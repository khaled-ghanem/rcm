import io
import zipfile
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select

from rcm.config.settings import secret_value
from rcm.db.models import Batch, Tenant
from rcm.db.world_models import Claim, ClaimDocument
from rcm.platform.errors import ApiError
from rcm.platform.metering.models import UsageOperation, UsageSubject
from rcm.platform.metering.service import Meter
from rcm.platform.operations.models import BackupRun
from rcm.platform.privacy.models import DataPolicy, PrivacyRequest
from rcm.platform.privacy.service import PrivacyService
from rcm.platform.privacy.subjects import keys
from rcm.services.s3_storage import LocalStore


@pytest.fixture()
def privacy(sessions, platform_settings):
    with sessions.begin() as db:
        for tenant in ("a", "b"):
            db.add(Tenant(id=tenant, name=f"Hospital {tenant}"))
            db.add(DataPolicy(tenant_id=tenant, version="v1", agreement_reference="SIGNED-AGREEMENT",
                purpose="Revenue cycle processing", lawful_basis="contractual_necessity", retention_days=90,
                accepted_by="controller-admin", four_eyes=True))
        for tenant, patient, reference in (("a", "patient-1", "A1"), ("a", "patient-2", "A2"), ("b", "patient-1", "B1")):
            member, _ = keys(patient, tenant, secret_value(platform_settings.hash_secret))
            claim = Claim(tenant_id=tenant, claim_ref=reference, member_key=member, payer="PAYER",
                encounter_type="outpatient", service_date=date(2026, 11, 1), submitted_on=date(2026, 11, 2),
                diagnoses=[f"PRIVATE-{reference}"], identifiers={"mrn": patient}, origin="uploaded")
            db.add(claim)
            db.flush()
            db.add(ClaimDocument(tenant_id=tenant, claim_id=claim.id, doc_ref=f"doc-{reference}",
                doc_type="clinical_note", title="Clinical note", sections=[{"text": f"EVIDENCE-{reference}"}], origin="uploaded"))
    return PrivacyService(sessions, platform_settings, LocalStore(platform_settings.data_dir))


def approved(privacy, kind="export"):
    request = privacy.create("a", "admin-one", kind, "patient-1", "Verified patient request")
    privacy.verify("a", "admin-one", request["id"], "authorized_hospital_record", "IDENTITY-CHECK-001")
    privacy.approve("a", "admin-two", request["id"])
    return request["id"]


def test_export_is_verified_encrypted_and_contains_only_the_requested_patient(privacy, sessions, platform_settings):
    identifier = approved(privacy)
    result = privacy.fulfil("a", "admin-one", identifier)
    assert result["state"] == "export_ready"
    with sessions() as db:
        row = db.get(PrivacyRequest, identifier)
        assert "patient-1" not in row.subject_ciphertext
        encrypted = privacy.store.get_bytes(row.export_key)
        assert b"PRIVATE-A1" not in encrypted
    content = privacy.download("a", "admin-one", identifier)
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        exported = archive.read("records.json")
    assert b"PRIVATE-A1" in exported and b"EVIDENCE-A1" in exported
    assert b"PRIVATE-A2" not in exported and b"PRIVATE-B1" not in exported
    with pytest.raises(ApiError) as other:
        privacy.download("b", "admin-other", identifier)
    assert other.value.status_code == 404


def test_identity_and_second_administrator_are_required(privacy):
    request = privacy.create("a", "admin-one", "delete", "patient-1", "Patient request")
    with pytest.raises(ApiError):
        privacy.approve("a", "admin-two", request["id"])
    privacy.verify("a", "admin-one", request["id"], "in_person", "CHECK")
    with pytest.raises(ApiError) as own:
        privacy.approve("a", "admin-one", request["id"])
    assert own.value.detail["code"] == "privacy_four_eyes"


def test_a_retention_hold_prevents_live_erasure(privacy, sessions):
    with sessions.begin() as db:
        db.get(DataPolicy, "a").legal_hold = True
    identifier = approved(privacy, "delete")
    with pytest.raises(ApiError):
        privacy.fulfil("a", "admin-one", identifier)
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(Claim)) == 3


def test_live_deletion_preserves_other_patients_and_waits_for_backup_erasure(privacy, sessions):
    with sessions.begin() as db:
        db.add(BackupRun(state="completed", started_at=datetime.now(UTC) - timedelta(hours=2),
                         finished_at=datetime.now(UTC) - timedelta(hours=1)))
    identifier = approved(privacy, "delete")
    result = privacy.fulfil("a", "admin-one", identifier)
    assert result["state"] == "awaiting_external_erasure"
    with sessions() as db:
        assert sorted(db.scalars(select(Claim.claim_ref))) == ["A2", "B1"]
        assert db.get(PrivacyRequest, identifier).subject_ciphertext is None
    with pytest.raises(ApiError) as pending:
        privacy.acknowledge_external_erasure("a", "admin-two", identifier, "Verified external erasure")
    assert pending.value.detail["code"] == "privacy_backups_pending"
    assert privacy.store.exists("privacy/deletion-registry.bin")


