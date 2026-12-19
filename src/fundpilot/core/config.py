"""应用配置。"""

from pathlib import Path

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    """从环境变量读取的基础配置。"""

    app_name: str = os.getenv("FUNDPILOT_APP_NAME", "FundPilot")
    environment: str = os.getenv("FUNDPILOT_ENVIRONMENT", "development")
    timezone: str = os.getenv("FUNDPILOT_TIMEZONE", "Asia/Shanghai")
    data_dir: Path = Path(os.getenv("FUNDPILOT_DATA_DIR", "data"))
    log_level: str = os.getenv("FUNDPILOT_LOG_LEVEL", "INFO")
