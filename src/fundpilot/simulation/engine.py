"""离线、确定性、可恢复的场外基金模拟交易引擎。"""

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from fundpilot.core.time import require_aware
from fundpilot.simulation.calendar import SHANGHAI, FundCalendar, local_time
from fundpilot.simulation.fees import purchase, redemption
from fundpilot.simulation.models import (
    NAV,
    ZERO,
    Account,
    Allocation,
    Dividend,
    Lot,
    Order,
    Position,
    ProductRules,
    Snapshot,
    Status,
    Transition,
)
from fundpilot.simulation.repository import SimulationError, SimulationRepository

ACTIVE = {Status.PENDING_NAV, Status.PENDING_CONFIRMATION}
TRANSITIONS = {
    Status.CREATED: {Status.SUBMITTED, Status.REJECTED},
    Status.SUBMITTED: {Status.PENDING_NAV},
    Status.PENDING_NAV: {
        Status.PENDING_CONFIRMATION,
        Status.CANCELLED,
        Status.FAILED,
    },
    Status.PENDING_CONFIRMATION: {Status.COMPLETED, Status.PENDING_SETTLEMENT},
    Status.PENDING_SETTLEMENT: {Status.COMPLETED},
}


def _transition(order: Order, status: Status, at: datetime, reason: str) -> None:
    if status not in TRANSITIONS.get(order.status, set()):
        raise SimulationError(f"invalid order transition {order.status} -> {status}")
    order.history.append(Transition(status=status, at=at, reason=reason))
    order.status = status


def _decimal(value: Decimal, *, positive: bool = True) -> Decimal:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise SimulationError("amounts must be finite Decimal values")
    if value < ZERO or (positive and value == ZERO):
        raise SimulationError("invalid negative or zero amount")
    return value


