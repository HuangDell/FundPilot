"""synthetic 手工算例覆盖交易时间、金额和份额守恒。"""

from datetime import date, datetime
from decimal import Decimal as D

import pytest
from pydantic import ValidationError

from conftest import buy, confirmed_buy, nav, sell, stamp, synthetic_calendar, synthetic_rules
from fundpilot.simulation import (
    FundCalendar,
    SimulationEngine,
    SimulationError,
    SimulationRepository,
    Status,
)
from fundpilot.simulation.fees import purchase, redemption
from fundpilot.simulation.models import Fee, PurchaseTier, RedemptionTier
from fundpilot.storage import SQLiteStore


@pytest.mark.parametrize(
    ("day", "clock", "expected"),
    [
        ("2025-01-03", "15:01", "2025-01-06"),  # 周五截止后
        ("2025-01-03", "15:00", "2025-01-06"),  # 边界保守顺延
        ("2025-01-03", "14:59", "2025-01-03"),
        ("2025-01-04", "10:00", "2025-01-06"),
        ("2025-01-27", "15:01", "2025-02-05"),  # synthetic 春节休市
        ("2025-01-28", "10:00", "2025-02-05"),
    ],
)
def test_cutoff_and_holiday(engine: SimulationEngine, day: str, clock: str, expected: str) -> None:
    order = engine.submit("test", "1", "000001", "BUY", D("100"), stamp(day, clock), reason="test")
    assert order.trade_day == date.fromisoformat(expected)
    account = engine.repository.get("test")
    assert account.available_cash == D("900")
    assert account.frozen_cash == D("100")


def test_delayed_nav_unknown_price_and_estimate_rejected(engine: SimulationEngine) -> None:
    buy(engine, "2025-01-02")
    at = stamp("2025-01-06")
    account = engine.advance("test", at, [nav("2025-01-03"), nav("2025-01-02", estimated=True)])
    assert account.orders["buy"].status == Status.PENDING_NAV
    assert account.frozen_cash == D("100") and not account.lots
    delayed = nav(
        "2025-01-02",
        "2",
        published_at=stamp("2025-01-07", "20:00"),
        fetched_at=stamp("2025-01-07", "21:00"),
        available_at=stamp("2025-01-07", "21:00"),
    )
    account = engine.advance("test", stamp("2025-01-07", "20:30"), [delayed])
    assert not account.lots
    account = engine.advance("test", stamp("2025-01-07", "21:01"), [delayed])
    assert account.orders["buy"].status == Status.COMPLETED
    assert account.lots["buy/buy"].shares == D("50")
    assert account.lots["buy/buy"].holding_since == date(2025, 1, 7)
    assert account.frozen_cash == 0


def test_purchase_confirmation_and_order_history(engine: SimulationEngine) -> None:
    order = buy(engine, "2025-01-02")
    assert [t.status for t in order.history] == [
        Status.CREATED,
        Status.SUBMITTED,
        Status.PENDING_NAV,
    ]
    account = engine.advance("test", stamp("2025-01-02", "21:00"), [nav("2025-01-02", "2")])
    assert account.orders["buy"].status == Status.PENDING_CONFIRMATION
    assert account.frozen_cash == D("100") and not account.lots
    account = engine.advance("test", stamp("2025-01-03"))
    assert account.available_cash == D("900") and account.frozen_cash == 0
    assert account.lots["buy/buy"].shares == D("50")
    assert account.lots["buy/buy"].cost == D("100")
    assert [t.status for t in account.orders["buy"].history][-2:] == [
        Status.PENDING_CONFIRMATION,
        Status.COMPLETED,
    ]


