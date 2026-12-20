"""有界持久化消息队列和单使用者绑定，不接触金融账户写入。"""

import secrets
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class IncomingMessage:
    """已校验的文本消息。"""

    message_id: str
    sender_id: str
    chat_id: str
    text: str


class Inbox:
    """SDK 回调只保存任务，发送由单个后台 worker 执行。"""

    def __init__(self, path: Path, bind_code: str, limit: int = 100):
        self.path, self.bind_code, self.limit = path, bind_code, limit
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS owner (id INTEGER PRIMARY KEY CHECK(id=1), user TEXT);
                CREATE TABLE IF NOT EXISTS inbox (
                    message_id TEXT PRIMARY KEY, chat_id TEXT NOT NULL, command TEXT NOT NULL,
                    response TEXT, status TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0, next_attempt REAL NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL
                );
            """)
            db.execute("UPDATE inbox SET status='pending' WHERE status='sending'")

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """每次使用独立连接，SDK 回调与 worker 不共享连接。"""
        db = sqlite3.connect(self.path, timeout=0.25)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def enqueue(self, message: IncomingMessage) -> bool:
        """只接受已绑定使用者，首次用本地一次性绑定码绑定。"""
        if len(message.text) > 2000:
            return False
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute(
                "SELECT 1 FROM inbox WHERE message_id=?", (message.message_id,)
            ).fetchone():
                return False
            owner = db.execute("SELECT user FROM owner WHERE id=1").fetchone()
            binding = secrets.compare_digest(
                message.text.encode(), f"绑定 {self.bind_code}".encode()
            )
            if owner is None and not binding:
                return False
            if owner is not None and owner[0] != message.sender_id:
                return False
            count = db.execute(
                "SELECT COUNT(*) FROM inbox WHERE status IN ('pending', 'sending')"
            ).fetchone()[0]
            if count >= self.limit:
                raise RuntimeError("inbox full")
            if owner is None:
                db.execute("INSERT INTO owner VALUES (1, ?)", (message.sender_id,))
            # 绑定口令不进入消息数据库。
            command = "帮助" if binding else message.text
            db.execute(
                """INSERT INTO inbox(message_id,chat_id,command,created_at)
                VALUES(?,?,?,?)""",
                (message.message_id, message.chat_id, command, time.time()),
            )
            return True

    def take(self) -> dict[str, object] | None:
        """取出一条待处理消息，同一服务只有一个发送 worker。"""
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                """SELECT * FROM inbox WHERE status='pending' AND next_attempt<=?
                ORDER BY created_at LIMIT 1""",
                (time.time(),),
            ).fetchone()
            if row is None:
                return None
            db.execute(
                "UPDATE inbox SET status='sending', attempts=attempts+1 WHERE message_id=?",
                (row["message_id"],),
            )
            return dict(row)

    def response(self, message_id: str, response: str) -> None:
        """保存回复，重试复用相同文字和发送 UUID。"""
        with self.connection() as db:
            db.execute("UPDATE inbox SET response=? WHERE message_id=?", (response, message_id))

    def finish(self, message_id: str, success: bool) -> None:
        """最多尝试三次，保留失败状态，已结束消息保留七天去重。"""
        with self.connection() as db:
            row = db.execute(
                "SELECT attempts FROM inbox WHERE message_id=?", (message_id,)
            ).fetchone()
            if row is None:
                raise ValueError("unknown message")
            status = "done" if success else "failed" if row[0] >= 3 else "pending"
            db.execute(
                "UPDATE inbox SET status=?,next_attempt=? WHERE message_id=?",
                (status, time.time() + 5 * 2 ** row[0], message_id),
            )
            db.execute(
                "DELETE FROM inbox WHERE status IN ('done','failed') AND created_at<?",
                (time.time() - 7 * 86400,),
            )
