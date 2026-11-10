import os
import sys
from pathlib import Path

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError

from rcm.config.settings import secret_value
from rcm.control.app import create_control_app
from rcm.control.models import Deployment, OperatorAudit
from rcm.control.provision import provision
from rcm.control.schemas import DeploymentIn
from rcm.platform.metering.service import digest
from rcm.platform.operations import worker


@pytest.fixture()
def control_setup(platform_settings, tmp_path):
    settings = platform_settings.model_copy(update={"product_profile": "control",
        "control_database_url": f"sqlite:///{tmp_path / 'control.db'}", "platform_tenant": "control-owner"})
    app = create_control_app(settings)
    return settings, app.state.sessions


def deployment():
    return DeploymentIn(name="Subscriber service", environment="production", product="suite", region="us-east-1")


def test_bootstrap_registration_is_audited_and_never_copies_control_secrets(control_setup, tmp_path, capsys):
    settings, sessions = control_setup
    destination = tmp_path / "private" / "reporter.env"
    identifier = provision(settings, deployment(), destination, "https://control.example.test/v1/control/ingest",
                           "Initial deployment activation")
    assert destination.stat().st_mode & 0o777 == 0o600
    assert destination.parent.stat().st_mode & 0o777 == 0o700
    values = dict(line.split("=", 1) for line in destination.read_text().splitlines() if not line.startswith("#"))
    assert values["RCM_JWT_SECRET"] != secret_value(settings.jwt_secret)
    assert values["RCM_HASH_SECRET"] != secret_value(settings.hash_secret)
    assert "RCM_DATA_KEY" not in values and "RCM_BOOTSTRAP_ADMIN_PASSWORD" not in values
    with sessions() as db:
        row = db.get(Deployment, identifier)
        assert row.key_hash == digest(secret_value(settings.hash_secret), "control", "agent", values["RCM_CONTROL_AGENT_KEY"])
        audit = db.scalar(select(OperatorAudit).where(OperatorAudit.object_id == identifier))
        assert audit.actor == "bootstrap:deployment-registration"
        assert audit.detail["reason"] == "Initial deployment activation"
        assert values["RCM_CONTROL_AGENT_KEY"] not in str(audit.detail)
    assert not capsys.readouterr().out


def test_bootstrap_refuses_overwrite_duplicate_and_unsafe_endpoint(control_setup, tmp_path):
    settings, sessions = control_setup
    destination = tmp_path / "private" / "reporter.env"
    endpoint = "https://control.example.test/v1/control/ingest"
    reason = "Initial deployment activation"
    provision(settings, deployment(), destination, endpoint, reason)
    original = destination.read_bytes()
    with pytest.raises(FileExistsError):
        provision(settings, deployment(), destination, endpoint, reason)
    with pytest.raises(ValueError, match="already exists"):
        provision(settings, deployment(), tmp_path / "other.env", endpoint, reason)
    with pytest.raises(ValueError):
        provision(settings, deployment(), tmp_path / "unsafe.env", "http://external.example.test", reason)
    assert original == destination.read_bytes()
    assert not (tmp_path / "other.env").exists()
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(Deployment)) == 1


def test_agent_file_failure_rolls_back_registration(control_setup, tmp_path, monkeypatch):
    settings, sessions = control_setup
    def failed_open(*args, **kwargs):
        raise PermissionError("synthetic file error")
    monkeypatch.setattr(os, "open", failed_open)
    with pytest.raises(PermissionError):
        provision(settings, deployment(), tmp_path / "private" / "reporter.env",
                  "https://control.example.test/v1/control/ingest", "Initial deployment activation")
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(Deployment)) == 0
        assert db.scalar(select(func.count()).select_from(OperatorAudit)) == 0


def test_control_self_report_file_does_not_override_maintenance_identity(control_setup, tmp_path):
    settings, _ = control_setup
    destination = tmp_path / "self.env"
    provision(settings, DeploymentIn(name="Control", environment="production", product="control"), destination,
              "http://api:8000/v1/control/ingest", "Initial deployment activation")
    names = {line.split("=", 1)[0] for line in destination.read_text().splitlines() if not line.startswith("#")}
    assert names == {"RCM_CONTROL_AGENT_URL", "RCM_CONTROL_AGENT_KEY"}


def test_reporter_reads_wal_but_denies_writes_even_on_writable_mount(platform_settings, sessions):
    engine = worker.reporter_engine(secret_value(platform_settings.database_url))
    with engine.connect() as connection:
        assert connection.scalar(text("select count(*) from tenants")) == 0
        with pytest.raises(OperationalError, match="readonly"):
            connection.execute(text("create table forbidden_reporter_write (id integer)"))
    engine.dispose()
    absent = Path(platform_settings.data_dir) / "missing.db"
    with pytest.raises(FileNotFoundError):
        worker.reporter_engine(f"sqlite:///{absent}")
    assert not absent.exists()


def test_report_only_never_initializes_schema_backups_storage_or_cleanup(platform_settings, sessions, monkeypatch):
    settings = platform_settings.model_copy(update={"control_agent_url": "https://control.example.test/v1/control/ingest",
                                                     "control_agent_key": "synthetic-agent-key"})
    monkeypatch.setattr(sys, "argv", ["worker", "--report-only", "--once"])
    monkeypatch.setattr(worker, "get_settings", lambda: settings)
    monkeypatch.setattr(worker.signal, "signal", lambda *args: None)
    def forbidden(*args, **kwargs):
        pytest.fail("Read-only telemetry attempted a maintenance operation")
    monkeypatch.setattr(worker, "create_schema", forbidden)
    monkeypatch.setattr(worker, "backup_due", forbidden)
    monkeypatch.setattr(worker, "cleanup", forbidden)
    monkeypatch.setattr("rcm.services.s3_storage.configure", forbidden)
    reports = []
    def report(settings, factory):
        with factory() as db:
            reports.append(db.scalar(text("select count(*) from tenants")))
        return {"reported": True}
    monkeypatch.setattr(worker, "report_once", report)
    worker.main()
    assert reports == [0]
