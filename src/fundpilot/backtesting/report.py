"""显式本地 JSON 报告保存，不覆盖已有文件。"""

import json
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from fundpilot.backtesting.engine import compare
from fundpilot.backtesting.fund import FundBacktestResult
from fundpilot.backtesting.models import BacktestResult


def code_version() -> dict[str, str | bool | None]:
    """取得当前源码仓库版本，Git 不可用时明确记录未知。"""
    root = Path(__file__).resolve().parents[3]
    try:
        revision = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout
        return {"revision": revision, "dirty": bool(dirty)}
    except (OSError, subprocess.SubprocessError):
        return {"revision": "unknown", "dirty": None}


def save_report(path: Path, results: Sequence[BacktestResult | FundBacktestResult]) -> None:
    """保存包含实际输入、业务结果及比较的报告，文件已存在或写入失败时抛错。"""
    if not results or any(result.experiment is None for result in results):
        raise ValueError("results with experiment inputs required")
    simplified = [result for result in results if isinstance(result, BacktestResult)]
    if simplified and len(simplified) != len(results):
        raise ValueError("cannot mix execution engines")
    comparisons: list[dict[str, Any]]
    if simplified:
        comparisons = compare(simplified)
    else:
        first = results[0].experiment
        assert first is not None
        for result in results[1:]:
            assert result.experiment is not None
            if {k: v for k, v in first.items() if k != "strategy"} != {
                k: v for k, v in result.experiment.items() if k != "strategy"
            }:
                raise ValueError("results have different experiment inputs")
        comparisons = [
            {
                "strategy_id": result.strategy_id,
                "strategy_version": result.strategy_version,
                **result.metrics,
            }
            for result in results
        ]
    payload = {
        "schema_version": 1,
        "code": code_version(),
        "execution_semantics": (
            "same-point price execution with explicit fee rate"
            if simplified
            else "SimulationEngine orders, confirmation and settlement, no terminal liquidation"
        ),
        "results": [result.model_dump(mode="json") for result in results],
        "comparison": comparisons,
    }
    encoded = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)
    with path.open("x", encoding="utf-8") as output:
        output.write(encoded)
        output.write("\n")
