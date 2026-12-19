"""轻量 SQLite 存储基础设施。

该模块只负责连接、迁移和事务边界。金融业务表将在后续阶段逐步增加。
"""

import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from fundpilot.core.exceptions import FundPilotError


class StorageError(FundPilotError):
    """本地存储操作失败。"""


_SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS app_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class SQLiteStore:
    """带显式事务的 SQLite 数据库连接。"""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._connection: sqlite3.Connection | None = None

    def connect(self) -> "SQLiteStore":
        """打开连接并应用基础 schema。"""
        if self._connection is not None:
            return self
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(self.path)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(_SCHEMA)
            connection.commit()
            self._connection = connection
            return self
        except sqlite3.Error as exc:
            raise StorageError(f"cannot open database: {self.path}") from exc

    @property
    def connection(self) -> sqlite3.Connection:
        """返回已打开连接。"""
        if self._connection is None:
            raise StorageError("database is not connected")
        return self._connection

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """执行一个可回滚事务。"""
        connection = self.connection
        try:
            yield connection
            connection.commit()
        except sqlite3.Error as exc:
            connection.rollback()
            raise StorageError("database transaction failed") from exc
        except BaseException:
            connection.rollback()
            raise

    def execute(self, sql: str, parameters: Sequence[object] = ()) -> sqlite3.Cursor:
        """执行单条 SQL，并由调用者决定提交时机。"""
        try:
            return self.connection.execute(sql, parameters)
        except sqlite3.Error as exc:
            raise StorageError("database query failed") from exc

    def healthcheck(self) -> bool:
        """执行本地数据库健康检查。"""
        try:
            row = self.connection.execute("SELECT 1").fetchone()
            return row is not None and int(row[0]) == 1
        except sqlite3.Error as exc:
            raise StorageError("database healthcheck failed") from exc

    def close(self) -> None:
        """关闭连接。"""
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def __enter__(self) -> "SQLiteStore":
        return self.connect()

    def __exit__(self, *_: object) -> None:
        self.close()