def test_mixed_holding_period_redemption_and_unsettled_cash(store: SQLiteStore) -> None:
    rules = synthetic_rules(
        redemption_tiers=(
            RedemptionTier(days=7, fee=Fee(rate=D(".015"))),
            RedemptionTier(days=30, fee=Fee(rate=D(".005"))),
            RedemptionTier(),
        )
    )
    engine = SimulationEngine(SimulationRepository(store), [synthetic_calendar()], [rules])
    engine.create_account("test", D("1000"), stamp("2025-01-02", "08:00"))
    confirmed_buy(engine, amount="600", order="old")  # 600份，1月3日起算
    confirmed_buy(engine, "2025-01-13", amount="400", order="new")  # 400份，1月14日起算
    order = sell(engine, "2025-01-15", "800")
    assert [(a.shares, a.holding_days) for a in order.allocations] == [
        (D("600"), 12),
        (D("200"), 1),
    ]
    assert sum(lot.frozen_shares for lot in engine.repository.get("test").lots.values()) == D("800")
    account = engine.advance("test", stamp("2025-01-16"), [nav("2025-01-15", "2")])
    # 600*2*.005 + 200*2*.015 = 12，到账1588，剩200份成本200。
    assert account.fees == D("12")
    assert account.unsettled_cash == D("1588") and account.available_cash == 0
    assert account.orders["sell"].status == Status.PENDING_SETTLEMENT
    assert sum(lot.shares for lot in account.lots.values()) == D("200")
    assert sum(lot.cost for lot in account.lots.values()) == D("200")
    assert buy(engine, "2025-01-16", "1", order="too-early").status == Status.REJECTED
    snap = engine.snapshot(
        "test",
        stamp("2025-01-16", "21:00"),
        [nav("2025-01-15", "2")],
        expected_nav_days={"000001": date(2025, 1, 15)},
    )
    assert snap.total_assets == D("1988") and snap.profit == D("988")
    assert snap.positions[0].available_shares == D("200")
    account = engine.advance("test", stamp("2025-01-20"))
    assert account.available_cash == D("1588") and account.unsettled_cash == 0
    assert account.orders["sell"].status == Status.COMPLETED
    assert buy(engine, "2025-01-20", "100", order="after-settle").status == Status.PENDING_NAV


@pytest.mark.parametrize(
    ("amount", "rate", "discount", "fee", "shares"),
    [
        ("100", ".01", "1", ".99", "49.51"),
        ("100", ".01", ".1", ".10", "49.95"),
        ("100", "0", "1", "0", "50"),
    ],
)
def test_purchase_manual_fee(amount: str, rate: str, discount: str, fee: str, shares: str) -> None:
    rules = synthetic_rules(
        purchase_tiers=(PurchaseTier(fee=Fee(rate=D(rate))),), purchase_discount=D(discount)
    )
    assert purchase(D(amount), D("2"), rules) == (D(fee), D(shares))


def test_fixed_fees_amount_tiers_and_class_c() -> None:
    rules = synthetic_rules(
        purchase_tiers=(
            PurchaseTier(upper=D("1000"), fee=Fee(rate=D(".01"))),
            PurchaseTier(fee=Fee(fixed=D("5"))),
        ),
        purchase_discount=D(".1"),
    )
    assert purchase(D("1000"), D("2"), rules) == (D("5"), D("497.50"))
    c_rules = synthetic_rules(fund_code="000002", share_class="C")
    assert purchase(D("1000"), D("2"), c_rules) == (D("0"), D("500"))
    fixed_redemption = synthetic_rules(redemption_tiers=(RedemptionTier(fee=Fee(fixed=D("2"))),))
    assert redemption(D("10"), D("2"), 7, fixed_redemption) == (D("20"), D("2"))


@pytest.mark.parametrize(
    ("days", "fee"), [(0, "1.50"), (6, "1.50"), (7, ".50"), (29, ".50"), (30, "0")]
)
def test_holding_period_fee_boundaries(days: int, fee: str) -> None:
    rules = synthetic_rules(
        redemption_tiers=(
            RedemptionTier(days=7, fee=Fee(rate=D(".015"))),
            RedemptionTier(days=30, fee=Fee(rate=D(".005"))),
            RedemptionTier(),
        )
    )
    assert redemption(D("50"), D("2"), days, rules) == (D("100"), D(fee))


