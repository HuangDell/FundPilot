"""本地持久化接口。"""

from fundpilot.storage.sqlite import SQLiteStore, StorageError

__all__ = ["SQLiteStore", "StorageError"]
