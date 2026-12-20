"""P4 复核缺陷的独立 synthetic 数值及报告回归。"""

import json
from datetime import date, datetime, timedelta
from decimal import Decimal as D
from math import sqrt
from zoneinfo import ZoneInfo

import pytest

from fundpilot.backtesting.engine import BacktestEngine, BacktestError, compare
from fundpilot.backtesting.models import BacktestConfig, BacktestPoint, CashFlow
from fundpilot.backtesting.report import save_report
from fundpilot.strategies.baseline import BuyAndHoldStrategy, CashStrategy, FixedDcaStrategy

TZ = ZoneInfo("Asia/Shanghai")


def points(values=("1", "1", "1"), offset=0):
    result = []
    for index, value in enumerate(values):
        day = date(2024, 1, 1) + timedelta(days=index + offset)
        at = datetime(day.year, day.month, day.day, 20, tzinfo=TZ)
        result.append(
            BacktestPoint(
                day=day,
                at=at,
                prices={"x": {"symbol": "x", "day": day, "value": value, "available_at": at}},
            )
        )
    return result


def config(fee="0", **kwargs):
    return BacktestConfig(initial_cash=D("100"), fee_rate=D(fee), **kwargs)


def test_sortino_daily_scale_and_cash_adjusted_risk():
    data = points(("1", ".9", "1.08"))
    cfg = config(trading_days=tuple(p.day for p in data))
    result = BacktestEngine().run(BuyAndHoldStrategy("x"), data, cfg)
    daily_returns = [0, -0.1, 0.2]
    mean = sum(daily_returns) / len(daily_returns)
    variance = sum((value - mean) ** 2 for value in daily_returns) / (len(daily_returns) - 1)
    downside = sqrt(sum(min(value, 0) ** 2 for value in daily_returns) / len(daily_returns))
    assert result.metrics["annualized_volatility"] == pytest.approx(sqrt(variance * 252))
    assert result.metrics["sharpe_ratio"] == pytest.approx(mean / sqrt(variance) * sqrt(252))
    assert result.metrics["sortino_ratio"] == pytest.approx(mean / downside * sqrt(252))
    flows = [CashFlow(at=data[-1].at, amount=D("100"), reason="synthetic")]
    added = BacktestEngine().run(BuyAndHoldStrategy("x"), data, cfg, flows)
    for name in (
        "twr",
        "maximum_drawdown",
        "annualized_return",
        "annualized_volatility",
        "sharpe_ratio",
        "sortino_ratio",
    ):
        assert added.metrics[name] == pytest.approx(result.metrics[name])


def test_deposit_then_fee_and_cash_only():
    data = points()
    flows = [CashFlow(at=data[0].at, amount=D("50"), reason="synthetic")]
    result = BacktestEngine().run(BuyAndHoldStrategy("x"), data, config(".01"), flows)
    assert result.snapshots[0].assets_before_flow == D("100")
    assert result.trades[0].fee == D("1.50")
    assert result.metrics["twr"] == pytest.approx(-0.01)
    cash = BacktestEngine().run(CashStrategy(), data, config(), flows)
    for name in ("profit", "twr", "maximum_drawdown"):
        assert cash.metrics[name] == 0


@pytest.mark.parametrize(
    "data,fee",
    [(points()[:1], "0"), (points(), "0"), (points(), "1"), (points(offset=10)[::2], "0")],
)
def test_undefined_metrics_have_reasons(data, fee):
    cfg = config(fee, trading_days=tuple(p.day for p in data))
    result = BacktestEngine().run(BuyAndHoldStrategy("x"), data, cfg)
    if len(data) == 1:
        assert result.metrics["xirr"] is None
        assert result.metrics["annualized_return"] is None
    if fee == "1":
        assert result.metrics["xirr"] is None
        assert result.metrics["twr"] == -1
        assert result.metrics["maximum_drawdown"] == -1
    assert result.metrics["sharpe_ratio"] is None
    assert result.metrics["sortino_ratio"] is None
    for name, value in result.metrics.items():
        assert (name in result.metric_reasons) == (value is None)


def test_unverified_daily_calendar_does_not_annualize_risk():
    result = BacktestEngine().run(BuyAndHoldStrategy("x"), points(("1", ".9", "1.08")), config())
    assert result.metrics["annualized_volatility"] is None
    assert "calendar" in result.metric_reasons["annualized_volatility"]


def test_cash_flow_between_decisions_is_rejected():
    data = points()
    flows = [CashFlow(at=data[0].at + timedelta(hours=1), amount=D("10"), reason="synthetic")]
    with pytest.raises(BacktestError, match="exact decision"):
        BacktestEngine().run(CashStrategy(), data, config(), flows)


