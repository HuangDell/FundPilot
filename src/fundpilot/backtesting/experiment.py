"""回测输入留存及策略生命周期隔离。"""

from copy import deepcopy
from typing import Any, cast

from pydantic import TypeAdapter

from fundpilot.strategies.models import Strategy


def copy_strategy(strategy: Strategy) -> Strategy:
    """独立复制调用方提供的未执行策略，复制失败时拒绝运行。"""
    try:
        copied = deepcopy(strategy)
    except Exception as error:
        raise ValueError("strategy cannot be copied") from error
    if copied is strategy:
        raise ValueError("strategy copy must be independent")
    return copied


def experiment_inputs(
    strategy: Strategy, engine: str, config: Any, **inputs: Any
) -> dict[str, Any]:
    """保存实际输入作为数据和规则标识，Decimal 在 JSON 中保留字符串精度。"""
    payload = TypeAdapter(dict[str, Any]).dump_python(
        {
            "engine": engine,
            "config": config,
            "strategy": {
                "strategy_id": strategy.strategy_id,
                "version": strategy.version,
                "class": f"{type(strategy).__module__}.{type(strategy).__qualname__}",
                "parameters": deepcopy(vars(strategy)),
            },
            **inputs,
        },
        mode="json",
    )
    return cast(dict[str, Any], payload)
