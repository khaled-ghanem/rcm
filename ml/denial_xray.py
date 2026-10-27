"""The Denial X-ray of one payers' answers file (rcm.outcomes.xray): a printable HTML report in Arabic or English.

    python ml/denial_xray.py --raw answers.csv --out xray.html [--lang ar|en] [--organization "Name"] [--synthetic]

The file is the organization's own export with the payers' answers (the raw layout of docs: CategoryName, LastStatus,
ApprovedAmount, rejection_reason ...), cleaned by the one normalizer (clean_claims). Nothing leaves the machine: names
get their Arabic only from the hand-checked glossary. `--synthetic` marks every page as made-up data (the demo export
of ml/make_demo_export.py).
"""

from __future__ import annotations

import argparse
from pathlib import Path

from rcm.batch.excel import read_upload
from rcm.data.claims_parser import clean_claims
from rcm.localize.glossary import arabic_name
from rcm.logging import configure_logging, get_logger
from rcm.outcomes.ingest import NAME_COLUMNS, add_arabic, build_outcomes
from rcm.outcomes.xray import build_xray, render_html

log = get_logger("denial_xray")


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--raw", required=True, help="the answers file (.csv or .xlsx)")
    ap.add_argument("--out", required=True, help="the HTML report to write")
    ap.add_argument("--lang", choices=("ar", "en"), default="ar")
    ap.add_argument("--organization", default=None)
    ap.add_argument("--synthetic", action="store_true", help="say on every page that the data are made up")
    args = ap.parse_args(argv)
    raw = read_upload(args.raw, keep_response=True)
    clean, _issues = clean_claims(raw)
    outcomes = build_outcomes(clean)
    names = {str(v) for column in NAME_COLUMNS for v in outcomes[column].dropna().unique()}
    outcomes = add_arabic(outcomes, {n: ar for n in names if (ar := arabic_name(n))})
    xray = build_xray(outcomes, Path(args.raw).name, args.organization, args.synthetic)
    Path(args.out).write_text(render_html(xray, args.lang), encoding="utf-8")
    log.info("denial x-ray written: %s (%d lines)", args.out, len(outcomes))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
