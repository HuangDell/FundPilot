"""离线框架功能验证，输出可保存的 JSON 证据。"""

import argparse
import importlib.metadata
import json
import platform
import tempfile
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--skip-xalpha", action="store_true", help="仅验证 research 和 analytics 可选依赖"
    )
    args = parser.parse_args()
    import duckdb
    import numpy as np
    import pandas as pd
    import pyarrow as pa
    import pyarrow.parquet as pq
    import quantstats as qs
    from pypfopt import EfficientFrontier

    results = {"environment": {"python": platform.python_version(), "machine": platform.machine()}}
    packages = ["akshare", "duckdb", "pyarrow", "quantstats", "PyPortfolioOpt"]
    if not args.skip_xalpha:
        packages.append("xalpha")
    for package in packages:
        meta = importlib.metadata.metadata(package)
        results[package] = {
            "version": meta["Version"],
            "python": meta.get("Requires-Python"),
            "license": meta.get("License-Expression") or meta.get("License"),
        }
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory)
        table = pa.table({"code": ["000001"], "nav": ["1.2300"]})
        pq.write_table(table, path / "sample.parquet")
        assert pq.read_table(path / "sample.parquet").equals(table)
        with duckdb.connect(str(path / "test.db")) as db:
            db.execute(
                "CREATE TABLE sample AS SELECT * FROM read_parquet(?)",
                [str(path / "sample.parquet")],
            )
        with duckdb.connect(str(path / "test.db")) as db:
            assert db.execute("SELECT * FROM sample").fetchall() == [("000001", "1.2300")]
    returns = pd.Series([0.01, -0.02, 0.03], index=pd.date_range("2025-01-01", periods=3))
    assert abs(qs.stats.comp(returns) - (1.01 * 0.98 * 1.03 - 1)) < 1e-12
    assert abs(qs.stats.max_drawdown(returns) + 0.02) < 1e-12
    ef = EfficientFrontier(np.array([0.1, 0.2]), np.array([[0.04, 0.01], [0.01, 0.09]]))
    weights = ef.min_volatility()
    assert abs(sum(weights.values()) - 1) < 1e-8
    if args.skip_xalpha:
        results["xalpha"] = {"status": "skipped", "reason": "--skip-xalpha"}
    else:
        import xalpha as xa

        cash = xa.cashinfo(interest=0, start="2025-01-01")
        policy = xa.policy.scheduled(cash, 100, pd.to_datetime(["2025-01-02", "2025-02-03"]))
        trade = xa.trade(cash, policy.status)
        results["xalpha"]["scheduled_cash_sum"] = float(trade.cftable["cash"].sum())
        results["xalpha"]["expected_cash_sum"] = -200
        results["xalpha"]["scheduled_check_passed"] = bool(
            abs(float(trade.cftable["cash"].sum()) + 200) < 1e-6
        )
    results["checks"] = [
        "Parquet roundtrip",
        "DuckDB reopen",
        "QuantStats comp/max_drawdown",
        "PyPortfolioOpt min_volatility",
    ]
    if not args.skip_xalpha:
        results["checks"].append("xalpha scheduled cash trades recorded separately")
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
