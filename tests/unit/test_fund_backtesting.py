"""全部使用 synthetic 数据验证回放与交易引擎的一致性。"""

from datetime import date, datetime, timedelta
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest

from fundpilot.backtesting.engine import BacktestError
from fundpilot.backtesting.fund import (
    FundBacktestConfig,
    FundBacktestEngine,
    FundBacktestStep,
    load_fund_navs,
)
from fundpilot.ingestion.models import Observation, Request
from fundpilot.simulation.calendar import FundCalendar
from fundpilot.simulation.models import NAV, Fee, ProductRules, PurchaseTier, RedemptionTier, Status
from fundpilot.simulation.repository import SimulationError
from fundpilot.storage.market import MarketRepository
from fundpilot.storage.sqlite import SQLiteStore
from fundpilot.strategies.baseline import BuyAndHoldStrategy, CashStrategy, FixedDcaStrategy
from fundpilot.strategies.models import Signal

TZ = ZoneInfo("Asia/Shanghai")


def at(day, hour=14):
    return datetime(2025, 1, day, hour, tzinfo=TZ)


def nav(day, value, available=None):
    available = available or at(day, 20)
    return NAV(
        fund_code="000001",
        day=date(2025, 1, day),
        value=value,
        published_at=None,
        fetched_at=available,
        available_at=available,
        source="synthetic",
        version="1",
    )


def step(day, valuation, decide=True):
    return FundBacktestStep(
        at=at(day), valuation_days={"000001": date(2025, 1, valuation)}, decide=decide
    )


def engine(**overrides):
    calendar = FundCalendar(
        calendar_id="CN",
        source="synthetic",
        version="1",
        available_at=at(1),
        covered_from=date(2025, 1, 1),
        covered_until=date(2025, 1, 31),
        open_days=tuple(
            date(2025, 1, 1) + timedelta(days=i)
            for i in range(31)
            if (date(2025, 1, 1) + timedelta(days=i)).weekday() < 5
        ),
    )
    rules = ProductRules(
        fund_code="000001",
        share_class="A",
        version="1",
        source="synthetic",
        available_at=at(1),
        effective_from=date(2025, 1, 1),
        calendar_id="CN",
        **overrides,
    )
    return FundBacktestEngine([calendar], [rules])


def run(strategy=None, steps=None, navs=None, **rules):
    return engine(**rules).run(
        strategy or BuyAndHoldStrategy("000001"),
        steps or [step(6, 3), step(7, 6), step(8, 7)],
        navs or [nav(3, "1"), nav(6, "2"), nav(7, "3")],
        FundBacktestConfig(initial_cash=D("100")),
    )


def test_unknown_price_purchase_and_delayed_confirmation():
    result = run()
    assert result.snapshots[0].available_cash == 0
    assert result.snapshots[0].frozen_cash == 100
    assert not result.snapshots[0].positions
    order = result.account.orders["0/0"]
    assert order.nav.value == 2  # 决策价是 1，实际成交使用晚间公布的 2。
    assert order.confirmed_shares == 50
    assert result.snapshots[1].positions[0].shares == 50
    assert result.snapshots[-1].total_assets == 150
    assert order.history[-1].at == at(7)
    assert run() == result


def test_purchase_fee_uses_simulation_external_method():
    result = run(purchase_tiers=(PurchaseTier(fee=Fee(rate=D(".01"))),))
    order = result.account.orders["0/0"]
    assert order.fee == D(".99")
    assert order.confirmed_shares == D("49.51")
    assert result.account.fees == D(".99")


class RoundTrip:
    strategy_id = "round-trip"
    version = "1"

    def generate(self, context):
        quantity = {6: {"amount": D("100")}, 8: {"shares": D("50")}}
        if context.day.day not in quantity:
            return []
        return [
            Signal(
                strategy_id=self.strategy_id,
                strategy_version=self.version,
                action="BUY" if context.day.day == 6 else "SELL",
                symbol="000001",
                reason="synthetic round trip",
                **quantity[context.day.day],
            )
        ]


def test_redemption_fee_and_unsettled_cash_not_reinvested():
    result = run(
        RoundTrip(),
        [step(6, 3), step(7, 6), step(8, 7), step(9, 8), step(13, 8)],
        [nav(3, "1"), nav(6, "2"), nav(7, "3"), nav(8, "4")],
        redemption_tiers=(RedemptionTier(days=7, fee=Fee(rate=D(".015"))), RedemptionTier()),
    )
    assert result.snapshots[2].positions[0].frozen_shares == 50
    assert result.snapshots[3].available_cash == 0
    assert result.snapshots[3].unsettled_cash == 197
    assert result.snapshots[-1].available_cash == 197
    assert result.snapshots[-1].unsettled_cash == 0
    assert result.account.orders["2/0"].fee == 3
    assert result.account.orders["2/0"].status == Status.COMPLETED


