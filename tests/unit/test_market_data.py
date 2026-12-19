"""所有样本为 synthetic，默认不联网。"""

import json
import subprocess
from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from fundpilot.ingestion.models import Observation, Request, Universe
from fundpilot.ingestion.quality import inspect
from fundpilot.ingestion.service import IngestionService
from fundpilot.providers.akshare import AKShareProvider
from fundpilot.providers.market import ProviderClient, ProviderError
from fundpilot.storage import SQLiteStore, StorageError
from fundpilot.storage.market import MarketRepository

AT = datetime(2026, 12, 18, 22, tzinfo=ZoneInfo("Asia/Shanghai"))
DAY = date(2026, 12, 18)
REQUEST = Request(dataset="fund_nav", symbol="000001", start=DAY, end=DAY)


def observation(value="1.0001", *, source="mock", at=AT, day=DAY):
    return Observation(
        dataset="fund_nav",
        symbol="000001",
        day=day,
        values={"nav": value},
        source=source,
        fetched_at=at,
        available_at=at,
        synthetic=True,
    )


class MockProvider:
    name = "mock"

    def __init__(self, rows=None, failures=0):
        self.rows = rows if rows is not None else [observation()]
        self.failures = failures
        self.calls = 0

    def fetch(self, request):
        self.calls += 1
        if self.calls <= self.failures:
            raise ProviderError("synthetic outage")
        return self.rows


@pytest.fixture
def repository(tmp_path):
    with SQLiteStore(tmp_path / "synthetic.sqlite3") as store:
        yield MarketRepository(store, allow_synthetic=True)


def client(provider, **kwargs):
    return ProviderClient([provider], interval=0, cache_seconds=0, **kwargs)


def test_idempotent_reopen_and_precise_values(tmp_path):
    path = tmp_path / "synthetic.sqlite3"
    for _ in range(2):
        with SQLiteStore(path) as store:
            repo = MarketRepository(store, allow_synthetic=True)
            IngestionService(repo, client(MockProvider())).collect(REQUEST, expected_days={DAY})
            rows = repo.query("fund_nav", "000001", AT)
            assert rows[0].values["nav"] == Decimal("1.0001")
            assert rows[0].symbol == "000001"
            assert store.execute("SELECT COUNT(*) FROM fund_nav").fetchone()[0] == 1
            assert store.execute("SELECT COUNT(*) FROM ingestion_jobs").fetchone()[0] >= 1


def test_revision_asof_and_timezone(repository):
    provider = MockProvider()
    service = IngestionService(repository, client(provider))
    service.collect(REQUEST, expected_days={DAY})
    later = AT + timedelta(hours=1)
    provider.rows = [observation("1.0002", at=later)]
    service.collect(REQUEST, expected_days={DAY})
    assert repository.query("fund_nav", "000001", AT - timedelta(seconds=1)) == []
    assert repository.query("fund_nav", "000001", AT)[0].values["nav"] == Decimal("1.0001")
    assert repository.query("fund_nav", "000001", later)[0].values["nav"] == Decimal("1.0002")
    utc = later.astimezone(ZoneInfo("UTC"))
    assert repository.query("fund_nav", "000001", utc)[0].values["nav"] == Decimal("1.0002")
    assert (
        repository.store.execute(
            "SELECT COUNT(*) FROM data_quality_events WHERE kind='revision'"
        ).fetchone()[0]
        == 1
    )
    with pytest.raises(ValueError):
        repository.query("fund_nav", "000001", datetime(2026, 12, 19))


def test_failure_preserves_existing_history_and_health(repository):
    IngestionService(repository, client(MockProvider())).collect(REQUEST)
    with pytest.raises(ProviderError):
        IngestionService(repository, client(MockProvider(failures=100))).collect(REQUEST)
    assert len(repository.query("fund_nav", "000001", AT)) == 1
    assert (
        repository.store.execute(
            "SELECT COUNT(*) FROM ingestion_jobs WHERE status='failed'"
        ).fetchone()[0]
        == 1
    )
    assert (
        repository.store.execute("SELECT COUNT(*) FROM provider_health WHERE success=0").fetchone()[
            0
        ]
        == 2
    )


