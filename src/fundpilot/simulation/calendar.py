"""使用显式开放日，覆盖范围不足时拒绝猜测。"""

from bisect import bisect_left
from datetime import date, datetime, time
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import model_validator

from fundpilot.simulation.models import Identifier, Model

SHANGHAI = ZoneInfo("Asia/Shanghai")


def local_time(day: date, clock: time) -> datetime:
    """将产品配置时间解释为上海业务时间。"""
    return datetime.combine(day, clock, SHANGHAI)


class FundCalendar(Model):
    """每一只产品适用的完整开放日清单及其来源。"""

    calendar_id: Identifier
    data_mode: Literal["synthetic", "actual"] = "synthetic"
    source: Identifier
    version: Identifier
    available_at: datetime
    covered_from: date
    covered_until: date
    open_days: tuple[date, ...]

    @model_validator(mode="after")
    def validate_days(self) -> "FundCalendar":
        if self.covered_from > self.covered_until:
            raise ValueError("invalid calendar coverage")
        if list(self.open_days) != sorted(set(self.open_days)):
            raise ValueError("calendar open days must be unique and increasing")
        if any(not self.covered_from <= day <= self.covered_until for day in self.open_days):
            raise ValueError("open day outside calendar coverage")
        return self

    def next_open(self, day: date) -> date:
        """取得不早于指定日期的开放日。"""
        if not self.covered_from <= day <= self.covered_until:
            raise ValueError("calendar coverage is insufficient")
        index = bisect_left(self.open_days, day)
        if index >= len(self.open_days):
            raise ValueError("calendar has no subsequent open day")
        return self.open_days[index]

    def shift(self, day: date, days: int) -> date:
        """从已知开放日顺延指定数量的产品开放日。"""
        index = bisect_left(self.open_days, day)
        if days < 0 or index >= len(self.open_days) or self.open_days[index] != day:
            raise ValueError("cannot shift a non-open day or negative offset")
        if index + days >= len(self.open_days):
            raise ValueError("calendar coverage is insufficient for confirmation/settlement")
        return self.open_days[index + days]