def test_missing_execution_nav_stays_pending_at_end():
    result = run(steps=[step(6, 3), step(7, 3)], navs=[nav(3, "1")])
    assert result.account.orders["0/0"].status == Status.PENDING_NAV
    assert result.snapshots[-1].frozen_cash == 100


def test_suspension_is_auditable_rejection():
    result = run(purchase_suspended=True)
    assert all(order.status == Status.REJECTED for order in result.account.orders.values())
    assert result.snapshots[-1].available_cash == 100
    assert result.account.orders["0/0"].history[-1].reason == "purchase suspended"


def test_dca_uses_only_available_cash():
    result = run(FixedDcaStrategy("000001", D("60")))
    assert [order.quantity for order in result.account.orders.values()] == [60, 40]
    assert result.account.available_cash == 0


def test_future_rule_and_missing_valuation_are_rejected():
    adapter = engine()
    adapter.rules[0].available_at = at(9)
    with pytest.raises(SimulationError, match="available effective"):
        adapter.run(
            BuyAndHoldStrategy("000001"),
            [step(6, 3)],
            [nav(3, "1")],
            FundBacktestConfig(initial_cash=D("100")),
        )
    with pytest.raises(BacktestError, match="unavailable"):
        run(steps=[step(6, 6)], navs=[nav(6, "2")])
    with pytest.raises(BacktestError, match="missing valuation"):
        run(steps=[step(6, 3), FundBacktestStep(at=at(7), valuation_days={})])


@pytest.mark.parametrize("steps", [[], [step(7, 6), step(6, 3)], [step(6, 3), step(6, 3)]])
def test_invalid_timeline(steps):
    with pytest.raises(BacktestError, match="ordered"):
        engine().run(CashStrategy(), steps, [], FundBacktestConfig(initial_cash=D("100")))


def test_calendar_rolls_weekend_and_after_cutoff_forward():
    result = run(steps=[step(9, 8).model_copy(update={"at": at(9, 16)})], navs=[nav(8, "1")])
    assert result.account.orders["0/0"].trade_day == date(2025, 1, 10)
    result = run(steps=[step(10, 9).model_copy(update={"at": at(11)})], navs=[nav(9, "1")])
    assert result.account.orders["0/0"].trade_day == date(2025, 1, 13)


def test_conflicting_sources_and_mixed_data_are_rejected():
    one = nav(3, "1")
    with pytest.raises(SimulationError, match="conflicting"):
        run(
            steps=[step(6, 3)],
            navs=[one, one.model_copy(update={"source": "other", "value": D(2)})],
        )
    with pytest.raises(BacktestError, match="mode mismatch"):
        run(navs=[one.model_copy(update={"data_mode": "actual"})])


def test_history_loader_preserves_unknown_publication_and_revisions(tmp_path):
    with SQLiteStore(tmp_path / "market.sqlite3") as store:
        repository = MarketRepository(store, allow_synthetic=True)
        request = Request(
            dataset="fund_nav", symbol="000001", start=date(2025, 1, 3), end=date(2025, 1, 6)
        )
        for row in [nav(3, "1"), nav(6, "2"), nav(6, "4", at(8, 20))]:
            observation = Observation(
                dataset="fund_nav",
                symbol=row.fund_code,
                day=row.day,
                values={"nav": row.value},
                source=row.source,
                fetched_at=row.fetched_at,
                available_at=row.available_at,
                synthetic=True,
            )
            job = repository.begin(request, row.fetched_at)
            repository.finish(job, [observation], [], [], at=row.fetched_at)
        navs = load_fund_navs(repository, ["000001"], request.start, request.end, as_of=at(9))
        assert len(navs) == 3
        assert all(row.published_at is None for row in navs)
        assert (
            len(load_fund_navs(repository, ["000001"], request.start, request.end, as_of=at(7)))
            == 2
        )
        result = run(steps=[step(6, 3), step(7, 6), step(9, 6)], navs=navs)
        assert result.account.orders["0/0"].nav.value == 2
        assert result.snapshots[-1].positions[0].nav.value == 4
        assert result.snapshots[-1].total_assets == 200
        assert result == type(result).model_validate_json(result.model_dump_json())


def test_no_decision_keeps_cash_and_assumptions():
    config = FundBacktestConfig(initial_cash=D("100"), assumptions=("synthetic test",))
    result = engine().run(BuyAndHoldStrategy("000001"), [step(6, 3, False)], [nav(3, "1")], config)
    assert not result.account.orders
    assert result.snapshots[-1].total_assets == 100
    assert result.assumptions == ("synthetic test",)


def test_two_steps_on_same_business_day_are_rejected():
    with pytest.raises(BacktestError, match="one step"):
        run(steps=[step(6, 3), step(6, 3).model_copy(update={"at": at(6, 16)})])


