"""场外基金模拟使用的精确金额、规则和持久化模型。"""

from datetime import date, datetime, time
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fundpilot.core.time import require_aware

ZERO = Decimal("0")
NonNegative = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]
Positive = Annotated[Decimal, Field(gt=0, allow_inf_nan=False)]
Rate = Annotated[Decimal, Field(ge=0, le=1, allow_inf_nan=False)]
Identifier = Annotated[str, Field(min_length=1)]
FundCode = Annotated[str, Field(pattern=r"^[0-9]{6}$")]


class Model(BaseModel):
    """拒绝多余字段、浮点金额和无时区时间。"""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    @field_validator("*", mode="before")
    @classmethod
    def validate_scalar(cls, value: object) -> object:
        if isinstance(value, float):
            raise ValueError("use Decimal or a decimal string, never float")
        if isinstance(value, datetime):
            require_aware(value)
        return value

    @model_validator(mode="after")
    def validate_times(self) -> "Model":
        for value in self.__dict__.values():
            if isinstance(value, datetime):
                require_aware(value)
        return self


class Fee(Model):
    """单一比例费或固定费，固定费不参与渠道折扣。"""

    rate: Rate = ZERO
    fixed: NonNegative = ZERO

    @model_validator(mode="after")
    def exclusive(self) -> "Fee":
        if self.rate and self.fixed:
            raise ValueError("rate and fixed fee are mutually exclusive")
        return self


class PurchaseTier(Model):
    """金额小于 upper 时适用，最后一档 upper 为空。"""

    upper: Positive | None = None
    fee: Fee = Field(default_factory=Fee)


class RedemptionTier(Model):
    """持有日数小于 days 时适用，最后一档 days 为空。"""

    days: Annotated[int, Field(gt=0)] | None = None
    fee: Fee = Field(default_factory=Fee)


class ProductRules(Model):
    """按基金代码、份额类别、生效日期和可用时间确定的规则版本。"""

    fund_code: FundCode
    share_class: Identifier
    version: Identifier
    source: Identifier
    available_at: datetime
    effective_from: date
    effective_until: date | None = None
    calendar_id: Identifier
    cutoff: time = time(15)
    confirmation_days: Annotated[int, Field(ge=0)] = 1
    settlement_days: Annotated[int, Field(ge=0)] = 3
    confirmation_time: time = time(9)
    settlement_time: time = time(9)
    minimum_purchase: NonNegative = Decimal("1")
    daily_purchase_limit: Positive | None = None
    minimum_redemption: NonNegative = ZERO
    minimum_remaining: NonNegative = ZERO
    purchase_suspended: bool = False
    redemption_suspended: bool = False
    purchase_tiers: tuple[PurchaseTier, ...] = (PurchaseTier(),)
    purchase_discount: Rate = Decimal("1")
    redemption_tiers: tuple[RedemptionTier, ...] = (RedemptionTier(),)
    money_quantum: Positive = Decimal("0.01")
    share_quantum: Positive = Decimal("0.01")
    rounding: Literal["ROUND_HALF_UP", "ROUND_DOWN"] = ROUND_HALF_UP
    lot_order: Literal["FIFO", "LIFO"] = "FIFO"
    holding_start: Literal["confirmation", "trade"] = "confirmation"
    data_mode: Literal["synthetic", "actual"] = "synthetic"

    @model_validator(mode="after")
    def validate_rules(self) -> "ProductRules":
        if self.effective_until is not None and self.effective_until < self.effective_from:
            raise ValueError("invalid effective date range")
        if self.settlement_days < self.confirmation_days:
            raise ValueError("settlement must not precede confirmation")
        if self.settlement_days == self.confirmation_days:
            if self.settlement_time < self.confirmation_time:
                raise ValueError("settlement must not precede confirmation")
        if self.cutoff.tzinfo or self.confirmation_time.tzinfo or self.settlement_time.tzinfo:
            raise ValueError("rule times must be local Asia/Shanghai times")
        for values in (
            [tier.upper for tier in self.purchase_tiers],
            [tier.days for tier in self.redemption_tiers],
        ):
            if not values or values[-1] is not None or any(v is None for v in values[:-1]):
                raise ValueError("tiers require exactly one unbounded final tier")
            bounded = [v for v in values if v is not None]
            if bounded != sorted(set(bounded)):
                raise ValueError("tier boundaries must be strictly increasing")
        for quantum in (self.money_quantum, self.share_quantum):
            if quantum.normalize().as_tuple().digits != (1,):
                raise ValueError("quantum must be a power of ten")
        return self


