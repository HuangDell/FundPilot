"""将 AKShare 当前公开字段转换为 Phase 3 的真实产品规则。

费率和申赎状态来自来源响应。确认天数、到账天数和截止时间若来源没有披露，
必须由调用方显式提供并记录为假设。
"""

import json
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from fundpilot.providers.market import ProviderError
from fundpilot.simulation.calendar import FundCalendar
from fundpilot.simulation.models import (
    Fee,
    ProductRules,
    PurchaseTier,
    RedemptionTier,
)

SHANGHAI = ZoneInfo("Asia/Shanghai")
_PERCENT = re.compile(r"([0-9]+(?:\.[0-9]+)?)%")
_AMOUNT = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*万元")
_DAYS = re.compile(r"([0-9]+)天")


@dataclass(frozen=True)
class RuleBundle:
    """真实来源规则及未由来源确认的假设。"""

    calendar: FundCalendar
    rules: ProductRules
    assumptions: tuple[str, ...]


def _decimal(value: object) -> Decimal:
    if value is None or str(value) in {"nan", "NaT", "None"}:
        raise ValueError("missing numeric rule field")
    return Decimal(str(value).replace(",", "").strip())


def _percent(value: str) -> Decimal:
    match = _PERCENT.search(value)
    if not match:
        raise ValueError(f"missing percentage: {value}")
    return _decimal(match.group(1)) / 100


def _purchase_tiers(rows: Sequence[Mapping[str, object]]) -> tuple[PurchaseTier, ...]:
    tiers: list[PurchaseTier] = []
    for row in rows:
        amount_text = str(row.get("适用金额", ""))
        fee_text = str(row.get("原费率|天天基金优惠费率", ""))
        upper_matches = _AMOUNT.findall(amount_text)
        upper = (
            Decimal(upper_matches[-1]) * 10000 if "小于" in amount_text and upper_matches else None
        )
        if "每笔" in fee_text:
            fixed_match = re.search(r"([0-9]+(?:\.[0-9]+)?)", fee_text)
            if not fixed_match:
                raise ValueError(f"invalid fixed purchase fee: {fee_text}")
            fee = Fee(fixed=_decimal(fixed_match.group(1)))
        else:
            fee = Fee(rate=_percent(fee_text.split("|")[0]))
        tiers.append(PurchaseTier(upper=upper, fee=fee))
    if not tiers or tiers[-1].upper is not None:
        raise ValueError("purchase fee table must contain an unbounded final tier")
    return tuple(tiers)


def _redemption_tiers(rows: Sequence[Mapping[str, object]]) -> tuple[RedemptionTier, ...]:
    tiers: list[RedemptionTier] = []
    for row in rows:
        period = str(row.get("适用期限", ""))
        days = _DAYS.findall(period)
        if not days:
            raise ValueError(f"invalid redemption holding period: {period}")
        maximum = int(days[-1])
        # ProductRules uses a strict less-than boundary. Source wording is inclusive.
        upper: int | None = maximum + 1 if "小于等于" in period else maximum
        if "大于等于" in period and "小于等于" not in period and "以上" in period:
            upper = None
        fee = Fee(rate=_percent(str(row.get("赎回费率", ""))))
        tiers.append(RedemptionTier(days=upper, fee=fee))
    if not tiers:
        raise ValueError("redemption fee table is empty")
    if tiers[-1].days is not None:
        tiers[-1] = RedemptionTier(days=None, fee=tiers[-1].fee)
    return tuple(tiers)


def _status(value: str) -> bool:
    return any(word in value for word in ("暂停", "封闭", "不开放"))


