"""业务时间工具。"""

from datetime import datetime
from zoneinfo import ZoneInfo


def now(tz: ZoneInfo) -> datetime:
    """返回带业务时区的当前时间。"""
    return datetime.now(tz)


def require_aware(value: datetime) -> datetime:
    """检查时间戳带时区，避免无意混用本地时间。"""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("datetime must be timezone-aware")
    return value
