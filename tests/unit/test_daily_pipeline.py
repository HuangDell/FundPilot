"""隔离临时库与固定 mock 来源验证单账户日频编排，不访问网络。"""

import fcntl
import json
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from conftest import stamp, synthetic_calendar, synthetic_rules
from fundpilot.ingestion.models import Observation
from fundpilot.providers.fund_rules import RuleBundle
from fundpilot.providers.market import ProviderClient, ProviderError
from fundpilot.scheduler import daily
from fundpilot.scheduler.config import DailyConfig, verify_storage
from fundpilot.scheduler.daily import AlreadyRunning, DailyPipeline
from fundpilot.scheduler.systemd import quote, render_units
from fundpilot.simulation import SimulationEngine, SimulationError, SimulationRepository, Status
from fundpilot.storage import SQLiteStore


class MockProvider:
    name = "mock-provider"

    def __init__(self, clock):
        self.clock = clock
        self.calls = 0
        self.missing = self.fail = self.synthetic = self.abnormal = self.cross_midnight = False

    def fetch(self, request):
        self.calls += 1
        if self.fail:
            raise ProviderError("mock unavailable")
        days = [d for d in synthetic_calendar().open_days if request.start <= d <= request.end]
        if self.missing and request.dataset == "fund_nav":
            days = days[:-1]
        rows = []
        for day in days:
            if request.dataset == "fund_nav":
                values = {"nav": "2" if self.abnormal and day == days[-1] else "1"}
            elif request.dataset == "index_daily":
                values = {key: "100" for key in ("open", "high", "low", "close")}
            else:
                values = {"is_open": "1"}
            rows.append(
                Observation(
                    dataset=request.dataset,
                    symbol=request.symbol,
                    day=day,
                    values=values,
                    source=self.name,
                    fetched_at=self.clock[0],
                    available_at=self.clock[0],
                    synthetic=self.synthetic,
                )
            )
        if self.cross_midnight and request.dataset == "index_daily":
            self.clock[0] += timedelta(days=1)
        return rows


@pytest.fixture
def deployment(tmp_path, monkeypatch):
    # actual 输入契约仅用于覆盖部署检查，固定样本明确标记 mock 并只写临时库。
    monkeypatch.setattr(daily, "verify_storage", lambda config: None)
    config = DailyConfig(
        storage_root=tmp_path,
        data_dir=tmp_path / "data",
        symbol="000001",
        start=date(2025, 1, 2),
        confirmation_days=1,
        settlement_days=3,
        cutoff="15:00",
    )
    clock = [stamp("2025-01-03", "21:00")]
    provider = MockProvider(clock)

    def rules():
        return RuleBundle(
            synthetic_calendar().model_copy(
                update={
                    "data_mode": "actual",
                    "source": "mock-rules",
                    "available_at": clock[0],
                }
            ),
            synthetic_rules().model_copy(
                update={
                    "data_mode": "actual",
                    "source": "mock-rules",
                    "available_at": clock[0],
                }
            ),
            ("mock timing assumption",),
        )

    return (
        DailyPipeline(
            config,
            client=ProviderClient([provider], attempts=1, interval=0, cache_seconds=0),
            rule_source=rules,
            clock=lambda: clock[0],
        ),
        provider,
        clock,
    )


def account(pipeline):
    with SQLiteStore(pipeline.config.database) as store:
        return SimulationRepository(store).get("paper")


def attempts(pipeline):
    with SQLiteStore(pipeline.config.database) as store:
        return [
            r[0]
            for r in store.execute(
                "SELECT status FROM daily_pipeline_attempts ORDER BY rowid"
            ).fetchall()
        ]


def test_idempotent_retry_with_new_time_restores_report_without_network(deployment):
    pipeline, provider, clock = deployment
    first = pipeline.run()
    assert first["status"] == "completed" and not first["reused"]
    assert first["report"]["assumptions"] == ["mock timing assumption"]
    before = account(pipeline)
    assert len(before.orders) == 1 and before.frozen_cash == Decimal("100")
    assert provider.calls == 3
    for path in (pipeline.config.report_dir / "2025-01-03").glob("*.json"):
        path.unlink()
    clock[0] += timedelta(hours=1)
    provider.fail = True
    second = pipeline.run()
    assert second["reused"] and second["report"] == first["report"]
    assert provider.calls == 3 and account(pipeline) == before
    assert list((pipeline.config.report_dir / "2025-01-03").glob("*.json"))
    assert attempts(pipeline) == ["completed", "completed"]


