"""日报 AI 的独立配置与受限凭据。"""

import logging
import stat
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from fundpilot.ai.daily import DailyInsightService, OpenAICompatibleProvider

LOGGER = logging.getLogger(__name__)


class AISecrets(BaseSettings):
    """第三方 OpenAI 兼容服务密钥。"""

    model_config = SettingsConfigDict(env_prefix="AI_", extra="ignore")
    api_key: SecretStr = Field(min_length=1)


class DailyAIConfig(BaseModel):
    """默认关闭；缺少 URL、模型或密钥时不调用外部服务。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    enabled: bool = False
    api_url: str | None = None
    api_mode: Literal["responses", "chat_completions"] = "chat_completions"
    model: str | None = None
    supports_json_schema: bool = True
    credentials_file: Path
    reasoning_effort: Literal["none", "low", "medium", "high"] = "none"
    timeout: float = Field(default=30, gt=0, le=60)

    @field_validator("api_url")
    @classmethod
    def secure_api_url(cls, value: str | None) -> str | None:
        if value is None or not value:
            return value
        from urllib.parse import urlsplit

        parsed = urlsplit(value)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("api_url must be an HTTPS endpoint without embedded credentials")
        if parsed.query or parsed.fragment:
            raise ValueError("api_url must not contain query parameters or a fragment")
        return value

    @field_validator("model")
    @classmethod
    def valid_model(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return value
        if len(value) > 100 or any(
            char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-"
            for char in value
        ):
            raise ValueError("invalid model identifier")
        return value

    def load_key(self) -> str:
        """不接收全局可读的凭证文件。"""
        if not self.credentials_file.is_file():
            raise ValueError("OpenAI credentials file is missing")
        if stat.S_IMODE(self.credentials_file.stat().st_mode) & 0o077:
            raise ValueError("OpenAI credentials file must have permissions 0600")
        secrets = AISecrets(_env_file=self.credentials_file)  # type: ignore[call-arg]
        return secrets.api_key.get_secret_value()

    def build_service(self, data_dir: Path) -> DailyInsightService | None:
        """配置或凭据不可用时显式降级，飞书只读及原始日报继续工作。"""
        if not self.enabled or not self.api_url or not self.model:
            return None
        try:
            provider = OpenAICompatibleProvider(
                self.load_key(),
                self.api_url,
                self.model,
                self.api_mode,
                self.timeout,
                self.reasoning_effort,
                self.supports_json_schema,
            )
            return DailyInsightService(data_dir / "database" / "ai.sqlite3", provider)
        except Exception:
            LOGGER.warning("AI 配置或凭据不可用，保留基础模拟日报推送")
            return None