def test_insufficient_cash_shares_and_multiple_reservations(engine: SimulationEngine) -> None:
    assert buy(engine, "2025-01-02", "1001").status == Status.REJECTED
    assert sell(engine, "2025-01-02").status == Status.REJECTED
    assert engine.repository.get("test").available_cash == D("1000")
    confirmed_buy(engine, order="good")
    assert sell(engine, shares="60", order="s1").status == Status.PENDING_NAV
    assert sell(engine, shares="41", order="s2").status == Status.REJECTED
    assert sell(engine, shares="40", order="s3").status == Status.PENDING_NAV
    account = engine.advance("test", stamp("2025-01-07"), [nav("2025-01-06")])
    assert account.lots["buy/good"].shares == account.lots["buy/good"].cost == 0
    assert account.unsettled_cash == D("100")


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_suspensions(store: SQLiteStore, side: str) -> None:
    rules = synthetic_rules(
        **{"purchase_suspended" if side == "BUY" else "redemption_suspended": True}
    )
    engine = SimulationEngine(SimulationRepository(store), [synthetic_calendar()], [rules])
    engine.create_account("test", D("1000"), stamp("2025-01-02", "08:00"))
    if side == "BUY":
        order = buy(engine, "2025-01-02")
    else:
        confirmed_buy(engine)
        order = sell(engine)
    assert order.status == Status.REJECTED
    assert "suspended" in order.history[-1].reason


def test_product_limits_and_cancelled_quota(store: SQLiteStore) -> None:
    rules = synthetic_rules(
        minimum_purchase=D("10"),
        daily_purchase_limit=D("150"),
        minimum_redemption=D("5"),
        minimum_remaining=D("10"),
    )
    engine = SimulationEngine(SimulationRepository(store), [synthetic_calendar()], [rules])
    engine.create_account("test", D("1000"), stamp("2025-01-02", "08:00"))
    assert buy(engine, "2025-01-02", "9", order="small").status == Status.REJECTED
    assert buy(engine, "2025-01-02", "100", order="one").status == Status.PENDING_NAV
    assert buy(engine, "2025-01-02", "51", order="two").status == Status.REJECTED
    engine.cancel("test", "one", stamp("2025-01-02", "10:01"))
    order = engine.submit(
        "test", "three", "000001", "BUY", D("100"), stamp("2025-01-02", "10:02"), reason="test"
    )
    engine.advance("test", order.confirmation_at, [nav("2025-01-02")])
    assert sell(engine, shares="4", order="tiny").status == Status.REJECTED
    assert sell(engine, shares="95", order="residual").status == Status.REJECTED
    assert sell(engine, shares="100", order="all").status == Status.PENDING_NAV


def test_cancellation_and_failure_release_once(engine: SimulationEngine) -> None:
    buy(engine, "2025-01-03")
    engine.cancel("test", "buy", stamp("2025-01-03", "11:00"))
    engine.cancel("test", "buy", stamp("2025-01-03", "11:00"))
    assert engine.repository.get("test").available_cash == D("1000")
    buy(engine, "2025-01-06", order="failed")
    engine.fail("test", "failed", stamp("2025-01-07"), reason="synthetic registration failure")
    engine.fail("test", "failed", stamp("2025-01-07"), reason="synthetic registration failure")
    assert engine.repository.get("test").frozen_cash == 0
    confirmed_buy(engine, "2025-01-08", order="confirmed")
    sell(engine, "2025-01-10")
    engine.cancel("test", "sell", stamp("2025-01-10", "11:00"))
    assert engine.repository.get("test").lots["buy/confirmed"].frozen_shares == 0


