"""生成飞书常驻服务文件，不自动安装或启用。"""

import argparse
import os
import pwd
from pathlib import Path

from fundpilot.notifications.config import FeishuConfig
from fundpilot.notifications.systemd import render_service
from fundpilot.scheduler.config import DailyConfig, verify_storage


def main() -> None:
    """检查 SSD 后输出不含凭证的 systemd 服务单元。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("data/processed/systemd"))
    args = parser.parse_args()
    config = FeishuConfig.model_validate_json(args.config.read_text(encoding="utf-8"))
    daily = DailyConfig.model_validate_json(config.daily_config.read_text(encoding="utf-8"))
    if daily.storage_root != config.storage_root or daily.data_dir != config.data_dir:
        raise ValueError("feishu and daily storage configurations must match")
    verify_storage(daily)
    args.output.mkdir(parents=True, exist_ok=True)
    path = args.output / "fundpilot-feishu.service"
    path.write_text(
        render_service(
            config,
            args.config.resolve(),
            Path(__file__).resolve().parents[1],
            pwd.getpwuid(os.getuid()).pw_name,
        ),
        encoding="utf-8",
    )
    print(path)


if __name__ == "__main__":
    main()