def test_retry_fallback_and_expiring_cache():
    times = [0.0]
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        times[0] += seconds

    failing = MockProvider(failures=100)
    secondary = MockProvider()
    provider_client = ProviderClient(
        [failing, secondary],
        attempts=2,
        interval=1,
        cache_seconds=10,
        clock=lambda: times[0],
        sleep=sleep,
    )
    assert provider_client.fetch(REQUEST)
    assert failing.calls == 2 and secondary.calls == 1
    assert len(provider_client.health) == 3
    assert sum(sleeps) >= 2
    cached = provider_client.fetch(REQUEST)
    cached[0].values["nav"] = Decimal("999")
    assert provider_client.fetch(REQUEST)[0].values["nav"] == Decimal("1.0001")
    times[0] += 11
    secondary.failures = 100
    with pytest.raises(ProviderError):
        provider_client.fetch(REQUEST)


@pytest.mark.parametrize("value", ["0", "-1", "NaN", "Infinity"])
def test_invalid_nav(value):
    with pytest.raises(ValidationError):
        observation(value)


def test_naive_future_and_backdated_availability():
    with pytest.raises(ValidationError):
        observation(at=AT.replace(tzinfo=None))
    with pytest.raises(ValidationError):
        observation(day=DAY + timedelta(days=1))
    row = observation().model_dump()
    row["available_at"] = AT - timedelta(hours=1)
    with pytest.raises(ValidationError):
        Observation.model_validate(row)


def test_quality_missing_duplicate_conflict_and_split():
    report = inspect([observation(), observation()], expected_days={DAY - timedelta(days=1), DAY})
    assert {kind for kind, _ in report.events} == {"duplicate", "missing_dates"}
    assert not report.ready and report.score == 60
    assert inspect([observation(), observation("2")]).quarantine
    assert inspect([observation(), observation("2", day=DAY - timedelta(days=1))]).quarantine
    assert not inspect([observation()]).ready


def test_quarantine_keeps_raw_batch_without_mutating_history(repository):
    provider = MockProvider([observation(), observation("2")])
    count, report = IngestionService(repository, client(provider)).collect(REQUEST)
    assert report.quarantine and count == 0
    assert repository.query("fund_nav", "000001", AT) == []
    assert (
        len(json.loads(repository.store.execute("SELECT payload FROM data_versions").fetchone()[0]))
        == 2
    )


def test_sources_conflict_saved_separately(repository):
    service = IngestionService(repository, client(MockProvider()))
    service.collect(REQUEST)
    alternate = MockProvider([observation("1.2", source="secondary")])
    alternate.name = "secondary"
    IngestionService(repository, client(alternate)).collect(REQUEST)
    assert repository.query("fund_nav", "000001", AT, source="mock")[0].values["nav"] == Decimal(
        "1.0001"
    )
    assert repository.query("fund_nav", "000001", AT, source="secondary")[0].values[
        "nav"
    ] == Decimal("1.2")
    assert (
        repository.store.execute(
            "SELECT COUNT(*) FROM data_quality_events WHERE kind='source_conflict'"
        ).fetchone()[0]
        == 1
    )


def test_synthetic_rejected_by_default(tmp_path):
    with SQLiteStore(tmp_path / "actual.sqlite3") as store:
        repo = MarketRepository(store)
        with pytest.raises(ValueError, match="synthetic"):
            IngestionService(repo, client(MockProvider())).collect(REQUEST)
        assert store.execute("SELECT COUNT(*) FROM fund_nav").fetchone()[0] == 0


def test_interrupted_commit_rolls_back_and_can_retry(repository):
    repository.store.connection.execute("""
        CREATE TRIGGER synthetic_failure BEFORE INSERT ON fund_nav
        BEGIN SELECT RAISE(ABORT, 'synthetic disk failure'); END
    """)
    with pytest.raises(StorageError):
        IngestionService(repository, client(MockProvider())).collect(REQUEST)
    assert repository.store.execute("SELECT COUNT(*) FROM fund_nav").fetchone()[0] == 0
    assert repository.store.execute("SELECT COUNT(*) FROM data_versions").fetchone()[0] == 1
    repository.store.connection.execute("DROP TRIGGER synthetic_failure")
    IngestionService(repository, client(MockProvider())).collect(REQUEST)
    assert len(repository.query("fund_nav", "000001", AT)) == 1


