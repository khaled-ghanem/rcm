"""The closed-month backtest from the command line (docs/recovery_change_plan.md C46), like the Denial X-ray:

    python ml/backtest.py --claims month.xlsx --settlement remittance.xlsx [--approvals pa.xlsx] [--date-order DMY]
                          [--lang ar] --out backtest.xlsx

Any sheet layout the column mapper reads; everything stays in memory; the workbook says what was actionable, never what
Teriaq "would have recovered".
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from rcm.recovery_agent import backtest  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--claims", type=Path, required=True)
    ap.add_argument("--settlement", type=Path, required=True)
    ap.add_argument("--approvals", type=Path, default=None)
    ap.add_argument("--date-order", choices=("DMY", "MDY"), default=None)
    ap.add_argument("--lang", choices=("en", "ar"), default="en")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    read = lambda p: (p.read_bytes(), p.name) if p else None  # noqa: E731
    try:
        result = backtest.run(read(args.claims), read(args.settlement), read(args.approvals), args.date_order)
    except backtest.BacktestError as exc:
        print(f"cannot read: {exc}", file=sys.stderr)
        return 2
    args.out.write_bytes(backtest.workbook(result, args.lang))
    left = {k: v for k, v in result["summary"].items() if v["lines"]}
    print(f"{result['count']} denied lines, SAR {result['denied']:,.2f}; the team got back SAR {result['team_recovered']:,.2f}")
    for k, v in left.items():
        print(f"  {k}: {v['lines']} lines, SAR {v['amount']:,.2f}")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
