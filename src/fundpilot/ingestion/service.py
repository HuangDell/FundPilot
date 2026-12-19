"""可重跑的日频采集与质量审计。"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fundpilot.ingestion.models import Dataset, Request, Universe
from fundpilot.ingestion.quality import QualityReport, inspect
from fundpilot.providers.market import ProviderClient
from fundpilot.storage.market import MarketRepository


class IngestionService:
    """按单数据集、单标的原子提交，失败后从持久化进度重跑。"""

    def __init__(self, repository: MarketRepository, client: ProviderClient):
        self.repository = repository
        self.client = client

    def collect(
        self, request: Request, *, expected_days: set[date] | None = None
    ) -> tuple[int, QualityReport]:
        """获取并审计一个批次，错误落库后继续向调用方抛出。"""
        job = self.repository.begin(request, datetime.now(ZoneInfo("Asia/Shanghai")))
        self.client.health = []
        rows = []
        try:
            rows = self.client.fetch(request)
            report = inspect(rows, expected_days=expected_days)
            count = self.repository.finish(
                job,
                rows,
                report.events,
                self._health(),
                at=datetime.now(ZoneInfo("Asia/Shanghai")),
                quarantine=report.quarantine,
            )
            return count, report
        except Exception as exc:
            # finish 若失败则事务已回滚，已有金融历史不会被覆盖。
            self.repository.finish(
                job,
                [],
                [("collection_failed", type(exc).__name__)],
                self._health(),
                at=datetime.now(ZoneInfo("Asia/Shanghai")),
                error=str(exc),
            )
            raise

    def _health(self) -> list[tuple[str, bool, float, str | None]]:
        return [(h.provider, h.success, h.seconds, h.error) for h in self.client.health]

    def daily(self, universe: Universe, end: date) -> list[tuple[str, int, QualityReport]]:
        """串行更新，重叠窗口发现近期修订，完整回填可另行指定 Request。"""
        results = []
        calendar_request = Request(
            dataset="trading_calendar", symbol="CN", start=universe.start, end=end
        )
        count, report = self.collect(calendar_request, expected_days=set())
        results.append(("CN", count, report))
        calendar = self.repository.query(
            "trading_calendar", "CN", datetime.now(ZoneInfo("Asia/Shanghai"))
        )
        days = {row.day for row in calendar}
        groups: list[tuple[Dataset, list[str]]] = [
            ("fund_nav", universe.funds),
            ("index_daily", universe.indices),
        ]
        for dataset, symbols in groups:
            for symbol in symbols:
                last = self.repository.latest_day(dataset, symbol)
                start = (
                    max(universe.start, last - timedelta(days=universe.overlap_days))
                    if last
                    else universe.start
                )
                request = Request(dataset=dataset, symbol=symbol, start=start, end=end)
                expected = {day for day in days if start <= day <= end}
                # 来源日历未覆盖到请求结束时，不能宣称已验证完整性。
                covered = bool(days) and max(days) >= end
                count, report = self.collect(request, expected_days=expected if covered else None)
                results.append((symbol, count, report))
        return results
