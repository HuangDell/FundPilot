"""串行采集、质量检查、单账户模拟和可重试日报导出。"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import asdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, Protocol
from uuid import uuid4

from fundpilot.backtesting.fund import load_fund_navs
from fundpilot.core.time import require_aware
from fundpilot.ingestion.models import Dataset, Request
from fundpilot.ingestion.service import IngestionService
from fundpilot.providers.akshare import AKShareProvider
from fundpilot.providers.fund_rules import AKShareFundRuleProvider, RuleBundle
from fundpilot.providers.market import ProviderClient
from fundpilot.scheduler.config import DailyConfig, verify_storage
from fundpilot.simulation import (
    DailyPaperRunner,
    SimulationEngine,
    SimulationError,
    SimulationRepository,
)
from fundpilot.simulation.calendar import SHANGHAI
from fundpilot.storage.market import MarketRepository
from fundpilot.storage.sqlite import SQLiteStore
from fundpilot.strategies.baseline import BuyAndHoldStrategy, CashStrategy, FixedDcaStrategy
from fundpilot.strategies.models import Strategy

ACCOUNT_ID = "paper"


class AlreadyRunning(Exception):
    """同一数据目录已有日频任务运行。"""


class Paused(Exception):
    """数据尚不满足本次决策条件，可补齐后重试。"""


class RuleSource(Protocol):
    """隔离可测试的产品规则获取。"""

    def __call__(self) -> RuleBundle:
        """返回本次真实获取的产品规则。"""
        ...


def atomic_json(path: Path, payload: dict[str, Any]) -> None:
    """在目标目录内完成临时写入和原子替换，适用于可更新的运行摘要。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class DailyPipeline:
    """完成当天一次决策，重复执行恢复报告，失败及暂停均保留审计记录。"""

    def __init__(
        self,
        config: DailyConfig,
        *,
        client: ProviderClient | None = None,
        rule_source: RuleSource | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(SHANGHAI),
    ) -> None:
        self.config = config
        self.clock = clock
        self.client = client or ProviderClient(
            [AKShareProvider(timeout=config.timeout), AKShareProvider("tx", timeout=config.timeout)]
        )
        self.rule_source = rule_source or self._fetch_rules

    def _fetch_rules(self) -> RuleBundle:
        return AKShareFundRuleProvider(timeout=self.config.rule_timeout).fetch(
            self.config.symbol,
            confirmation_days=self.config.confirmation_days,
            settlement_days=self.config.settlement_days,
            cutoff=self.config.cutoff,
        )

    def run(self) -> dict[str, Any]:
        """使用进程锁串行运行，不补发停机期间的历史交易信号。"""
        verify_storage(self.config)
        directory = self.config.data_dir / "logs"
        directory.mkdir(parents=True, exist_ok=True)
        with (directory / "paper-daily.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise AlreadyRunning("daily pipeline is already running") from error
            with SQLiteStore(self.config.database) as store:
                return self._run(store)

    def _run(self, store: SQLiteStore) -> dict[str, Any]:
        started = require_aware(self.clock())
        day = started.astimezone(SHANGHAI).date()
        repository = SimulationRepository(store)
        market = MarketRepository(store)
        runner = DailyPaperRunner(
            SimulationEngine(repository, [], []), repository, self.config.report_dir
        )
        store.connection.executescript("""
            CREATE TABLE IF NOT EXISTS daily_pipeline_settings (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), configuration TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS daily_pipeline_attempts (
                id TEXT PRIMARY KEY, day TEXT NOT NULL, started_at TEXT NOT NULL,
                finished_at TEXT, status TEXT NOT NULL, reason TEXT, payload TEXT
            );
        """)
        with repository.atomic():
            self._bind_account(store, repository, started)
            store.execute(
                """UPDATE daily_pipeline_attempts SET status='interrupted', finished_at=?,
                   reason='previous process exited before attempt completion'
                   WHERE status='running'""",
                (started.isoformat(),),
            )
        attempt_id = uuid4().hex
        with store.transaction():
            store.execute(
                "INSERT INTO daily_pipeline_attempts VALUES (?, ?, ?, NULL, 'running', NULL, NULL)",
                (attempt_id, str(day), started.isoformat()),
            )
        payload: dict[str, Any] = {
            "attempt_id": attempt_id,
            "day": str(day),
            "started_at": started.isoformat(),
            "account_id": ACCOUNT_ID,
            "simulation": True,
            "data_mode": "actual",
            "checks": [],
            "reused": False,
        }
        status: Literal["completed", "paused", "failed", "interrupted"] = "failed"
        reason: str | None = None
        try:
            # 导出上一次已提交日报，覆盖跨日导出失败的恢复场景。
            latest = store.execute(
                "SELECT day FROM paper_daily_runs WHERE account_id=? ORDER BY day DESC LIMIT 1",
                (ACCOUNT_ID,),
            ).fetchone()
            if latest:
                runner.completed_report(ACCOUNT_ID, date.fromisoformat(latest[0]))
            saved = runner.completed_report(ACCOUNT_ID, day)
            if saved is not None:
                payload.update(report=saved.model_dump(mode="json"), reused=True)
            else:
                self._execute(store, repository, market, day, payload)
            status = "completed"
        except Paused as error:
            status, reason = "paused", str(error)
        except Exception as error:
            status, reason = "failed", f"{type(error).__name__}: {error}"
        except BaseException as error:
            self._finish(store, payload, "interrupted", type(error).__name__)
            raise
        return self._finish(store, payload, status, reason)

    def _bind_account(
        self, store: SQLiteStore, repository: SimulationRepository, at: datetime
    ) -> None:
        accounts = store.execute("SELECT account_id FROM simulation_accounts").fetchall()
        if any(row[0] != ACCOUNT_ID for row in accounts):
            raise SimulationError("daily deployment supports only its single paper account")
        saved = store.execute("SELECT configuration FROM daily_pipeline_settings").fetchone()
        configuration = self.config.account_configuration()
        if saved and saved[0] != configuration:
            raise SimulationError("persistent single-account configuration changed")
        if not saved and accounts:
            raise SimulationError("cannot adopt an existing unbound account")
        if not saved:
            SimulationEngine(repository, [], []).create_account(
                ACCOUNT_ID, self.config.initial_cash, at, data_mode="actual"
            )
            store.execute("INSERT INTO daily_pipeline_settings VALUES (1, ?)", (configuration,))
        account = repository.get(ACCOUNT_ID)
        if account.data_mode != "actual" or account.initial_cash != self.config.initial_cash:
            raise SimulationError("persistent account differs from deployment configuration")
        if at < account.last_event_at:
            raise SimulationError("system clock precedes persistent account state")

    def _execute(
        self,
        store: SQLiteStore,
        repository: SimulationRepository,
        market: MarketRepository,
        day: date,
        payload: dict[str, Any],
    ) -> None:
        bundle = self.rule_source()
        at = require_aware(self.clock())
        calendar, rules = bundle.calendar, bundle.rules
        if (
            calendar.data_mode != "actual"
            or rules.data_mode != "actual"
            or rules.fund_code != self.config.symbol
            or rules.calendar_id != calendar.calendar_id
            or calendar.available_at > at
            or rules.available_at > at
            or rules.available_at.astimezone(SHANGHAI).date() != day
            or rules.effective_from > day
            or (rules.effective_until is not None and rules.effective_until < day)
            or not calendar.covered_from <= day <= calendar.covered_until
        ):
            raise Paused("current available product rules or calendar coverage unavailable")
        if (rules.confirmation_days, rules.settlement_days, rules.cutoff) != (
            self.config.confirmation_days,
            self.config.settlement_days,
            self.config.cutoff,
        ):
            raise Paused("product timing differs from explicit configuration")
        if calendar.covered_from > self.config.start:
            raise Paused("calendar does not cover configured data start")
        days = [value for value in calendar.open_days if self.config.start <= value <= day]
        if not days:
            raise Paused("no known open day available for valuation")
        target = max(days)
        payload["valuation_date"] = str(target)
        bundle_payload = {
            "calendar": calendar.model_dump(mode="json"),
            "rules": rules.model_dump(mode="json"),
            "assumptions": list(bundle.assumptions),
        }
        digest = hashlib.sha256(json.dumps(bundle_payload, sort_keys=True).encode()).hexdigest()
        rule_path = self.config.data_dir / "processed" / "paper" / "rules" / f"{digest}.json"
        if not rule_path.exists():
            atomic_json(rule_path, bundle_payload)
        elif json.loads(rule_path.read_text()) != bundle_payload:
            raise SimulationError("stored rule snapshot content conflict")
        payload["rules_snapshot"] = str(rule_path)
        service = IngestionService(market, self.client)
        requests: tuple[tuple[Dataset, str], ...] = (
            ("trading_calendar", "CN"),
            ("fund_nav", self.config.symbol),
            ("index_daily", self.config.index_symbol),
        )
        for dataset, symbol in requests:
            last = market.latest_day(dataset, symbol)
            start = (
                max(self.config.start, last - timedelta(days=self.config.overlap_days))
                if last
                else self.config.start
            )
            known = market.query(dataset, symbol, require_aware(self.clock()))
            missing = set(days) - {row.day for row in known}
            if missing:
                start = min(start, min(missing))
            expected = {value for value in days if start <= value <= target}
            count, report = service.collect(
                Request(dataset=dataset, symbol=symbol, start=start, end=target),
                expected_days=expected,
            )
            check = {
                "dataset": dataset,
                "symbol": symbol,
                "inserted": count,
                "score": report.score,
                "ready": report.ready,
                "events": report.events,
                "sources": [asdict(health) for health in self.client.health],
            }
            payload["checks"].append(check)
            rows = market.query(dataset, symbol, require_aware(self.clock()))
            actual = {row.day for row in rows if self.config.start <= row.day <= target}
            # 基金可能披露非开放日净值，保留这些实际记录，但不据此增加开放日。
            invalid_days = bool(set(days) - actual) or (
                dataset != "fund_nav" and actual != set(days)
            )
            if not report.ready or invalid_days or any(row.synthetic for row in rows):
                raise Paused(f"{dataset} {symbol} failed data completeness or quality checks")
        at = require_aware(self.clock())
        if at.astimezone(SHANGHAI).date() != day:
            raise Paused("business date changed during collection, retry for the new date")
        navs = load_fund_navs(market, [self.config.symbol], self.config.start, target, as_of=at)
        if any(nav.data_mode != "actual" for nav in navs):
            raise Paused("synthetic NAV cannot enter daily deployment")
        strategy: Strategy
        if self.config.strategy == "cash":
            strategy = CashStrategy()
        elif self.config.strategy == "buy-hold":
            strategy = BuyAndHoldStrategy(self.config.symbol)
        else:
            strategy = FixedDcaStrategy(
                self.config.symbol, self.config.amount, self.config.interval
            )
        runner = DailyPaperRunner(
            SimulationEngine(repository, [calendar], [rules]),
            repository,
            self.config.report_dir,
            assumptions=bundle.assumptions,
        )
        result = runner.run(ACCOUNT_ID, strategy, at, navs, {self.config.symbol: target})
        payload["report"] = result.model_dump(mode="json")
        if result.status != "completed":
            raise Paused(result.reason or "paper runner paused")

    def _finish(
        self, store: SQLiteStore, payload: dict[str, Any], status: str, reason: str | None
    ) -> dict[str, Any]:
        at = require_aware(self.clock())
        usage = shutil.disk_usage(self.config.storage_root)
        payload.update(
            status=status,
            reason=reason,
            finished_at=at.isoformat(),
            duration_seconds=(at - datetime.fromisoformat(payload["started_at"])).total_seconds(),
            disk_free_bytes=usage.free,
            database_bytes=self.config.database.stat().st_size,
        )
        with store.transaction():
            store.execute(
                """UPDATE daily_pipeline_attempts SET finished_at=?, status=?, reason=?, payload=?
                WHERE id=?""",
                (at.isoformat(), status, reason, json.dumps(payload), payload["attempt_id"]),
            )
        atomic_json(self.config.report_dir / "pipeline-latest.json", payload)
        return payload
