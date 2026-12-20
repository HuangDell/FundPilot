"""独立飞书消息服务，不修改采集调度或模拟账户。"""

import argparse
import fcntl
import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

from fundpilot.notifications.commands import ReadOnlyCommands
from fundpilot.notifications.config import FeishuConfig
from fundpilot.notifications.feishu import connect
from fundpilot.notifications.inbox import Inbox
from fundpilot.scheduler.config import DailyConfig, verify_storage


def main() -> None:
    """加载受限本地凭证并维持飞书连接，异常仅输出固定诊断。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        config = FeishuConfig.model_validate_json(args.config.read_text())
        daily = DailyConfig.model_validate_json(config.daily_config.read_text())
        if daily.storage_root != config.storage_root or daily.data_dir != config.data_dir:
            raise ValueError("feishu and daily storage configurations must match")
        verify_storage(daily)
        log_dir = config.data_dir / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            log_dir / "feishu.log", maxBytes=1024 * 1024, backupCount=3, encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logging.basicConfig(level=logging.INFO, handlers=[handler])
        with (log_dir / "feishu.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            secrets = config.secrets()
            inbox = Inbox(config.database, secrets.bind_code.get_secret_value(), config.inbox_limit)
            logging.info("飞书消息服务启动，群聊与私聊共用只读命令")
            daily_ai = config.daily_ai.build_service(config.data_dir) if config.daily_ai else None
            connect(secrets, inbox, ReadOnlyCommands(daily), config.daily_chat_id, daily_ai)
    except KeyboardInterrupt:
        logging.info("飞书消息服务停止")
    except Exception as error:
        # Pydantic 校验详情或 SDK 异常可能包含凭证，禁止输出异常内容。
        logging.error("飞书消息服务启动或运行失败，错误类型 %s", type(error).__name__)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