def test_closed_cancellation_window_and_terminal_order(engine: SimulationEngine) -> None:
    buy(engine, "2025-01-02")
    with pytest.raises(SimulationError, match="window"):
        engine.cancel("test", "buy", stamp("2025-01-02", "15:00"))
    engine.advance("test", stamp("2025-01-03"), [nav("2025-01-02")])
    with pytest.raises(SimulationError, match="unmatched"):
        engine.cancel("test", "buy", stamp("2025-01-03", "11:00"))
    assert not engine.repository.store.connection.in_transaction


def test_orders_and_accounts_idempotency(engine: SimulationEngine) -> None:
    first = buy(engine, "2025-01-02")
    assert buy(engine, "2025-01-02") == first
    assert engine.repository.get("test").frozen_cash == D("100")
    with pytest.raises(SimulationError, match="idempotency"):
        buy(engine, "2025-01-02", "101")
    engine.advance("test", stamp("2025-01-03"), [nav("2025-01-02")])
    assert buy(engine, "2025-01-02").status == Status.COMPLETED
    before = engine.repository.get("test")
    engine.advance("test", stamp("2025-01-03"), [nav("2025-01-02")])
    assert engine.repository.get("test") == before
    engine.create_account("test", D("1000"), stamp("2025-01-02", "08:00"))
    assert engine.repository.get("test") == before
    with pytest.raises(SimulationError, match="idempotency"):
        engine.create_account("test", D("1001"), stamp("2025-01-02", "08:00"))


def test_historical_fee_versions_and_rule_pinning(store: SQLiteStore) -> None:
    old = synthetic_rules(
        effective_until=date(2025, 1, 5), purchase_tiers=(PurchaseTier(fee=Fee(rate=D(".01"))),)
    )
    new = synthetic_rules(version="synthetic-2", effective_from=date(2025, 1, 6))
    engine = SimulationEngine(SimulationRepository(store), [synthetic_calendar()], [old, new])
    engine.create_account("test", D("1000"), stamp("2025-01-02", "08:00"))
    confirmed_buy(engine, value="2", order="old")
    order = engine.submit(
        "test", "new", "000001", "BUY", D("100"), stamp("2025-01-03", "15:01"), reason="test"
    )
    assert order.trade_day == date(2025, 1, 6) and order.rules.version == "synthetic-2"
    account = engine.advance("test", stamp("2025-01-07"), [nav("2025-01-06", "2")])
    assert account.orders["old"].fee == D(".99")
    assert account.orders["new"].fee == 0
    assert account.lots["buy/new"].shares == D("50")


@pytest.mark.parametrize("mode", ["cash", "reinvest"])
def test_dividends_conserve_assets_and_are_idempotent(engine: SimulationEngine, mode: str) -> None:
    confirmed_buy(engine)
    arguments = dict(
        account_id="test",
        event_id="div",
        fund_code="000001",
        amount_per_share=D(".1"),
        at=stamp("2025-01-06", "08:00"),
        payable_at=stamp("2025-01-07"),
        mode=mode,
        reinvest_day=date(2025, 1, 6),
        source="synthetic",
    )
    dividend = engine.record_dividend(**arguments)
    assert dividend.eligible_shares == D("100") and dividend.amount == D("10")
    ex_nav = nav("2025-01-06", ".9")
    snapshot = engine.snapshot(
        "test",
        stamp("2025-01-06", "21:00"),
        [ex_nav],
        expected_nav_days={"000001": date(2025, 1, 6)},
    )
    assert snapshot.total_assets == D("1000") and snapshot.dividend_receivable == D("10")
    account = engine.advance("test", stamp("2025-01-07"), [ex_nav])
    if mode == "cash":
        assert account.available_cash == D("910")
    else:
        assert account.available_cash == D("900")
        assert account.lots["dividend/div"].shares == D("11.11")
        assert account.lots["dividend/div"].cost == D("10")
        assert account.fees == 0
    assert account.dividends["div"].paid
    engine.record_dividend(**arguments)
    engine.advance("test", stamp("2025-01-07"), [ex_nav])
    assert engine.repository.get("test") == account
    with pytest.raises(SimulationError, match="idempotency"):
        engine.record_dividend(**{**arguments, "amount_per_share": D(".2")})


