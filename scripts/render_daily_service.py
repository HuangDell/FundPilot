"""生成待核验的 systemd 服务单元和定时器，不自动安装或启用。"""

import argparse
import os
import pwd
from pathlib import Path

from fundpilot.scheduler.config import DailyConfig, verify_storage
from fundpilot.scheduler.systemd import render_units


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("configs/daily.json"))
    parser.add_argument("--output", type=Path, default=Path("data/processed/systemd"))
    args = parser.parse_args()
    config = DailyConfig.model_validate_json(args.config.read_text(encoding="utf-8"))
    verify_storage(config)
    args.output.mkdir(parents=True, exist_ok=True)
    units = render_units(
        config,
        args.config.resolve(),
        Path(__file__).resolve().parents[1],
        pwd.getpwuid(os.getuid()).pw_name,
    )
    for name, text in units.items():
        path = args.output / name
        path.write_text(text, encoding="utf-8")
        print(path)


if __name__ == "__main__":
    main()
