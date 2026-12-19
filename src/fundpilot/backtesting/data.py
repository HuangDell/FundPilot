"""将已保存日频数据转换为回测输入，保留可用时间约束。"""

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from fundpilot.backtesting.models import BacktestPoint
from fundpilot.ingestion.models import Dataset, Observation
from fundpilot.storage.market import MarketRepository
from fundpilot.strategies.models import Price

SHANGHAI = ZoneInfo("Asia/Shanghai")


def observations_to_points(
    observations: list[Observation], *, decision_clock: time = time(23, 59)
) -> list[BacktestPoint]:
    """按业务日期合并观察值，缺少 NAV 的日期不会被填零。"""
    grouped: dict[date, dict[str, Price]] = {}
    for observation in observations:
        key = "nav" if observation.dataset == "fund_nav" else "close"
        if key not in observation.values:
            raise ValueError(f"observation missing {key}")
        price = Price(
            symbol=observation.symbol,
            day=observation.day,
            value=observation.values[key],
            available_at=observation.available_at,
        )
        grouped.setdefault(observation.day, {})[observation.symbol] = price
    return [
        BacktestPoint(day=day, at=datetime.combine(day, decision_clock, SHANGHAI), prices=prices)
        for day, prices in sorted(grouped.items())
    ]


def load_points(
    repository: MarketRepository,
    symbols: list[str],
    start: date,
    end: date,
    *,
    as_of: datetime,
    dataset: Dataset = "fund_nav",
) -> list[BacktestPoint]:
    """加载截止时点可见的原始版本，数据不足时返回相应缺口而不补值。"""
    if dataset not in {"fund_nav", "index_daily"}:
        raise ValueError("backtest dataset must be fund_nav or index_daily")
    observations: list[Observation] = []
    for symbol in symbols:
        rows = repository.query(dataset, symbol, as_of)
        observations.extend(row for row in rows if start <= row.day <= end)
    return observations_to_points(observations)
