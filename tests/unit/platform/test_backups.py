import io
import tarfile
from datetime import date

import pytest
from cryptography.exceptions import InvalidTag
from cryptography.fernet import Fernet

from rcm.config.settings import secret_value
from rcm.db.models import Tenant
from rcm.db.world_models import Claim, ClaimDocument
from rcm.platform.operations.backups import (
    BackupError,
    EncryptedWriter,
    create_backup,
    record_restore_verification,
    restore_backup,
)
from rcm.platform.operations.models import BackupRun


def test_encrypted_database_and_papers_restore_with_verified_counts_and_decryption(sessions, platform_settings, tmp_path):
    with sessions.begin() as db:
        db.add(Tenant(id="hospital", name="Synthetic hospital"))
        claim = Claim(tenant_id="hospital", claim_ref="C-1", member_key="hash", payer="PAYER", encounter_type="outpatient",
                      service_date=date(2026, 11, 1), submitted_on=date(2026, 11, 2),
                      diagnoses=["PRIVATE-SYNTHETIC-CLINICAL-TEXT"], origin="uploaded")
        db.add(claim)
        db.flush()
        db.add(ClaimDocument(tenant_id="hospital", claim_id=claim.id, doc_ref="D-1", doc_type="clinical_note",
                            title="Synthetic document", sections=[{"text": "PRIVATE-SYNTHETIC-EVIDENCE"}], origin="uploaded"))
    paper = platform_settings.data_dir / "papers" / "hospital_D-1.bin"
    paper.parent.mkdir()
    paper.write_bytes(b"synthetic original paper")
    platform_settings.backup_replica_dir = tmp_path / "replica"
    result = create_backup(platform_settings, sessions)
    artifact = platform_settings.backup_dir / result["artifact_name"]
    assert b"PRIVATE-SYNTHETIC" not in artifact.read_bytes()
    assert artifact.stat().st_mode & 0o777 == 0o600
    receipt = restore_backup(artifact, tmp_path / "restored", secret_value(platform_settings.data_key))
    assert receipt["checks"]["counts"]["claims"] == 1
    assert receipt["checks"]["decrypted_column_samples"] == 2
    assert (tmp_path / "restored" / "papers" / "hospital_D-1.bin").read_bytes() == b"synthetic original paper"
    assert (tmp_path / "restored" / ".restore-quarantine").exists()
    assert result["replica_copies"] == 1
    assert (platform_settings.backup_replica_dir / artifact.name).read_bytes() == artifact.read_bytes()
    record_restore_verification(sessions, tmp_path / "restored" / ".restore-receipt", secret_value(platform_settings.data_key))
    with sessions() as db:
        assert db.get(BackupRun, result["id"]).restored_at is not None


def test_tampering_is_rejected_before_extracting_any_content(sessions, platform_settings, tmp_path):
    result = create_backup(platform_settings, sessions)
    path = platform_settings.backup_dir / result["artifact_name"]
    content = bytearray(path.read_bytes())
    content[-20] ^= 1
    path.write_bytes(content)
    with pytest.raises(InvalidTag):
        restore_backup(path, tmp_path / "restored", secret_value(platform_settings.data_key))
    assert not (tmp_path / "restored").exists()


def test_restore_never_overwrites_an_existing_directory(sessions, platform_settings, tmp_path):
    result = create_backup(platform_settings, sessions)
    target = tmp_path / "existing"
    target.mkdir()
    marker = target / "important.txt"
    marker.write_text("keep")
    with pytest.raises(BackupError, match="new_directory"):
        restore_backup(platform_settings.backup_dir / result["artifact_name"], target, secret_value(platform_settings.data_key))
    assert marker.read_text() == "keep"


def test_key_rotation_can_restore_an_archive_encrypted_with_the_old_key(sessions, platform_settings, tmp_path):
    result = create_backup(platform_settings, sessions)
    new_key = Fernet.generate_key().decode()
    receipt = restore_backup(platform_settings.backup_dir / result["artifact_name"], tmp_path / "restored",
                             new_key + "," + secret_value(platform_settings.data_key))
    assert receipt["checks"]["authenticated"]


def test_a_signed_archive_with_path_traversal_is_still_refused(platform_settings, tmp_path):
    import base64
    artifact = tmp_path / "malformed.tqb"
    with artifact.open("wb") as handle:
        writer = EncryptedWriter(handle, base64.urlsafe_b64decode(secret_value(platform_settings.data_key)))
        with tarfile.open(fileobj=writer, mode="w|gz") as archive:
            info = tarfile.TarInfo("../escape.txt")
            info.size = 4
            archive.addfile(info, io.BytesIO(b"data"))
        writer.finish()
    with pytest.raises(BackupError, match="unsafe_archive_path"):
        restore_backup(artifact, tmp_path / "restored", secret_value(platform_settings.data_key))
    assert not (tmp_path / "escape.txt").exists()


def test_object_store_files_missing_from_local_cache_are_included(sessions, platform_settings, tmp_path):
    from rcm.services.s3_storage import LocalStore
    class RemoteStore(LocalStore):
        kind = "s3"
    store = RemoteStore(tmp_path / "remote")
    store.put_bytes("uploads/doctor_audio/hospital/sample.wav", b"synthetic remote audio")
    result = create_backup(platform_settings, sessions, store)
    restore_backup(platform_settings.backup_dir / result["artifact_name"], tmp_path / "restored", secret_value(platform_settings.data_key))
    assert (tmp_path / "restored" / "uploads/doctor_audio/hospital/sample.wav").read_bytes() == b"synthetic remote audio"


def test_a_failed_replica_keeps_a_tracked_artifact_and_expires_without_blocking_privacy_forever(sessions, platform_settings, tmp_path):
    from datetime import UTC, datetime, timedelta
    from unittest.mock import patch

    from sqlalchemy import select

    from rcm.platform.operations.worker import cleanup

    platform_settings.backup_replica_dir = tmp_path / "replica"
    with patch("rcm.platform.operations.backups.shutil.copyfile", side_effect=OSError("synthetic replica unavailable")):
        with pytest.raises(OSError):
            create_backup(platform_settings, sessions)
    with sessions() as db:
        failed = db.scalar(select(BackupRun))
        assert failed.state == "failed" and failed.artifact_name
        name = failed.artifact_name
        assert (platform_settings.backup_dir / name).exists()
    cleanup(sessions, platform_settings, datetime.now(UTC) + timedelta(days=platform_settings.backup_keep_days + 1))
    with sessions() as db:
        assert db.scalar(select(BackupRun)).state == "expired"
    assert not (platform_settings.backup_dir / name).exists()
