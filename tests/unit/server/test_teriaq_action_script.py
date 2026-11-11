"""The server action script's argument checks (tests/server/teriaq_action_test.sh), run with bash only: no Docker."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.skipif(not shutil.which("flock"), reason="flock (util-linux) is on the server and in CI, not on every laptop")
def test_teriaq_action_refuses_every_bad_argument_before_docker_git_or_rsync():
    done = subprocess.run(["bash", str(ROOT / "tests/server/teriaq_action_test.sh")], capture_output=True, text=True,
                          timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
    assert " 0 failed" in done.stdout


def test_the_ssm_document_runs_only_the_script_with_three_checked_values():
    import json
    import re

    document = json.loads((ROOT / "docker/iam/teriaq-server-action.json").read_text())
    assert document["schemaVersion"] == "2.2"
    params = document["parameters"]
    assert params["action"]["allowedValues"] == ["status", "restart", "backup", "demo-reset", "deploy", "provision", "retire",
                                                 "backups", "restore-drill", "purge-org"]
    assert params["deployment"]["allowedValues"] == ["demo", "recovery", "insights", "prior_auth", "claims", "documentation"]
    tag = re.compile(params["tag"]["allowedPattern"])
    assert tag.fullmatch("") and tag.fullmatch("v1.2.3") and not tag.fullmatch("v1.2.3;id")
    code = re.compile(params["code"]["allowedPattern"])
    assert code.fullmatch("") and code.fullmatch("A" * 32) and not code.fullmatch("A" * 31 + ";")
    assert not code.fullmatch("A" * 33) and params["code"]["default"] == ""
    tenant = re.compile(params["tenant"]["allowedPattern"])
    assert tenant.fullmatch("") and tenant.fullmatch("hospital-a") and params["tenant"]["default"] == ""
    assert not any(tenant.fullmatch(t) for t in ("Hospital-A", "hospital a", "hospital-a;id", "-a", "../x"))
    (step,) = document["mainSteps"]
    assert step["action"] == "aws:runShellScript"
    assert step["inputs"]["runCommand"] == [
        "/srv/teriaq/bin/teriaq-action '{{ action }}' '{{ deployment }}' '{{ tag }}' '{{ code }}' '{{ tenant }}'"]
