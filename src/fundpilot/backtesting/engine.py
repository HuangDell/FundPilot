"""无未来数据泄露的确定性基准回测引擎。"""

from collections.abc import Sequence
from decimal import Decimal

from fundpilot.backtesting.experiment import copy_strategy, experiment_inputs
from fundpilot.backtesting.metrics import metric_report
from fundpilot.backtesting.models import (
    BacktestConfig,
    BacktestPoint,
    BacktestResult,
    BacktestSnapshot,
    CashFlow,
    Trade,
)
from fundpilot.strategies.models import Strategy, StrategyContext


class BacktestError(ValueError):
    """回测输入或交易意图不满足约束。"""


class BacktestEngine:
    """策略只产生信号，引擎负责现金、份额、费用和资产守恒。"""

    def run(
        self,
        strategy: Strategy,
        points: Sequence[BacktestPoint],
        config: BacktestConfig,
        flows: Sequence[CashFlow] = (),
    ) -> BacktestResult:
        strategy = copy_strategy(strategy)
        experiment = experiment_inputs(strategy, "simplified", config, points=points, flows=flows)
        if not points:
            raise BacktestError("points cannot be empty")
        if list(points) != sorted(points, key=lambda point: point.at):
            raise BacktestError("points must be ordered")
        if len({point.at for point in points}) != len(points):
            raise BacktestError("duplicate decision time")
        if list(flows) != sorted(flows, key=lambda flow: flow.at):
            raise BacktestError("cash flows must be ordered")
        if any(flow.at < points[0].at or flow.at > points[-1].at for flow in flows):
            raise BacktestError("cash flow outside backtest range")
        decision_times = {point.at for point in points}
        if any(flow.at not in decision_times for flow in flows):
            raise BacktestError("cash flows require exact decision times")
        cash = config.initial_cash
        contributed = config.initial_cash
        positions: dict[str, Decimal] = {}
        snapshots: list[BacktestSnapshot] = []
        trades: list[Trade] = []
        flow_index = 0
        for index, point in enumerate(points):
            visible_before = {
                symbol: price
                for symbol, price in point.prices.items()
                if price.available_at <= point.at
            }
            if any(value and symbol not in visible_before for symbol, value in positions.items()):
                raise BacktestError("missing valuation price for held position")
            assets_before_flow = cash + sum(
                (
                    value * visible_before[symbol].value
                    for symbol, value in positions.items()
                    if value
                ),
                Decimal(0),
            )
            while flow_index < len(flows) and flows[flow_index].at <= point.at:
                cash += flows[flow_index].amount
                contributed += flows[flow_index].amount
                flow_index += 1
            visible = {
                symbol: price
                for symbol, price in point.prices.items()
                if price.available_at <= point.at
            }
            context = StrategyContext(
                at=point.at,
                day=point.day,
                cash=cash,
                contributed=contributed,
                positions=dict(positions),
                prices=visible,
            )
            signals = strategy.generate(context) if index % config.decision_frequency == 0 else []
            if any(signal.symbol not in visible for signal in signals):
                raise BacktestError("strategy used unavailable price")
            # 先卖后买，允许再平衡释放现金。保持策略输出顺序只用于同类信号。
            signals = sorted(signals, key=lambda signal: signal.action == "BUY")
            for signal in signals:
                if signal.action == "HOLD":
                    continue
                price = visible[signal.symbol].value
                if signal.amount is not None:
                    gross = signal.amount
                    shares = gross / price
                elif signal.shares is not None:
                    shares = signal.shares
                    gross = shares * price
                else:
                    raise BacktestError("signal has no quantity")
                fee = gross * config.fee_rate
                if signal.action == "BUY":
                    if gross > cash:
                        raise BacktestError("insufficient cash for signal")
                    net_shares = (gross - fee) / price
                    cash -= gross
                    positions[signal.symbol] = positions.get(signal.symbol, Decimal(0)) + net_shares
                    shares = net_shares
                else:
                    current_shares = positions.get(signal.symbol, Decimal(0))
                    if shares > current_shares:
                        raise BacktestError("insufficient shares for signal")
                    cash += gross - fee
                    positions[signal.symbol] = current_shares - shares
                trades.append(
                    Trade(
                        at=point.at,
                        day=point.day,
                        strategy_id=signal.strategy_id,
                        strategy_version=signal.strategy_version,
                        action=signal.action,
                        symbol=signal.symbol,
                        shares=shares,
                        price=price,
                        gross=gross,
                        fee=fee,
                        reason=signal.reason,
                    )
                )
            held_positions = {symbol: value for symbol, value in positions.items() if value}
            if any(symbol not in visible for symbol in held_positions):
                raise BacktestError("missing valuation price for held position")
            market_value = sum(
                (value * visible[symbol].value for symbol, value in held_positions.items()),
                Decimal(0),
            )
            snapshots.append(
                BacktestSnapshot(
                    day=point.day,
                    at=point.at,
                    cash=cash,
                    positions=held_positions,
                    prices={symbol: visible[symbol].value for symbol in held_positions},
                    market_value=market_value,
                    total_assets=cash + market_value,
                    contributed=contributed,
                    assets_before_flow=assets_before_flow,
                )
            )
        metrics, reasons = metric_report(
            snapshots, flows, config.initial_cash, trading_days=config.trading_days
        )
        return BacktestResult(
            strategy_id=strategy.strategy_id,
            strategy_version=strategy.version,
            initial_cash=config.initial_cash,
            snapshots=tuple(snapshots),
            trades=tuple(trades),
            cash_flows=tuple(flows),
            metrics=metrics,
            metric_reasons=reasons,
            experiment=experiment,
        )


def compare(results: Sequence[BacktestResult]) -> list[dict[str, float | str | None]]:
    """按总收益和风险指标整理同一实验配置下的策略结果。"""
    if not results:
        raise BacktestError("at least one result is required")
    if any(not isinstance(result, BacktestResult) for result in results):
        raise BacktestError("cannot mix execution engines")
    first = results[0]
    if any(result.experiment is None for result in results):
        raise BacktestError("missing experiment inputs")
    for result in results[1:]:
        if result.initial_cash != first.initial_cash:
            raise BacktestError("results have different initial cash")
        if [(s.day, s.at) for s in result.snapshots] != [(s.day, s.at) for s in first.snapshots]:
            raise BacktestError("results have different time ranges")
        if [(f.at, f.amount) for f in result.cash_flows] != [
            (f.at, f.amount) for f in first.cash_flows
        ]:
            raise BacktestError("results have different cash flows")
        assert result.experiment is not None and first.experiment is not None
        if {k: v for k, v in result.experiment.items() if k != "strategy"} != {
            k: v for k, v in first.experiment.items() if k != "strategy"
        }:
            raise BacktestError("results have different experiment inputs")
    return [
        {
            "strategy_id": result.strategy_id,
            "strategy_version": result.strategy_version,
            "final_assets": result.metrics["final_assets"],
            "total_return": result.metrics["total_return"],
            "maximum_drawdown": result.metrics["maximum_drawdown"],
            "twr": result.metrics["twr"],
        }
        for result in results
    ]
