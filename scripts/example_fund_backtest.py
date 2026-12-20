"""使用 synthetic 数据演示基准策略经场外基金交易引擎执行。"""

from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from fundpilot.backtesting.fund import (
    FundBacktestConfig,
    FundBacktestEngine,
    FundBacktestStep,
)
from fundpilot.simulation.calendar import FundCalendar
from fundpilot.simulation.models import NAV, Fee, ProductRules, PurchaseTier
from fundpilot.strategies.baseline import BuyAndHoldStrategy


def main() -> None:
    """在独立临时数据库中运行，不写入实际采集库和模拟账户。"""
    tz = ZoneInfo("Asia/Shanghai")
    known = datetime(2025, 1, 1, tzinfo=tz)
    days = tuple(date(2025, 1, day) for day in (2, 3, 6, 7, 8, 9, 10, 13))
    calendar = FundCalendar(
        calendar_id="synthetic-CN",
        source="synthetic",
        version="1",
        available_at=known,
        covered_from=days[0],
        covered_until=days[-1],
        open_days=days,
    )
    rules = ProductRules(
        fund_code="000001",
        share_class="A",
        source="synthetic",
        version="1",
        available_at=known,
        effective_from=known.date(),
        calendar_id=calendar.calendar_id,
        purchase_tiers=(PurchaseTier(fee=Fee(rate=Decimal("0.01"))),),
    )
    navs = []
    for day, value in ((3, "1"), (6, "2"), (7, "3")):
        published = datetime(2025, 1, day, 20, tzinfo=tz)
        navs.append(
            NAV(
                fund_code="000001",
                day=published.date(),
                value=Decimal(value),
                published_at=published,
                fetched_at=published,
                available_at=published,
                source="synthetic",
                version="1",
            )
        )
    steps = [
        FundBacktestStep(
            at=datetime(2025, 1, day, 14, 40, tzinfo=tz),
            valuation_days={"000001": date(2025, 1, valuation)},
        )
        for day, valuation in ((6, 3), (7, 6), (8, 7))
    ]
    result = FundBacktestEngine([calendar], [rules]).run(
        BuyAndHoldStrategy("000001"),
        steps,
        navs,
        FundBacktestConfig(
            initial_cash=Decimal("100"),
            assumptions=("All prices, fees and calendar dates in this example are synthetic.",),
        ),
    )
    print(result.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