def test_dividend_reinvestment_waits_for_actual_nav(engine: SimulationEngine) -> None:
    confirmed_buy(engine)
    engine.record_dividend(
        "test",
        "div",
        "000001",
        D(".1"),
        stamp("2025-01-06", "08:00"),
        stamp("2025-01-07"),
        mode="reinvest",
        reinvest_day=date(2025, 1, 6),
        source="synthetic",
    )
    account = engine.advance("test", stamp("2025-01-07"))
    assert not account.dividends["div"].paid and account.available_cash == D("900")
    account = engine.advance("test", stamp("2025-01-08"), [nav("2025-01-06")])
    assert account.dividends["div"].paid


def test_snapshot_requires_explicit_available_nav_and_is_immutable(
    engine: SimulationEngine,
) -> None:
    confirmed_buy(engine)
    at = stamp("2025-01-06", "14:40")
    with pytest.raises(SimulationError, match="unavailable"):
        engine.snapshot(
            "test", at, [nav("2025-01-06")], expected_nav_days={"000001": date(2025, 1, 6)}
        )
    with pytest.raises(SimulationError, match="explicit"):
        engine.snapshot("test", at, [nav("2025-01-03")], expected_nav_days={})
    first = engine.snapshot(
        "test", at, [nav("2025-01-03", "2")], expected_nav_days={"000001": date(2025, 1, 3)}
    )
    assert first.total_assets == D("1100") and first.profit == D("100")
    assert (
        engine.snapshot(
            "test", at, [nav("2025-01-03", "2")], expected_nav_days={"000001": date(2025, 1, 3)}
        )
        == first
    )
    with pytest.raises(SimulationError, match="already exists"):
        engine.snapshot(
            "test", at, [nav("2025-01-03", "3")], expected_nav_days={"000001": date(2025, 1, 3)}
        )


def test_missing_calendar_rules_and_no_time_travel(engine: SimulationEngine) -> None:
    with pytest.raises(ValueError, match="coverage"):
        buy(engine, "2025-05-01")
    assert engine.repository.get("test").available_cash == D("1000")
    buy(engine, "2025-01-03", order="later")
    with pytest.raises(SimulationError, match="past"):
        buy(engine, "2025-01-02", order="earlier")
    assert len(engine.repository.get("test").orders) == 1
    with pytest.raises(SimulationError, match="unknown fund"):
        engine.submit(
            "test", "unknown", "999999", "BUY", D("1"), stamp("2025-01-06"), reason="test"
        )
    with pytest.raises(ValueError, match="timezone"):
        engine.advance("test", datetime(2025, 1, 6))


def test_conflicting_nav_rolls_back_and_future_revision_is_not_used(
    engine: SimulationEngine,
) -> None:
    buy(engine, "2025-01-02")
    initial = engine.repository.get("test")
    with pytest.raises(SimulationError, match="conflicting"):
        engine.advance(
            "test", stamp("2025-01-03"), [nav("2025-01-02"), nav("2025-01-02", "2", source="other")]
        )
    assert engine.repository.get("test") == initial
    later = stamp("2025-01-07")
    revision = nav("2025-01-02", "3", version="2", available_at=later, fetched_at=later)
    account = engine.advance("test", stamp("2025-01-03"), [nav("2025-01-02", "2"), revision])
    assert account.lots["buy/buy"].shares == D("50")
    account = engine.advance("test", later, [revision])
    assert account.orders["buy"].nav.value == D("2")


def test_data_mode_isolation(engine: SimulationEngine) -> None:
    buy(engine, "2025-01-02")
    account = engine.advance("test", stamp("2025-01-03"), [nav("2025-01-02", data_mode="actual")])
    assert not account.lots
    engine.create_account("actual", D("1000"), stamp("2025-01-03"), data_mode="actual")
    with pytest.raises(SimulationError, match="data modes"):
        engine.submit(
            "actual", "buy", "000001", "BUY", D("100"), stamp("2025-01-03"), reason="test"
        )


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-1", "0"])
def test_invalid_amounts(engine: SimulationEngine, value: str) -> None:
    with pytest.raises(SimulationError):
        buy(engine, "2025-01-02", value)


