import json
import shutil
import threading
from datetime import datetime

import pytest

from rcm.adapters.canonical import CanonicalLine, CanonicalRequest
from rcm.models.registry import Registry
from rcm.models.service import ScoringService
from rcm.models.tenant_models import Gate, judge, promote, rollback, status


def line(i):
    return CanonicalLine(line_id=f"L{i}", request_id="R1", request_datetime=datetime(2025, 5, 3, 10, 0),
                         payer="BUPA ARABIA - NCCI", service_category="Investigations", service_code="FMLAB-2023",
                         service_name="CREATININE ( SERUM )", quantity=1, amount=67.25)


def own_registry(registry_with_models, tmp_path) -> Registry:
    """A copy of the session registry with a second version of each head, named so it can be told apart."""
    root = tmp_path / "reg"
    shutil.copytree(registry_with_models.root, root)
    reg = Registry(root)
    for name in ("full", "no_clinical"):
        general = reg.resolve(name, "latest")
        shutil.copytree(root / name / general, root / name / "own-h1")
        reg.set_alias(name, general, "production")
        reg.set_alias(name, "own-h1", "candidate@h1")
    return reg


def test_the_gate_wants_enough_lines_a_real_gain_and_calibration():
    general = {"pr_auc": 0.60, "ece": 0.02}
    assert judge({"pr_auc": 0.63, "ece": 0.03}, general, 8000) == (True, [])
    ok, why = judge({"pr_auc": 0.605, "ece": 0.02}, general, 8000)
    assert not ok and "gain" in why[0]
    ok, why = judge({"pr_auc": 0.70, "ece": 0.06}, general, 1000, Gate(min_lines=5000))
    assert not ok and len(why) == 3  # too few lines, too high an error, worse than the general model's


def test_promote_serves_the_candidate_and_rollback_brings_the_general_back(registry_with_models, tmp_path):
    reg = own_registry(registry_with_models, tmp_path)
    assert status(reg, "h1")["own"] is False
    assert promote(reg, "h1") == {"full": "own-h1", "no_clinical": "own-h1"}
    now = status(reg, "h1")
    assert now["own"] and now["production"] == {"full": "own-h1", "no_clinical": "own-h1"}
    assert rollback(reg, "h1") is None  # nothing before it: back on the general model
    assert status(reg, "h1")["own"] is False
    with pytest.raises(ValueError):
        promote(reg, "h2")


def test_each_hospital_is_scored_with_its_own_model_and_others_with_the_general(registry_with_models, tmp_path):
    reg = own_registry(registry_with_models, tmp_path)
    promote(reg, "h1")
    svc = ScoringService(reg, None, tenant_models_max=1)
    assert svc.models_for("h1").key == "production@h1"
    assert svc.models_for("h2") is svc.models_for("") is svc._global
    own = svc.score_request(CanonicalRequest(tenant_id="h1", lines=[line(1)]))
    general = svc.score_request(CanonicalRequest(tenant_id="h2", lines=[line(1)]))
    assert own.model.version == "own-h1" and general.model.version != "own-h1"
    # outside a call the service shows the general model; inside one, the hospital's
    with svc.for_tenant("h1"):
        assert svc.predictor.full.version == "own-h1"
    assert svc.predictor.full.version != "own-h1"
    # a rollback reaches the service once it forgets the hospital
    rollback(reg, "h1")
    svc.forget_tenant("h1")
    assert svc.models_for("h1") is svc._global


def test_concurrent_calls_for_two_hospitals_never_mix(registry_with_models, tmp_path):
    reg = own_registry(registry_with_models, tmp_path)
    promote(reg, "h1")
    svc = ScoringService(reg, None)
    seen: dict[str, set[str]] = {"h1": set(), "h2": set()}
    barrier = threading.Barrier(2)

    def work(tenant):
        with svc.for_tenant(tenant):
            barrier.wait()  # both inside at once
            for _ in range(50):
                seen[tenant].add(svc.predictor.full.version)

    threads = [threading.Thread(target=work, args=(t,)) for t in ("h1", "h2")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert seen["h1"] == {"own-h1"} and len(seen["h2"]) == 1 and "own-h1" not in seen["h2"]


def test_a_broken_hospital_model_falls_back_to_the_general_one(registry_with_models, tmp_path):
    reg = own_registry(registry_with_models, tmp_path)
    promote(reg, "h1")
    (reg.root / "full" / "own-h1" / "metadata.json").write_text(json.dumps({"broken": True}))
    svc = ScoringService(reg, None)
    assert svc.models_for("h1") is svc._global  # logged, never raised

