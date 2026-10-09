"""Create synthetic data and a demo model bundle so the API and UI run without real data."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src"), str(ROOT / "tests")]

from ml.train_final import main as train_main  # noqa: E402
from rcm.data.clean_cli import main as clean_main  # noqa: E402
from synth import write_synthetic_csv  # noqa: E402


def main() -> int:
    demo = ROOT / "data" / "demo"
    demo.mkdir(parents=True, exist_ok=True)
    raw, clean = demo / "synthetic_claims.csv", demo / "claims_clean.parquet"
    write_synthetic_csv(str(raw), n_requests=4000, seed=1)
    clean_main(["--raw", str(raw), "--out", str(clean)])
    return train_main(["--clean", str(clean), "--registry", str(ROOT / "models" / "registry"), "--seeds", "2"])


if __name__ == "__main__":
    raise SystemExit(main())
