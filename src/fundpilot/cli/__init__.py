"""命令行入口。"""

import argparse

from fundpilot import __version__
from fundpilot.core.config import Settings
from fundpilot.core.logging import configure_logging
from fundpilot.core.paths import ensure_data_directories


def main() -> None:
    parser = argparse.ArgumentParser(description="FundPilot 基金量化研究平台")
    parser.add_argument("command", choices=("version", "init"))
    args = parser.parse_args()
    if args.command == "version":
        print(__version__)
        return
    settings = Settings()
    configure_logging(settings.log_level)
    ensure_data_directories(settings.data_dir)
    print(f"已初始化数据目录: {settings.data_dir}")


app = main
