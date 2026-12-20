"""复用场外基金交易引擎执行日频历史回放。"""

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Literal

from pydantic import Field, model_validator

from fundpilot.backtesting.engine import BacktestError
from fundpilot.backtesting.experiment import copy_strategy, experiment_inputs
from fundpilot.backtesting.metrics import metric_report
from fundpilot.backtesting.models import BacktestSnapshot
from fundpilot.simulation.calendar import SHANGHAI, FundCalendar
from fundpilot.simulation.engine import SimulationEngine
from fundpilot.simulation.models import NAV, ZERO, Account, Model, ProductRules, Snapshot
from fundpilot.simulation.repository import SimulationRepository
from fundpilot.storage.market import MarketRepository
from fundpilot.storage.sqlite import SQLiteStore
from fundpilot.strategies.models import Price, Strategy, StrategyContext


class FundBacktestStep(Model):
    """每日处理时点及调用方明确要求使用的净值日期。"""

    at: datetime
    valuation_days: dict[str, date]
    decide: bool = True

    @model_validator(mode="after")
    def validate_days(self) -> "FundBacktestStep":
        if any(day > self.at.astimezone(SHANGHAI).date() for day in self.valuation_days.values()):
            raise ValueError("valuation date cannot be in the future")
        return self


class FundBacktestResult(Model):
    """包含未完成及拒绝订单的完整模拟结果，不代表实际交易收益。"""

    strategy_id: str
    strategy_version: str
    snapshots: tuple[Snapshot, ...]
    account: Account
    assumptions: tuple[str, ...] = ()
    metrics: dict[str, float | None] = Field(default_factory=dict)
    metric_reasons: dict[str, str] = Field(default_factory=dict)
    experiment: dict[str, Any] | None = None


class FundBacktestConfig(Model):
    trading_days: tuple[date, ...] = ()
    initial_cash: Decimal = Field(gt=0, allow_inf_nan=False)
    data_mode: Literal["synthetic", "actual"] = "synthetic"
    assumptions: tuple[str, ...] = ()


def load_fund_navs(
    repository: MarketRepository,
    symbols: Sequence[str],
    start: date,
    end: date,
    *,
    as_of: datetime,
    source: str | None = None,
) -> list[NAV]:
    """保留历史修订、未知发布时间和原始获取时间，不回填历史可用时间。"""
    navs = []
    for symbol in symbols:
        for index, row in enumerate(
            repository.history("fund_nav", symbol, start, end, as_of=as_of, source=source)
        ):
            navs.append(
                NAV(
                    fund_code=row.symbol,
                    day=row.day,
                    value=row.values["nav"],
                    published_at=row.published_at,
                    fetched_at=row.fetched_at,
                    available_at=row.available_at,
                    source=row.source,
                    version=str(index),
                    data_mode="synthetic" if row.synthetic else "actual",
                )
            )
    return navs


class FundBacktestEngine:
    """每次运行使用独立临时数据库，所有交易业务均委托 SimulationEngine。"""

    def __init__(self, calendars: Sequence[FundCalendar], rules: Sequence[ProductRules]):
        self.calendars = [calendar.model_copy(deep=True) for calendar in calendars]
        self.rules = [rule.model_copy(deep=True) for rule in rules]

    def run(
        self,
        strategy: Strategy,
        steps: Sequence[FundBacktestStep],
        navs: Sequence[NAV],
        config: FundBacktestConfig,
    ) -> FundBacktestResult:
        """先推进确认和到账，再生成信号并记录快照。仅支持申购金额、赎回份额。"""
        strategy = copy_strategy(strategy)
        experiment = experiment_inputs(
            strategy,
            "fund",
            config,
            steps=steps,
            navs=navs,
            calendars=self.calendars,
            rules=self.rules,
        )
        if not steps or any(a.at >= b.at for a, b in zip(steps, steps[1:], strict=False)):
            raise BacktestError("steps must be nonempty and strictly ordered")
        if len({step.at.astimezone(SHANGHAI).date() for step in steps}) != len(steps):
            raise BacktestError("only one step per business date is supported")
        if any(nav.data_mode != config.data_mode or nav.estimated for nav in navs):
            raise BacktestError("NAV mode mismatch or estimated NAV")
        with TemporaryDirectory(prefix="fundpilot-backtest-") as directory:
            with SQLiteStore(Path(directory) / "simulation.sqlite3") as store:
                repository = SimulationRepository(store)
                engine = SimulationEngine(repository, self.calendars, self.rules)
                engine.create_account(
                    "backtest", config.initial_cash, steps[0].at, data_mode=config.data_mode
                )
                snapshots = []
                for index, step in enumerate(steps):
                    account = engine.advance("backtest", step.at, navs)
                    prices = {}
                    for symbol, day in step.valuation_days.items():
                        nav = engine.select_nav(account, navs, symbol, day, step.at)
                        if nav is None:
                            raise BacktestError("explicit valuation NAV unavailable")
                        prices[symbol] = Price(
                            symbol=symbol, day=day, value=nav.value, available_at=nav.available_at
                        )
                    positions: dict[str, Decimal] = {}
                    for lot in account.lots.values():
                        positions[lot.fund_code] = positions.get(lot.fund_code, ZERO) + lot.shares
                    if any(shares and symbol not in prices for symbol, shares in positions.items()):
                        raise BacktestError("missing valuation date for held position")
                    context = StrategyContext(
                        at=step.at,
                        day=step.at.astimezone(SHANGHAI).date(),
                        cash=account.available_cash,
                        contributed=account.initial_cash,
                        positions=positions,
                        prices=prices,
                    )
                    signals = strategy.generate(context) if step.decide else []
                    for signal_index, signal in enumerate(signals):
                        if (signal.strategy_id, signal.strategy_version) != (
                            strategy.strategy_id,
                            strategy.version,
                        ):
                            raise BacktestError("signal strategy identity mismatch")
                        if signal.action == "HOLD":
                            continue
                        if signal.symbol not in prices:
                            raise BacktestError("signal requires an available valuation price")
                        quantity = signal.amount if signal.action == "BUY" else signal.shares
                        if quantity is None:
                            raise BacktestError("fund orders require BUY amount or SELL shares")
                        engine.submit(
                            "backtest",
                            f"{index}/{signal_index}",
                            signal.symbol,
                            signal.action,
                            quantity,
                            step.at,
                            reason=signal.reason,
                        )
                    # 零日确认同样通过交易引擎处理，缺少适用净值时继续等待。
                    engine.advance("backtest", step.at, navs)
                    snapshots.append(
                        engine.snapshot(
                            "backtest", step.at, navs, expected_nav_days=step.valuation_days
                        )
                    )
                metric_snapshots = [
                    BacktestSnapshot(
                        day=s.day,
                        at=s.at,
                        cash=s.available_cash,
                        positions={},
                        prices={},
                        market_value=ZERO,
                        total_assets=s.total_assets,
                        contributed=s.contributed,
                    )
                    for s in snapshots
                ]
                metrics, reasons = metric_report(
                    metric_snapshots, (), config.initial_cash, trading_days=config.trading_days
                )
                return FundBacktestResult(
                    strategy_id=strategy.strategy_id,
                    strategy_version=strategy.version,
                    snapshots=tuple(snapshots),
                    account=repository.get("backtest"),
                    assumptions=config.assumptions,
                    metrics=metrics,
                    metric_reasons=reasons,
                    experiment=experiment,
                )
