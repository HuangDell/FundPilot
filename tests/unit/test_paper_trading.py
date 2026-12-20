"""P5 最小日频运行器的幂等、恢复和数据不足回归。"""

from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest

from conftest import nav, stamp, synthetic_calendar, synthetic_rules
from fundpilot.simulation import (
    DailyPaperRunner,
    PaperRunConflict,
    SimulationEngine,
    SimulationError,
    SimulationRepository,
    Status,
)
from fundpilot.storage import SQLiteStore
from fundpilot.strategies.baseline import BuyAndHoldStrategy, CashStrategy, FixedDcaStrategy


def test_daily_run_is_idempotent_and_writes_report(tmp_path: Path):
    path = tmp_path / "paper.sqlite3"
    report_dir = tmp_path / "reports"
    with SQLiteStore(path) as store:
        repository = SimulationRepository(store)
        engine = SimulationEngine(repository, [synthetic_calendar()], [synthetic_rules()])
        engine.create_account("paper-a", D("1000"), stamp("2025-01-02", "08:00"))
        runner = DailyPaperRunner(engine, repository, report_dir)
        at = stamp("2025-01-02", "21:00")
        records = [nav("2025-01-02", "1")]
        first = runner.run(
            "paper-a", BuyAndHoldStrategy("000001"), at, records, {"000001": date(2025, 1, 2)}
        )
        repeated = runner.run(
            "paper-a", BuyAndHoldStrategy("000001"), at, records, {"000001": date(2025, 1, 2)}
        )
        assert first == repeated
        assert first.status == "completed"
        assert len(first.orders) == 1
        assert first.orders[0].status == Status.PENDING_NAV
        assert first.orders[0].reason == "initial buy and hold allocation"
        assert first.snapshot is not None and first.snapshot.frozen_cash == D("1000")
        assert store.execute("SELECT COUNT(*) FROM paper_daily_runs").fetchone()[0] == 1
        report_path = (
            report_dir
            / "2025-01-02"
            / f"{runner._order_id('paper-a', date(2025, 1, 2), 0).split('-')[1]}.json"
        )
        assert report_path.exists()
        with pytest.raises(PaperRunConflict, match="different inputs"):
            runner.run(
                "paper-a",
                BuyAndHoldStrategy("000001"),
                at,
                [nav("2025-01-02", "1.1")],
                {"000001": date(2025, 1, 2)},
            )


def test_daily_dca_counter_survives_restart_without_duplicate_order(tmp_path: Path):
    path = tmp_path / "paper.sqlite3"
    report_dir = tmp_path / "reports"
    first_at = stamp("2025-01-02", "21:00")
    first_navs = [nav("2025-01-02", "1")]
    with SQLiteStore(path) as store:
        repository = SimulationRepository(store)
        engine = SimulationEngine(repository, [synthetic_calendar()], [synthetic_rules()])
        engine.create_account("dca", D("1000"), stamp("2025-01-02", "08:00"))
        runner = DailyPaperRunner(engine, repository, report_dir)
        strategy = FixedDcaStrategy("000001", D("100"), interval=2)
        one = runner.run("dca", strategy, first_at, first_navs, {"000001": date(2025, 1, 2)})
        assert len(one.orders) == 1 and strategy._decisions == 0

    with SQLiteStore(path) as store:
        repository = SimulationRepository(store)
        engine = SimulationEngine(repository, [synthetic_calendar()], [synthetic_rules()])
        runner = DailyPaperRunner(engine, repository, report_dir)
        two = runner.run(
            "dca",
            FixedDcaStrategy("000001", D("100"), interval=2),
            stamp("2025-01-03", "21:00"),
            [nav("2025-01-02", "1"), nav("2025-01-03", "1.1")],
            {"000001": date(2025, 1, 3)},
        )
        assert not two.orders
        assert two.decision_count == 2
        three = runner.run(
            "dca",
            FixedDcaStrategy("000001", D("100"), interval=2),
            stamp("2025-01-06", "21:00"),
            [nav("2025-01-02", "1"), nav("2025-01-03", "1.1"), nav("2025-01-06", "1.2")],
            {"000001": date(2025, 1, 6)},
        )
        assert len(three.orders) == 1
        assert three.orders[0].order_id.endswith("-0")
        account = repository.get("dca")
        assert len(account.orders) == 2
        assert repository.replay("dca") == account
        assert account.orders[three.orders[0].order_id].status == Status.PENDING_NAV


