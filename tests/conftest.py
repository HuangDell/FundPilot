"""交易引擎全部使用显式 synthetic 数据，不访问网络。"""

from collections.abc import Iterator
from datetime import date, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from fundpilot.simulation import (
    NAV,
    FundCalendar,
    ProductRules,
    SimulationEngine,
    SimulationRepository,
)
from fundpilot.simulation.models import Order
from fundpilot.storage import SQLiteStore

TZ = ZoneInfo("Asia/Shanghai")


def stamp(day: str, clock: str = "10:00") -> datetime:
    return datetime.fromisoformat(f"{day}T{clock}:00").replace(tzinfo=TZ)


def synthetic_calendar() -> FundCalendar:
    start = date(2025, 1, 1)
    holidays = {
        date(2025, 1, 1),
        date(2025, 1, 28),
        date(2025, 1, 29),
        date(2025, 1, 30),
        date(2025, 1, 31),
        date(2025, 2, 3),
        date(2025, 2, 4),
    }
    days = tuple(
        start + timedelta(days=i)
        for i in range(120)
        if (start + timedelta(days=i)).weekday() < 5 and start + timedelta(days=i) not in holidays
    )
    return FundCalendar(
        calendar_id="synthetic-cn",
        source="synthetic",
        version="1",
        available_at=stamp("2024-12-01"),
        covered_from=start,
        covered_until=date(2025, 4, 30),
        open_days=days,
    )


def synthetic_rules(**overrides: object) -> ProductRules:
    values: dict[str, object] = dict(
        fund_code="000001",
        share_class="A",
        version="synthetic-1",
        source="synthetic",
        available_at=stamp("2024-12-01"),
        effective_from=date(2025, 1, 1),
        calendar_id="synthetic-cn",
        confirmation_days=1,
        settlement_days=3,
    )
    values.update(overrides)
    return ProductRules.model_validate(values)


@pytest.fixture
def store(tmp_path: Path) -> Iterator[SQLiteStore]:
    with SQLiteStore(tmp_path / "simulation.sqlite3") as database:
        yield database


@pytest.fixture
def engine(store: SQLiteStore) -> SimulationEngine:
    result = SimulationEngine(
        SimulationRepository(store), [synthetic_calendar()], [synthetic_rules()]
    )
    result.create_account("test", D("1000"), stamp("2025-01-02", "08:00"))
    return result


def nav(day: str, value: str = "1", *, code: str = "000001", **extra: object) -> NAV:
    at = stamp(day, "20:00")
    values: dict[str, object] = dict(
        fund_code=code,
        day=date.fromisoformat(day),
        value=D(value),
        published_at=at,
        fetched_at=at,
        available_at=at,
        source="synthetic",
        version="1",
    )
    values.update(extra)
    return NAV.model_validate(values)


def buy(engine: SimulationEngine, day: str, amount: str = "100", *, order: str = "buy") -> Order:
    return engine.submit("test", order, "000001", "BUY", D(amount), stamp(day), reason="synthetic")


def confirmed_buy(
    engine: SimulationEngine,
    day: str = "2025-01-02",
    value: str = "1",
    amount: str = "100",
    order: str = "buy",
) -> None:
    placed = buy(engine, day, amount, order=order)
    engine.advance("test", placed.confirmation_at, [nav(day, value)])


def sell(
    engine: SimulationEngine, day: str = "2025-01-06", shares: str = "50", order: str = "sell"
) -> Order:
    return engine.submit("test", order, "000001", "SELL", D(shares), stamp(day), reason="synthetic")
