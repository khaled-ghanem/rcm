"""Build the ICD-10-AM catalogue (data/reference/icd10am.json.gz, RCM_ICD_CATALOG_PATH).

    python ml/build_icd10am.py --from-file licensed_icd10am.xlsx   # the hospital's licensed list (columns: code, description)
    python ml/build_icd10am.py --from-package                      # development seed from the public `icd10-am` package

ICD-10-AM is IHACPA's licensed classification, so the file is built locally (and pushed to S3 reference_data/ for the
servers) and never committed. The package seed does not state its edition: it is marked `unofficial-seed` and is
replaced by the licensed list as soon as the hospital provides it. The package is downloaded as a wheel into its own
folder and only its JSON data is read; none of its code runs.
"""

from __future__ import annotations

import argparse
import gzip
import json
import subprocess
import sys
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from rcm.codes.icd import normalize  # noqa: E402
from rcm.config import get_settings  # noqa: E402

PACKAGE = "icd10-am==0.1.1"
PACKAGE_DATA = "icd10am/data/icd10_map.json"


def from_package(work: Path) -> tuple[list[dict], dict]:
    work.mkdir(parents=True, exist_ok=True)
    wheels = list(work.glob("icd10_am-*.whl"))
    if not wheels:
        subprocess.run([sys.executable, "-m", "pip", "download", "-q", "--no-deps", PACKAGE, "-d", str(work)], check=True)
        wheels = list(work.glob("icd10_am-*.whl"))
    raw = json.loads(zipfile.ZipFile(wheels[0]).read(PACKAGE_DATA))
    codes = []
    for key, entry in raw.items():
        kind = entry.get("type")
        if kind == "chapter":
            continue
        code = normalize(key)
        if code is None:
            continue
        parent = normalize(entry.get("parent") or "") if kind == "child" else None
        title = raw.get(entry.get("parent") or "", {}).get("description") if kind == "child" else None
        codes.append({"code": code, "description": str(entry.get("description") or "").strip(),
                      "chapter": entry.get("chapter"), "parent": parent, "block_title": title,
                      "assignable": kind == "child" or not entry.get("children")})
    meta = {"source": f"PyPI {PACKAGE}", "origin": "unofficial-seed", "edition": "not stated",
            "note": "Development seed. Replace with the licensed ICD-10-AM list (ml/build_icd10am.py --from-file)."}
    return codes, meta


def from_file(path: Path) -> tuple[list[dict], dict]:
    frame = pd.read_excel(path, dtype=str) if path.suffix.lower() in (".xlsx", ".xls") else pd.read_csv(path, dtype=str)
    frame.columns = [c.strip().lower().replace(" ", "_") for c in frame.columns]
    for need in ("code", "description"):
        if need not in frame.columns:
            raise SystemExit(f"the file needs a '{need}' column (it has: {', '.join(frame.columns)})")
    rows = {}
    for r in frame.itertuples(index=False):
        code = normalize(r.code)
        if code and str(r.description or "").strip():
            rows[code] = {"code": code, "description": str(r.description).strip(), "chapter": getattr(r, "chapter", None)}
    codes = []
    for code, row in rows.items():
        parent = code[:3] if len(code) > 3 and code[:3] in rows else (code[:-1] if len(code) == 6 and code[:-1] in rows else None)
        has_children = any(other != code and other.startswith(code if "." in code else code + ".") for other in rows)
        codes.append({**row, "parent": parent, "block_title": rows[parent]["description"] if parent else None,
                      "assignable": not has_children})
    meta = {"source": path.name, "origin": "licensed", "edition": "as provided"}
    return codes, meta


def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--from-file", type=Path)
    group.add_argument("--from-package", action="store_true")
    ap.add_argument("--edition", default=None, help="the edition of the licensed file, e.g. 10th")
    ap.add_argument("--out", type=Path, default=settings.icd_catalog_path)
    args = ap.parse_args(argv)
    if args.from_package:
        codes, meta = from_package(settings.data_dir / "reference" / "source" / "icd10am")
    else:
        codes, meta = from_file(args.from_file)
        if args.edition:
            meta["edition"] = args.edition
    meta.update(count=len(codes), assignable=sum(c["assignable"] for c in codes), built_at=datetime.now(UTC).isoformat(),
                licence="ICD-10-AM is (c) IHACPA; use under the hospital's licence.")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(args.out, "wt", encoding="utf-8") as f:
        json.dump({"meta": meta, "codes": codes}, f, ensure_ascii=False)
    print(f"{args.out}: {meta['count']} codes ({meta['assignable']} assignable), origin {meta['origin']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
