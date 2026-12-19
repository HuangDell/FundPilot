"""策略协议使用的不可变数据结构。"""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fundpilot.core.time import require_aware

Action = Literal["BUY", "SELL", "HOLD"]


class Price(BaseModel):
    """单一产品在决策时点可用的价格。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    symbol: str = Field(min_length=1)
    day: date
    value: Decimal = Field(gt=0)
    available_at: datetime

    @model_validator(mode="after")
    def validate_time(self) -> "Price":
        require_aware(self.available_at)
        return self


class Signal(BaseModel):
    """策略意图，不包含账户修改逻辑。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    strategy_id: str = Field(min_length=1)
    strategy_version: str = Field(min_length=1)
    action: Action
    symbol: str = Field(min_length=1)
    amount: Decimal | None = Field(default=None, gt=0)
    shares: Decimal | None = Field(default=None, gt=0)
    reason: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_quantity(self) -> "Signal":
        if self.action == "HOLD" and (self.amount or self.shares):
            raise ValueError("HOLD cannot carry quantity")
        if self.action != "HOLD" and bool(self.amount) == bool(self.shares):
            raise ValueError("BUY or SELL requires exactly one quantity")
        return self


class StrategyContext(BaseModel):
    """决策时点账户状态和已公开价格。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    at: datetime
    day: date
    cash: Decimal = Field(ge=0)
    contributed: Decimal = Field(ge=0)
    positions: dict[str, Decimal]
    prices: dict[str, Price]

    @model_validator(mode="after")
    def aware(self) -> "StrategyContext":
        require_aware(self.at)
        if any(value < 0 for value in self.positions.values()):
            raise ValueError("positions cannot be negative")
        if any(price.available_at > self.at for price in self.prices.values()):
            raise ValueError("context contains unavailable data")
        return self


class Strategy(Protocol):
    """策略只读上下文并返回信号。"""

    strategy_id: str
    version: str

    def generate(self, context: StrategyContext) -> list[Signal]:
        """生成当前决策时点的结构化意图。"""
        ...
