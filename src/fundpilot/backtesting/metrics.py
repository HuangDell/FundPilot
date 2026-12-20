"""现金流分段后的确定性绩效，未定义指标返回空值及原因。"""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from math import exp, expm1, isfinite, log, sqrt
from typing import cast

from fundpilot.backtesting.models import BacktestSnapshot, CashFlow


def _growth(
    snapshots: Sequence[BacktestSnapshot], flows: Sequence[CashFlow], initial_cash: Decimal
) -> list[tuple[float, float]]:
    previous = initial_cash
    growth = []
    for snapshot in snapshots:
        added = sum((flow.amount for flow in flows if flow.at == snapshot.at), Decimal(0))
        before = snapshot.assets_before_flow
        if before is None:
            if added:
                raise ValueError("pre-flow valuation required")
            before = snapshot.total_assets
        # 零资产之后无法延续单位净值，即使随后有新投入。
        if previous == 0:
            if before or added or snapshot.total_assets:
                raise ValueError("return undefined after zero assets")
            growth.append((1.0, 1.0))
        else:
            market_growth = before / previous
            denominator = before + added
            trading_growth = snapshot.total_assets / denominator if denominator else Decimal(1)
            growth.append((float(market_growth), float(trading_growth)))
        previous = snapshot.total_assets
    return growth


def _maximum_drawdown_factors(growth: Sequence[float]) -> float:
    """相对于初始单位净值 1 的现金流调整后最大回撤。"""
    peak = value = 1.0
    drawdown = 0.0
    for factor in growth:
        value *= factor
        peak = max(peak, value)
        drawdown = min(drawdown, value / peak - 1)
    return drawdown


def maximum_drawdown(values: Sequence[BacktestSnapshot] | Sequence[float]) -> float:
    """计算最大回撤，兼容旧的快照调用形式。"""
    if values and isinstance(values[0], BacktestSnapshot):
        snapshots = cast(Sequence[BacktestSnapshot], values)
        factors = [
            float(current.total_assets / previous.total_assets) if previous.total_assets else 1.0
            for previous, current in zip(snapshots, snapshots[1:], strict=False)
        ]
        return _maximum_drawdown_factors(factors)
    factor_values = cast(Sequence[float], values)
    return _maximum_drawdown_factors(factor_values)


def _returns(snapshots: Sequence[BacktestSnapshot], flows: Sequence[CashFlow] = ()) -> list[float]:
    """返回现金流调整后的区间收益，保留旧指标辅助函数。"""
    if not snapshots:
        return []
    initial = (
        snapshots[0].assets_before_flow
        if snapshots[0].assets_before_flow is not None
        else snapshots[0].contributed
    )
    segments = _growth(snapshots, flows, initial)
    return [market * trading - 1 for market, trading in segments]


def twr(snapshots: Sequence[BacktestSnapshot], flows: Sequence[CashFlow]) -> float:
    """返回现金流分段后的时间加权收益。"""
    if not snapshots:
        return 0.0
    value = 1.0
    for change in _returns(snapshots, flows):
        value *= 1 + change
    return float(value - 1)


def _xirr(
    snapshots: Sequence[BacktestSnapshot], flows: Sequence[CashFlow], initial_cash: float
) -> float | None:
    start, end = snapshots[0].at, snapshots[-1].at
    if end <= start or snapshots[-1].day <= snapshots[0].day or snapshots[-1].total_assets <= 0:
        return None
    duration = (end - start).total_seconds() / 86400 / 365
    # 以期末为基准，在 log(1+r) 空间求解，避免近 -100% 时的幂溢出。
    investments = [(initial_cash, duration)] + [
        (float(flow.amount), (end - flow.at).total_seconds() / 86400 / 365) for flow in flows
    ]
    final = float(snapshots[-1].total_assets)

    def balance(rate: float) -> float:
        total = 0.0
        for amount, years in investments:
            exponent = rate * years
            if exponent > 700:
                return float("inf")
            total += amount * exp(exponent)
        return total - final

    low, high = -1.0, 1.0
    for _ in range(64):
        if balance(low) <= 0 <= balance(high):
            break
        low *= 2
        high *= 2
    else:
        return None
    for _ in range(200):
        middle = (low + high) / 2
        if balance(middle) > 0:
            high = middle
        else:
            low = middle
    try:
        result = expm1((low + high) / 2)
    except OverflowError:
        return None
    return result if isfinite(result) and result > -1 else None


