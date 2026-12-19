from datetime import date, datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from fundpilot.providers.fund_rules import AKShareFundRuleProvider, build_rule_bundle
from fundpilot.providers.market import ProviderError
from fundpilot.simulation.engine import SimulationEngine
from fundpilot.simulation.repository import SimulationRepository
from fundpilot.storage.sqlite import SQLiteStore

AT = datetime(2026, 12, 19, 21, tzinfo=ZoneInfo("Asia/Shanghai"))
PURCHASE = [
    {"适用金额": "小于100万元", "原费率|天天基金优惠费率": "1.20% | 0.12%"},
    {"适用金额": "大于等于100万元，小于500万元", "原费率|天天基金优惠费率": "0.80% | 0.08%"},
    {"适用金额": "大于等于500万元，小于1000万元", "原费率|天天基金优惠费率": "0.20% | 0.02%"},
    {"适用金额": "大于等于1000万元", "原费率|天天基金优惠费率": "每笔1000元"},
]
REDEMPTION = [
    {"适用期限": "小于等于6天", "赎回费率": "1.50%"},
    {"适用期限": "大于等于7天，小于等于364天", "赎回费率": "0.50%"},
    {"适用期限": "大于等于365天，小于等于729天", "赎回费率": "0.25%"},
    {"适用期限": "大于等于730天", "赎回费率": "0.00%"},
]
STATUS = {"申购状态": "开放申购", "赎回状态": "开放赎回", "购买起点": 10, "日累计限定金额": 100000}
DAYS = [date(2026, 12, 18), date(2026, 12, 19)]


def test_builds_actual_rules_without_channel_discount():
    bundle = build_rule_bundle(
        "110020",
        purchase_rows=PURCHASE,
        redemption_rows=REDEMPTION,
        status_row=STATUS,
        calendar_days=DAYS,
        fetched_at=AT,
        confirmation_days=1,
        settlement_days=3,
        cutoff=time(15),
    )
    assert bundle.rules.data_mode == "actual"
    assert bundle.calendar.data_mode == "actual"
    assert bundle.rules.minimum_purchase == Decimal("10")
    assert bundle.rules.daily_purchase_limit == Decimal("100000")
    assert bundle.rules.purchase_tiers[0].fee.rate == Decimal(".012")
    assert bundle.rules.purchase_tiers[-1].fee.fixed == Decimal("1000")
    assert bundle.rules.redemption_tiers[0].days == 7
    assert bundle.rules.redemption_tiers[2].days == 730
    assert bundle.rules.redemption_tiers[-1].days is None
    assert any("original rate" in item for item in bundle.assumptions)


def test_status_maps_suspensions_and_calendar_rejects_future():
    status = dict(STATUS, **{"申购状态": "暂停申购", "赎回状态": "暂停赎回"})
    bundle = build_rule_bundle(
        "110020",
        purchase_rows=PURCHASE,
        redemption_rows=REDEMPTION,
        status_row=status,
        calendar_days=DAYS,
        fetched_at=AT,
        confirmation_days=1,
        settlement_days=3,
    )
    assert bundle.rules.purchase_suspended and bundle.rules.redemption_suspended
    future_bundle = build_rule_bundle(
        "110020",
        purchase_rows=PURCHASE,
        redemption_rows=REDEMPTION,
        status_row=STATUS,
        calendar_days=[date(2026, 12, 20)],
        fetched_at=AT,
        confirmation_days=1,
        settlement_days=3,
    )
    assert future_bundle.calendar.next_open(date(2026, 12, 20)) == date(2026, 12, 20)


def test_missing_fee_or_status_is_rejected():
    with pytest.raises(ValueError):
        build_rule_bundle(
            "110020",
            purchase_rows=[],
            redemption_rows=REDEMPTION,
            status_row=STATUS,
            calendar_days=DAYS,
            fetched_at=AT,
            confirmation_days=1,
            settlement_days=3,
        )
    with pytest.raises(ValueError):
        build_rule_bundle(
            "110020",
            purchase_rows=PURCHASE,
            redemption_rows=REDEMPTION,
            status_row={"购买起点": 10},
            calendar_days=DAYS,
            fetched_at=AT,
            confirmation_days=1,
            settlement_days=3,
        )


def test_worker_timeout_is_controlled():
    import subprocess
    from unittest.mock import patch

    with patch(
        "fundpilot.providers.fund_rules.subprocess.run",
        side_effect=subprocess.TimeoutExpired("x", 1),
    ):
        with pytest.raises(ProviderError, match="timed out"):
            AKShareFundRuleProvider(timeout=1).fetch(
                "110020", confirmation_days=1, settlement_days=3
            )


def test_bundle_is_accepted_by_actual_simulation_engine(tmp_path):
    bundle = build_rule_bundle(
        "110020",
        purchase_rows=PURCHASE,
        redemption_rows=REDEMPTION,
        status_row=STATUS,
        calendar_days=DAYS,
        fetched_at=AT,
        confirmation_days=1,
        settlement_days=3,
    )
    with SQLiteStore(tmp_path / "actual.sqlite3") as store:
        engine = SimulationEngine(SimulationRepository(store), [bundle.calendar], [bundle.rules])
        account = engine.create_account("actual", Decimal("1000"), AT, data_mode="actual")
        assert account.data_mode == "actual"
