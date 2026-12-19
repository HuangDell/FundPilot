"""Phase 0 定投算术验证。仅支持无分红、无拆分的净值序列。"""

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal


@dataclass(frozen=True)
class Nav:
    """真实或显式 synthetic 的单位净值。"""

    day: date
    value: Decimal


@dataclass(frozen=True)
class Snapshot:
    """模拟估值快照，份额包含待确认申购权益。"""

    day: date
    cash: Decimal
    shares: Decimal
    fees: Decimal
    assets: Decimal
    profit: Decimal


def simulate_dca(
    navs: list[Nav],
    schedule: list[date],
    capital: Decimal = Decimal("1000"),
    amount: Decimal = Decimal("100"),
    fee_rate: Decimal = Decimal("0"),
) -> list[Snapshot]:
    """按预先指定日期顺延到下一净值日申购，外扣法计算费用。

    不生成交易建议，无赎回，无新增资金。零费率是研究假设。
    每笔净申购金额及份额按两位小数四舍五入，尾差留在基金资产内。
    缺失净值视为不可交易日仅是 PoC 假设，不能用于生产交易日判定。
    """
    if not all(v.is_finite() for v in (capital, amount, fee_rate)):
        raise ValueError("金额和费率必须有限")
    if capital < 0 or amount <= 0 or fee_rate < 0:
        raise ValueError("金额或费率越界")
    if schedule != sorted(set(schedule)):
        raise ValueError("申购日期必须唯一且递增")
    if any(not n.value.is_finite() or n.value <= 0 for n in navs):
        raise ValueError("净值必须为正有限数")
    if [n.day for n in navs] != sorted({n.day for n in navs}):
        raise ValueError("净值日期必须唯一且递增")
    cash, shares, fees = capital, Decimal("0"), Decimal("0")
    pending = iter(schedule)
    due = next(pending, None)
    snapshots = []
    for nav in navs:
        while due is not None and due <= nav.day:
            if cash < amount:
                raise ValueError("模拟现金不足")
            net = (amount / (1 + fee_rate)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
            fees += amount - net
            shares += (net / nav.value).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
            cash -= amount
            due = next(pending, None)
        assets = cash + shares * nav.value
        snapshots.append(Snapshot(nav.day, cash, shares, fees, assets, assets - capital))
    if due is not None:
        raise ValueError("净值范围未覆盖申购计划")
    return snapshots
