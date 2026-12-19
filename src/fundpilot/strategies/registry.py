"""显式策略注册表，避免回测配置中的动态导入。"""

from fundpilot.strategies.models import Strategy


class StrategyRegistry:
    def __init__(self) -> None:
        self._strategies: dict[str, Strategy] = {}

    def register(self, strategy: Strategy) -> None:
        key = f"{strategy.strategy_id}@{strategy.version}"
        if key in self._strategies:
            raise ValueError(f"strategy already registered: {key}")
        self._strategies[key] = strategy

    def get(self, strategy_id: str, version: str) -> Strategy:
        try:
            return self._strategies[f"{strategy_id}@{version}"]
        except KeyError as exc:
            raise KeyError(f"unknown strategy: {strategy_id}@{version}") from exc

    def list(self) -> tuple[str, ...]:
        return tuple(sorted(self._strategies))
