"""使用验证脚本归档的真实净值生成定投 CSV 和收益曲线。"""

import argparse
import csv
import json
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from pathlib import Path

from fundpilot.research.dca import Nav, simulate_dca


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("data/raw/phase0/nav.csv"))
    parser.add_argument("--output", type=Path, default=Path("data/reports/phase0"))
    parser.add_argument("--start", type=date.fromisoformat, default=date(2025, 1, 1))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2025, 10, 31))
    args = parser.parse_args()
    with args.input.open() as stream:
        navs = [
            Nav(date.fromisoformat(r["净值日期"]), Decimal(r["单位净值"]))
            for r in csv.DictReader(stream)
        ]
    navs = [n for n in navs if args.start <= n.day <= args.end]
    if not navs:
        raise ValueError("区间内没有净值")
    schedule = [
        date(
            args.start.year + (args.start.month - 1 + i) // 12,
            (args.start.month - 1 + i) % 12 + 1,
            1,
        )
        for i in range(10)
    ]
    result = simulate_dca(navs, schedule)
    args.output.mkdir(parents=True, exist_ok=True)
    with (args.output / "dca.csv").open("w") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(asdict(result[0])))
        writer.writeheader()
        writer.writerows(asdict(r) for r in result)
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.plot([r.day for r in result], [float(r.profit) for r in result])
    plt.ylabel("Simulated P/L (CNY)")
    plt.xticks(rotation=30)
    plt.tight_layout()
    plt.savefig(args.output / "curve.png")
    summary = {
        "fund": "110020",
        "synthetic": False,
        "simulation": True,
        "initial_capital": "1000",
        "fee_assumption": "0",
        "final": {k: str(v) for k, v in asdict(result[-1]).items()},
    }
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
