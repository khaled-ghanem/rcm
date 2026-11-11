"""The service and gateway templates render for every profile (docker compose config), and the table of ports,
memory and hostnames is the same in Control (rcm.control.slots), the server script and the gateway."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from rcm.control.slots import API_SERVICES, GATEWAY_PORT, SLOTS, deployment_env

ROOT = Path(__file__).resolve().parents[3]
SERVICE = ROOT / "docker/deployments/service/compose.yml"
GATEWAY = ROOT / "docker/deployments/gateway"
compose = pytest.mark.skipif(shutil.which("docker") is None or subprocess.run(
    ["docker", "compose", "version"], capture_output=True).returncode != 0, reason="docker compose is not installed")


def rendered(service: str, folder: Path) -> dict:
    values = deployment_env(service, str(folder))
    (folder / service).mkdir(parents=True)
    for name in ("compose.env", "agent.env", "reporter.env"):
        (folder / service / name).write_text("")
    env = folder / f"{service}.deployment.env"
    env.write_text("".join(f"{k}={v}\n" for k, v in values.items()))
    done = subprocess.run(["docker", "compose", "--env-file", str(env), "-f", str(SERVICE), "config", "--format", "json"],
                          capture_output=True, text=True, timeout=60,
                          env={"PATH": "/usr/bin:/bin:/usr/local/bin", "COMPOSE_PROFILES": values.get("COMPOSE_PROFILES", "")})
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@compose
@pytest.mark.parametrize("service", list(SLOTS))
def test_the_service_template_renders_for_every_profile(service, tmp_path):
    slot = SLOTS[service]
    config = rendered(service, tmp_path)
    assert config["name"] == slot.project
    services = config["services"]
    assert set(services) == ({"api", "maintenance", "reporter", "web"} if slot.web_port else {"api", "maintenance", "reporter"})
    api = services["api"]
    env = api["environment"]
    assert env["RCM_PRODUCT_PROFILE"] == service and env["RCM_SCHEMA_SCOPE"] == "profile"
    assert env["REQUIRE_MFA"] == "1" and env["RCM_ENV"] == "prod" and env["RCM_DEMO_TENANT"] == ""
    assert [(p["host_ip"], p["published"]) for p in api["ports"]] == [("127.0.0.1", str(slot.api_port))]
    assert api["mem_limit"] and api["mem_limit"] == services["api"]["mem_limit"]
    assert services["maintenance"]["environment"]["RCM_OPERATIONS_REPORT"] == "0"
    reporter = services["reporter"]
    assert reporter["read_only"] is True and reporter["cap_drop"] == ["ALL"]
    assert not any("compose.env" in str(f) for f in reporter.get("env_file", []))  # none of the service's secrets
    assert all(v.get("read_only") for v in reporter["volumes"])
    if slot.web_port:
        assert [(p["host_ip"], p["published"]) for p in services["web"]["ports"]] == [("127.0.0.1", str(slot.web_port))]
    for name, item in services.items():
        for port in item.get("ports", []):
            assert port["host_ip"] == "127.0.0.1", (name, port)


@compose
def test_the_gateway_template_renders_and_holds_no_secret():
    done = subprocess.run(["docker", "compose", "-f", str(GATEWAY / "compose.yml"), "config", "--format", "json"],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    gateway = json.loads(done.stdout)["services"]["gateway"]
    assert gateway["network_mode"] == "host" and gateway["read_only"] is True and "env_file" not in gateway



def test_the_gateway_sends_each_prefix_to_its_service_port_and_answers_its_own_health():
    conf = (GATEWAY / "nginx.conf").read_text()
    assert f"listen 127.0.0.1:{GATEWAY_PORT};" in conf
    for service in API_SERVICES:
        slot = SLOTS[service]
        block = re.search(rf"location {re.escape(slot.prefix)} \{{(.*?)\}}", conf, re.S)
        assert block, service
        assert f"proxy_pass http://127.0.0.1:{slot.api_port}/;" in block.group(1)
        assert f"X-Forwarded-Prefix {slot.prefix.rstrip('/')};" in block.group(1)
    assert "client_max_body_size 2m;" in conf and "client_max_body_size 26m;" in conf
    assert "location = /healthz" in conf


def test_the_server_script_has_the_same_table():
    script = (ROOT / "scripts/server/teriaq-action").read_text()
    for service, slot in SLOTS.items():
        line = re.search(rf"^  \[{service}\]=\"([^\"]+)\"", script, re.M)
        assert line, service
        api, memory, hostname, web, mode = line.group(1).split()
        assert (int(api), memory, hostname) == (slot.api_port, slot.memory, slot.hostname)
        assert (web, mode) == ((str(slot.web_port), slot.web_mode) if slot.web_port else ("-", "-"))
