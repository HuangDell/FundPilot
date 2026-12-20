"""账户完整状态日志，每个业务命令以 SQLite 原子事务提交。"""

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from datetime import datetime
from typing import TypeVar

from fundpilot.core.exceptions import FundPilotError
from fundpilot.simulation.models import ZERO, Account, Status
from fundpilot.storage import SQLiteStore

T = TypeVar("T")


class SimulationError(FundPilotError):
    """模拟输入、状态或幂等请求发生冲突。"""


SCHEMA = """
CREATE TABLE IF NOT EXISTS simulation_accounts (
    account_id TEXT PRIMARY KEY,
    revision INTEGER NOT NULL,
    state TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS simulation_events (
    account_id TEXT NOT NULL REFERENCES simulation_accounts(account_id),
    revision INTEGER NOT NULL,
    at TEXT NOT NULL,
    kind TEXT NOT NULL,
    state TEXT NOT NULL,
    PRIMARY KEY (account_id, revision)
);
"""


def validate_account(account: Account) -> None:
    """验证现金及份额冻结守恒，损坏状态不得写入。"""
    Account.model_validate_json(account.model_dump_json())
    buy_frozen = sum(
        o.quantity
        for o in account.orders.values()
        if o.side == "BUY" and o.status in {Status.PENDING_NAV, Status.PENDING_CONFIRMATION}
    )
    unsettled = sum(
        o.proceeds for o in account.orders.values() if o.status == Status.PENDING_SETTLEMENT
    )
    if account.frozen_cash != buy_frozen or account.unsettled_cash != unsettled:
        raise SimulationError("cash conservation violation")
    confirmed = {Status.COMPLETED, Status.PENDING_SETTLEMENT}
    purchases = sum(
        (
            o.quantity
            for o in account.orders.values()
            if o.side == "BUY" and o.status == Status.COMPLETED
        ),
        ZERO,
    )
    redemptions = sum(
        (o.proceeds for o in account.orders.values() if o.side == "SELL" and o.status in confirmed),
        ZERO,
    )
    dividends = sum(
        (d.amount for d in account.dividends.values() if d.paid and d.mode == "cash"), ZERO
    )
    if account.available_cash + account.frozen_cash + account.unsettled_cash != (
        account.initial_cash - purchases + redemptions + dividends
    ):
        raise SimulationError("total cash conservation violation")
    if account.fees != sum((o.fee for o in account.orders.values() if o.status in confirmed), ZERO):
        raise SimulationError("fee conservation violation")
    for code in {lot.fund_code for lot in account.lots.values()} | {
        order.fund_code for order in account.orders.values()
    }:
        bought = sum(
            (
                o.confirmed_shares
                for o in account.orders.values()
                if o.fund_code == code and o.side == "BUY" and o.status == Status.COMPLETED
            ),
            ZERO,
        )
        reinvested = sum(
            (
                d.reinvested_shares
                for d in account.dividends.values()
                if d.fund_code == code and d.paid
            ),
            ZERO,
        )
        sold = sum(
            (
                o.confirmed_shares
                for o in account.orders.values()
                if o.fund_code == code and o.side == "SELL" and o.status in confirmed
            ),
            ZERO,
        )
        if sum((lot.shares for lot in account.lots.values() if lot.fund_code == code), ZERO) != (
            bought + reinvested - sold
        ):
            raise SimulationError("total share conservation violation")
    for lot in account.lots.values():
        frozen = sum(
            allocation.shares
            for order in account.orders.values()
            if order.side == "SELL"
            and order.status in {Status.PENDING_NAV, Status.PENDING_CONFIRMATION}
            for allocation in order.allocations
            if allocation.lot_id == lot.lot_id
        )
        if lot.frozen_shares != frozen:
            raise SimulationError("share conservation violation")


