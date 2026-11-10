import json
from pathlib import Path

import pytest

from rcm.config import get_settings
from rcm.data.clean_cli import main as clean_main
from rcm.models.registry import Registry

pytestmark = pytest.mark.slow  # trains, compares and serves models through the scripts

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


def test_a_hospital_model_is_trained_compared_and_served_only_if_it_wins(synthetic_csv, tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    from ml.train_final import main as train_main
    from ml.train_tenant import main as tenant_main

    from rcm.models.tenant_models import status

    clean = tmp_path / "clean.parquet"
    assert clean_main(["--raw", str(synthetic_csv), "--out", str(clean)]) == 0
    reg = tmp_path / "reg"
    assert train_main(["--clean", str(clean), "--registry", str(reg), "--seeds", "1", "--params", str(_params(tmp_path))]) == 0
    general = Registry(reg).aliases("full")["production"]
    monkeypatch.setenv("RCM_DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()  # the script reads the data folder from the settings
    try:
        code = tenant_main(["--tenant", "H1", "--raw", str(synthetic_csv), "--registry", str(reg), "--seeds", "1",
                            "--params", str(_params(tmp_path)), "--promote", "--min-lines", "1", "--min-gain", "-1"])
    finally:
        get_settings.cache_clear()
    assert code == 0
    now = status(Registry(reg), "h1")
    assert now["candidate"] and now["own"]  # the gate was opened for the test, so it is served
    assert now["report"]["passed"] and now["report"]["held_out_lines"] > 0
    assert set(now["report"]["candidate_metrics"]) >= {"pr_auc", "ece"}
    assert Registry(reg).aliases("full")["latest"] == general  # a hospital's model never becomes the general "latest"
    assert not (tmp_path / "data" / "tenants" / "h1").exists()  # the cleaned history (patient-level) is gone
