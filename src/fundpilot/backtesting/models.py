"""回测输入、交易和账户快照模型。"""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fundpilot.core.time import require_aware
from fundpilot.strategies.models import Price


class BacktestPoint(BaseModel):
    """一个决策时点，价格必须带有独立可用时间。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    day: date
    at: datetime
    prices: dict[str, Price]

    @model_validator(mode="after")
    def validate_point(self) -> "BacktestPoint":
        require_aware(self.at)
        if any(price.day != self.day for price in self.prices.values()):
            raise ValueError("price day differs from point day")
        return self


class CashFlow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    at: datetime
    amount: Decimal = Field(gt=0)
    reason: str = Field(min_length=1)

    @model_validator(mode="after")
    def aware(self) -> "CashFlow":
        require_aware(self.at)
        return self


class Trade(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    at: datetime
    day: date
    strategy_id: str
    strategy_version: str
    action: Literal["BUY", "SELL"]
    symbol: str
    shares: Decimal = Field(ge=0)
    price: Decimal = Field(gt=0)
    gross: Decimal = Field(gt=0)
    fee: Decimal = Field(ge=0)
    reason: str = Field(min_length=1)

    @model_validator(mode="after")
    def zero_shares(self) -> "Trade":
        if self.shares == 0 and not (self.action == "BUY" and self.fee == self.gross):
            raise ValueError("zero shares require a purchase fully consumed by fees")
        return self


class BacktestSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    day: date
    at: datetime
    cash: Decimal = Field(ge=0)
    positions: dict[str, Decimal]
    prices: dict[str, Decimal]
    market_value: Decimal = Field(ge=0)
    total_assets: Decimal = Field(ge=0)
    contributed: Decimal = Field(gt=0)
    assets_before_flow: Decimal | None = Field(default=None, ge=0)


class BacktestResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    strategy_id: str
    strategy_version: str
    initial_cash: Decimal = Field(ge=0)
    snapshots: tuple[BacktestSnapshot, ...]
    trades: tuple[Trade, ...]
    cash_flows: tuple[CashFlow, ...]
    metrics: dict[str, float | None]
    metric_reasons: dict[str, str] = Field(default_factory=dict)
    experiment: dict[str, Any] | None = None


class BacktestConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    initial_cash: Decimal = Field(ge=0)
    fee_rate: Decimal = Field(ge=0, le=1)
    decision_frequency: int = Field(default=1, ge=1)
    data_mode: Literal["synthetic", "actual"] = "synthetic"
    trading_days: tuple[date, ...] = ()

    @model_validator(mode="after")
    def cash(self) -> "BacktestConfig":
        if self.initial_cash == 0:
            raise ValueError("initial cash must be positive")
        return self
