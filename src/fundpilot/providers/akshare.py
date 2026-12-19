"""AKShare 适配器，在独立子进程内执行可强制终止的网络请求。"""

import json
import subprocess
import sys
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

from fundpilot.ingestion.models import Observation, Request
from fundpilot.providers.market import ProviderError


class AKShareProvider:
    """东方财富净值、交易日历与新浪或腾讯指数日行情。"""

    def __init__(self, index_source: Literal["sina", "tx"] = "sina", timeout: float = 45) -> None:
        if index_source not in {"sina", "tx"} or timeout <= 0:
            raise ValueError("invalid AKShare configuration")
        self.index_source = index_source
        self.timeout = timeout
        self.name = f"akshare-{index_source}"

    def fetch(self, request: Request) -> list[Observation]:
        """执行有界调用，获取时间为整个响应实际收到的时间。"""
        if self.index_source == "tx" and request.dataset != "index_daily":
            raise ProviderError("secondary source supports index_daily only")
        try:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "fundpilot.providers.akshare",
                    request.model_dump_json(),
                    self.index_source,
                ],
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            raise ProviderError("AKShare request timed out or worker unavailable") from exc
        if result.returncode:
            raise ProviderError(
                "AKShare worker failed, inspect source availability and dependencies"
            )
        try:
            records = json.loads(result.stdout)
            if not isinstance(records, list):
                raise ValueError("expected a record list")
            fetched = datetime.now(ZoneInfo("Asia/Shanghai"))
            return [
                Observation(
                    dataset=request.dataset,
                    symbol=request.symbol,
                    day=row["day"],
                    values=row["values"],
                    source=self.name,
                    fetched_at=fetched,
                    available_at=fetched,
                )
                for row in records
            ]
        except (ValueError, KeyError, TypeError) as exc:
            raise ProviderError("invalid AKShare response") from exc


def _worker(request: Request, source: str) -> None:
    import akshare as ak  # type: ignore[import-untyped]

    if request.dataset == "fund_nav":
        frame = ak.fund_open_fund_info_em(symbol=request.symbol, indicator="单位净值走势")
        fields = {"nav": "单位净值"}
        day_field = "净值日期"
    elif request.dataset == "trading_calendar":
        frame = ak.calendar_trade_date_hist_sina()
        fields = {}
        day_field = "trade_date"
    else:
        function = ak.index_zh_daily_sina if source == "sina" else ak.index_zh_daily_tx
        frame = function(symbol=request.symbol)
        fields = {name: name for name in ("open", "high", "low", "close")}
        day_field = "date"
    rows = []
    for record in frame.to_dict(orient="records"):
        day = str(record[day_field])[:10]
        if str(request.start) <= day <= str(request.end):
            values = {key: str(record[column]) for key, column in fields.items()}
            if not fields:
                values = {"is_open": "1"}
            rows.append({"day": day, "values": values})
    print(json.dumps(rows, allow_nan=False))


if __name__ == "__main__":
    _worker(Request.model_validate_json(sys.argv[1]), sys.argv[2])