def test_missing_price_pauses_without_record_then_retries(tmp_path: Path):
    path = tmp_path / "paper.sqlite3"
    at = stamp("2025-01-02", "21:00")
    with SQLiteStore(path) as store:
        repository = SimulationRepository(store)
        engine = SimulationEngine(repository, [synthetic_calendar()], [synthetic_rules()])
        engine.create_account("cash", D("1000"), stamp("2025-01-02", "08:00"))
        runner = DailyPaperRunner(engine, repository, tmp_path / "reports")
        paused = runner.run("cash", CashStrategy(), at, [], {})
        assert paused.status == "completed"

        engine.create_account("buy", D("1000"), stamp("2025-01-02", "08:00"))
        paused = runner.run("buy", BuyAndHoldStrategy("000001"), at, [], {})
        assert paused.status == "paused"
        assert "NAV unavailable" in (paused.reason or "")
        assert (
            store.execute(
                "SELECT COUNT(*) FROM paper_daily_runs WHERE account_id='buy'"
            ).fetchone()[0]
            == 0
        )
        resumed = runner.run(
            "buy",
            BuyAndHoldStrategy("000001"),
            at,
            [nav("2025-01-02", "1")],
            {"000001": date(2025, 1, 2)},
        )
        assert resumed.status == "completed"
        assert len(resumed.orders) == 1


def test_daily_accounts_are_independent(tmp_path: Path):
    path = tmp_path / "paper.sqlite3"
    with SQLiteStore(path) as store:
        repository = SimulationRepository(store)
        engine = SimulationEngine(repository, [synthetic_calendar()], [synthetic_rules()])
        engine.create_account("cash", D("1000"), stamp("2025-01-02", "08:00"))
        engine.create_account("buy", D("500"), stamp("2025-01-02", "08:00"))
        runner = DailyPaperRunner(engine, repository, tmp_path / "reports")
        at = stamp("2025-01-02", "21:00")
        data = [nav("2025-01-02", "1")]
        cash = runner.run("cash", CashStrategy(), at, data, {})
        buy_report = runner.run(
            "buy", BuyAndHoldStrategy("000001"), at, data, {"000001": date(2025, 1, 2)}
        )
        assert cash.account.available_cash == D("1000")
        assert buy_report.account.frozen_cash == D("500")


def test_daily_transaction_rolls_back_after_order_submission(tmp_path: Path, monkeypatch):
    with SQLiteStore(tmp_path / "paper.sqlite3") as store:
        repository = SimulationRepository(store)
        engine = SimulationEngine(repository, [synthetic_calendar()], [synthetic_rules()])
        before = engine.create_account("crash", D("1000"), stamp("2025-01-02", "08:00"))
        runner = DailyPaperRunner(engine, repository, tmp_path / "reports")
        submit = engine.submit

        def fail_after_submit(*args, **kwargs):
            submit(*args, **kwargs)
            raise RuntimeError("simulated interruption after order")

        monkeypatch.setattr(engine, "submit", fail_after_submit)
        arguments = (
            "crash",
            FixedDcaStrategy("000001", D("100")),
            stamp("2025-01-02", "21:00"),
            [nav("2025-01-02", "1")],
            {"000001": date(2025, 1, 2)},
        )
        with pytest.raises(RuntimeError, match="simulated interruption"):
            runner.run(*arguments)
        assert repository.get("crash") == before
        assert len(repository.history("crash")) == 1
        assert store.execute("SELECT COUNT(*) FROM paper_daily_runs").fetchone()[0] == 0
        monkeypatch.setattr(engine, "submit", submit)
        resumed = runner.run(*arguments)
        assert resumed.decision_count == 1 and len(resumed.orders) == 1