class SimulationEngine:
    """从独立输入契约获取产品规则、开放日和净值，不访问网络或真实账户。"""

    def __init__(
        self,
        repository: SimulationRepository,
        calendars: Sequence[FundCalendar],
        rules: Sequence[ProductRules],
    ) -> None:
        self.repository = repository
        self.calendars = {c.calendar_id: c.model_copy(deep=True) for c in calendars}
        if len(self.calendars) != len(calendars):
            raise SimulationError("duplicate calendar id")
        self.rules = [r.model_copy(deep=True) for r in rules]
        for rule in self.rules:
            if rule.calendar_id not in self.calendars:
                raise SimulationError("missing product calendar")
            if len({r.calendar_id for r in self.rules if r.fund_code == rule.fund_code}) != 1:
                raise SimulationError("calendar changes require a new simulation configuration")

    def create_account(
        self,
        account_id: str,
        initial_cash: Decimal,
        at: datetime,
        *,
        data_mode: Literal["synthetic", "actual"] = "synthetic",
    ) -> Account:
        """创建独立模拟账户，初始资金只在第一次调用时入账。"""
        require_aware(at)
        _decimal(initial_cash, positive=False)
        return self.repository.create(
            Account(
                account_id=account_id,
                data_mode=data_mode,
                created_at=at,
                last_event_at=at,
                initial_cash=initial_cash,
                available_cash=initial_cash,
            )
        )

    def _rules_at(self, fund_code: str, day: date, at: datetime) -> ProductRules:
        choices = [
            r
            for r in self.rules
            if r.fund_code == fund_code
            and r.available_at <= at
            and r.effective_from <= day
            and (r.effective_until is None or day <= r.effective_until)
        ]
        if len(choices) != 1:
            raise SimulationError("need exactly one available effective product rule")
        return choices[0].model_copy(deep=True)

    def _resolve(self, fund_code: str, at: datetime) -> tuple[date, ProductRules]:
        matching = [r for r in self.rules if r.fund_code == fund_code]
        if not matching:
            raise SimulationError("unknown fund code")
        calendar = self.calendars[matching[0].calendar_id]
        if calendar.available_at > at:
            raise SimulationError("calendar was unavailable at submission time")
        day = calendar.next_open(at.astimezone(SHANGHAI).date())
        rules = self._rules_at(fund_code, day, at)
        if at >= local_time(day, rules.cutoff):
            day = calendar.shift(day, 1)
            rules = self._rules_at(fund_code, day, at)
        return day, rules

    def submit(
        self,
        account_id: str,
        order_id: str,
        fund_code: str,
        side: Literal["BUY", "SELL"],
        quantity: Decimal,
        at: datetime,
        *,
        reason: str,
    ) -> Order:
        """提交申购金额或赎回份额，成功受理时立即冻结对应资产。"""
        require_aware(at)
        _decimal(quantity)
        if side not in {"BUY", "SELL"}:
            raise SimulationError("invalid order side")

        def operation(account: Account) -> Order:
            if order_id in account.orders:
                existing = account.orders[order_id]
                if (
                    existing.fund_code,
                    existing.side,
                    existing.quantity,
                    existing.submitted_at,
                    existing.reason,
                ) != (fund_code, side, quantity, at, reason):
                    raise SimulationError("order idempotency conflict")
                return existing
            day, rules = self._resolve(fund_code, at)
            if (
                rules.data_mode != account.data_mode
                or self.calendars[rules.calendar_id].data_mode != account.data_mode
            ):
                raise SimulationError("rule and account data modes differ")
            calendar = self.calendars[rules.calendar_id]
            order = Order(
                order_id=order_id,
                fund_code=fund_code,
                side=side,
                quantity=quantity,
                submitted_at=at,
                reason=reason,
                trade_day=day,
                rules=rules,
                confirmation_at=local_time(
                    calendar.shift(day, rules.confirmation_days), rules.confirmation_time
                ),
                settlement_at=local_time(
                    calendar.shift(day, rules.settlement_days), rules.settlement_time
                ),
                history=[Transition(status=Status.CREATED, at=at, reason=reason)],
            )
            rejection = self._check_order(account, order)
            account.orders[order_id] = order
            if rejection:
                _transition(order, Status.REJECTED, at, rejection)
                return order
            if side == "BUY":
                account.available_cash -= quantity
                account.frozen_cash += quantity
            else:
                self._reserve_lots(account, order)
            _transition(order, Status.SUBMITTED, at, "accepted and assets reserved")
            _transition(order, Status.PENDING_NAV, at, "waiting for published applicable NAV")
            return order

        return self.repository.mutate(account_id, at, "order_submitted", operation)

    @staticmethod
    def _check_order(account: Account, order: Order) -> str | None:
        rules, quantity = order.rules, order.quantity
        if order.side == "BUY":
            if rules.purchase_suspended:
                return "purchase suspended"
            if quantity != quantity.quantize(rules.money_quantum, rounding=rules.rounding):
                return "purchase amount precision exceeds product rule"
            if quantity < rules.minimum_purchase:
                return "below minimum purchase"
            if quantity > account.available_cash:
                return "insufficient available cash"
            if rules.daily_purchase_limit is not None:
                used = sum(
                    o.quantity
                    for o in account.orders.values()
                    if o.side == "BUY"
                    and o.fund_code == order.fund_code
                    and o.trade_day == order.trade_day
                    and o.status not in {Status.REJECTED, Status.CANCELLED, Status.FAILED}
                )
                if used + quantity > rules.daily_purchase_limit:
                    return "daily purchase limit exceeded"
        else:
            if rules.redemption_suspended:
                return "redemption suspended"
            if quantity != quantity.quantize(rules.share_quantum, rounding=rules.rounding):
                return "redemption share precision exceeds product rule"
            available = sum(
                lot.shares - lot.frozen_shares
                for lot in account.lots.values()
                if lot.fund_code == order.fund_code
            )
            if quantity > available:
                return "insufficient available shares"
            if quantity < rules.minimum_redemption:
                return "below minimum redemption"
            if ZERO < available - quantity < rules.minimum_remaining:
                return "remaining shares below minimum"
        return None

    @staticmethod
    def _reserve_lots(account: Account, order: Order) -> None:
        remaining = order.quantity
        lots = sorted(
            (lot for lot in account.lots.values() if lot.fund_code == order.fund_code),
            key=lambda lot: lot.acquisition_sequence,
            reverse=order.rules.lot_order == "LIFO",
        )
        for lot in lots:
            shares = min(remaining, lot.shares - lot.frozen_shares)
            if shares <= ZERO:
                continue
            cost = lot.cost if shares == lot.shares else lot.cost * shares / lot.shares
            order.allocations.append(
                Allocation(
                    lot_id=lot.lot_id,
                    shares=shares,
                    holding_days=(order.trade_day - lot.holding_since).days,
                    cost=cost,
                )
            )
            lot.frozen_shares += shares
            remaining -= shares
            if remaining == ZERO:
                break
        if remaining:
            raise SimulationError("share reservation incomplete")

    def _release(
        self, account_id: str, order_id: str, at: datetime, status: Status, reason: str
    ) -> Order:
        require_aware(at)

        def operation(account: Account) -> Order:
            if order_id not in account.orders:
                raise SimulationError("unknown order")
            order = account.orders[order_id]
            if order.status == status:
                if order.history[-1].reason != reason:
                    raise SimulationError("terminal order idempotency conflict")
                return order
            if order.status != Status.PENDING_NAV:
                raise SimulationError("only an unmatched order can be cancelled or failed")
            if status == Status.CANCELLED and at >= local_time(order.trade_day, order.rules.cutoff):
                raise SimulationError("cancellation window has closed")
            if order.side == "BUY":
                account.frozen_cash -= order.quantity
                account.available_cash += order.quantity
            else:
                for allocation in order.allocations:
                    account.lots[allocation.lot_id].frozen_shares -= allocation.shares
            _transition(order, status, at, reason)
            return order

        return self.repository.mutate(account_id, at, f"order_{status.value.lower()}", operation)

    def cancel(self, account_id: str, order_id: str, at: datetime) -> Order:
        """在产品受理截止前撤销未匹配净值的申请，幂等释放冻结。"""
        return self._release(account_id, order_id, at, Status.CANCELLED, "cancelled by user")

    def fail(self, account_id: str, order_id: str, at: datetime, *, reason: str) -> Order:
        """人工确认申请无效时标记 FAILED。净值迟到应继续等待。"""
        return self._release(account_id, order_id, at, Status.FAILED, reason)

    @staticmethod
    def select_nav(
        account: Account, records: Sequence[NAV], code: str, day: date, at: datetime
    ) -> NAV | None:
        """按时点选择产品净值，拒绝来源冲突并排除估算值。"""
        require_aware(at)
        eligible = [
            n
            for n in records
            if n.fund_code == code
            and n.day == day
            and n.available_at <= at
            and not n.estimated
            and n.data_mode == account.data_mode
        ]
        latest: dict[str, NAV] = {}
        for nav in sorted(eligible, key=lambda n: (n.available_at, n.version)):
            previous = latest.get(nav.source)
            if (
                previous
                and previous.available_at == nav.available_at
                and previous.value != nav.value
            ):
                raise SimulationError("conflicting NAV versions at the same availability time")
            latest[nav.source] = nav
        if len({n.value for n in latest.values()}) > 1:
            raise SimulationError("conflicting NAV sources require resolution")
        return max(latest.values(), key=lambda n: (n.available_at, n.source), default=None)

    def advance(self, account_id: str, at: datetime, navs: Sequence[NAV] = ()) -> Account:
        """推进所有订单和分红。重复推进不重复确认，缺失净值保持等待。"""
        require_aware(at)

        def operation(account: Account) -> Account:
            if at < account.last_event_at:
                raise SimulationError("cannot advance an account in the past")
            for order in account.orders.values():
                if order.status == Status.PENDING_NAV:
                    nav = self.select_nav(account, navs, order.fund_code, order.trade_day, at)
                    if nav is None:
                        continue
                    order.nav = nav.model_copy(deep=True)
                    if order.side == "BUY":
                        order.fee, order.confirmed_shares = purchase(
                            order.quantity, nav.value, order.rules
                        )
                        order.gross = order.quantity
                    else:
                        for allocation in order.allocations:
                            allocation.gross, allocation.fee = redemption(
                                allocation.shares, nav.value, allocation.holding_days, order.rules
                            )
                        order.gross = sum((a.gross for a in order.allocations), ZERO)
                        order.fee = sum((a.fee for a in order.allocations), ZERO)
                        order.proceeds = order.gross - order.fee
                        order.confirmed_shares = order.quantity
                    _transition(order, Status.PENDING_CONFIRMATION, at, "published NAV matched")
                if order.status == Status.PENDING_CONFIRMATION and at >= order.confirmation_at:
                    self._confirm(account, order, at)
                if order.status == Status.PENDING_SETTLEMENT and at >= order.settlement_at:
                    account.unsettled_cash -= order.proceeds
                    account.available_cash += order.proceeds
                    _transition(order, Status.COMPLETED, at, "redemption cash settled")
            for dividend in account.dividends.values():
                if not dividend.paid and at >= dividend.payable_at:
                    self._pay_dividend(account, dividend, at, navs)
            return account

        return self.repository.mutate(account_id, at, "account_advanced", operation)

    @staticmethod
    def _confirm(account: Account, order: Order, at: datetime) -> None:
        if order.nav is None:
            raise SimulationError("cannot confirm without a pinned NAV")
        if order.side == "BUY":
            account.frozen_cash -= order.quantity
            # 实际处理较晚时，以净值可用日与计划确认日的较晚日期起算持有日。
            confirmed = (
                max(order.confirmation_at, order.nav.available_at).astimezone(SHANGHAI).date()
            )
            account.lots[f"buy/{order.order_id}"] = Lot(
                lot_id=f"buy/{order.order_id}",
                fund_code=order.fund_code,
                trade_day=order.trade_day,
                holding_since=order.trade_day
                if order.rules.holding_start == "trade"
                else confirmed,
                acquisition_sequence=len(account.lots),
                shares=order.confirmed_shares,
                cost=order.quantity,
            )
            _transition(order, Status.COMPLETED, at, "purchase shares confirmed")
        else:
            for allocation in order.allocations:
                lot = account.lots[allocation.lot_id]
                allocation.cost = (
                    lot.cost
                    if allocation.shares == lot.shares
                    else lot.cost * allocation.shares / lot.shares
                )
                lot.frozen_shares -= allocation.shares
                lot.shares -= allocation.shares
                lot.cost -= allocation.cost
            account.unsettled_cash += order.proceeds
            _transition(
                order, Status.PENDING_SETTLEMENT, at, "redemption confirmed, cash in transit"
            )
        account.fees += order.fee

    def record_dividend(
        self,
        account_id: str,
        event_id: str,
        fund_code: str,
        amount_per_share: Decimal,
        at: datetime,
        payable_at: datetime,
        *,
        mode: Literal["cash", "reinvest"],
        reinvest_day: date,
        source: str,
    ) -> Dividend:
        """在权益登记时点固定已确认份额权益，支持现金分红和红利再投资。"""
        require_aware(at)
        require_aware(payable_at)
        _decimal(amount_per_share)
        if payable_at < at or reinvest_day < at.astimezone(SHANGHAI).date():
            raise SimulationError("dividend payment/reinvestment precedes record time")

        def operation(account: Account) -> Dividend:
            if event_id in account.dividends:
                current = account.dividends[event_id]
                if (
                    current.fund_code,
                    current.amount_per_share,
                    current.recorded_at,
                    current.payable_at,
                    current.mode,
                    current.reinvest_day,
                    current.source,
                ) != (fund_code, amount_per_share, at, payable_at, mode, reinvest_day, source):
                    raise SimulationError("dividend idempotency conflict")
                return current
            if any(
                o.fund_code == fund_code and o.status in ACTIVE and o.confirmation_at <= at
                for o in account.orders.values()
            ):
                raise SimulationError("confirm due orders before recording dividend entitlement")
            rules = self._rules_at(fund_code, at.astimezone(SHANGHAI).date(), at)
            if (
                rules.data_mode != account.data_mode
                or self.calendars[rules.calendar_id].data_mode != account.data_mode
            ):
                raise SimulationError("rule and account data modes differ")
            shares = sum(
                (lot.shares for lot in account.lots.values() if lot.fund_code == fund_code), ZERO
            )
            if shares <= ZERO:
                raise SimulationError("no confirmed shares eligible for dividend")
            dividend = Dividend(
                event_id=event_id,
                fund_code=fund_code,
                recorded_at=at,
                payable_at=payable_at,
                amount_per_share=amount_per_share,
                eligible_shares=shares,
                amount=(shares * amount_per_share).quantize(
                    rules.money_quantum, rounding=rules.rounding
                ),
                mode=mode,
                reinvest_day=reinvest_day,
                rules=rules,
                source=source,
            )
            account.dividends[event_id] = dividend
            return dividend

        return self.repository.mutate(account_id, at, "dividend_recorded", operation)

    def _pay_dividend(
        self, account: Account, dividend: Dividend, at: datetime, navs: Sequence[NAV]
    ) -> None:
        if dividend.amount == ZERO:
            dividend.paid = True
            return
        if dividend.mode == "cash":
            account.available_cash += dividend.amount
        else:
            nav = self.select_nav(account, navs, dividend.fund_code, dividend.reinvest_day, at)
            if nav is None:
                return
            shares = (dividend.amount / nav.value).quantize(
                dividend.rules.share_quantum, rounding=dividend.rules.rounding
            )
            if shares <= ZERO:
                raise SimulationError("reinvested dividend rounds to zero shares")
            dividend.nav = nav.model_copy(deep=True)
            dividend.reinvested_shares = shares
            lot_id = f"dividend/{dividend.event_id}"
            account.lots[lot_id] = Lot(
                lot_id=lot_id,
                fund_code=dividend.fund_code,
                trade_day=dividend.reinvest_day,
                holding_since=max(dividend.payable_at, nav.available_at)
                .astimezone(SHANGHAI)
                .date(),
                acquisition_sequence=len(account.lots),
                shares=shares,
                cost=dividend.amount,
            )
        dividend.paid = True

    def snapshot(
        self,
        account_id: str,
        at: datetime,
        navs: Sequence[NAV],
        *,
        expected_nav_days: dict[str, date],
    ) -> Snapshot:
        """保存每日快照，必须明确指定各产品估值净值日，禁止静默使用旧净值。"""
        require_aware(at)
        day = at.astimezone(SHANGHAI).date()

        def operation(account: Account) -> Snapshot:
            positions = []
            for code in sorted(
                {lot.fund_code for lot in account.lots.values() if lot.shares > ZERO}
            ):
                if code not in expected_nav_days:
                    raise SimulationError("missing explicit valuation date")
                nav = self.select_nav(account, navs, code, expected_nav_days[code], at)
                if nav is None:
                    raise SimulationError("required valuation NAV unavailable")
                lots = [lot for lot in account.lots.values() if lot.fund_code == code]
                shares = sum((lot.shares for lot in lots), ZERO)
                frozen = sum((lot.frozen_shares for lot in lots), ZERO)
                positions.append(
                    Position(
                        fund_code=code,
                        shares=shares,
                        available_shares=shares - frozen,
                        frozen_shares=frozen,
                        cost=sum((lot.cost for lot in lots), ZERO),
                        nav=nav,
                        market_value=shares * nav.value,
                    )
                )
            receivable = sum((d.amount for d in account.dividends.values() if not d.paid), ZERO)
            total = (
                account.available_cash
                + account.frozen_cash
                + account.unsettled_cash
                + receivable
                + sum((p.market_value for p in positions), ZERO)
            )
            result = Snapshot(
                day=day,
                at=at,
                data_mode=account.data_mode,
                available_cash=account.available_cash,
                frozen_cash=account.frozen_cash,
                unsettled_cash=account.unsettled_cash,
                dividend_receivable=receivable,
                contributed=account.initial_cash,
                fees=account.fees,
                positions=positions,
                total_assets=total,
                profit=total - account.initial_cash,
            )
            key = day.isoformat()
            if key in account.snapshots and account.snapshots[key] != result:
                raise SimulationError("daily snapshot already exists with different inputs")
            account.snapshots[key] = result
            return result

        return self.repository.mutate(account_id, at, "daily_snapshot", operation)