def test_missing_data_pauses_persists_then_resumes(deployment):
    pipeline, provider, clock = deployment
    provider.missing = True
    first = pipeline.run()
    assert first["status"] == "paused" and "fund_nav" in first["reason"]
    assert not account(pipeline).orders
    assert (
        json.loads((pipeline.config.report_dir / "pipeline-latest.json").read_text())["status"]
        == "paused"
    )
    provider.missing = False
    clock[0] += timedelta(minutes=30)
    assert pipeline.run()["status"] == "completed"
    assert len(account(pipeline).orders) == 1
    assert attempts(pipeline) == ["paused", "completed"]


@pytest.mark.parametrize("kind", ["stale", "future", "synthetic", "coverage", "timing"])
def test_unavailable_rules_pause_before_fetch(deployment, kind):
    from dataclasses import replace

    pipeline, provider, _ = deployment
    source = pipeline.rule_source

    def invalid():
        bundle = source()
        if kind == "stale":
            bundle.rules.available_at -= timedelta(days=1)
        elif kind == "future":
            bundle.calendar.available_at += timedelta(hours=1)
        elif kind == "synthetic":
            bundle.rules.data_mode = "synthetic"
        elif kind == "coverage":
            return replace(
                bundle,
                calendar=bundle.calendar.model_copy(
                    update={
                        "covered_until": date(2025, 1, 2),
                    }
                ),
            )
        else:
            bundle.rules.confirmation_days = 2
        return bundle

    pipeline.rule_source = invalid
    assert pipeline.run()["status"] == "paused"
    assert provider.calls == 0 and not account(pipeline).orders


@pytest.mark.parametrize("kind", ["fail", "synthetic", "abnormal", "cross_midnight"])
def test_source_errors_never_generate_orders(deployment, kind):
    pipeline, provider, _ = deployment
    setattr(provider, kind, True)
    result = pipeline.run()
    assert result["status"] in {"paused", "failed"}
    assert result["reason"] and not account(pipeline).orders
    assert attempts(pipeline) == [result["status"]]


def test_weekend_then_open_days_and_confirmation(deployment):
    pipeline, _, clock = deployment
    clock[0] = stamp("2025-01-04", "21:00")
    weekend = pipeline.run()
    assert weekend["status"] == "completed"
    assert weekend["valuation_date"] == "2025-01-03"
    assert weekend["report"]["decision_count"] == 0 and not account(pipeline).orders
    clock[0] = stamp("2025-01-06", "21:00")
    assert pipeline.run()["report"]["decision_count"] == 1
    assert len(account(pipeline).orders) == 1
    clock[0] = stamp("2025-01-08", "21:00")
    pipeline.run()
    saved = account(pipeline)
    assert len(saved.orders) == 1
    assert next(iter(saved.orders.values())).status == Status.COMPLETED
    with SQLiteStore(pipeline.config.database) as store:
        assert SimulationRepository(store).replay("paper") == saved


def test_process_lock_prevents_concurrent_creation(deployment):
    pipeline, _, _ = deployment
    path = pipeline.config.data_dir / "logs" / "paper-daily.lock"
    path.parent.mkdir(parents=True)
    with path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(AlreadyRunning):
            pipeline.run()
        assert not pipeline.config.database.exists()


def test_interrupt_rolls_back_order_and_retries(deployment, monkeypatch):
    pipeline, _, clock = deployment
    submit = SimulationEngine.submit

    def interrupted(*args, **kwargs):
        submit(*args, **kwargs)
        raise KeyboardInterrupt()

    monkeypatch.setattr(SimulationEngine, "submit", interrupted)
    with pytest.raises(KeyboardInterrupt):
        pipeline.run()
    assert not account(pipeline).orders and attempts(pipeline) == ["interrupted"]
    monkeypatch.setattr(SimulationEngine, "submit", submit)
    clock[0] += timedelta(minutes=30)
    assert pipeline.run()["status"] == "completed" and len(account(pipeline).orders) == 1


