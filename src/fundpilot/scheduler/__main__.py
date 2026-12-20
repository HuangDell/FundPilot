"""可由 systemd 调用的单账户日频任务命令。"""

import argparse
import json
import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

from fundpilot.scheduler.config import DailyConfig, verify_storage
from fundpilot.scheduler.daily import AlreadyRunning, DailyPipeline


def main() -> None:
    """完成返回 0，数据暂停返回 2，失败返回 1，运行锁冲突返回 75。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    previous_umask = os.umask(0o077)
    handler: RotatingFileHandler | None = None
    try:
        config = DailyConfig.model_validate_json(args.config.read_text(encoding="utf-8"))
        verify_storage(config)
        directory = config.data_dir / "logs"
        directory.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            directory / "paper-daily.log",
            maxBytes=1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logging.getLogger().addHandler(handler)
        logging.getLogger().setLevel(logging.INFO)
        result = DailyPipeline(config).run()
        summary = {key: result[key] for key in ("status", "reason", "day", "attempt_id", "reused")}
        logging.info("daily pipeline %s", json.dumps(summary, ensure_ascii=False))
        print(json.dumps(summary, ensure_ascii=False))
        raise SystemExit({"completed": 0, "paused": 2, "failed": 1}[result["status"]])
    except AlreadyRunning as error:
        print(json.dumps({"status": "busy", "reason": str(error)}))
        raise SystemExit(75) from error
    except Exception as error:
        logging.exception("daily pipeline failed before completion")
        print(json.dumps({"status": "failed", "reason": str(error)}, ensure_ascii=False))
        raise SystemExit(1) from error
    finally:
        os.umask(previous_umask)
        if handler is not None:
            logging.getLogger().removeHandler(handler)
            handler.close()


if __name__ == "__main__":
    main()