def test_weekends_do_not_advance_dca_decisions_and_configuration_is_fixed(tmp_path: Path):
    with SQLiteStore(tmp_path / "paper.sqlite3") as store:
        repository = SimulationRepository(store)
        engine = SimulationEngine(repository, [synthetic_calendar()], [synthetic_rules()])
        engine.create_account("dca", D("1000"), stamp("2025-01-03", "08:00"))
        runner = DailyPaperRunner(engine, repository, tmp_path / "reports")
        strategy = FixedDcaStrategy("000001", D("100"), 2)
        records = [nav("2025-01-03", "1")]
        first = runner.run(
            "dca", strategy, stamp("2025-01-03", "21:00"), records, {"000001": date(2025, 1, 3)}
        )
        weekend = runner.run(
            "dca", strategy, stamp("2025-01-04", "21:00"), records, {"000001": date(2025, 1, 3)}
        )
        assert not weekend.signals and weekend.decision_count == 1
        monday = runner.run(
            "dca",
            strategy,
            stamp("2025-01-06", "21:00"),
            records + [nav("2025-01-06", "1.1")],
            {"000001": date(2025, 1, 6)},
        )
        assert monday.decision_count == 2 and not monday.signals
        assert monday.snapshot is not None and monday.snapshot.frozen_cash == D("100")
        assert next(iter(monday.account.orders.values())).status == Status.PENDING_CONFIRMATION
        # Later account changes do not prevent retrieval of an earlier completed report.
        assert (
            runner.run(
                "dca", strategy, stamp("2025-01-03", "21:00"), records, {"000001": date(2025, 1, 3)}
            )
            == first
        )
        with pytest.raises(PaperRunConflict, match="configuration changed"):
            runner.run("dca", CashStrategy(), stamp("2025-01-07", "21:00"), [], {})


def test_newly_confirmed_purchase_is_in_same_day_snapshot(tmp_path: Path):
    from datetime import time

    with SQLiteStore(tmp_path / "paper.sqlite3") as store:
        repository = SimulationRepository(store)
        engine = SimulationEngine(
            repository,
            [synthetic_calendar()],
            [synthetic_rules(confirmation_days=0, cutoff=time(23))],
        )
        engine.create_account("same-day", D("1000"), stamp("2025-01-02", "08:00"))
        report = DailyPaperRunner(engine, repository, tmp_path / "reports").run(
            "same-day",
            BuyAndHoldStrategy("000001"),
            stamp("2025-01-02", "21:00"),
            [nav("2025-01-02", "1")],
            {"000001": date(2025, 1, 2)},
        )
        assert report.orders[0].status == Status.COMPLETED
        assert report.snapshot is not None
        assert report.snapshot.positions[0].shares == D("1000")


@pytest.mark.parametrize("kind", ["estimated", "future", "different_mode", "calendar"])
def test_unusable_data_cannot_generate_orders(tmp_path: Path, kind: str):
    with SQLiteStore(tmp_path / "paper.sqlite3") as store:
        repository = SimulationRepository(store)
        calendar = synthetic_calendar()
        if kind == "calendar":
            calendar.available_at = stamp("2025-01-03")
        engine = SimulationEngine(repository, [calendar], [synthetic_rules()])
        engine.create_account("buy", D("1000"), stamp("2025-01-02", "08:00"))
        record = nav("2025-01-02", "1")
        if kind == "estimated":
            record.estimated = True
        elif kind == "future":
            record.available_at = stamp("2025-01-03")
        elif kind == "different_mode":
            record.data_mode = "actual"
        runner = DailyPaperRunner(engine, repository, tmp_path / "reports")
        report = runner.run(
            "buy",
            BuyAndHoldStrategy("000001"),
            stamp("2025-01-02", "21:00"),
            [record],
            {"000001": date(2025, 1, 2)},
        )
        assert report.status == "paused"
        assert not repository.get("buy").orders


def test_concurrent_daily_calls_create_one_order(tmp_path: Path):
    from concurrent.futures import ThreadPoolExecutor

    database = tmp_path / "paper.sqlite3"
    with SQLiteStore(database) as store:
        repository = SimulationRepository(store)
        engine = SimulationEngine(repository, [synthetic_calendar()], [synthetic_rules()])
        engine.create_account("race", D("1000"), stamp("2025-01-02", "08:00"))

    def execute():
        with SQLiteStore(database) as store:
            repository = SimulationRepository(store)
            engine = SimulationEngine(repository, [synthetic_calendar()], [synthetic_rules()])
            return DailyPaperRunner(engine, repository, tmp_path / "reports").run(
                "race",
                BuyAndHoldStrategy("000001"),
                stamp("2025-01-02", "21:00"),
                [nav("2025-01-02", "1")],
                {"000001": date(2025, 1, 2)},
            )

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: execute(), range(2)))
    assert results[0] == results[1]
    with SQLiteStore(database) as store:
        assert len(SimulationRepository(store).get("race").orders) == 1


