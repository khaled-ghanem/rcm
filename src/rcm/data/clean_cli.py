"""Command line: raw claims file -> cleaned parquet. This is the only step that touches the raw file."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from rcm.config import get_settings
from rcm.data.claims_parser import save_service_code_map
from rcm.data.dataset import clean_raw_file
from rcm.logging import configure_logging, get_logger

log = get_logger(__name__)


def build_parser() -> argparse.ArgumentParser:
    s = get_settings()
    p = argparse.ArgumentParser(prog="rcm-clean", description=__doc__)
    p.add_argument("--raw", default=str(s.raw_data_path))
    p.add_argument("--out", default=str(s.clean_data_path))
    p.add_argument("--nrows", type=int, default=None, help="read only the first N rows (smoke test)")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    configure_logging(get_settings().log_level)
    raw = Path(args.raw)
    if not raw.exists():
        log.error("raw file not found: %s", raw)
        return 2
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    written, issues = clean_raw_file(str(raw), str(out), nrows=args.nrows)
    code_map = issues.get("service_code_map", {})
    map_path = out.with_name("service_code_map.json")
    save_service_code_map(code_map, str(map_path))
    summary_path = out.with_name("clean_issues.json")
    summary = {k: v for k, v in issues.items() if k != "service_code_map"}
    summary_path.write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    log.info("wrote %s, %s, %s", written, map_path, summary_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