def test_unsupported_quantity_is_explicitly_rejected():
    class AmountRedemption:
        strategy_id = "unsupported"
        version = "1"

        def generate(self, context):
            return [
                Signal(
                    strategy_id=self.strategy_id,
                    strategy_version=self.version,
                    symbol="000001",
                    action="SELL",
                    amount=D("10"),
                    reason="amount redemption unsupported",
                )
            ]

    with pytest.raises(BacktestError, match="SELL shares"):
        run(AmountRedemption())


def test_nav_unknown_publication_still_enforces_fetch_time():
    with pytest.raises(ValueError, match="publication or fetching"):
        NAV(
            fund_code="000001",
            day=date(2025, 1, 3),
            value=D("1"),
            fetched_at=at(6),
            available_at=at(3),
            source="synthetic",
            version="1",
        )


def test_unknown_publication_cannot_admit_future_business_date():
    with pytest.raises(ValueError, match="business date"):
        NAV(
            fund_code="000001",
            day=date(2025, 1, 7),
            value=D("1"),
            fetched_at=at(6),
            available_at=at(6),
            source="synthetic",
            version="1",
        )
    with pytest.raises(ValueError, match="future"):
        step(6, 7)


@pytest.mark.parametrize("kind", ["HOLD", "identity", "unavailable"])
def test_signal_validation(kind):
    class CustomStrategy:
        strategy_id = "custom"
        version = "1"

        def generate(self, context):
            return [
                Signal(
                    strategy_id="wrong" if kind == "identity" else self.strategy_id,
                    strategy_version=self.version,
                    action="HOLD" if kind == "HOLD" else "BUY",
                    symbol="000002" if kind == "unavailable" else "000001",
                    amount=None if kind == "HOLD" else D("10"),
                    reason="test",
                )
            ]

    if kind == "HOLD":
        assert not run(CustomStrategy()).account.orders
    else:
        with pytest.raises(BacktestError, match="identity" if kind == "identity" else "available"):
            run(CustomStrategy())


def test_fund_strategy_reuse_isolated_and_report_replays(tmp_path):
    import json

    from fundpilot.backtesting.report import save_report

    strategy = FixedDcaStrategy("000001", D("10"), interval=3)
    original = run(strategy=strategy)
    assert run(strategy=strategy) == original
    assert strategy._decisions == 0
    assert original.metrics["final_assets"] == float(original.snapshots[-1].total_assets)
    path = tmp_path / "fund.json"
    save_report(path, [original])
    saved = json.loads(path.read_text())["results"][0]
    inputs = saved["experiment"]
    replay = FundBacktestEngine(
        [FundCalendar.model_validate(c) for c in inputs["calendars"]],
        [ProductRules.model_validate(r) for r in inputs["rules"]],
    ).run(
        FixedDcaStrategy("000001", D("10"), interval=3),
        [FundBacktestStep.model_validate(s) for s in inputs["steps"]],
        [NAV.model_validate(n) for n in inputs["navs"]],
        FundBacktestConfig.model_validate(inputs["config"]),
    )
    assert replay == original
    assert saved["account"]["orders"]["0/0"]["reason"]


def test_fund_report_preserves_pending_and_assumptions(tmp_path):
    import json

    from fundpilot.backtesting.report import save_report

    config = FundBacktestConfig(initial_cash=D("100"), assumptions=("synthetic timing",))
    result = engine().run(BuyAndHoldStrategy("000001"), [step(6, 3)], [nav(3, "1")], config)
    path = tmp_path / "pending.json"
    save_report(path, [result])
    saved = json.loads(path.read_text())["results"][0]
    assert saved["account"] == result.account.model_dump(mode="json")
    assert saved["snapshots"][0]["frozen_cash"] == "100"
    assert saved["assumptions"] == ["synthetic timing"]
    assert saved["metrics"]["xirr"] is None
    assert saved["metric_reasons"]["xirr"]


def test_fund_report_rejects_different_rules_and_mixed_engines(tmp_path):
    from fundpilot.backtesting.engine import BacktestEngine
    from fundpilot.backtesting.models import BacktestConfig, BacktestPoint
    from fundpilot.backtesting.report import save_report

    first = run()
    different = run(purchase_tiers=(PurchaseTier(fee=Fee(rate=D(".01"))),))
    with pytest.raises(ValueError, match="different experiment"):
        save_report(tmp_path / "different.json", [first, different])
    simple = BacktestEngine().run(
        CashStrategy(),
        [BacktestPoint(day=at(6).date(), at=at(6), prices={})],
        BacktestConfig(initial_cash=D("100"), fee_rate=D("0")),
    )
    with pytest.raises(ValueError, match="mix execution"):
        save_report(tmp_path / "mixed.json", [first, simple])
