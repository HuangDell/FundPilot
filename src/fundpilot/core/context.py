"""应用运行时上下文。"""

from dataclasses import dataclass

from fundpilot.core.config import Settings
from fundpilot.core.logging import configure_logging
from fundpilot.core.paths import ensure_data_directories
from fundpilot.storage import SQLiteStore


@dataclass
class ApplicationContext:
    """集中管理配置、日志、目录和数据库资源。"""

    settings: Settings
    store: SQLiteStore

    @classmethod
    def create(cls, settings: Settings | None = None) -> "ApplicationContext":
        """创建并初始化应用上下文。"""
        settings = settings or Settings()
        configure_logging(settings.log_level)
        ensure_data_directories(settings.data_dir)
        store = SQLiteStore(settings.data_dir / "database" / "fundpilot.sqlite3").connect()
        return cls(settings=settings, store=store)

    def close(self) -> None:
        """释放应用资源。"""
        self.store.close()
