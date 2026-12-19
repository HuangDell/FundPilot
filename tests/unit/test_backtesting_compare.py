from datetime import date, datetime
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest

from fundpilot.backtesting.data import observations_to_points
from fundpilot.backtesting.engine import BacktestEngine, BacktestError, compare
from fundpilot.backtesting.models import BacktestConfig, BacktestPoint
from fundpilot.ingestion.models import Observation
from fundpilot.strategies.baseline import CashStrategy

TZ = ZoneInfo("Asia/Shanghai")


def make_points():
    points = []
    for day, value in [(date(2025, 1, 1), "1"), (date(2025, 1, 2), "2")]:
        at = datetime.combine(day, datetime.min.time(), TZ).replace(hour=20)
        points.append(
            BacktestPoint(
                day=day,
                at=at,
                prices={"x": {"symbol": "x", "day": day, "value": value, "available_at": at}},
            )
        )
    return points


def test_compare_requires_same_experiment_shape():
    engine = BacktestEngine()
    config = BacktestConfig(initial_cash=D("100"), fee_rate=D("0"))
    one = engine.run(CashStrategy(), make_points(), config)
    two = engine.run(CashStrategy(), make_points(), config)
    assert compare([one, two])[0]["final_assets"] == 100
    with pytest.raises(BacktestError):
        compare([one, engine.run(CashStrategy(), make_points()[:1], config)])


def test_observations_keep_availability_and_merge_symbols():
    at = datetime(2025, 1, 2, 20, tzinfo=TZ)
    rows = [
        Observation(
            dataset="fund_nav",
            symbol="000001",
            day=date(2025, 1, 1),
            values={"nav": "1.2"},
            source="mock",
            fetched_at=at,
            available_at=at,
        ),
        Observation(
            dataset="fund_nav",
            symbol="000002",
            day=date(2025, 1, 1),
            values={"nav": "2.2"},
            source="mock",
            fetched_at=at,
            available_at=at,
        ),
    ]
    points = observations_to_points(rows)
    assert set(points[0].prices) == {"000001", "000002"}
    assert points[0].prices["000001"].available_at == at
