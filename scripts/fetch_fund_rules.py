"""获取当前公开基金规则并保存为 Phase 3 可加载的规则快照。"""

import argparse
import json
from datetime import time
from pathlib import Path

from fundpilot.providers.fund_rules import AKShareFundRuleProvider


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fund_code")
    parser.add_argument("--confirmation-days", type=int, required=True)
    parser.add_argument("--settlement-days", type=int, required=True)
    parser.add_argument("--cutoff", default="15:00")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args()
    hour, minute = (int(value) for value in args.cutoff.split(":", 1))
    bundle = AKShareFundRuleProvider(timeout=args.timeout).fetch(
        args.fund_code,
        confirmation_days=args.confirmation_days,
        settlement_days=args.settlement_days,
        cutoff=time(hour, minute),
    )
    payload = {
        "fund_code": args.fund_code,
        "assumptions": list(bundle.assumptions),
        "calendar": bundle.calendar.model_dump(mode="json"),
        "rules": bundle.rules.model_dump(mode="json"),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {"output": str(args.output), "assumptions": payload["assumptions"]}, ensure_ascii=False
        )
    )


if __name__ == "__main__":
    main()
