from datetime import date, datetime, timedelta
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest

from fundpilot.backtesting.engine import BacktestEngine, BacktestError
from fundpilot.backtesting.models import BacktestConfig, BacktestPoint, CashFlow
from fundpilot.strategies.baseline import (
    BuyAndHoldStrategy,
    CashStrategy,
    FixedDcaStrategy,
    RebalanceStrategy,
)
from fundpilot.strategies.models import Price, Signal, StrategyContext
from fundpilot.strategies.registry import StrategyRegistry

TZ = ZoneInfo("Asia/Shanghai")


def point(day: date, value: str, *, available: datetime | None = None) -> BacktestPoint:
    at = datetime.combine(day, datetime.min.time(), TZ) + timedelta(hours=20)
    return BacktestPoint(
        day=day,
        at=at,
        prices={
            "000001": Price(symbol="000001", day=day, value=value, available_at=available or at)
        },
    )


def test_cash_strategy_preserves_contribution_and_assets():
    result = BacktestEngine().run(
        CashStrategy(),
        [point(date(2025, 1, 1), "1"), point(date(2025, 1, 2), "2")],
        BacktestConfig(initial_cash=D("100"), fee_rate=D("0")),
    )
    assert not result.trades
    assert result.metrics["final_assets"] == 100
    assert result.metrics["total_return"] == 0


def test_buy_hold_uses_current_available_price_and_fee():
    points = [point(date(2025, 1, 1), "2"), point(date(2025, 1, 2), "4")]
    result = BacktestEngine().run(
        BuyAndHoldStrategy("000001"),
        points,
        BacktestConfig(initial_cash=D("100"), fee_rate=D(".01")),
    )
    assert len(result.trades) == 1
    assert result.trades[0].shares == D("49.5")
    assert result.snapshots[-1].total_assets == D("198")
    assert result.metrics["profit"] == 98


def test_unavailable_data_is_not_visible_and_does_not_trade():
    first = point(date(2025, 1, 1), "2", available=datetime(2025, 1, 2, tzinfo=TZ))
    second = point(date(2025, 1, 2), "4")
    result = BacktestEngine().run(
        BuyAndHoldStrategy("000001"),
        [first, second],
        BacktestConfig(initial_cash=D("100"), fee_rate=D("0")),
    )
    assert len(result.trades) == 1
    assert result.trades[0].day == date(2025, 1, 2)


def test_future_price_signal_is_rejected():
    class BadStrategy:
        strategy_id = "BAD"
        version = "1"

        def generate(self, context):
            return [
                Signal(
                    strategy_id="BAD",
                    strategy_version="1",
                    action="BUY",
                    symbol="future",
                    amount=D("1"),
                    reason="future",
                )
            ]

    with pytest.raises(BacktestError, match="unavailable"):
        BacktestEngine().run(
            BadStrategy(),
            [point(date(2025, 1, 1), "1")],
            BacktestConfig(initial_cash=D("10"), fee_rate=D("0")),
        )


def test_fixed_dca_and_cash_flow_are_deterministic():
    points = [point(date(2025, 1, i), str(i)) for i in range(1, 5)]
    config = BacktestConfig(initial_cash=D("100"), fee_rate=D("0"))
    flows = [CashFlow(at=points[2].at, amount=D("50"), reason="monthly contribution")]
    one = BacktestEngine().run(FixedDcaStrategy("000001", D("25")), points, config, flows)
    two = BacktestEngine().run(FixedDcaStrategy("000001", D("25")), points, config, flows)
    assert one == two
    assert len(one.trades) == 4
    assert one.snapshots[-1].contributed == D("150")