def test_unindexed_shared_files_block_erasure_before_any_live_rows_change(privacy, sessions):
    with sessions.begin() as db:
        db.add(Batch(tenant_id="a", filename="legacy.xlsx", created_by="admin", result_path="shared-result.xlsx"))
    identifier = approved(privacy, "delete")
    with pytest.raises(ApiError) as gap:
        privacy.fulfil("a", "admin-one", identifier)
    assert gap.value.detail["code"] == "privacy_coverage"
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(Claim)) == 3


def test_export_cannot_claim_complete_coverage_when_legacy_files_exist(privacy, sessions):
    with sessions.begin() as db:
        db.add(Batch(tenant_id="a", filename="legacy.xlsx", created_by="admin", result_path="shared-result.xlsx"))
    identifier = approved(privacy)
    assert privacy.fulfil("a", "admin-one", identifier)["state"] == "export_partial"


def test_erasure_cannot_be_undone_by_a_prediction_finishing_late(privacy, sessions, platform_settings):
    meter = Meter(sessions, platform_settings)
    hold = meter.begin("a", "claims", "HIS", {"patient": "patient-1"}, 1, "delayed", subjects=["patient-1"])
    identifier = approved(privacy, "delete")
    privacy.fulfil("a", "admin-one", identifier)
    meter.complete(hold, {"private": "patient data from before erasure"})
    with sessions() as db:
        operation = db.get(UsageOperation, hold.operation_id)
        assert operation.state == "completed" and operation.response_ciphertext is None and operation.response_redacted
        assert db.scalar(select(func.count()).select_from(UsageSubject)) == 0


def test_export_expires_and_is_removed_from_storage(privacy, sessions):
    identifier = approved(privacy)
    privacy.fulfil("a", "admin-one", identifier)
    with sessions.begin() as db:
        row = db.get(PrivacyRequest, identifier)
        key = row.export_key
        row.export_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    with pytest.raises(ApiError) as gone:
        privacy.download("a", "admin-one", identifier)
    assert gone.value.status_code == 410
    privacy.cleanup_exports()
    assert not privacy.store.exists(key)


def test_trained_models_need_scope_review_even_when_the_training_upload_is_gone(privacy, sessions):
    from rcm.db.models import TrainingRun

    with sessions.begin() as db:
        db.add(TrainingRun(tenant_id="a", uploaded_by="controller-admin", filename="history.csv",
            file_key=None, status="done", started_at=datetime.now(UTC)))
    identifier = approved(privacy, "delete")
    with pytest.raises(ApiError) as blocked:
        privacy.fulfil("a", "admin-two", identifier)
    assert blocked.value.detail["code"] == "privacy_coverage"
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(Claim).where(Claim.tenant_id == "a")) == 2


def test_legacy_tenant_purge_cannot_bypass_a_recorded_retention_hold(privacy, sessions, platform_settings):
    from rcm.recovery_agent.desk import DeskError, purge

    with sessions.begin() as db:
        db.get(DataPolicy, "a").legal_hold = True
    with pytest.raises(DeskError) as blocked:
        purge(sessions, "a", platform_settings.data_dir, "platform-operator")
    assert blocked.value.code == "privacy_retention_hold"
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(Claim).where(Claim.tenant_id == "a")) == 2


def test_patient_linked_predictions_are_included_and_erased_without_touching_other_patients(privacy, sessions, platform_settings):
    from rcm.db.models import ScoredLine

    with sessions.begin() as db:
        for tenant, patient in (("a", "patient-1"), ("a", "patient-2"), ("b", "patient-1")):
            _, member = keys(patient, tenant, secret_value(platform_settings.hash_secret))
            db.add(ScoredLine(tenant_id=tenant, member_key=member, request_hash="hashed-request",
                line_hash="hashed-line", light="yellow", model_version="synthetic-version"))
    identifier = approved(privacy, "export")
    privacy.fulfil("a", "admin-two", identifier)
    with zipfile.ZipFile(io.BytesIO(privacy.download("a", "admin-two", identifier))) as archive:
        import json
        records = json.loads(archive.read("records.json"))["records"]["scored_lines"]
        assert len(records) == 1 and records[0]["tenant_id"] == "a"
    identifier = approved(privacy, "delete")
    privacy.fulfil("a", "admin-two", identifier)
    with sessions() as db:
        remaining = db.scalars(select(ScoredLine)).all()
        assert len(remaining) == 2
        assert len([r for r in remaining if r.tenant_id == "b"]) == 1
