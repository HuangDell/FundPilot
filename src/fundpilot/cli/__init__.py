"""命令行入口。"""

import argparse

from fundpilot import __version__
from fundpilot.core.config import Settings
from fundpilot.core.context import ApplicationContext


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="FundPilot 基金量化研究平台")
    parser.add_argument("command", choices=("version", "init", "config", "doctor"))
    args = parser.parse_args(arguments)
    if args.command == "version":
        print(__version__)
        return
    settings = Settings()
    if args.command == "config":
        print(settings.model_dump_json(indent=2))
        return
    context = ApplicationContext.create(settings)
    try:
        if args.command == "doctor":
            print(f"配置有效: {settings.environment}")
            print(f"数据库健康: {context.store.healthcheck()}")
            return
        print(f"已初始化数据目录: {settings.data_dir}")
        print(f"数据库: {context.store.path}")
    finally:
        context.close()


app = main