def test_model_rejects_floats_naive_times_invalid_tiers_and_bad_nav() -> None:
    with pytest.raises(ValidationError):
        synthetic_rules(minimum_purchase=1.1)
    with pytest.raises(ValidationError):
        synthetic_rules(available_at=datetime(2025, 1, 1))
    with pytest.raises(ValidationError):
        synthetic_rules(purchase_tiers=())
    with pytest.raises(ValidationError):
        synthetic_rules(redemption_tiers=(RedemptionTier(days=7),))
    with pytest.raises(ValidationError):
        synthetic_rules(share_quantum=D(".05"))
    with pytest.raises(ValidationError):
        Fee(rate=D(".01"), fixed=D("1"))
    with pytest.raises(ValidationError):
        nav("2025-01-02", available_at=stamp("2025-01-02", "19:00"))
    with pytest.raises(ValidationError):
        nav("2025-01-02", "-1")


def test_lifo_and_partial_redemption_cost(store: SQLiteStore) -> None:
    rules = synthetic_rules(lot_order="LIFO", holding_start="trade")
    engine = SimulationEngine(SimulationRepository(store), [synthetic_calendar()], [rules])
    engine.create_account("test", D("1000"), stamp("2025-01-02", "08:00"))
    confirmed_buy(engine, value="2", order="old")
    confirmed_buy(engine, "2025-01-06", value="1", order="new")
    order = sell(engine, "2025-01-08", "120")
    assert [(a.lot_id, a.shares) for a in order.allocations] == [
        ("buy/new", D("100")),
        ("buy/old", D("20")),
    ]
    account = engine.advance("test", stamp("2025-01-09"), [nav("2025-01-08", "2")])
    assert account.lots["buy/new"].shares == account.lots["buy/new"].cost == 0
    assert account.lots["buy/old"].shares == D("30")
    assert account.lots["buy/old"].cost == D("60")
    assert account.lots["buy/old"].holding_since == date(2025, 1, 2)


def test_same_day_fifo_uses_acquisition_order(engine: SimulationEngine) -> None:
    # 标识符的字典序与真正的申购先后相反。
    buy(engine, "2025-01-02", order="z-first")
    buy(engine, "2025-01-02", order="a-second")
    engine.advance("test", stamp("2025-01-03"), [nav("2025-01-02")])
    order = sell(engine, shares="50")
    assert order.allocations[0].lot_id == "buy/z-first"


def test_failed_reason_conflict_and_precision_rejection(engine: SimulationEngine) -> None:
    assert buy(engine, "2025-01-02", "1.001", order="precision").status == Status.REJECTED
    buy(engine, "2025-01-02")
    engine.fail("test", "buy", stamp("2025-01-02", "11:00"), reason="registration rejected")
    with pytest.raises(SimulationError, match="idempotency"):
        engine.fail("test", "buy", stamp("2025-01-02", "11:00"), reason="different reason")


def test_unavailable_and_overlapping_rules_are_rejected(store: SQLiteStore) -> None:
    for rules in (
        [synthetic_rules(available_at=stamp("2025-01-03"))],
        [synthetic_rules(), synthetic_rules(version="overlap")],
    ):
        engine = SimulationEngine(SimulationRepository(store), [synthetic_calendar()], rules)
        engine.create_account("test", D("1000"), stamp("2025-01-02", "08:00"))
        with pytest.raises(SimulationError, match="exactly one"):
            buy(engine, "2025-01-02")
        assert not store.connection.in_transaction