class NAV(Model):
    """已公布单位净值，禁止把估值用于确认。"""

    fund_code: FundCode
    day: date
    value: Positive
    published_at: datetime | None = None
    fetched_at: datetime
    available_at: datetime
    source: Identifier
    version: Identifier
    data_mode: Literal["synthetic", "actual"] = "synthetic"
    estimated: bool = False

    @model_validator(mode="after")
    def validate_availability(self) -> "NAV":
        from zoneinfo import ZoneInfo

        if self.fetched_at.astimezone(ZoneInfo("Asia/Shanghai")).date() < self.day:
            raise ValueError("NAV cannot be fetched before its business date")
        if self.available_at < max(self.published_at or self.fetched_at, self.fetched_at):
            raise ValueError("NAV cannot be available before publication or fetching")
        if (
            self.published_at
            and self.published_at.astimezone(ZoneInfo("Asia/Shanghai")).date() < self.day
        ):
            raise ValueError("NAV cannot be published before its business date")
        return self


class Status(StrEnum):
    CREATED = "CREATED"
    SUBMITTED = "SUBMITTED"
    PENDING_NAV = "PENDING_NAV"
    PENDING_CONFIRMATION = "PENDING_CONFIRMATION"
    PENDING_SETTLEMENT = "PENDING_SETTLEMENT"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"
    FAILED = "FAILED"


class Transition(Model):
    status: Status
    at: datetime
    reason: Identifier


class Allocation(Model):
    lot_id: Identifier
    shares: Positive
    holding_days: int
    cost: NonNegative
    gross: NonNegative = ZERO
    fee: NonNegative = ZERO


class Order(Model):
    """一个申购或赎回申请及其固定规则、净值和完整状态记录。"""

    order_id: Identifier
    fund_code: FundCode
    side: Literal["BUY", "SELL"]
    quantity: Positive
    submitted_at: datetime
    reason: Identifier
    trade_day: date
    confirmation_at: datetime
    settlement_at: datetime
    rules: ProductRules
    status: Status = Status.CREATED
    history: list[Transition] = Field(default_factory=list)
    allocations: list[Allocation] = Field(default_factory=list)
    nav: NAV | None = None
    confirmed_shares: NonNegative = ZERO
    gross: NonNegative = ZERO
    fee: NonNegative = ZERO
    proceeds: NonNegative = ZERO


class Lot(Model):
    """按批次跟踪剩余份额、冻结份额和剩余成本。"""

    lot_id: Identifier
    fund_code: FundCode
    trade_day: date
    holding_since: date
    acquisition_sequence: Annotated[int, Field(ge=0)]
    shares: NonNegative
    frozen_shares: NonNegative = ZERO
    cost: NonNegative

    @model_validator(mode="after")
    def validate_frozen(self) -> "Lot":
        if self.frozen_shares > self.shares:
            raise ValueError("frozen shares exceed lot shares")
        return self


class Dividend(Model):
    """权益登记时固定应得分红，支付前计入应收款。"""

    event_id: Identifier
    fund_code: FundCode
    recorded_at: datetime
    payable_at: datetime
    amount_per_share: Positive
    eligible_shares: Positive
    amount: NonNegative
    mode: Literal["cash", "reinvest"]
    reinvest_day: date
    rules: ProductRules
    source: Identifier
    paid: bool = False
    nav: NAV | None = None
    reinvested_shares: NonNegative = ZERO


class Position(Model):
    fund_code: FundCode
    shares: NonNegative
    available_shares: NonNegative
    frozen_shares: NonNegative
    cost: NonNegative
    nav: NAV
    market_value: NonNegative


class Snapshot(Model):
    """按指定时点可用净值计算的模拟资产快照。"""

    day: date
    at: datetime
    data_mode: Literal["synthetic", "actual"]
    available_cash: NonNegative
    frozen_cash: NonNegative
    unsettled_cash: NonNegative
    dividend_receivable: NonNegative
    contributed: NonNegative
    fees: NonNegative
    positions: list[Position]
    total_assets: NonNegative
    profit: Decimal


class Account(Model):
    """仅模拟账户，无真实资金连接。"""

    account_id: Identifier
    data_mode: Literal["synthetic", "actual"]
    created_at: datetime
    last_event_at: datetime
    revision: int = 0
    initial_cash: NonNegative
    available_cash: NonNegative
    frozen_cash: NonNegative = ZERO
    unsettled_cash: NonNegative = ZERO
    fees: NonNegative = ZERO
    lots: dict[str, Lot] = Field(default_factory=dict)
    orders: dict[str, Order] = Field(default_factory=dict)
    dividends: dict[str, Dividend] = Field(default_factory=dict)
    snapshots: dict[str, Snapshot] = Field(default_factory=dict)
