

def test_text_experiment_runs_and_has_a_verdict(clean_synth, tmp_path):
    import sys
    sys.path.insert(0, "ml")
    from experiment_text import main

    path = tmp_path / "clean.parquet"
    clean_synth.to_parquet(path)
    out = tmp_path / "t.md"
    assert main(["--clean", str(path), "--out", str(out), "--boot", "20"]) == 0
    assert "verdict:" in out.read_text()
