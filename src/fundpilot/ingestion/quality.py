"""离线数据质量检查，不将缺失交易日推断为零。"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from fundpilot.ingestion.models import Observation


@dataclass
class QualityReport:
    """事件列表及可直接用于阻止策略的安全标记。"""

    events: list[tuple[str, str]]
    quarantine: bool = False

    @property
    def ready(self) -> bool:
        """只有无事件的数据批次允许直接用于策略。"""
        return not self.events and not self.quarantine

    @property
    def score(self) -> int:
        """运维分数，不作为统计置信度。"""
        return max(0, 100 - 20 * len(self.events))


def inspect(
    rows: list[Observation],
    *,
    expected_days: set[date] | None = None,
    max_change: Decimal = Decimal("0.2"),
) -> QualityReport:
    """检查重复、冲突、日期缺口及大幅波动，阈值属于可配置研究假设。"""
    events: list[tuple[str, str]] = []
    seen: dict[tuple[str, date, str], Observation] = {}
    quarantine = False
    for row in rows:
        key = (row.symbol, row.day, row.source)
        if key in seen:
            conflict = seen[key].values != row.values
            events.append(("conflicting_duplicate" if conflict else "duplicate", str(row.day)))
            quarantine |= conflict
        seen[key] = row
    if expected_days is None:
        events.append(("calendar_unavailable", "未验证日期完整性"))
    else:
        missing = expected_days - {row.day for row in rows}
        if missing:
            events.append(("missing_dates", ",".join(map(str, sorted(missing)))))
    ordered = sorted(seen.values(), key=lambda r: (r.symbol, r.source, r.day))
    for previous, current in zip(ordered, ordered[1:], strict=False):
        if (previous.symbol, previous.source) != (current.symbol, current.source):
            continue
        field = "nav" if current.dataset == "fund_nav" else "close"
        if field not in current.values:
            continue
        change = current.values[field] / previous.values[field] - 1
        if abs(change) > max_change:
            events.append(("abnormal_change", f"{current.day} {change}，需核对分红或拆分"))
            quarantine = True
    return QualityReport(events, quarantine)