def test_runner_rejects_unsupported_strategy_and_naive_time(tmp_path: Path):
    from fundpilot.strategies.baseline import RebalanceStrategy

    with SQLiteStore(tmp_path / "paper.sqlite3") as store:
        repository = SimulationRepository(store)
        engine = SimulationEngine(repository, [synthetic_calendar()], [synthetic_rules()])
        engine.create_account("cash", D("1000"), stamp("2025-01-02", "08:00"))
        runner = DailyPaperRunner(engine, repository, tmp_path / "reports")
        with pytest.raises(SimulationError, match="timezone-aware"):
            runner.run("cash", CashStrategy(), stamp("2025-01-02").replace(tzinfo=None), [], {})
        with pytest.raises(SimulationError, match="minimum scope"):
            runner.run("cash", RebalanceStrategy({"000001": D("1")}), stamp("2025-01-02"), [], {})


def test_report_write_failure_can_resume_from_committed_database(tmp_path: Path):
    path = tmp_path / "paper.sqlite3"
    blocked_reports = tmp_path / "blocked"
    blocked_reports.write_text("file blocks the report directory", encoding="utf-8")
    at = stamp("2025-01-02", "21:00")
    data = [nav("2025-01-02", "1")]
    values = {"000001": date(2025, 1, 2)}
    with SQLiteStore(path) as store:
        repository = SimulationRepository(store)
        engine = SimulationEngine(repository, [synthetic_calendar()], [synthetic_rules()])
        engine.create_account("resume", D("1000"), stamp("2025-01-02", "08:00"))
        runner = DailyPaperRunner(engine, repository, blocked_reports)
        with pytest.raises(OSError):
            runner.run("resume", BuyAndHoldStrategy("000001"), at, data, values)
        account_before = repository.get("resume")
        assert len(account_before.orders) == 1
        assert store.execute("SELECT COUNT(*) FROM paper_daily_runs").fetchone()[0] == 1
        blocked_reports.unlink()
        runner.report_dir.mkdir()
        resumed = runner.run("resume", BuyAndHoldStrategy("000001"), at, data, values)
        assert resumed.status == "completed"
        assert repository.get("resume") == account_before
        assert len(resumed.orders) == 1


def test_daily_cli_uses_local_market_data_and_is_restart_safe(tmp_path: Path):
    import json
    import subprocess
    import sys

    from fundpilot.ingestion.models import Observation, Request
    from fundpilot.storage.market import MarketRepository

    database = tmp_path / "paper.sqlite3"
    rules_path = tmp_path / "rules.json"
    with SQLiteStore(database) as store:
        market = MarketRepository(store, allow_synthetic=True)
        at = stamp("2025-01-02", "20:00")
        job = market.begin(
            Request(
                dataset="fund_nav", symbol="000001", start=date(2025, 1, 2), end=date(2025, 1, 2)
            ),
            at,
        )
        observation = Observation(
            dataset="fund_nav",
            symbol="000001",
            day=date(2025, 1, 2),
            values={"nav": D("1")},
            source="synthetic",
            fetched_at=at,
            available_at=at,
            synthetic=True,
        )
        market.finish(job, [observation], [], [], at=at)
    rules_path.write_text(
        json.dumps(
            {
                "assumptions": ["synthetic test"],
                "calendar": synthetic_calendar().model_dump(mode="json"),
                "rules": synthetic_rules().model_dump(mode="json"),
            }
        ),
        encoding="utf-8",
    )
    command = [
        sys.executable,
        "scripts/run_paper_day.py",
        "--database",
        str(database),
        "--rules",
        str(rules_path),
        "--account",
        "cli-paper",
        "--symbol",
        "000001",
        "--at",
        "2025-01-02T21:00:00+08:00",
        "--valuation-date",
        "2025-01-02",
        "--strategy",
        "buy-hold",
        "--report-dir",
        str(tmp_path / "reports"),
    ]
    first = json.loads(subprocess.run(command, check=True, capture_output=True, text=True).stdout)
    second = json.loads(subprocess.run(command, check=True, capture_output=True, text=True).stdout)
    assert first == second
    assert first["status"] == "completed"
    assert first["assumptions"] == ["synthetic test"]
    with SQLiteStore(database) as store:
        repository = SimulationRepository(store)
        assert len(repository.get("cli-paper").orders) == 1
        assert repository.replay("cli-paper") == repository.get("cli-paper")
