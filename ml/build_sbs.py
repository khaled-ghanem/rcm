"""Build the SBS V3 code catalogue from CHI's official Tabular List (PDF) into src/rcm/codes/data/sbs_v3.json.gz.

    python ml/build_sbs.py                        # downloads the book to data/reference/ if it is not there
    python ml/build_sbs.py --pdf path/to/SBS_V3_Tabular_List.pdf

Needs `pdftotext` (poppler-utils). The catalogue is official public data (Source: Council of Health Insurance); it is
committed with the package so the API never needs the PDF or the network.
"""

from __future__ import annotations

import argparse
import gzip
import json
import shutil
import subprocess
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

from rcm.codes.sbs import CATALOG_PATH, EFFECTIVE, SOURCE_URL
from rcm.codes.sbs_parse import parse_tabular
from rcm.logging import configure_logging, get_logger

log = get_logger("build_sbs")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--pdf", default="data/reference/SBS_V3_Tabular_List.pdf")
    ap.add_argument("--out", default=str(CATALOG_PATH))
    args = ap.parse_args(argv)
    configure_logging("INFO")
    pdf = Path(args.pdf)
    if not pdf.exists():
        pdf.parent.mkdir(parents=True, exist_ok=True)
        log.info("downloading %s", SOURCE_URL)
        request = urllib.request.Request(SOURCE_URL, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=300) as response, open(pdf, "wb") as f:
            shutil.copyfileobj(response, f)
    if shutil.which("pdftotext") is None:
        raise SystemExit("pdftotext is required (apt install poppler-utils)")
    text = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], check=True, capture_output=True).stdout.decode("utf-8")
    codes, meta = parse_tabular(text)
    if meta["codes"] != 9937:
        log.warning("expected 9,937 active codes (CHI V3 summary), found %s", meta["codes"])
    payload = {"meta": {"system": "SBS", "version": "3.0", "effective": EFFECTIVE.isoformat(), "source": SOURCE_URL,
                        "attribution": "Source: Council of Health Insurance (CHI), Saudi Billing System V3 Tabular List",
                        "built_at": datetime.now(UTC).isoformat(timespec="seconds"), **meta},
               "codes": [c.as_dict() for c in codes]}
    out = Path(args.out)
    with gzip.open(out, "wt", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    log.info("%s codes (%s with a description, %s blocks) -> %s (%.0f KB)", meta["codes"], meta["with_description"],
             meta["blocks"], out, out.stat().st_size / 1024)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
