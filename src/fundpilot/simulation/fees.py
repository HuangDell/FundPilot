"""可独立验证的 Decimal 费用计算，持续费用已经包含于单位净值。"""

from decimal import Decimal

from fundpilot.simulation.models import ZERO, ProductRules


def purchase(amount: Decimal, nav: Decimal, rules: ProductRules) -> tuple[Decimal, Decimal]:
    """返回外扣法申购费用及确认份额。"""
    if not amount.is_finite() or amount <= 0 or not nav.is_finite() or nav <= 0:
        raise ValueError("amount and NAV must be finite and positive")
    fee_spec = next(t.fee for t in rules.purchase_tiers if t.upper is None or amount < t.upper)
    if fee_spec.fixed:
        fee = fee_spec.fixed.quantize(rules.money_quantum, rounding=rules.rounding)
    else:
        net = (amount / (1 + fee_spec.rate * rules.purchase_discount)).quantize(
            rules.money_quantum, rounding=rules.rounding
        )
        fee = amount - net
    if fee >= amount:
        raise ValueError("purchase fee consumes the entire amount")
    shares = ((amount - fee) / nav).quantize(rules.share_quantum, rounding=rules.rounding)
    if shares <= 0:
        raise ValueError("purchase rounds to zero shares")
    return fee, shares


def redemption(
    shares: Decimal, nav: Decimal, holding_days: int, rules: ProductRules
) -> tuple[Decimal, Decimal]:
    """逐批次计算赎回总额和费用，持有期限使用自然日差。"""
    if any(not v.is_finite() or v <= 0 for v in (shares, nav)) or holding_days < 0:
        raise ValueError("invalid shares, NAV or holding period")
    fee_spec = next(
        t.fee for t in rules.redemption_tiers if t.days is None or holding_days < t.days
    )
    gross = (shares * nav).quantize(rules.money_quantum, rounding=rules.rounding)
    fee = (fee_spec.fixed or gross * fee_spec.rate).quantize(
        rules.money_quantum, rounding=rules.rounding
    )
    if fee > gross or gross == ZERO:
        raise ValueError("redemption fee exceeds proceeds or gross rounds to zero")
    return gross, fee
