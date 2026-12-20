"""成功日报的持久化主动推送，与金融任务和消息回复分别记账。"""

import json
import logging
import time
from collections.abc import Callable
from datetime import datetime
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

from fundpilot.ai.daily import DailyInsightService
from fundpilot.notifications.commands import format_daily_report
from fundpilot.notifications.inbox import Inbox
from fundpilot.scheduler.config import DailyConfig
from fundpilot.simulation.paper import PaperDayReport

LOGGER = logging.getLogger(__name__)
SHANGHAI = ZoneInfo("Asia/Shanghai")


class DailyPublisher:
    """单 worker 每 30 秒检查一次，只发送上海当天成功的实际数据模拟日报。"""

    def __init__(
        self,
        inbox: Inbox,
        config: DailyConfig,
        chat_id: str,
        send: Callable[[str, str, str], None],
        daily_ai: DailyInsightService | None = None,
    ) -> None:
        self.inbox, self.config, self.chat_id, self.send = inbox, config, chat_id, send
        self.daily_ai = daily_ai
        self.next_poll = 0.0
        with inbox.connection() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS daily_outbox (
                chat_id TEXT NOT NULL, day TEXT NOT NULL, content TEXT NOT NULL,
                uuid TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
                attempts INTEGER NOT NULL DEFAULT 0, next_attempt REAL NOT NULL DEFAULT 0,
                created_at REAL NOT NULL, PRIMARY KEY(chat_id, day)
            )""")

    def __call__(self) -> None:
        """网络失败最多三次，重启沿用原文及 UUID，不补发过期报告。"""
        if time.monotonic() < self.next_poll:
            return
        self.next_poll = time.monotonic() + 30
        today = datetime.now(SHANGHAI).date()
        now = time.time()
        path = self.config.report_dir / "pipeline-latest.json"
        if path.exists():
            value = json.loads(path.read_text(encoding="utf-8"))
            if (
                isinstance(value, dict)
                and value.get("status") == "completed"
                and value.get("day") == str(today)
            ):
                report = PaperDayReport.model_validate(value.get("report"))
                if (
                    report.status == "completed"
                    and report.day == today
                    and report.at.astimezone(SHANGHAI).date() == today
                    and report.account_id == "paper"
                    and report.data_mode == "actual"
                    and report.snapshot is not None
                    and report.snapshot.data_mode == "actual"
                ):
                    with self.inbox.connection() as db:
                        exists = db.execute(
                            "SELECT 1 FROM daily_outbox WHERE chat_id=? AND day=?",
                            (self.chat_id, str(today)),
                        ).fetchone()
                    if exists is None:
                        self._enqueue_report(report, now)

        with self.inbox.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            # 飞书 UUID 去重窗口有限，超过十分钟的未确认发送保留为失败待检查。
            db.execute(
                """UPDATE daily_outbox SET status='failed' WHERE status='pending'
                AND (day<>? OR attempts>=3 OR (attempts>0 AND created_at<?))""",
                (str(today), now - 600),
            )
            row = db.execute(
                """SELECT * FROM daily_outbox WHERE chat_id=? AND day=?
                AND status='pending' AND next_attempt<=?""",
                (self.chat_id, str(today), now),
            ).fetchone()
            if row is None:
                return
            # 在发送前消耗尝试次数，崩溃不会绕过次数上限。
            db.execute(
                """UPDATE daily_outbox SET attempts=attempts+1,next_attempt=?
                WHERE chat_id=? AND day=?""",
                (now + 30 * 2 ** row["attempts"], self.chat_id, str(today)),
            )
        try:
            self.send(self.chat_id, row["content"], row["uuid"])
        except Exception:
            LOGGER.warning("飞书日报发送失败，将按有限次数重试")
            if row["attempts"] < 2:
                return
            status = "failed"
        else:
            status = "done"
            LOGGER.info("飞书日报发送成功，业务日 %s", today)
        with self.inbox.connection() as db:
            db.execute(
                "UPDATE daily_outbox SET status=? WHERE chat_id=? AND day=?",
                (status, self.chat_id, str(today)),
            )

    def _enqueue_report(self, report: PaperDayReport, now: float) -> None:
        """先保存模型调用结果，再冻结发送正文，投递重试不再请求模型。"""
        content = format_daily_report(report)
        if self.daily_ai is not None:
            try:
                insight = self.daily_ai.analyze(report)
            except Exception:
                LOGGER.warning("AI 记录不可用，继续发送基础模拟日报")
                insight = None
            if insight:
                content += "\n\n" + insight
            elif self.daily_ai is not None:
                content += "\n\nAI 解读本次不可用，以上为程序生成的模拟日报。"
        if len(json.dumps({"text": content}, ensure_ascii=False).encode()) > 20000:
            content = format_daily_report(report) + "\nAI 解读超过消息长度限制，本次跳过。"
        key = str(uuid5(NAMESPACE_URL, f"fundpilot/daily/{self.chat_id}/{report.day}"))
        with self.inbox.connection() as db:
            db.execute(
                """INSERT OR IGNORE INTO daily_outbox
                (chat_id,day,content,uuid,created_at) VALUES(?,?,?,?,?)""",
                (self.chat_id, str(report.day), content, key, now),
            )
