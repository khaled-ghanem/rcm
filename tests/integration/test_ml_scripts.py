from pathlib import Path

import pytest

pytestmark = pytest.mark.slow  # runs the ml scripts end to end on trained models


def test_text_experiment_runs_and_has_a_verdict(clean_synth, tmp_path):
    import sys
    sys.path.insert(0, "ml")
    from experiment_text import main

    path = tmp_path / "clean.parquet"
    clean_synth.to_parquet(path)
    out = tmp_path / "t.md"
    assert main(["--clean", str(path), "--out", str(out), "--boot", "20"]) == 0
    assert "verdict:" in out.read_text()


def test_the_demo_export_is_synthetic_reproducible_and_feeds_the_sample_files(registry_with_models, tmp_path, monkeypatch):
    import shutil
    from datetime import datetime

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from ml.make_demo_export import main as make_export
    from ml.reset_demo import sample_files

    from rcm.models.registry import Registry

    reg = tmp_path / "reg"
    shutil.copytree(registry_with_models.root, reg)
    for name in ("full", "no_clinical"):
        Registry(reg).set_alias(name, Registry(reg).resolve(name, "latest"), "production")
    one, two = tmp_path / "a.csv", tmp_path / "b.csv"
    for out in (one, two):
        assert make_export(["--requests", "300", "--registry", str(reg), "--out", str(out), "--today", "2026-10-26"]) == 0
    assert one.read_bytes() == two.read_bytes()  # the same seed and day give the same file
    text = one.read_text()
    assert "SECRET" not in text and "PATIENT" not in text  # only generated words
    requests, answers = sample_files(one, datetime(2026, 10, 26))
    assert requests.count(b"\n") < answers.count(b"\n") < text.count("\n")  # 45 days < six months < the whole year
    assert requests.splitlines()[0] == answers.splitlines()[0] == text.splitlines()[0].encode()
