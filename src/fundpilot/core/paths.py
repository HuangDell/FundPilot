"""项目目录管理。"""

from pathlib import Path


DEFAULT_DATA_SUBDIRECTORIES = ("raw", "processed", "database", "reports", "backups", "logs")


def ensure_data_directories(data_dir: Path) -> None:
    """创建本地数据目录。"""
    for name in DEFAULT_DATA_SUBDIRECTORIES:
        (data_dir / name).mkdir(parents=True, exist_ok=True)