def test_abandoned_attempt_is_recovered(deployment):
    pipeline, _, clock = deployment
    pipeline.run()
    with SQLiteStore(pipeline.config.database) as store, store.transaction():
        store.execute(
            "INSERT INTO daily_pipeline_attempts "
            "VALUES ('crash', ?, ?, NULL, 'running', NULL, NULL)",
            ("2025-01-03", clock[0].isoformat()),
        )
    pipeline.run()
    assert attempts(pipeline) == ["completed", "interrupted", "completed"]


def test_export_failure_after_commit_reuses_order(deployment, monkeypatch):
    pipeline, provider, clock = deployment
    original = daily.atomic_json

    def blocked(path, payload):
        if path.name == "pipeline-latest.json":
            raise OSError("mock export unavailable")
        original(path, payload)

    monkeypatch.setattr(daily, "atomic_json", blocked)
    with pytest.raises(OSError, match="mock export"):
        pipeline.run()
    before = account(pipeline)
    assert len(before.orders) == 1
    monkeypatch.setattr(daily, "atomic_json", original)
    clock[0] += timedelta(minutes=30)
    provider.fail = True
    assert pipeline.run()["reused"] and account(pipeline) == before


def test_account_bootstrap_rolls_back_configuration_failure(deployment, monkeypatch):
    pipeline, _, _ = deployment
    execute = SQLiteStore.execute

    def broken(self, sql, parameters=()):
        if sql.startswith("INSERT INTO daily_pipeline_settings"):
            raise RuntimeError("mock config failure")
        return execute(self, sql, parameters)

    monkeypatch.setattr(SQLiteStore, "execute", broken)
    with pytest.raises(RuntimeError):
        pipeline.run()
    with SQLiteStore(pipeline.config.database) as store:
        assert store.execute("SELECT COUNT(*) FROM simulation_accounts").fetchone()[0] == 0
        assert store.execute("SELECT COUNT(*) FROM simulation_events").fetchone()[0] == 0


def test_configuration_change_requires_explicit_migration(deployment):
    pipeline, _, _ = deployment
    pipeline.run()
    before = account(pipeline)
    pipeline.config = pipeline.config.model_copy(update={"amount": Decimal("200")})
    with pytest.raises(SimulationError, match="configuration changed"):
        pipeline.run()
    assert account(pipeline) == before


def test_additional_account_is_rejected(deployment):
    pipeline, _, clock = deployment
    pipeline.run()
    with SQLiteStore(pipeline.config.database) as store:
        SimulationEngine(SimulationRepository(store), [], []).create_account(
            "other", Decimal("100"), clock[0]
        )
    with pytest.raises(SimulationError, match="single paper account"):
        pipeline.run()


def test_config_rejects_multiple_accounts_and_path_escape(deployment):
    config = deployment[0].config.model_dump()
    with pytest.raises(ValidationError):
        DailyConfig.model_validate({**config, "accounts": []})
    with pytest.raises(ValidationError):
        DailyConfig.model_validate({**config, "data_dir": Path("/other")})


def test_unmounted_storage_fails_without_creating_data(deployment):
    pipeline, _, _ = deployment
    with pytest.raises(OSError, match="not mounted"):
        verify_storage(pipeline.config)
    assert not pipeline.config.data_dir.exists()


def test_low_space_fails_before_run(deployment, monkeypatch):
    from collections import namedtuple

    pipeline, _, _ = deployment
    monkeypatch.setattr(Path, "is_mount", lambda path: True)
    usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(
        "fundpilot.scheduler.config.shutil.disk_usage", lambda path: usage(100, 99, 1)
    )
    with pytest.raises(OSError, match="insufficient free space"):
        verify_storage(pipeline.config)


