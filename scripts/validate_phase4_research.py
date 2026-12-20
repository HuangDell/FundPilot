"""运行 Phase 4 研究验证矩阵，仅使用固定 synthetic 输入。

该脚本验证现金流、未来数据、样本外、滚动窗口、参数敏感性、市场阶段、
交易费用和初始资金边界。它不把测试结果当作投资收益，也不自动选择生产策略。
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from itertools import product
from zoneinfo import ZoneInfo

from fundpilot.backtesting.engine import BacktestEngine
from fundpilot.backtesting.models import BacktestConfig, BacktestPoint, CashFlow
from fundpilot.strategies.baseline import BuyAndHoldStrategy, CashStrategy, FixedDcaStrategy
from fundpilot.strategies.models import Price

TZ = ZoneInfo("Asia/Shanghai")
ENGINE = BacktestEngine()


def make_points(values: list[str], start: date = date(2024, 1, 1)) -> list[BacktestPoint]:
    points = []
    for offset, value in enumerate(values):
        day = start + timedelta(days=offset)
        at = datetime.combine(day, datetime.min.time(), TZ).replace(hour=20)
        points.append(
            BacktestPoint(
                day=day,
                at=at,
                prices={"x": Price(symbol="x", day=day, value=Decimal(value), available_at=at)},
            )
        )
    return points


def run(strategy, points, *, initial="100", fee="0", flows=(), trading_days=()):
    return ENGINE.run(
        strategy,
        points,
        BacktestConfig(
            initial_cash=Decimal(initial),
            fee_rate=Decimal(fee),
            trading_days=tuple(point.day for point in points) if trading_days else (),
        ),
        flows,
    )


def main() -> None:
    daily = make_points(["1", "1.02", "0.99", "1.04", "1.08", "1.05", "1.12", "1.15"])
    train, test = daily[:4], daily[4:]

    contribution = CashFlow(at=daily[4].at, amount=Decimal("100"), reason="validation")
    cash_with_flow = run(CashStrategy(), daily, flows=(contribution,))
    falling = make_points(["1", ".5"])
    falling_flow = CashFlow(at=falling[1].at, amount=Decimal("100"), reason="validation")
    adjusted_loss = run(BuyAndHoldStrategy("x"), falling, flows=(falling_flow,))

    unavailable = make_points(["1", "1.1"])
    unavailable[0] = unavailable[0].model_copy(
        update={
            "prices": {
                "x": unavailable[0]
                .prices["x"]
                .model_copy(update={"available_at": unavailable[1].at})
            }
        }
    )
    delayed = run(BuyAndHoldStrategy("x"), unavailable)

    train_grid = []
    for amount, interval in product(("10", "20"), (1, 2)):
        result = run(FixedDcaStrategy("x", Decimal(amount), interval), train)
        train_grid.append(
            {
                "amount": amount,
                "interval": interval,
                "train_total_return": result.metrics["total_return"],
            }
        )
    selected = max(train_grid, key=lambda row: row["train_total_return"] or float("-inf"))
    selected_test = run(
        FixedDcaStrategy("x", Decimal(selected["amount"]), selected["interval"]), test
    )

    walk_forward = []
    for index in range(2, len(daily) - 1, 2):
        in_sample = daily[:index]
        out_sample = daily[index : index + 2]
        candidates = [
            (
                amount,
                interval,
                run(FixedDcaStrategy("x", Decimal(amount), interval), in_sample),
            )
            for amount, interval in product(("10", "20"), (1, 2))
        ]
        amount, interval, candidate = max(
            candidates, key=lambda item: item[2].metrics["total_return"] or float("-inf")
        )
        forward = run(FixedDcaStrategy("x", Decimal(amount), interval), out_sample)
        walk_forward.append(
            {
                "train_end": in_sample[-1].day.isoformat(),
                "test_start": out_sample[0].day.isoformat(),
                "test_end": out_sample[-1].day.isoformat(),
                "test_runs": len(out_sample),
                "selected_from_train": {"amount": amount, "interval": interval},
                "train_total_return": candidate.metrics["total_return"],
                "test_total_return": forward.metrics["total_return"],
            }
        )

    report = {
        "data_mode": "synthetic",
        "cash_flow_consistency": {
            "cash_profit": cash_with_flow.metrics["profit"],
            "cash_twr": cash_with_flow.metrics["twr"],
            "deposit_is_not_return": cash_with_flow.metrics["twr"] == 0,
            "drawdown_after_loss_and_deposit": adjusted_loss.metrics["maximum_drawdown"],
        },
        "future_data_guard": {
            "trade_day": delayed.trades[0].day.isoformat(),
            "first_point_trades": 0,
            "passed": delayed.trades[0].day == unavailable[1].day,
        },
        "out_of_sample": {
            "train_points": len(train),
            "test_points": len(test),
            "selected_parameters": selected,
            "test_total_return": selected_test.metrics["total_return"],
        },
        "walk_forward": walk_forward,
        "parameter_sensitivity": train_grid,
        "transaction_costs": {
            "zero_fee": run(BuyAndHoldStrategy("x"), daily, trading_days=True).metrics["twr"],
            "one_percent_fee": run(
                BuyAndHoldStrategy("x"), daily, fee=".01", trading_days=True
            ).metrics["twr"],
        },
        "initial_capital": {
            str(capital): run(
                BuyAndHoldStrategy("x"), daily, initial=capital, trading_days=True
            ).metrics["total_return"]
            for capital in ("100", "1000")
        },
        "market_regimes": {
            "rising_twr": run(BuyAndHoldStrategy("x"), make_points(["1", "1.2"])).metrics["twr"],
            "falling_twr": run(BuyAndHoldStrategy("x"), make_points(["1", ".8"])).metrics["twr"],
        },
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
