"""命令行入口。"""

import argparse
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fundpilot import __version__
from fundpilot.core.config import Settings
from fundpilot.core.context import ApplicationContext


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="FundPilot 基金量化研究平台")
    parser.add_argument("command", choices=("version", "init", "config", "doctor", "collect"))
    parser.add_argument("--universe", type=Path, default=Path("configs/universe.json"))
    parser.add_argument("--timeout", type=float, default=45)
    parser.add_argument("--end", type=date.fromisoformat, default=None)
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
        if args.command == "collect":
            from fundpilot.ingestion.models import Universe
            from fundpilot.ingestion.service import IngestionService
            from fundpilot.providers.akshare import AKShareProvider
            from fundpilot.providers.market import ProviderClient
            from fundpilot.storage.market import MarketRepository

            universe = Universe.model_validate_json(args.universe.read_text(encoding="utf-8"))
            client = ProviderClient(
                [
                    AKShareProvider(timeout=args.timeout),
                    AKShareProvider("tx", timeout=args.timeout),
                ]
            )
            service = IngestionService(MarketRepository(context.store), client)
            end = args.end or datetime.now(ZoneInfo("Asia/Shanghai")).date()
            results = service.daily(universe, end)
            for symbol, count, report in results:
                print(f"{symbol} 新增版本 {count}，质量评分 {report.score}，可用 {report.ready}")
                for kind, detail in report.events:
                    print(f"  {kind} {detail}")
            if any(not report.ready for _, _, report in results):
                raise SystemExit(2)
            return
        if args.command == "doctor":
            print(f"配置有效: {settings.environment}")
            print(f"数据库健康: {context.store.healthcheck()}")
            return
        print(f"已初始化数据目录: {settings.data_dir}")
        print(f"数据库: {context.store.path}")
    finally:
        context.close()


app = main
