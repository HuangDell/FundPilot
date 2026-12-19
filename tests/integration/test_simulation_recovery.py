"""synthetic 持久化、并发连接、故障注入和历史重放。"""

from decimal import Decimal as D
from pathlib import Path

import pytest

from conftest import buy, nav, stamp, synthetic_calendar, synthetic_rules
from fundpilot.simulation import SimulationEngine, SimulationRepository, Status
from fundpilot.storage import SQLiteStore, StorageError


def test_restart_replay_and_multiple_accounts(tmp_path: Path) -> None:
    path = tmp_path / "recovery.sqlite3"
    with SQLiteStore(path) as store:
        engine = SimulationEngine(
            SimulationRepository(store), [synthetic_calendar()], [synthetic_rules()]
        )
        engine.create_account("test", D("1000"), stamp("2025-01-02", "08:00"))
        engine.create_account("other", D("2000"), stamp("2025-01-02", "08:00"))
        buy(engine, "2025-01-02")
        engine.advance("test", stamp("2025-01-02", "21:00"), [nav("2025-01-02", "2")])
        assert engine.repository.get("test").orders["buy"].status == Status.PENDING_CONFIRMATION
    with SQLiteStore(path) as store:
        engine = SimulationEngine(
            SimulationRepository(store), [synthetic_calendar()], [synthetic_rules()]
        )
        state = engine.advance("test", stamp("2025-01-03"))
        assert state.lots["buy/buy"].shares == D("50")
        assert engine.repository.replay("test") == state
        assert not engine.repository.replay("test", through_revision=0).orders
        assert engine.repository.get("other").available_cash == D("2000")
        engine.advance("test", stamp("2025-01-03"), [nav("2025-01-02", "2")])
        assert engine.repository.get("test") == state
        assert len(engine.repository.history("test")) == state.revision + 1


def test_non_sql_exception_rolls_back(store: SQLiteStore) -> None:
    with pytest.raises(ValueError, match="injected"):
        with store.transaction() as connection:
            connection.execute("INSERT INTO app_metadata VALUES ('transient', 'value')")
            raise ValueError("injected failure")
    assert not store.connection.in_transaction
    assert store.execute("SELECT COUNT(*) FROM app_metadata").fetchone()[0] == 0


def test_journal_failure_rolls_back_account_and_retry_is_safe(engine: SimulationEngine) -> None:
    buy(engine, "2025-01-02")
    before = engine.repository.get("test")
    connection = engine.repository.store.connection
    connection.execute(
        "CREATE TEMP TRIGGER simulated_disk_failure BEFORE INSERT ON simulation_events "
        "BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END"
    )
    with pytest.raises(StorageError):
        engine.advance("test", stamp("2025-01-03"), [nav("2025-01-02", "2")])
    assert engine.repository.get("test") == before
    assert not connection.in_transaction
    connection.execute("DROP TRIGGER simulated_disk_failure")
    result = engine.advance("test", stamp("2025-01-03"), [nav("2025-01-02", "2")])
    assert result.lots["buy/buy"].shares == D("50")
    assert engine.repository.replay("test") == result


def test_two_connections_observe_reservations_and_duplicate_orders(
    engine: SimulationEngine,
) -> None:
    buy(engine, "2025-01-02", "800")
    with SQLiteStore(engine.repository.store.path) as second:
        other = SimulationEngine(
            SimulationRepository(second), [synthetic_calendar()], [synthetic_rules()]
        )
        assert buy(other, "2025-01-02", "800").status == Status.PENDING_NAV
        assert buy(other, "2025-01-02", "201", order="another").status == Status.REJECTED
    account = engine.repository.get("test")
    assert account.available_cash == D("200") and account.frozen_cash == D("800")


@pytest.mark.parametrize("error", [RuntimeError, KeyboardInterrupt])
def test_interrupted_transactions_are_rolled_back(
    store: SQLiteStore, error: type[BaseException]
) -> None:
    with pytest.raises(error):
        with store.transaction() as connection:
            connection.execute("INSERT INTO app_metadata VALUES ('interrupted', 'value')")
            raise error("synthetic interruption")
    assert not store.connection.in_transaction
    assert store.execute("SELECT COUNT(*) FROM app_metadata").fetchone()[0] == 0


def test_concurrent_connections_cannot_overspend(engine: SimulationEngine) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    barrier = Barrier(2)

    def place(order_id: str) -> Status:
        with SQLiteStore(engine.repository.store.path) as store:
            worker = SimulationEngine(
                SimulationRepository(store), [synthetic_calendar()], [synthetic_rules()]
            )
            barrier.wait(timeout=10)
            return buy(worker, "2025-01-02", "800", order=order_id).status

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(place, ["one", "two"]))
    assert set(statuses) == {Status.PENDING_NAV, Status.REJECTED}
    account = engine.repository.get("test")
    assert account.available_cash == D("200") and account.frozen_cash == D("800")