def calculate_metrics(
    snapshots: Sequence[BacktestSnapshot],
    flows: Sequence[CashFlow],
    initial_cash: Decimal | float,
    *,
    trading_days: Sequence[date] = (),
) -> dict[str, float | None]:
    """TWR 按入金前估值分段，风险年化要求显式完整交易日历。"""
    return metric_report(snapshots, flows, initial_cash, trading_days=trading_days)[0]


def metric_report(
    snapshots: Sequence[BacktestSnapshot],
    flows: Sequence[CashFlow],
    initial_cash: Decimal | float,
    *,
    trading_days: Sequence[date] = (),
) -> tuple[dict[str, float | None], dict[str, str]]:
    """返回指标及不可计算原因，日频年化使用 252，无风险和目标收益为零。"""
    if not snapshots:
        raise ValueError("at least one snapshot is required")
    initial = Decimal(str(initial_cash))
    final, contributed = snapshots[-1].total_assets, snapshots[-1].contributed
    metrics: dict[str, float | None] = {
        "final_assets": float(final),
        "contributed": float(contributed),
        "profit": float(final - contributed),
        "total_return": float(final / contributed - 1) if contributed else None,
        "annualized_return": None,
        "maximum_drawdown": None,
        "annualized_volatility": None,
        "sharpe_ratio": None,
        "sortino_ratio": None,
        "twr": None,
        "xirr": _xirr(snapshots, flows, float(initial)),
    }
    reasons = {}
    try:
        segments = _growth(snapshots, flows, initial)
        growth = [market * trading for market, trading in segments]
    except ValueError as error:
        growth = []
        reasons.update(dict.fromkeys(("twr", "maximum_drawdown"), str(error)))
    if growth:
        cumulative = 1.0
        for factor in growth:
            cumulative *= factor
        metrics["twr"] = cumulative - 1
        metrics["maximum_drawdown"] = _maximum_drawdown_factors(
            [factor for pair in segments for factor in pair]
        )
        days = (snapshots[-1].at - snapshots[0].at).total_seconds() / 86400
        if snapshots[-1].day > snapshots[0].day and days > 0:
            try:
                annualized = expm1(log(cumulative) * 365 / days) if cumulative else -1.0
                if isfinite(annualized):
                    metrics["annualized_return"] = annualized
            except OverflowError:
                pass
        # 每个快照贡献一个日频区间，首日包含初始交易费，避免丢失首笔成本。
        values = [market * trading - 1 for market, trading in segments]
        days_seen = [snapshot.day for snapshot in snapshots]
        daily = bool(trading_days) and list(trading_days) == days_seen
        positive_bases = all(snapshot.total_assets > 0 for snapshot in snapshots[:-1])
        if daily and len(set(days_seen)) == len(days_seen) and len(values) >= 2 and positive_bases:
            mean = sum(values) / len(values)
            variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
            downside = sqrt(sum(min(value, 0) ** 2 for value in values) / len(values))
            metrics["annualized_volatility"] = sqrt(variance * 252)
            if variance:
                metrics["sharpe_ratio"] = mean / sqrt(variance) * sqrt(252)
            if downside:
                metrics["sortino_ratio"] = mean / downside * sqrt(252)
    for name, value in metrics.items():
        if value is None and name not in reasons:
            reasons[name] = {
                "xirr": "no finite root, zero terminal assets, or zero duration",
                "annualized_return": "zero duration, undefined TWR, or numerical overflow",
                "sharpe_ratio": "daily calendar required, insufficient samples, or zero volatility",
                "sortino_ratio": "daily calendar required, too few samples, or zero downside",
            }.get(name, "daily calendar required, insufficient samples, or undefined return")
    return metrics, reasons