@pytest.mark.parametrize("difference", ["dates", "flows", "fees", "prices", "availability", "mode"])
def test_comparison_rejects_unfair_inputs(difference):
    engine = BacktestEngine()
    original = engine.run(CashStrategy(), points(), config())
    data, cfg, flows = points(), config(), []
    if difference == "dates":
        data = points(offset=10)
    elif difference == "flows":
        flows = [CashFlow(at=data[1].at, amount=D("1"), reason="synthetic")]
    elif difference == "fees":
        cfg = config(".01")
    elif difference == "prices":
        data = points(("1", "2", "3"))
    elif difference == "availability":
        data[0] = data[0].model_copy(
            update={
                "prices": {
                    "x": data[0]
                    .prices["x"]
                    .model_copy(update={"available_at": data[0].at - timedelta(hours=1)})
                }
            }
        )
    else:
        cfg = config(data_mode="actual")
    with pytest.raises(BacktestError):
        compare([original, engine.run(CashStrategy(), data, cfg, flows)])
    with pytest.raises(BacktestError, match="missing experiment"):
        compare([original.model_copy(update={"experiment": None})])


def test_three_baselines_save_and_replay(tmp_path):
    engine = BacktestEngine()
    strategies = [CashStrategy(), BuyAndHoldStrategy("x"), FixedDcaStrategy("x", D("10"), 3)]
    results = [engine.run(strategy, points(), config(".01")) for strategy in strategies]
    assert len(compare(results)) == 3
    path = tmp_path / "report.json"
    save_report(path, results)
    payload = json.loads(path.read_text())
    assert payload["code"]["revision"]
    assert isinstance(payload["code"]["dirty"], bool)
    for strategy, saved, original in zip(strategies, payload["results"], results, strict=True):
        inputs = saved["experiment"]
        replay = engine.run(
            strategy,
            [BacktestPoint.model_validate(p) for p in inputs["points"]],
            BacktestConfig.model_validate(inputs["config"]),
            [CashFlow.model_validate(f) for f in inputs["flows"]],
        )
        assert replay == original
    assert payload["results"][1]["trades"][0]["fee"] == "1.00"
    assert payload["results"][1]["trades"][0]["reason"]
    with pytest.raises(FileExistsError):
        save_report(path, results)
    with pytest.raises(OSError):
        save_report(tmp_path / "missing" / "report.json", results)


def test_uncopyable_strategy_fails_explicitly():
    class Uncopyable(CashStrategy):
        def __deepcopy__(self, memo):
            raise TypeError("synthetic failure")

    with pytest.raises(ValueError, match="cannot be copied"):
        BacktestEngine().run(Uncopyable(), points(), config())


def test_drawdown_observes_pre_trade_peak():
    from fundpilot.backtesting.metrics import metric_report
    from fundpilot.backtesting.models import BacktestSnapshot

    data = points()[:2]
    snapshots = [
        BacktestSnapshot(
            day=p.day,
            at=p.at,
            cash=D(assets),
            positions={},
            prices={},
            market_value=D("0"),
            total_assets=D(assets),
            contributed=D("100"),
            assets_before_flow=D(before),
        )
        for p, assets, before in zip(data, ("100", "150"), ("100", "200"), strict=True)
    ]
    metrics, _ = metric_report(snapshots, (), D("100"))
    assert metrics["twr"] == pytest.approx(0.5)
    assert metrics["maximum_drawdown"] == pytest.approx(-0.25)


def test_terminal_deposit_is_not_xirr_profit():
    data = points(("1", "1.1"))
    data[1] = points(("1", "1.1"), offset=364)[1]
    flows = [CashFlow(at=data[-1].at, amount=D("100"), reason="synthetic")]
    result = BacktestEngine().run(BuyAndHoldStrategy("x"), data, config(), flows)
    assert result.metrics["xirr"] == pytest.approx(0.1)
    assert result.metrics["annualized_return"] == pytest.approx(0.1)


def test_same_business_day_annualization_is_undefined():
    day = date(2024, 1, 1)
    first = datetime(2024, 1, 1, 10, tzinfo=TZ)
    second = datetime(2024, 1, 1, 20, tzinfo=TZ)
    data = [
        BacktestPoint(
            day=day,
            at=first,
            prices={"x": {"symbol": "x", "day": day, "value": "1", "available_at": first}},
        ),
        BacktestPoint(
            day=day,
            at=second,
            prices={"x": {"symbol": "x", "day": day, "value": "1.1", "available_at": second}},
        ),
    ]
    result = BacktestEngine().run(BuyAndHoldStrategy("x"), data, config())
    assert result.metrics["xirr"] is None
    assert result.metrics["annualized_return"] is None
    assert result.metric_reasons["xirr"]
    assert result.metric_reasons["annualized_return"]
