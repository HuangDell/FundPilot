"""应用配置。"""

from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """从环境变量读取的应用配置。"""

    model_config = SettingsConfigDict(env_prefix="FUNDPILOT_", env_file=".env", extra="ignore")

    app_name: str = "FundPilot"
    environment: str = "development"
    timezone: str = "Asia/Shanghai"
    data_dir: Path = Field(default=Path("data"))
    log_level: str = "INFO"

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except Exception as exc:
            raise ValueError(f"invalid timezone: {value}") from exc
        return value

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, value: str) -> str:
        value = value.upper()
        if value not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError(f"invalid log level: {value}")
        return value

    def business_timezone(self) -> ZoneInfo:
        """返回业务时区对象。"""
        return ZoneInfo(self.timezone)
