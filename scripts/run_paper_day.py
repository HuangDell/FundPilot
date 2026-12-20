"""执行一次持久化的 P5 日频模拟，不调用真实交易接口。"""

from __future__ import annotations

import argparse
import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from fundpilot.backtesting.fund import load_fund_navs
from fundpilot.simulation import (
    DailyPaperRunner,
    FundCalendar,
    ProductRules,
    SimulationEngine,
    SimulationError,
    SimulationRepository,
)
from fundpilot.storage.market import MarketRepository
from fundpilot.storage.sqlite import SQLiteStore
from fundpilot.strategies.baseline import BuyAndHoldStrategy, CashStrategy, FixedDcaStrategy
from fundpilot.strategies.models import Strategy

TZ = ZoneInfo("Asia/Shanghai")


def run(args: argparse.Namespace) -> dict[str, object]:
    """从本地数据仓库读取历史净值，按显式规则和估值日期运行单日任务。"""
    at = datetime.fromisoformat(args.at)
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError("--at must include an ISO 8601 timezone offset")
    bundle = json.loads(args.rules.read_text(encoding="utf-8"))
    calendar = FundCalendar.model_validate(bundle["calendar"])
    rules = ProductRules.model_validate(bundle["rules"])
    if rules.fund_code != args.symbol:
        raise ValueError("fund code differs from rule bundle")
    if calendar.data_mode != rules.data_mode:
        raise ValueError("rule and calendar data modes must match")
    if args.strategy in {"buy-hold", "dca"} and args.valuation_date is None:
        raise ValueError("--valuation-date is required for investment strategies")
    strategy: Strategy
    if args.strategy == "cash":
        strategy = CashStrategy()
    elif args.strategy == "buy-hold":
        strategy = BuyAndHoldStrategy(args.symbol)
    else:
        strategy = FixedDcaStrategy(args.symbol, Decimal(args.amount), args.interval)
    expected = {args.symbol: args.valuation_date} if args.valuation_date else {}
    with SQLiteStore(args.database) as store:
        market = MarketRepository(store)
        navs = load_fund_navs(
            market,
            [args.symbol],
            calendar.covered_from,
            min(calendar.covered_until, at.astimezone(TZ).date()),
            as_of=at,
        )
        repository = SimulationRepository(store)
        engine = SimulationEngine(repository, [calendar], [rules])
        try:
            account = repository.get(args.account)
        except SimulationError as error:
            if str(error) != "unknown simulation account":
                raise
            account = engine.create_account(
                args.account,
                Decimal(args.initial_cash),
                at,
                data_mode=rules.data_mode,
            )
        if account.initial_cash != Decimal(args.initial_cash):
            raise ValueError("initial cash differs from persistent account configuration")
        if account.data_mode != rules.data_mode or calendar.data_mode != rules.data_mode:
            raise ValueError("account, rule and calendar data modes must match")
        runner = DailyPaperRunner(
            engine,
            repository,
            args.report_dir,
            assumptions=tuple(bundle.get("assumptions", ())),
        )
        report = runner.run(args.account, strategy, at, navs, expected)
        return report.model_dump(mode="json")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=Path("data/database/fundpilot.sqlite3"))
    parser.add_argument("--rules", type=Path, required=True, help="fund rule bundle JSON")
    parser.add_argument("--account", required=True)
    parser.add_argument("--symbol", required=True)
    parser.add_argument("--at", required=True, help="ISO 8601 timestamp with timezone")
    parser.add_argument("--valuation-date", type=date.fromisoformat)
    parser.add_argument("--strategy", choices=("cash", "buy-hold", "dca"), required=True)
    parser.add_argument("--initial-cash", default="1000")
    parser.add_argument("--amount", default="100")
    parser.add_argument("--interval", type=int, default=1)
    parser.add_argument("--report-dir", type=Path, default=Path("data/reports/paper"))
    args = parser.parse_args()
    print(json.dumps(run(args), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
