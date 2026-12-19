"""采集契约与严格的金融数据校验。"""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fundpilot.core.time import require_aware

Dataset = Literal["fund_nav", "index_daily", "trading_calendar"]
DATASETS: tuple[Dataset, ...] = ("fund_nav", "index_daily", "trading_calendar")


class Request(BaseModel):
    """指定来源无关的数据集、代码和日期范围。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    dataset: Dataset
    symbol: str = Field(min_length=1, pattern=r"^[A-Za-z0-9]+$")
    start: date
    end: date

    @model_validator(mode="after")
    def dates(self) -> "Request":
        if self.start > self.end:
            raise ValueError("start must not exceed end")
        return self


class Observation(BaseModel):
    """日频观察，未知发布时间以首次获取时间作为可用时间。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    dataset: Dataset
    symbol: str = Field(min_length=1)
    day: date
    values: dict[str, Decimal]
    source: str = Field(min_length=1)
    fetched_at: datetime
    published_at: datetime | None = None
    available_at: datetime
    synthetic: bool = False

    @field_validator("fetched_at", "published_at", "available_at")
    @classmethod
    def aware(cls, value: datetime | None) -> datetime | None:
        return require_aware(value) if value is not None else None

    @model_validator(mode="after")
    def validate_values(self) -> "Observation":
        if self.available_at < self.fetched_at:
            raise ValueError("available_at must not precede fetched_at")
        if self.published_at and self.available_at < self.published_at:
            raise ValueError("available_at must not precede publication")
        if self.day > self.fetched_at.astimezone(ZoneInfo("Asia/Shanghai")).date():
            raise ValueError("future observations are forbidden")
        if any(not value.is_finite() for value in self.values.values()):
            raise ValueError("non-finite value")
        if self.dataset == "fund_nav":
            if set(self.values) != {"nav"} or self.values["nav"] <= 0:
                raise ValueError("NAV must be positive")
        elif self.dataset == "index_daily":
            if set(self.values) != {"open", "high", "low", "close"}:
                raise ValueError("OHLC fields required")
            v = self.values
            if min(v.values()) <= 0 or not (
                v["low"] <= min(v["open"], v["close"]) <= max(v["open"], v["close"]) <= v["high"]
            ):
                raise ValueError("invalid OHLC")
        elif self.values != {"is_open": Decimal(1)}:
            raise ValueError("calendar records must be confirmed open days")
        return self


class Universe(BaseModel):
    """配置研究范围，不设置默认投资标的。"""

    model_config = ConfigDict(extra="forbid")
    funds: list[str] = Field(default_factory=list)
    indices: list[str] = Field(default_factory=list)
    start: date
    overlap_days: int = Field(default=14, ge=1, le=3660)

    @field_validator("funds", "indices")
    @classmethod
    def codes(cls, values: list[str]) -> list[str]:
        if len(set(values)) != len(values):
            raise ValueError("duplicate symbols")
        for value in values:
            if not value.isascii() or not value.isalnum():
                raise ValueError("symbols must be alphanumeric strings")
        return values