def test_rebalance_sell_before_buy_and_tolerance():
    points = [
        BacktestPoint(
            day=date(2025, 1, 1),
            at=datetime(2025, 1, 1, 20, tzinfo=TZ),
            prices={
                "A": Price(
                    symbol="A",
                    day=date(2025, 1, 1),
                    value=D("1"),
                    available_at=datetime(2025, 1, 1, 20, tzinfo=TZ),
                ),
                "B": Price(
                    symbol="B",
                    day=date(2025, 1, 1),
                    value=D("1"),
                    available_at=datetime(2025, 1, 1, 20, tzinfo=TZ),
                ),
            },
        ),
        BacktestPoint(
            day=date(2025, 1, 2),
            at=datetime(2025, 1, 2, 20, tzinfo=TZ),
            prices={
                "A": Price(
                    symbol="A",
                    day=date(2025, 1, 2),
                    value=D("2"),
                    available_at=datetime(2025, 1, 2, 20, tzinfo=TZ),
                ),
                "B": Price(
                    symbol="B",
                    day=date(2025, 1, 2),
                    value=D("1"),
                    available_at=datetime(2025, 1, 2, 20, tzinfo=TZ),
                ),
            },
        ),
    ]
    # Initial equal allocation, second point keeps target equal after A appreciation.
    result = BacktestEngine().run(
        RebalanceStrategy({"A": D(".5"), "B": D(".5")}),
        points,
        BacktestConfig(initial_cash=D("100"), fee_rate=D("0")),
    )
    assert [trade.action for trade in result.trades] == ["BUY", "BUY", "SELL", "BUY"]
    assert result.snapshots[-1].total_assets == D("150")


def test_registry_rejects_duplicate_and_resolves_version():
    registry = StrategyRegistry()
    strategy = CashStrategy()
    registry.register(strategy)
    assert registry.get("S001", "1.0") is strategy
    assert registry.list() == ("S001@1.0",)
    with pytest.raises(ValueError):
        registry.register(CashStrategy())


def test_signal_and_context_contracts():
    with pytest.raises(ValueError):
        Signal(
            strategy_id="x",
            strategy_version="1",
            action="HOLD",
            symbol="x",
            amount=D("1"),
            reason="bad",
        )
    with pytest.raises(ValueError):
        StrategyContext(
            at=datetime(2025, 1, 1, tzinfo=TZ),
            day=date(2025, 1, 1),
            cash=D("1"),
            contributed=D("1"),
            positions={},
            prices={
                "x": Price(
                    symbol="x",
                    day=date(2025, 1, 1),
                    value=D("1"),
                    available_at=datetime(2025, 1, 2, tzinfo=TZ),
                )
            },
        )


@pytest.mark.parametrize("added", ["0", "50"])
def test_xirr_annual_growth(added):
    start = date(2024, 1, 1)
    points = [point(start, "1"), point(start + timedelta(days=365), "1.1")]
    flows = [CashFlow(at=points[0].at, amount=D(added), reason="synthetic")] if D(added) else []
    result = BacktestEngine().run(
        BuyAndHoldStrategy("000001"),
        points,
        BacktestConfig(initial_cash=D("100"), fee_rate=D("0")),
        flows,
    )
    assert result.metrics["xirr"] == pytest.approx(0.1)


def test_first_fee_and_deposit_drawdown():
    points = [point(date(2024, 1, 1), "1"), point(date(2024, 1, 2), "1")]
    config = BacktestConfig(initial_cash=D("100"), fee_rate=D(".01"))
    result = BacktestEngine().run(BuyAndHoldStrategy("000001"), points, config)
    assert result.metrics["twr"] == pytest.approx(-0.01)
    assert result.metrics["maximum_drawdown"] == pytest.approx(-0.01)
    points[1] = point(date(2024, 1, 2), ".5")
    flows = [CashFlow(at=points[1].at, amount=D("100"), reason="synthetic")]
    result = BacktestEngine().run(
        BuyAndHoldStrategy("000001"), points, config.model_copy(update={"fee_rate": D("0")}), flows
    )
    assert result.metrics["twr"] == pytest.approx(-0.5)
    assert result.metrics["maximum_drawdown"] == pytest.approx(-0.5)


@pytest.mark.parametrize(
    "strategy",
    [
        FixedDcaStrategy("000001", D("10"), interval=3),
        RebalanceStrategy({"000001": D("1")}, interval=3),
    ],
)
def test_reused_strategy_is_isolated(strategy):
    points = [point(date(2024, 1, i), "1") for i in (1, 2)]
    config = BacktestConfig(initial_cash=D("100"), fee_rate=D("0"))
    first = BacktestEngine().run(strategy, points, config)
    assert first == BacktestEngine().run(strategy, points, config)
    assert strategy._decisions == 0
