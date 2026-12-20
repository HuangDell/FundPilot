"""检查本地 SQLite 日频归档的主键、范围和采集质量事件。"""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path


def validate(path: Path) -> dict[str, object]:
    """返回可保存的归档检查结果，不把质量事件静默视为通过。"""
    with sqlite3.connect(path) as connection:
        summary: dict[str, object] = {}
        for table in ("fund_nav", "index_daily", "trading_calendar"):
            rows = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            duplicate_keys = connection.execute(
                f"""SELECT COUNT(*) FROM (
                    SELECT symbol, day, source, version FROM {table}
                    GROUP BY symbol, day, source, version HAVING COUNT(*) > 1
                )"""
            ).fetchone()[0]
            first, last = connection.execute(f"SELECT MIN(day), MAX(day) FROM {table}").fetchone()
            summary[table] = {
                "rows": rows,
                "duplicate_keys": duplicate_keys,
                "from": first,
                "until": last,
            }
        summary["jobs"] = dict(
            connection.execute("SELECT status, COUNT(*) FROM ingestion_jobs GROUP BY status")
        )
        summary["quality_events"] = dict(
            connection.execute("SELECT kind, COUNT(*) FROM data_quality_events GROUP BY kind")
        )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=Path("data/database/fundpilot.sqlite3"))
    args = parser.parse_args()
    result = validate(args.database)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if any(
        value["duplicate_keys"]
        for key, value in result.items()
        if key in {"fund_nav", "index_daily", "trading_calendar"}
    ):
        raise SystemExit("duplicate archive keys found")


if __name__ == "__main__":
    main()
