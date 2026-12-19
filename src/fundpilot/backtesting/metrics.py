"""不依赖 AI 的确定性回测指标。"""

from collections.abc import Sequence
from math import sqrt

from fundpilot.backtesting.models import BacktestSnapshot, CashFlow


def _returns(snapshots: Sequence[BacktestSnapshot]) -> list[float]:
    return [
        float(current.total_assets / previous.total_assets - 1)
        for previous, current in zip(snapshots, snapshots[1:], strict=False)
        if previous.total_assets > 0
    ]


def maximum_drawdown(snapshots: Sequence[BacktestSnapshot]) -> float:
    peak = 0.0
    drawdown = 0.0
    for snapshot in snapshots:
        value = float(snapshot.total_assets)
        peak = max(peak, value)
        if peak:
            drawdown = min(drawdown, value / peak - 1)
    return drawdown


def twr(snapshots: Sequence[BacktestSnapshot], flows: Sequence[CashFlow]) -> float:
    """时间加权收益，外部现金流按时点切分。"""
    if len(snapshots) < 2:
        return 0.0
    growth = 1.0
    for previous, current in zip(snapshots, snapshots[1:], strict=False):
        added = sum(float(flow.amount) for flow in flows if previous.at < flow.at <= current.at)
        denominator = float(previous.total_assets)
        if denominator > 0:
            growth *= (float(current.total_assets) - added) / denominator
    return growth - 1


def _xirr(
    snapshots: Sequence[BacktestSnapshot], flows: Sequence[CashFlow], initial_cash: float
) -> float | None:
    if not snapshots:
        return None
    start = snapshots[0].at
    cashflows = [(-initial_cash, 0.0)]
    cashflows.extend(
        (float(flow.amount), (flow.at - start).total_seconds() / 86400 / 365) for flow in flows
    )
    cashflows.append(
        (
            -float(snapshots[-1].total_assets),
            (snapshots[-1].at - start).total_seconds() / 86400 / 365,
        )
    )
    rate = 0.05
    for _ in range(100):
        value = sum(amount / (1 + rate) ** years for amount, years in cashflows)
        derivative = sum(-years * amount / (1 + rate) ** (years + 1) for amount, years in cashflows)
        if abs(derivative) < 1e-12:
            return None
        next_rate = rate - value / derivative
        if next_rate <= -0.999999 or not (next_rate == next_rate):
            return None
        if abs(next_rate - rate) < 1e-10:
            return float(next_rate)
        rate = next_rate
    return None


def calculate_metrics(
    snapshots: Sequence[BacktestSnapshot], flows: Sequence[CashFlow], initial_cash: float
) -> dict[str, float]:
    if not snapshots:
        raise ValueError("at least one snapshot is required")
    values = _returns(snapshots)
    final = float(snapshots[-1].total_assets)
    contributed = float(snapshots[-1].contributed)
    days = max((snapshots[-1].day - snapshots[0].day).days, 0)
    annualized = (final / contributed) ** (365 / days) - 1 if days and contributed else 0.0
    mean = sum(values) / len(values) if values else 0.0
    variance = (
        sum((value - mean) ** 2 for value in values) / (len(values) - 1) if len(values) > 1 else 0.0
    )
    volatility = sqrt(variance) * sqrt(252)
    downside = [min(value, 0.0) ** 2 for value in values]
    downside_dev = sqrt(sum(downside) / len(downside)) * sqrt(252) if downside else 0.0
    return {
        "final_assets": final,
        "contributed": contributed,
        "profit": final - contributed,
        "total_return": final / contributed - 1 if contributed else 0.0,
        "annualized_return": annualized,
        "maximum_drawdown": maximum_drawdown(snapshots),
        "annualized_volatility": volatility,
        "sharpe_ratio": mean / sqrt(variance) * sqrt(252) if variance else 0.0,
        "sortino_ratio": mean / downside_dev * sqrt(252) if downside_dev else 0.0,
        "twr": twr(snapshots, flows),
        "xirr": _xirr(snapshots, flows, initial_cash) or 0.0,
    }
