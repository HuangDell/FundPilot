"""来源无关接口、串行限频重试及有限期缓存。"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from fundpilot.ingestion.models import Observation, Request

logger = logging.getLogger(__name__)


class ProviderError(Exception):
    """来源失败，禁止用零值或过期缓存替代。"""


class DataProvider(Protocol):
    """Provider 必须自行保证单次 fetch 的硬超时。"""

    name: str

    def fetch(self, request: Request) -> list[Observation]:
        """获取指定区间数据，空结果必须明确处理。"""
        ...


@dataclass(frozen=True)
class Health:
    """单次真实来源调用的健康记录。"""

    provider: str
    success: bool
    seconds: float
    error: str | None = None


class ProviderClient:
    """按配置顺序回退，重试采用指数退避，缓存使用单调时钟。"""

    def __init__(
        self,
        providers: list[DataProvider],
        *,
        attempts: int = 2,
        interval: float = 1,
        cache_seconds: float = 60,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not providers or attempts < 1 or interval < 0 or cache_seconds < 0:
            raise ValueError("invalid provider policy")
        self.providers = providers
        self.attempts = attempts
        self.interval = interval
        self.cache_seconds = cache_seconds
        self.clock = clock
        self.sleep = sleep
        self.health: list[Health] = []
        self._cache: dict[str, tuple[float, list[Observation]]] = {}
        self._last_call: float | None = None

    def fetch(self, request: Request) -> list[Observation]:
        """返回新鲜缓存或有效来源响应，所有来源失败时抛错。"""
        self.health = []
        key = request.model_dump_json()
        cached = self._cache.get(key)
        if cached and self.clock() - cached[0] < self.cache_seconds:
            return [row.model_copy(deep=True) for row in cached[1]]
        self._cache.pop(key, None)
        if len(self._cache) >= 128:
            self._cache.pop(next(iter(self._cache)))
        for provider in self.providers:
            for attempt in range(self.attempts):
                if self._last_call is not None:
                    self.sleep(max(0, self.interval - (self.clock() - self._last_call)))
                start = self.clock()
                self._last_call = start
                try:
                    rows = provider.fetch(request)
                    if not rows:
                        raise ProviderError("empty response, completeness unknown")
                    if any(
                        r.dataset != request.dataset
                        or r.symbol != request.symbol
                        or not request.start <= r.day <= request.end
                        or r.source != provider.name
                        for r in rows
                    ):
                        raise ProviderError("response does not match request/source")
                except Exception as exc:
                    failure = (
                        exc
                        if isinstance(exc, ProviderError)
                        else ProviderError(f"provider exception: {type(exc).__name__}")
                    )
                    self.health.append(
                        Health(provider.name, False, self.clock() - start, str(failure))
                    )
                    logger.warning("provider %s failed: %s", provider.name, failure)
                    if attempt + 1 < self.attempts:
                        self.sleep(self.interval * 2**attempt)
                else:
                    self.health.append(Health(provider.name, True, self.clock() - start))
                    self._cache[key] = (self.clock(), [r.model_copy(deep=True) for r in rows])
                    return rows
        raise ProviderError("all configured providers failed")
