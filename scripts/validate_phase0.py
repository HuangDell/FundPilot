"""逐项隔离探测公开接口，保存原始响应及时间，失败返回非零。"""

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

NAMES = (
    "fund_list",
    "fund_info",
    "nav",
    "cumulative_nav",
    "dividends",
    "status",
    "fees",
    "index",
    "index_secondary",
    "minutes",
    "calendar",
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=NAMES)
    parser.add_argument("--output", type=Path, default=Path("data/raw/phase0"))
    parser.add_argument("--timeout", type=int, default=45)
    args = parser.parse_args()
    if not args.only:
        args.output = args.output / datetime.now(ZoneInfo("Asia/Shanghai")).strftime(
            "%Y%m%dT%H%M%S%f"
        )
    args.output.mkdir(parents=True, exist_ok=True)
    if args.only:
        from fundpilot.providers.validation import fetch_sample

        frame = fetch_sample(args.only)
        if frame.empty:
            raise ValueError("接口返回空表，不能视为已验证")
        frame.to_csv(args.output / f"{args.only}.csv", index=False)
        print(json.dumps({"rows": len(frame), "columns": list(frame.columns)}, ensure_ascii=False))
        return
    results = []
    blocked = False
    for name in NAMES:
        if blocked and name in ("minutes", "index_secondary"):
            continue
        start = time.monotonic()
        record = {
            "name": name,
            "source": "AKShare",
            "fetched_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
            "published_at": None,
            "version": "phase0",
            "quality_status": "unvalidated",
        }
        try:
            result = subprocess.run(
                [sys.executable, __file__, "--only", name, "--output", str(args.output)],
                capture_output=True,
                text=True,
                timeout=args.timeout,
                check=False,
            )
            record.update(
                ok=result.returncode == 0, output=result.stdout[-3000:], error=result.stderr[-3000:]
            )
        except subprocess.TimeoutExpired:
            record.update(ok=False, error=f"timeout after {args.timeout}s")
        if "Push2RateLimitError" in str(record.get("error", "")):
            blocked = True
        record["seconds"] = round(time.monotonic() - start, 3)
        results.append(record)
        (args.output / "validation.json").write_text(
            json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(name, record["ok"], record["seconds"], flush=True)
        time.sleep(1)
    if not all(r["ok"] for r in results):
        sys.exit(1)


if __name__ == "__main__":
    main()