class SimulationRepository:
    """复用项目 SQLiteStore，账户与事件存放在独立 simulation 表。"""

    def __init__(self, store: SQLiteStore) -> None:
        self.store = store
        self._atomic = False
        if store.connection.in_transaction:
            raise SimulationError("cannot initialize within an active transaction")
        store.connection.executescript(SCHEMA)

    @contextmanager
    def atomic(self) -> Iterator[None]:
        """将多个账户命令合并为一个事务，失败时回滚全部状态及事件。"""
        if self.store.connection.in_transaction or self._atomic:
            raise SimulationError("nested simulation transaction is unsupported")
        with self.store.transaction() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._atomic = True
            try:
                yield
            finally:
                self._atomic = False

    def get(self, account_id: str) -> Account:
        """从数据库读取独立账户副本。"""
        row = self.store.execute(
            "SELECT state FROM simulation_accounts WHERE account_id = ?", (account_id,)
        ).fetchone()
        if row is None:
            raise SimulationError("unknown simulation account")
        account = Account.model_validate_json(row[0])
        validate_account(account)
        return account

    def _append(self, account: Account, kind: str) -> None:
        validate_account(account)
        payload = account.model_dump_json()
        connection = self.store.connection
        connection.execute(
            "INSERT INTO simulation_accounts VALUES (?, ?, ?) "
            "ON CONFLICT(account_id) DO UPDATE SET "
            "revision=excluded.revision, state=excluded.state",
            (account.account_id, account.revision, payload),
        )
        connection.execute(
            "INSERT INTO simulation_events VALUES (?, ?, ?, ?, ?)",
            (
                account.account_id,
                account.revision,
                account.last_event_at.isoformat(),
                kind,
                payload,
            ),
        )

    def create(self, account: Account) -> Account:
        """幂等创建账户，重复标识必须具有相同初始化参数。"""
        if self.store.connection.in_transaction and not self._atomic:
            raise SimulationError("nested simulation transaction is unsupported")
        transaction = (
            nullcontext(self.store.connection) if self._atomic else self.store.transaction()
        )
        with transaction as connection:
            if not self._atomic:
                connection.execute("BEGIN IMMEDIATE")
            exists = connection.execute(
                "SELECT 1 FROM simulation_accounts WHERE account_id=?", (account.account_id,)
            ).fetchone()
            if exists:
                current = self.get(account.account_id)
                if (current.initial_cash, current.created_at, current.data_mode) != (
                    account.initial_cash,
                    account.created_at,
                    account.data_mode,
                ):
                    raise SimulationError("account idempotency conflict")
                return current
            self._append(account, "account_created")
        return account

    def mutate(
        self, account_id: str, at: datetime, kind: str, operation: Callable[[Account], T]
    ) -> T:
        """串行读取和修改，异常发生时撤销全部现金、份额、状态和事件。"""
        if self.store.connection.in_transaction and not self._atomic:
            raise SimulationError("nested simulation transaction is unsupported")
        transaction = (
            nullcontext(self.store.connection) if self._atomic else self.store.transaction()
        )
        with transaction as connection:
            if not self._atomic:
                connection.execute("BEGIN IMMEDIATE")
            account = self.get(account_id)
            before = account.model_dump_json()
            result = operation(account)
            if account.model_dump_json() != before:
                if at < account.last_event_at:
                    raise SimulationError("cannot mutate an account in the past")
                account.last_event_at = at
                account.revision += 1
                self._append(account, kind)
        return result

    def history(self, account_id: str) -> list[dict[str, object]]:
        """导出按 revision 排序的完整状态日志。"""
        self.get(account_id)
        rows = self.store.execute(
            "SELECT revision, at, kind, state FROM simulation_events "
            "WHERE account_id=? ORDER BY revision",
            (account_id,),
        ).fetchall()
        return [
            {"revision": row[0], "at": row[1], "kind": row[2], "state": json.loads(row[3])}
            for row in rows
        ]

    def replay(self, account_id: str, through_revision: int | None = None) -> Account:
        """按顺序校验并重放状态日志，可还原任意已提交版本。"""
        rows = self.store.execute(
            "SELECT revision, state FROM simulation_events WHERE account_id=? ORDER BY revision",
            (account_id,),
        ).fetchall()
        if through_revision is not None and (through_revision < 0 or through_revision >= len(rows)):
            raise SimulationError("no history at the requested revision")
        state = None
        for sequence, row in enumerate(rows):
            if through_revision is not None and sequence > through_revision:
                break
            if row[0] != sequence:
                raise SimulationError("non-contiguous simulation history")
            state = Account.model_validate_json(row[1])
            validate_account(state)
            if state.revision != sequence or state.account_id != account_id:
                raise SimulationError("simulation history identity mismatch")
        if state is None:
            raise SimulationError("no history at the requested revision")
        return state