@pytest.mark.parametrize("rows", [[], [observation(source="wrong")]])
def test_empty_or_wrong_source_fails(rows):
    with pytest.raises(ProviderError):
        client(MockProvider(rows)).fetch(REQUEST)


def test_worker_timeout_is_bounded():
    with patch(
        "fundpilot.providers.akshare.subprocess.run",
        side_effect=subprocess.TimeoutExpired("synthetic", 0.01),
    ):
        with pytest.raises(ProviderError, match="timed out"):
            AKShareProvider(timeout=0.01).fetch(REQUEST)


@pytest.mark.parametrize(
    "output", ["{}", "[{}]", "not-json", '[{"day":"2026-12-18","values":{"nav":0}}]']
)
def test_worker_malformed_response(output):
    with patch(
        "fundpilot.providers.akshare.subprocess.run",
        return_value=subprocess.CompletedProcess("synthetic", 0, stdout=output),
    ):
        with pytest.raises(ProviderError):
            AKShareProvider().fetch(REQUEST)


def test_worker_adapter_success_and_unsupported_secondary():
    with patch(
        "fundpilot.providers.akshare.subprocess.run",
        return_value=subprocess.CompletedProcess(
            "synthetic", 0, stdout='[{"day":"2020-01-01","values":{"nav":"1.1234"}}]'
        ),
    ):
        rows = AKShareProvider().fetch(REQUEST)
        assert rows[0].published_at is None
        assert rows[0].available_at == rows[0].fetched_at
        assert rows[0].values["nav"] == Decimal("1.1234")
    with pytest.raises(ProviderError, match="only"):
        AKShareProvider("tx").fetch(REQUEST)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"funds": ["000001", "000001"]},
        {"funds": [1]},
        {"indices": ["../bad"]},
        {"overlap_days": 0},
    ],
)
def test_invalid_universe(kwargs):
    with pytest.raises(ValidationError):
        Universe(start=DAY, **kwargs)


def test_index_ohlc_validation():
    kwargs = dict(
        dataset="index_daily",
        symbol="sh000300",
        day=DAY,
        source="mock",
        fetched_at=AT,
        available_at=AT,
        synthetic=True,
    )
    assert Observation(**kwargs, values={"open": 2, "high": 3, "low": 1, "close": 2})
    with pytest.raises(ValidationError):
        Observation(**kwargs, values={"open": 2, "high": 1, "low": 3, "close": 2})


def test_incremental_daily_uses_overlap_and_restarts(repository):
    requests = []

    class DailyProvider:
        name = "mock"

        def fetch(self, request):
            requests.append(request)
            return [
                Observation(
                    dataset=request.dataset,
                    symbol=request.symbol,
                    day=DAY,
                    values={"is_open": 1}
                    if request.dataset == "trading_calendar"
                    else {"nav": "1"},
                    source=self.name,
                    fetched_at=AT,
                    available_at=AT,
                    synthetic=True,
                )
            ]

    universe = Universe(funds=["000001"], start=DAY - timedelta(days=100), overlap_days=7)
    for _ in range(2):
        IngestionService(repository, client(DailyProvider())).daily(universe, DAY)
    assert requests[1].start == universe.start
    assert requests[3].start == DAY - timedelta(days=7)
    assert repository.store.execute("SELECT COUNT(*) FROM fund_nav").fetchone()[0] == 1
    assert repository.latest_day("fund_nav", "000001") == DAY


def test_unknown_dataset_cannot_be_sql_identifier(repository):
    with pytest.raises(ValueError):
        repository.query("fund_nav; DROP TABLE fund_nav", "000001", AT)


def test_query_refuses_unresolved_source_conflicts(repository):
    IngestionService(repository, client(MockProvider())).collect(REQUEST)
    alternate = MockProvider([observation("1.2", source="secondary")])
    alternate.name = "secondary"
    IngestionService(repository, client(alternate)).collect(REQUEST)
    with pytest.raises(ValueError, match="conflicting sources"):
        repository.query("fund_nav", "000001", AT)
