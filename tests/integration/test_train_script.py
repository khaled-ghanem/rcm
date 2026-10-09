import json
from pathlib import Path

from rcm.data.clean_cli import main as clean_main
from rcm.models.registry import Registry

ROOT = Path(__file__).resolve().parents[2]


def test_train_final_end_to_end(synthetic_csv, tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    from ml.train_final import main as train_main

    clean = tmp_path / "clean.parquet"
    assert clean_main(["--raw", str(synthetic_csv), "--out", str(clean)]) == 0
    code = train_main(["--clean", str(clean), "--registry", str(tmp_path / "reg"), "--seeds", "1",
                       "--params", str(_params(tmp_path))])
    assert code == 0
    registry = Registry(tmp_path / "reg")
    assert set(registry.list_models()) == {"full", "no_clinical"}
    assert registry.load("full", "production").metadata["defect_months"]


def _params(tmp_path):
    path = tmp_path / "p.json"
    path.write_text(json.dumps({"max_rounds": 40, "min_data_in_leaf": 30}))
    return path
