"""synthetic 申购、确认、部分赎回、到账、每日快照和重放示例。

默认使用临时数据库，所有价格、日历及规则均为人工构造。
"""

import argparse
import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from fundpilot.simulation import (
    NAV,
    FundCalendar,
    ProductRules,
    SimulationEngine,
    SimulationRepository,
)
from fundpilot.storage import SQLiteStore

TZ = ZoneInfo("Asia/Shanghai")


def timestamp(day: str, clock: str = "10:00") -> datetime:
    """构造带业务时区的 synthetic 时间。"""
    return datetime.fromisoformat(f"{day}T{clock}:00").replace(tzinfo=TZ)


def synthetic_nav(day: str, value: str) -> NAV:
    """构造显式标记 synthetic 的已公布净值。"""
    at = timestamp(day, "20:00")
    return NAV(
        fund_code="000001",
        day=date.fromisoformat(day),
        value=Decimal(value),
        published_at=at,
        fetched_at=at,
        available_at=at,
        source="synthetic-example",
        version="1",
        data_mode="synthetic",
    )


def run(database: Path) -> dict[str, object]:
    """执行可重复示例，返回 JSON 友好的 synthetic 结果。"""
    available = timestamp("2024-12-01")
    days = tuple(date(2025, 1, day) for day in (2, 3, 6, 7, 8, 9, 10, 13, 14))
    calendar = FundCalendar(
        calendar_id="synthetic-example",
        source="synthetic-example",
        version="1",
        available_at=available,
        covered_from=date(2025, 1, 1),
        covered_until=date(2025, 1, 14),
        open_days=days,
        data_mode="synthetic",
    )
    rules = ProductRules(
        fund_code="000001",
        share_class="A",
        version="synthetic-example-1",
        source="synthetic-example",
        available_at=available,
        effective_from=date(2025, 1, 1),
        calendar_id=calendar.calendar_id,
        confirmation_days=1,
        settlement_days=3,
        data_mode="synthetic",
    )
    with SQLiteStore(database) as store:
        repository = SimulationRepository(store)
        engine = SimulationEngine(repository, [calendar], [rules])
        engine.create_account(
            "synthetic-example", Decimal("1000"), timestamp("2025-01-02", "08:00")
        )

        def advance_if_due(account_id: str, at: datetime, navs: list[NAV] | None = None) -> None:
            if at >= repository.get(account_id).last_event_at:
                engine.advance(account_id, at, navs or [])

        engine.submit(
            "synthetic-example",
            "buy-1",
            "000001",
            "BUY",
            Decimal("100"),
            timestamp("2025-01-02"),
            reason="synthetic fixed purchase",
        )
        advance_if_due(
            "synthetic-example", timestamp("2025-01-03"), [synthetic_nav("2025-01-02", "2")]
        )
        engine.submit(
            "synthetic-example",
            "sell-1",
            "000001",
            "SELL",
            Decimal("25"),
            timestamp("2025-01-06"),
            reason="synthetic partial redemption",
        )
        advance_if_due(
            "synthetic-example", timestamp("2025-01-07"), [synthetic_nav("2025-01-06", "2.2")]
        )
        advance_if_due("synthetic-example", timestamp("2025-01-09"))
        snapshot = engine.snapshot(
            "synthetic-example",
            timestamp("2025-01-10"),
            [synthetic_nav("2025-01-09", "2.2")],
            expected_nav_days={"000001": date(2025, 1, 9)},
        )
        current = repository.get("synthetic-example")
        return {
            "data_mode": "synthetic",
            "disclaimer": "人工算例，所有结果均为模拟结果。零费率仅为示例假设。",
            "snapshot": snapshot.model_dump(mode="json"),
            "replay_matches": repository.replay("synthetic-example") == current,
            "event_count": len(repository.history("synthetic-example")),
        }


def main() -> None:
    """输出 synthetic 演示结果，可选持久化至指定数据库。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, help="可选的 synthetic 演示数据库路径")
    args = parser.parse_args()
    if args.database is not None:
        result = run(args.database)
    else:
        with TemporaryDirectory(prefix="fundpilot-synthetic-") as temporary:
            result = run(Path(temporary) / "simulation.sqlite3")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
