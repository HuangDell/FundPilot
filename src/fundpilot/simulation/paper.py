"""单日持续模拟执行器，复用持久化的 Phase 3 账户和交易引擎。"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import Field

from fundpilot.backtesting.experiment import copy_strategy
from fundpilot.simulation.calendar import SHANGHAI
from fundpilot.simulation.engine import SimulationEngine
from fundpilot.simulation.models import NAV, ZERO, Account, Model, Order, Snapshot
from fundpilot.simulation.repository import SimulationError, SimulationRepository
from fundpilot.strategies.baseline import (
    BuyAndHoldStrategy,
    CashStrategy,
    FixedDcaStrategy,
)
from fundpilot.strategies.models import Price, Signal, Strategy, StrategyContext


class PaperRunConflict(SimulationError):
    """同一账户和业务日期收到与已完成运行不同的输入。"""


class PaperDayReport(Model):
    """每日模拟记录，明确区分完成与因数据不足而暂停。"""

    account_id: str
    strategy_id: str
    strategy_version: str
    day: date
    at: datetime
    status: Literal["completed", "paused"]
    reason: str | None = None
    decision_count: int = Field(ge=0)
    signals: tuple[Signal, ...] = ()
    orders: tuple[Order, ...] = ()
    snapshot: Snapshot | None = None
    account: Account
    data_mode: Literal["synthetic", "actual"]
    assumptions: tuple[str, ...] = ()


class DailyPaperRunner:
    """按日运行 S001/S002/S003，重试使用稳定订单 ID 并保存日报。"""

    def __init__(
        self,
        engine: SimulationEngine,
        repository: SimulationRepository,
        report_dir: Path,
        *,
        assumptions: tuple[str, ...] = (),
    ) -> None:
        self.engine = engine
        self.repository = repository
        self.report_dir = report_dir
        self.assumptions = assumptions
        if engine.repository is not repository:
            raise SimulationError("runner and engine must share a repository")
        if repository.store.connection.in_transaction:
            raise SimulationError("cannot initialize within an active transaction")
        repository.store.connection.executescript(
            """CREATE TABLE IF NOT EXISTS paper_daily_runs (
                account_id TEXT NOT NULL,
                day TEXT NOT NULL,
                fingerprint TEXT NOT NULL,
                report TEXT NOT NULL,
                PRIMARY KEY(account_id, day)
            );
            CREATE TABLE IF NOT EXISTS paper_account_strategies (
                account_id TEXT PRIMARY KEY,
                configuration TEXT NOT NULL
            );"""
        )

    def run(
        self,
        account_id: str,
        strategy: Strategy,
        at: datetime,
        navs: tuple[NAV, ...] | list[NAV],
        valuation_days: dict[str, date],
    ) -> PaperDayReport:
        """推进入账、生成一次信号、提交幂等订单并保存当日快照。"""
        with self.repository.atomic():
            report = self._run(account_id, strategy, at, navs, valuation_days)
        if report.status == "completed":
            self._write_report(report)
        return report

    def completed_report(self, account_id: str, day: date) -> PaperDayReport | None:
        """重取已完成日报并恢复 JSON 导出，调用方负责核验账户配置。"""
        saved = self._saved(account_id, day)
        if saved is None:
            return None
        report = PaperDayReport.model_validate_json(saved[1])
        self._write_report(report)
        return report

    def _run(
        self,
        account_id: str,
        strategy: Strategy,
        at: datetime,
        navs: tuple[NAV, ...] | list[NAV],
        valuation_days: dict[str, date],
    ) -> PaperDayReport:
        if at.tzinfo is None or at.utcoffset() is None:
            raise SimulationError("paper run time must be timezone-aware")
        daily_strategy = copy_strategy(strategy)
        if not isinstance(daily_strategy, (CashStrategy, BuyAndHoldStrategy, FixedDcaStrategy)):
            raise SimulationError("P5 minimum scope supports Cash, Buy and Hold, and Fixed DCA")
        day = at.astimezone(SHANGHAI).date()
        account = self.repository.get(account_id)
        fingerprint = self._fingerprint(daily_strategy, at, navs, valuation_days)
        saved = self._saved(account_id, day)
        if saved is not None:
            if saved[0] != fingerprint:
                raise PaperRunConflict("daily run already completed with different inputs")
            return PaperDayReport.model_validate_json(saved[1])
        if at < account.last_event_at:
            raise SimulationError("paper run time precedes account state")
        configuration = json.dumps(
            {
                "strategy_id": daily_strategy.strategy_id,
                "version": daily_strategy.version,
                "parameters": {
                    key: value for key, value in vars(daily_strategy).items() if key != "_decisions"
                },
            },
            sort_keys=True,
            default=str,
        )
        previous = self.repository.store.execute(
            "SELECT configuration FROM paper_account_strategies WHERE account_id=?", (account_id,)
        ).fetchone()
        if previous and previous[0] != configuration:
            raise PaperRunConflict(
                "account strategy configuration changed, explicit migration needed"
            )

        decision_due = True
        if isinstance(daily_strategy, (BuyAndHoldStrategy, FixedDcaStrategy)):
            matching = [r for r in self.engine.rules if r.fund_code == daily_strategy.symbol]
            calendar = self.engine.calendars[matching[0].calendar_id] if matching else None
            if (
                calendar is None
                or calendar.available_at > at
                or calendar.data_mode != account.data_mode
                or not calendar.covered_from <= day <= calendar.covered_until
            ):
                return self._paused(account, daily_strategy, at, "required calendar unavailable")
            decision_due = day in calendar.open_days

        account = self.engine.advance(account_id, at, navs)
        positions: dict[str, Decimal] = {}
        for lot in account.lots.values():
            positions[lot.fund_code] = positions.get(lot.fund_code, ZERO) + lot.shares
        required = {code for code, shares in positions.items() if shares > ZERO}
        if isinstance(daily_strategy, (BuyAndHoldStrategy, FixedDcaStrategy)):
            required.add(daily_strategy.symbol)
        prices: dict[str, Price] = {}
        for code in required:
            valuation_day = valuation_days.get(code)
            nav = (
                self.engine.select_nav(account, navs, code, valuation_day, at)
                if valuation_day is not None
                else None
            )
            if nav is None:
                return self._paused(
                    account, daily_strategy, at, f"required published NAV unavailable for {code}"
                )
            if valuation_day is None:
                raise SimulationError("internal valuation date invariant failed")
            prices[code] = Price(
                symbol=code,
                day=valuation_day,
                value=nav.value,
                available_at=nav.available_at,
            )

        decision_count = self._decision_count(account_id, daily_strategy.strategy_id)
        if isinstance(daily_strategy, FixedDcaStrategy):
            daily_strategy._decisions = decision_count
        context = StrategyContext(
            at=at,
            day=day,
            cash=account.available_cash,
            contributed=account.initial_cash,
            positions=positions,
            prices=prices,
        )
        signals = daily_strategy.generate(context) if decision_due else []
        if any(signal.action == "SELL" for signal in signals):
            raise SimulationError("P5 minimum scope does not support redemption signals")
        for index, signal in enumerate(signals):
            if (signal.strategy_id, signal.strategy_version) != (
                daily_strategy.strategy_id,
                daily_strategy.version,
            ):
                raise SimulationError("signal strategy identity mismatch")
            if signal.action == "HOLD":
                continue
            if signal.symbol not in prices or signal.amount is None:
                raise SimulationError("P5 orders require an available price and BUY amount")
            self.engine.submit(
                account_id,
                self._order_id(account_id, day, index),
                signal.symbol,
                "BUY",
                signal.amount,
                at,
                reason=signal.reason,
            )
        account = self.engine.advance(account_id, at, navs)
        snapshot = self.engine.snapshot(
            account_id,
            at,
            navs,
            expected_nav_days={
                lot.fund_code: valuation_days[lot.fund_code]
                for lot in account.lots.values()
                if lot.shares > ZERO
            },
        )
        account = self.repository.get(account_id)
        report = PaperDayReport(
            account_id=account_id,
            strategy_id=daily_strategy.strategy_id,
            strategy_version=daily_strategy.version,
            day=day,
            at=at,
            status="completed",
            decision_count=decision_count + int(decision_due),
            signals=tuple(signals),
            orders=tuple(
                account.orders[self._order_id(account_id, day, index)]
                for index, signal in enumerate(signals)
                if signal.action != "HOLD"
            ),
            snapshot=snapshot,
            account=account,
            data_mode=account.data_mode,
            assumptions=self.assumptions,
        )
        self.repository.store.execute(
            "INSERT INTO paper_daily_runs VALUES (?, ?, ?, ?)",
            (account_id, day.isoformat(), fingerprint, report.model_dump_json()),
        )
        self.repository.store.execute(
            "INSERT OR IGNORE INTO paper_account_strategies VALUES (?, ?)",
            (account_id, configuration),
        )
        return report

    def _paused(
        self, account: Account, strategy: Strategy, at: datetime, reason: str
    ) -> PaperDayReport:
        return PaperDayReport(
            account_id=account.account_id,
            strategy_id=strategy.strategy_id,
            strategy_version=strategy.version,
            day=at.astimezone(SHANGHAI).date(),
            at=at,
            status="paused",
            reason=reason,
            decision_count=self._decision_count(account.account_id, strategy.strategy_id),
            account=account,
            data_mode=account.data_mode,
            assumptions=self.assumptions,
        )

    @staticmethod
    def _order_id(account_id: str, day: date, index: int) -> str:
        identity = hashlib.sha256(account_id.encode("utf-8")).hexdigest()[:16]
        return f"paper-{identity}-{day.isoformat()}-{index}"

    def _fingerprint(
        self,
        strategy: Strategy,
        at: datetime,
        navs: tuple[NAV, ...] | list[NAV],
        valuation_days: dict[str, date],
    ) -> str:
        payload = {
            "strategy_id": strategy.strategy_id,
            "strategy_version": strategy.version,
            "strategy_class": f"{type(strategy).__module__}.{type(strategy).__qualname__}",
            "parameters": vars(strategy),
            "at": at,
            "navs": [nav.model_dump(mode="json") for nav in navs],
            "valuation_days": valuation_days,
            "calendars": [
                calendar.model_dump(mode="json") for calendar in self.engine.calendars.values()
            ],
            "rules": [rule.model_dump(mode="json") for rule in self.engine.rules],
            "assumptions": self.assumptions,
        }

        def encode(value: object) -> str:
            if isinstance(value, (date, datetime)):
                return value.isoformat()
            return str(value)

        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=encode)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def _saved(self, account_id: str, day: date) -> tuple[str, str] | None:
        row = self.repository.store.execute(
            "SELECT fingerprint, report FROM paper_daily_runs WHERE account_id = ? AND day = ?",
            (account_id, day.isoformat()),
        ).fetchone()
        return (str(row[0]), str(row[1])) if row else None

    def _decision_count(self, account_id: str, strategy_id: str) -> int:
        row = self.repository.store.execute(
            "SELECT report FROM paper_daily_runs WHERE account_id = ? ORDER BY day DESC LIMIT 1",
            (account_id,),
        ).fetchone()
        if row is None:
            return 0
        report = PaperDayReport.model_validate_json(row[0])
        if report.strategy_id != strategy_id:
            raise PaperRunConflict("persistent strategy identity mismatch")
        return report.decision_count

    def _write_report(self, report: PaperDayReport) -> Path:
        identity = hashlib.sha256(report.account_id.encode("utf-8")).hexdigest()[:16]
        directory = self.report_dir / report.day.isoformat()
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{identity}.json"
        encoded = report.model_dump_json(indent=2) + "\n"
        temporary: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=directory, prefix=".paper-", delete=False
            ) as output:
                temporary = Path(output.name)
                output.write(encoded)
                output.flush()
                os.fsync(output.fileno())
            os.link(temporary, path)
        except FileExistsError:
            try:
                existing = PaperDayReport.model_validate_json(path.read_text(encoding="utf-8"))
            except ValueError as error:
                raise PaperRunConflict("existing daily report is invalid") from error
            if existing != report:
                raise PaperRunConflict(
                    "existing daily report conflicts with stored account state"
                ) from None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return path
