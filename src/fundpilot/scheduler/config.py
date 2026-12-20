"""原生日频任务的显式配置和 SSD 检查。"""

import shutil
from datetime import date, time
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class DailyConfig(BaseModel):
    """一个部署只管理一个模拟账户，不提供账户列表或账户接入参数。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    storage_root: Path
    data_dir: Path
    symbol: str = Field(pattern=r"^[0-9]{6}$")
    index_symbol: str = Field(default="sh000300", pattern=r"^[A-Za-z0-9]+$")
    start: date = date(2016, 1, 1)
    overlap_days: int = Field(default=14, ge=1, le=366)
    initial_cash: Decimal = Field(default=Decimal("1000"), gt=0, allow_inf_nan=False)
    strategy: Literal["cash", "buy-hold", "dca"] = "dca"
    amount: Decimal = Field(default=Decimal("100"), gt=0, allow_inf_nan=False)
    interval: int = Field(default=5, ge=1)
    confirmation_days: int = Field(ge=0)
    settlement_days: int = Field(ge=0)
    cutoff: time
    timeout: float = Field(default=45, gt=0, le=120)
    rule_timeout: float = Field(default=120, gt=0, le=300)
    min_free_mb: int = Field(default=256, ge=1)
    on_calendar: str = "*-*-* 21..23:00,30:00 Asia/Shanghai"

    @field_validator("initial_cash", "amount", mode="before")
    @classmethod
    def reject_float_money(cls, value: object) -> object:
        """金额配置使用十进制字符串，避免先经过二进制浮点。"""
        if isinstance(value, float):
            raise ValueError("money must use decimal strings instead of floats")
        return value

    @model_validator(mode="after")
    def validate_configuration(self) -> "DailyConfig":
        if not self.storage_root.is_absolute() or not self.data_dir.is_absolute():
            raise ValueError("storage_root and data_dir must be absolute")
        if not self.data_dir.resolve().is_relative_to(self.storage_root.resolve()):
            raise ValueError("data_dir must be inside storage_root")
        if self.cutoff.tzinfo is not None:
            raise ValueError("cutoff is a local Asia/Shanghai time")
        if any(character in self.on_calendar for character in "\r\n\x00"):
            raise ValueError("on_calendar must be a single systemd calendar expression")
        return self

    @property
    def database(self) -> Path:
        """返回本部署唯一数据库路径。"""
        return self.data_dir / "database" / "paper.sqlite3"

    @property
    def report_dir(self) -> Path:
        """返回单账户日报目录。"""
        return self.data_dir / "reports" / "paper"

    def account_configuration(self) -> str:
        """资金、策略与产品假设在账户建立后固定，避免悄悄改变实验条件。"""
        fields = {
            "symbol",
            "initial_cash",
            "strategy",
            "amount",
            "interval",
            "confirmation_days",
            "settlement_days",
            "cutoff",
        }
        return self.model_dump_json(include=fields)


def verify_storage(config: DailyConfig) -> None:
    """在创建数据目录前检查挂载、同一文件系统和可用容量，禁止静默回退。"""
    root = config.storage_root.resolve()
    if not root.is_mount():
        raise OSError(f"configured storage_root is not mounted: {root}")
    for path in (
        config.database,
        config.report_dir,
        config.data_dir / "processed" / "paper",
        config.data_dir / "logs",
    ):
        resolved = path.resolve()
        if not resolved.is_relative_to(root):
            raise OSError("data path escapes configured storage_root")
        parent = resolved
        while not parent.exists():
            parent = parent.parent
        if parent.stat().st_dev != root.stat().st_dev:
            raise OSError("data path is on a different filesystem")
    if shutil.disk_usage(root).free < config.min_free_mb * 1024 * 1024:
        raise OSError("insufficient free space on configured storage")
