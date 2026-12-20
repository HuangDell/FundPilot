"""飞书配置与本地凭证，凭证不出现在配置表示中。"""

import stat
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from fundpilot.ai.config import DailyAIConfig


class FeishuSecrets(BaseSettings):
    """凭证由受限本地文件或环境变量提供。"""

    model_config = SettingsConfigDict(env_prefix="FEISHU_", extra="ignore")
    app_id: str = Field(pattern=r"^cli_[A-Za-z0-9]+$")
    app_secret: SecretStr = Field(min_length=1)
    bot_open_id: str = Field(pattern=r"^ou_[A-Za-z0-9]+$")
    bind_code: SecretStr = Field(min_length=8)


class FeishuConfig(BaseModel):
    """普通配置不包含凭证，群聊和私聊共用命令与使用者绑定。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    storage_root: Path
    data_dir: Path
    daily_config: Path
    credentials_file: Path
    daily_chat_id: str | None = Field(default=None, pattern=r"^oc_[A-Za-z0-9]+$")
    daily_ai: DailyAIConfig | None = None
    inbox_limit: int = Field(default=100, ge=1, le=1000)

    @model_validator(mode="after")
    def paths(self) -> "FeishuConfig":
        for path in (self.storage_root, self.data_dir, self.daily_config, self.credentials_file):
            if not path.is_absolute():
                raise ValueError("configuration paths must be absolute")
            if not path.resolve().is_relative_to(self.storage_root.resolve()):
                raise ValueError("configuration path escapes storage_root")
        if self.daily_ai is not None:
            path = self.daily_ai.credentials_file
            if not path.is_absolute() or not path.resolve().is_relative_to(
                self.storage_root.resolve()
            ):
                raise ValueError("AI credentials path escapes storage_root")
        return self

    def secrets(self) -> FeishuSecrets:
        """拒绝其他用户可读的凭证文件。"""
        if stat.S_IMODE(self.credentials_file.stat().st_mode) & 0o077:
            raise ValueError("credentials file must have permissions 0600")
        return FeishuSecrets(_env_file=self.credentials_file)  # type: ignore[call-arg]

    @property
    def database(self) -> Path:
        """事件状态独立保存，不向金融数据库新增表。"""
        return self.data_dir / "database" / "feishu.sqlite3"