def test_same_command_sequence_is_reproducible(tmp_path: Path) -> None:
    states = []
    histories = []
    for index in range(2):
        with SQLiteStore(tmp_path / f"run-{index}.sqlite3") as store:
            engine = SimulationEngine(
                SimulationRepository(store), [synthetic_calendar()], [synthetic_rules()]
            )
            engine.create_account("test", D("1000"), stamp("2025-01-02", "08:00"))
            buy(engine, "2025-01-02")
            states.append(engine.advance("test", stamp("2025-01-03"), [nav("2025-01-02", "2")]))
            histories.append(engine.repository.history("test"))
    assert states[0] == states[1]
    assert histories[0] == histories[1]


def test_process_exit_leaves_committed_state_intact(engine: SimulationEngine) -> None:
    import subprocess
    import sys

    buy(engine, "2025-01-02")
    before = engine.repository.get("test")
    # 子进程在更新账户后、提交前退出，模拟中断。只操作 pytest 临时数据库。
    program = """
import os
import sqlite3
import sys
connection = sqlite3.connect(sys.argv[1])
connection.execute('BEGIN IMMEDIATE')
connection.execute("UPDATE simulation_accounts SET state='uncommitted' WHERE account_id='test'")
os._exit(17)
"""
    result = subprocess.run(
        [sys.executable, "-c", program, str(engine.repository.store.path)], check=False, timeout=10
    )
    assert result.returncode == 17
    assert engine.repository.get("test") == before
    with SQLiteStore(engine.repository.store.path) as reopened:
        worker = SimulationEngine(
            SimulationRepository(reopened), [synthetic_calendar()], [synthetic_rules()]
        )
        state = worker.advance("test", stamp("2025-01-03"), [nav("2025-01-02")])
        assert state.lots["buy/buy"].shares == D("100")
        assert worker.repository.replay("test") == state


def test_example_is_reproducible_and_has_no_duplicate_debits(tmp_path: Path) -> None:
    import json
    import subprocess
    import sys

    path = tmp_path / "synthetic-example.sqlite3"
    command = [sys.executable, "scripts/example_simulation.py", "--database", str(path)]
    first = json.loads(subprocess.run(command, check=True, capture_output=True, text=True).stdout)
    second = json.loads(subprocess.run(command, check=True, capture_output=True, text=True).stdout)
    assert first == second
    assert first["replay_matches"]
    assert first["snapshot"]["available_cash"] == "955.00"
    assert first["snapshot"]["total_assets"] == "1010.000"
    assert first["snapshot"]["profit"] == "10.000"


def test_redemption_survives_two_restarts_without_refetching_nav(tmp_path: Path) -> None:
    path = tmp_path / "redemption.sqlite3"
    with SQLiteStore(path) as store:
        engine = SimulationEngine(
            SimulationRepository(store), [synthetic_calendar()], [synthetic_rules()]
        )
        engine.create_account("test", D("1000"), stamp("2025-01-02", "08:00"))
        buy(engine, "2025-01-02")
        engine.advance("test", stamp("2025-01-03"), [nav("2025-01-02", "2")])
        engine.submit(
            "test", "sell", "000001", "SELL", D("25"), stamp("2025-01-06"), reason="synthetic"
        )
        state = engine.advance("test", stamp("2025-01-06", "21:00"), [nav("2025-01-06", "3")])
        assert state.orders["sell"].status == Status.PENDING_CONFIRMATION
    with SQLiteStore(path) as store:
        engine = SimulationEngine(
            SimulationRepository(store), [synthetic_calendar()], [synthetic_rules()]
        )
        state = engine.advance("test", stamp("2025-01-07"))
        assert state.orders["sell"].status == Status.PENDING_SETTLEMENT
        assert state.unsettled_cash == D("75") and state.available_cash == D("900")
    with SQLiteStore(path) as store:
        engine = SimulationEngine(
            SimulationRepository(store), [synthetic_calendar()], [synthetic_rules()]
        )
        state = engine.advance("test", stamp("2025-01-09"))
        assert state.orders["sell"].status == Status.COMPLETED
        assert state.available_cash == D("975") and state.unsettled_cash == 0
        assert engine.repository.replay("test") == state
        assert engine.advance("test", stamp("2025-01-09")) == state
