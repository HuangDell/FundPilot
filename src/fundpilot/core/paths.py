"""项目目录管理。"""

from pathlib import Path

DEFAULT_DATA_SUBDIRECTORIES = ("raw", "processed", "database", "reports", "backups", "logs")


def ensure_data_directories(data_dir: Path) -> None:
    """创建本地数据目录。"""
    for name in DEFAULT_DATA_SUBDIRECTORIES:
        (data_dir / name).mkdir(parents=True, exist_ok=True)


def resolve_data_path(data_dir: Path, *parts: str) -> Path:
    """生成数据目录下的路径，并拒绝路径穿越。"""
    root = data_dir.resolve()
    candidate = root.joinpath(*parts).resolve()
    if candidate != root and root not in candidate.parents:
        raise ValueError("path escapes data directory")
    return candidate