def test_systemd_units_use_single_config_and_ssd(deployment):
    config = deployment[0].config
    units = render_units(config, Path("/repo/configs/daily.json"), Path("/repo"), "smile")
    service, timer = units["fundpilot-daily.service"], units["fundpilot-daily.timer"]
    assert "User=smile" in service and "--config" in service and "--account" not in service
    assert "ExecStartPre=/usr/bin/mountpoint -q" in service and "RequiresMountsFor=" in service
    assert "MemoryMax=1G" in service and "RestartPreventExitStatus=75" in service
    assert "UnsetEnvironment=http_proxy" in service
    assert "Persistent=true" in timer and config.on_calendar in timer
    assert quote("/a%/$b", command=True) == '"/a%%/$$b"'
    with pytest.raises(ValueError):
        quote("bad\nvalue")


@pytest.mark.parametrize("status,code", [("completed", 0), ("paused", 2), ("failed", 1)])
def test_cli_exit_status_is_machine_readable(deployment, monkeypatch, capsys, status, code):
    import sys

    from fundpilot.scheduler import __main__ as cli

    pipeline, _, _ = deployment
    path = pipeline.config.data_dir.parent / "daily.json"
    path.write_text(pipeline.config.model_dump_json())
    monkeypatch.setattr(cli, "verify_storage", lambda config: None)
    monkeypatch.setattr(
        cli.DailyPipeline,
        "run",
        lambda self: {
            "status": status,
            "reason": "mock",
            "day": "2025-01-03",
            "attempt_id": "mock",
            "reused": False,
        },
    )
    monkeypatch.setattr(sys, "argv", ["daily", "--config", str(path)])
    with pytest.raises(SystemExit) as result:
        cli.main()
    assert result.value.code == code
    assert json.loads(capsys.readouterr().out)["status"] == status


def test_cli_lock_conflict_returns_75(deployment, monkeypatch, capsys):
    import sys

    from fundpilot.scheduler import __main__ as cli

    pipeline, _, _ = deployment
    path = pipeline.config.data_dir.parent / "daily.json"
    path.write_text(pipeline.config.model_dump_json())
    monkeypatch.setattr(cli, "verify_storage", lambda config: None)

    def busy(self):
        raise AlreadyRunning("mock lock")

    monkeypatch.setattr(cli.DailyPipeline, "run", busy)
    monkeypatch.setattr(sys, "argv", ["daily", "--config", str(path)])
    with pytest.raises(SystemExit) as result:
        cli.main()
    assert result.value.code == 75
    assert json.loads(capsys.readouterr().out)["status"] == "busy"


def test_float_money_and_systemd_line_injection_are_rejected(deployment):
    config = deployment[0].config.model_dump()
    for change in ({"amount": 100.1}, {"on_calendar": "daily\nExecStart=/other"}):
        with pytest.raises(ValidationError):
            DailyConfig.model_validate({**config, **change})


def test_storage_rejects_directory_symlink_escape(deployment, monkeypatch, tmp_path):
    pipeline, _, _ = deployment
    monkeypatch.setattr(Path, "is_mount", lambda path: True)
    outside = tmp_path.parent / f"outside-{tmp_path.name}"
    outside.mkdir()
    pipeline.config.data_dir.mkdir()
    (pipeline.config.data_dir / "logs").symlink_to(outside, target_is_directory=True)
    with pytest.raises(OSError, match="escapes"):
        verify_storage(pipeline.config)


def test_old_gap_outside_overlap_is_backfilled_before_decision(deployment):
    pipeline, provider, clock = deployment
    clock[0] = stamp("2025-02-28", "21:00")
    fetch = provider.fetch

    def missing_old_day(request):
        rows = fetch(request)
        return [r for r in rows if request.dataset != "fund_nav" or r.day != date(2025, 1, 2)]

    provider.fetch = missing_old_day
    assert pipeline.run()["status"] == "paused"
    clock[0] = stamp("2025-03-03", "21:00")
    provider.fetch = fetch
    resumed = pipeline.run()
    assert resumed["status"] == "completed"
    assert len(account(pipeline).orders) == 1
    nav_check = next(row for row in resumed["checks"] if row["dataset"] == "fund_nav")
    assert nav_check["inserted"] == 2