def build_rule_bundle(
    fund_code: str,
    *,
    purchase_rows: Sequence[Mapping[str, object]],
    redemption_rows: Sequence[Mapping[str, object]],
    status_row: Mapping[str, object],
    calendar_days: Sequence[date],
    fetched_at: datetime,
    confirmation_days: int,
    settlement_days: int,
    cutoff: time = time(15),
    share_class: str = "A",
    source: str = "akshare",
    version: str = "current",
) -> RuleBundle:
    """构造实际数据规则，并保留无法由接口确认的交易时序假设。"""
    if fetched_at.tzinfo is None or fetched_at.utcoffset() is None:
        raise ValueError("fetched_at must be timezone-aware")
    if not calendar_days:
        raise ValueError("calendar is empty")
    days = tuple(sorted(set(calendar_days)))
    if len(days) != len(calendar_days):
        raise ValueError("calendar contains duplicate days")
    # 交易日历可合法包含未来已发布的开放日安排。
    status_purchase = str(status_row.get("申购状态", ""))
    status_redemption = str(status_row.get("赎回状态", ""))
    if not status_purchase or not status_redemption:
        raise ValueError("purchase and redemption statuses are required")
    purchase_limit = status_row.get("日累计限定金额")
    limit = _decimal(purchase_limit) if purchase_limit not in (None, "", "nan") else None
    minimum = _decimal(status_row.get("购买起点"))
    effective = fetched_at.astimezone(SHANGHAI).date()
    calendar = FundCalendar(
        calendar_id=f"CN-{source}",
        data_mode="actual",
        source=source,
        version=version,
        available_at=fetched_at,
        covered_from=days[0],
        covered_until=days[-1],
        open_days=days,
    )
    rules = ProductRules(
        fund_code=fund_code,
        share_class=share_class,
        version=version,
        source=source,
        available_at=fetched_at,
        effective_from=effective,
        calendar_id=calendar.calendar_id,
        cutoff=cutoff,
        confirmation_days=confirmation_days,
        settlement_days=settlement_days,
        minimum_purchase=minimum,
        daily_purchase_limit=limit if limit and limit > 0 else None,
        purchase_suspended=_status(status_purchase),
        redemption_suspended=_status(status_redemption),
        purchase_tiers=_purchase_tiers(purchase_rows),
        redemption_tiers=_redemption_tiers(redemption_rows),
        data_mode="actual",
    )
    assumptions = (
        "confirmation_days comes from configuration because the public response did not expose it",
        "settlement_days comes from configuration because the public response did not expose it",
        "cutoff defaults to 15:00 Asia/Shanghai unless product prospectus overrides it",
        "purchase fee uses the original rate, not the 天天基金 channel discount",
    )
    return RuleBundle(calendar=calendar, rules=rules, assumptions=assumptions)


def _safe(value: Any) -> Any:
    if value is None or str(value) in {"nan", "NaT"}:
        return None
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def _worker(fund_code: str) -> None:
    import akshare as ak  # type: ignore[import-untyped]

    purchase = ak.fund_fee_em(symbol=fund_code, indicator="申购费率").to_dict(orient="records")
    redemption = ak.fund_fee_em(symbol=fund_code, indicator="赎回费率").to_dict(orient="records")
    status_frame = ak.fund_purchase_em()
    matching = status_frame[status_frame["基金代码"].astype(str).str.zfill(6) == fund_code]
    if matching.empty:
        raise ValueError(f"fund not found in purchase status: {fund_code}")
    calendar = ak.calendar_trade_date_hist_sina()["trade_date"].tolist()
    payload = {
        "purchase": [{k: _safe(v) for k, v in row.items()} for row in purchase],
        "redemption": [{k: _safe(v) for k, v in row.items()} for row in redemption],
        "status": {k: _safe(v) for k, v in matching.iloc[0].to_dict().items()},
        "calendar": [_safe(value) for value in calendar],
    }
    print(json.dumps(payload, ensure_ascii=False, allow_nan=False))


class AKShareFundRuleProvider:
    """通过隔离进程获取真实规则，避免供应商异常拖垮主进程。"""

    def __init__(self, timeout: float = 120):
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self.timeout = timeout

    def fetch(
        self,
        fund_code: str,
        *,
        confirmation_days: int,
        settlement_days: int,
        cutoff: time = time(15),
        fetched_at: datetime | None = None,
    ) -> RuleBundle:
        if not re.fullmatch(r"[0-9]{6}", fund_code):
            raise ValueError("fund code must contain six digits")
        try:
            result = subprocess.run(
                [sys.executable, "-m", "fundpilot.providers.fund_rules", fund_code],
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            raise ProviderError("fund rule request timed out or worker unavailable") from exc
        if result.returncode:
            raise ProviderError("fund rule worker failed, inspect provider availability")
        try:
            payload = json.loads(result.stdout)
            now = fetched_at or datetime.now(SHANGHAI)
            return build_rule_bundle(
                fund_code,
                purchase_rows=payload["purchase"],
                redemption_rows=payload["redemption"],
                status_row=payload["status"],
                calendar_days=[date.fromisoformat(value) for value in payload["calendar"]],
                fetched_at=now,
                confirmation_days=confirmation_days,
                settlement_days=settlement_days,
                cutoff=cutoff,
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ProviderError("invalid fund rule response") from exc


if __name__ == "__main__":
    _worker(sys.argv[1])