def test_unknown_orders_empty_accounts_and_multifund(engine: SimulationEngine) -> None:
    with pytest.raises(SimulationError, match="unknown order"):
        engine.cancel("test", "missing", stamp("2025-01-02"))
    with pytest.raises(SimulationError, match="unknown simulation"):
        engine.advance("unknown", stamp("2025-01-02"))
    engine.create_account("empty", D("0"), stamp("2025-01-02"))
    assert engine.snapshot("empty", stamp("2025-01-02"), [], expected_nav_days={}).total_assets == 0
    engine = SimulationEngine(
        engine.repository,
        [synthetic_calendar()],
        [synthetic_rules(), synthetic_rules(fund_code="000002", share_class="C")],
    )
    buy(engine, "2025-01-02")
    engine.submit("test", "c", "000002", "BUY", D("200"), stamp("2025-01-02"), reason="synthetic")
    engine.advance(
        "test", stamp("2025-01-03"), [nav("2025-01-02", "2"), nav("2025-01-02", "4", code="000002")]
    )
    snapshot = engine.snapshot(
        "test",
        stamp("2025-01-03", "21:00"),
        [nav("2025-01-03", "3"), nav("2025-01-03", "5", code="000002")],
        expected_nav_days={"000001": date(2025, 1, 3), "000002": date(2025, 1, 3)},
    )
    assert snapshot.total_assets == D("1100")
    assert [p.cost for p in snapshot.positions] == [D("100"), D("200")]


def test_dividend_cannot_register_past_or_unconfirmed_entitlements(
    engine: SimulationEngine,
) -> None:
    buy(engine, "2025-01-02")
    with pytest.raises(SimulationError, match="confirm due"):
        engine.record_dividend(
            "test",
            "div",
            "000001",
            D(".1"),
            stamp("2025-01-06"),
            stamp("2025-01-07"),
            mode="cash",
            reinvest_day=date(2025, 1, 6),
            source="synthetic",
        )
    assert not engine.repository.get("test").dividends


@pytest.mark.parametrize(("amount", "nav_value"), [("0", "1"), ("1", "0"), ("NaN", "1")])
def test_fee_inputs_are_validated(amount: str, nav_value: str) -> None:
    with pytest.raises(ValueError):
        purchase(D(amount), D(nav_value), synthetic_rules())
    with pytest.raises(ValueError):
        redemption(D(amount), D(nav_value), 1, synthetic_rules())


def test_fee_consuming_amount_and_zero_share_rejected() -> None:
    rules = synthetic_rules(purchase_tiers=(PurchaseTier(fee=Fee(fixed=D("2"))),))
    with pytest.raises(ValueError, match="entire"):
        purchase(D("1"), D("1"), rules)
    with pytest.raises(ValueError, match="zero shares"):
        purchase(D("1"), D("1000"), synthetic_rules())
    rules = synthetic_rules(redemption_tiers=(RedemptionTier(fee=Fee(fixed=D("2"))),))
    with pytest.raises(ValueError, match="exceeds"):
        redemption(D("1"), D("1"), 1, rules)


def test_advance_never_returns_future_account_state_for_past_time(engine: SimulationEngine) -> None:
    confirmed_buy(engine)
    with pytest.raises(SimulationError, match="past"):
        engine.advance("test", stamp("2025-01-02", "14:40"))
    assert engine.repository.get("test").orders["buy"].status == Status.COMPLETED


@pytest.mark.parametrize("revision", [-1, 100])
def test_replay_requires_existing_revision(engine: SimulationEngine, revision: int) -> None:
    with pytest.raises(SimulationError, match="no history"):
        engine.repository.replay("test", through_revision=revision)


def test_invalid_calendar_and_rule_inputs() -> None:
    calendar = synthetic_calendar().model_dump()
    with pytest.raises(ValidationError):
        FundCalendar.model_validate({**calendar, "open_days": (date(2025, 1, 2), date(2025, 1, 2))})
    with pytest.raises(ValueError, match="subsequent"):
        empty_tail = FundCalendar.model_validate({**calendar, "open_days": (date(2025, 1, 2),)})
        empty_tail.next_open(date(2025, 4, 30))
