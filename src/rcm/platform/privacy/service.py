"""Verified requests produce scoped exports or erase live records; backup/processor erasure stays explicit.

The controller supplies the processing basis and checks identity. A support session or reseller API key cannot
fulfil requests. Legacy artifacts with no reliable subject index block automatic deletion and are visible as gaps.
"""

from __future__ import annotations

import fcntl
import io
import json
import uuid
import zipfile
from datetime import UTC, datetime, timedelta

from fastapi.encoders import jsonable_encoder
from sqlalchemy import func, select, update

from rcm.config.settings import secret_value
from rcm.db.models import AuditLog, Tenant
from rcm.jsonutil import json_safe
from rcm.platform.errors import ApiError
from rcm.platform.hashing import hash_identifier
from rcm.platform.metering.service import data_cipher, digest, utc
from rcm.platform.operations.models import BackupRun
from rcm.platform.privacy.models import DataPolicy, DeletionTombstone, FileDeletion, PrivacyRequest
from rcm.platform.privacy.subjects import coverage, erase, export_rows, file_keys, groups, keys


def event(db, tenant: str, actor: str, action: str, identifier: str) -> None:
    db.add(AuditLog(tenant_id=tenant, user_id=actor, action=action, object_type="privacy", object_id=identifier))


def policy_json(policy: DataPolicy | None) -> dict | None:
    return json_safe({c.name: getattr(policy, c.name) for c in policy.__table__.columns}) if policy else None


class PrivacyService:
    def __init__(self, sessions, settings, store):
        self.sessions, self.settings, self.store = sessions, settings, store

    def cipher(self):
        cipher = data_cipher(secret_value(self.settings.data_key))
        if cipher is None:
            raise ApiError(503, "privacy_encryption", "Configure encryption before storing identity or exporting records")
        return cipher

    def payload(self, request: PrivacyRequest) -> dict:
        return json.loads(self.cipher().decrypt(request.subject_ciphertext.encode())) if request.subject_ciphertext else {}

    def public(self, row: PrivacyRequest) -> dict:
        patient = self.payload(row).get("patient_id", "")
        return json_safe({"id": row.id, "kind": row.kind, "state": row.state, "subject_hint": "***" + patient[-4:],
            "created_by": row.created_by, "created_at": row.created_at, "due_on": row.due_on,
            "verified_by": row.verified_by, "approved_by": row.approved_by, "summary": {key: value for key, value in row.summary.items()
                if key in {"records", "deleted", "coverage_gaps"}},
            "export_expires_at": row.export_expires_at, "live_deleted_at": row.live_deleted_at,
            "completed_at": row.completed_at})

    @staticmethod
    def owned(db, tenant: str, identifier: str) -> PrivacyRequest:
        row = db.get(PrivacyRequest, identifier)
        if row is None or row.tenant_id != tenant:
            raise ApiError(404, "not_found", "Privacy request not found")
        return row

    def create(self, tenant: str, actor: str, kind: str, patient: str, reason: str) -> dict:
        if not patient.strip():
            raise ApiError(422, "privacy_identity", "Enter the identifier used in the imported records")
        with self.sessions.begin() as db:
            row = PrivacyRequest(tenant_id=tenant, kind=kind, created_by=actor,
                subject_hash=digest(secret_value(self.settings.hash_secret), tenant, "subject", patient.strip()),
                subject_ciphertext=self.cipher().encrypt(json.dumps({"patient_id": patient.strip(), "reason": reason}).encode()).decode(),
                due_on=(datetime.now(UTC) + timedelta(days=30)).date())
            db.add(row)
            db.flush()
            event(db, tenant, actor, "privacy_requested", row.id)
            return self.public(row)

    def verify(self, tenant: str, actor: str, identifier: str, method: str, evidence: str) -> dict:
        with self.sessions.begin() as db:
            db.execute(update(Tenant).where(Tenant.id == tenant).values(name=Tenant.name))
            row = self.owned(db, tenant, identifier)
            if row.state != "pending":
                raise ApiError(409, "privacy_state", "Only a pending request can have its identity verified")
            payload = self.payload(row)
            payload["identity_evidence"] = evidence
            row.subject_ciphertext = self.cipher().encrypt(json.dumps(payload).encode()).decode()
            row.verified_by, row.verified_at, row.verification_method = actor, datetime.now(UTC), method
            row.state = "verified"
            event(db, tenant, actor, "privacy_identity_verified", row.id)
            return self.public(row)

    def approve(self, tenant: str, actor: str, identifier: str) -> dict:
        with self.sessions.begin() as db:
            db.execute(update(Tenant).where(Tenant.id == tenant).values(name=Tenant.name))
            row, policy = self.owned(db, tenant, identifier), db.get(DataPolicy, tenant)
            if row.state not in {"verified", "approved", "retention_hold", "export_expired"} or not row.verified_by:
                raise ApiError(409, "privacy_identity", "Verify identity before approval")
            if policy is None:
                raise ApiError(409, "privacy_policy_required", "Record the processing and retention policy first")
            if policy.four_eyes and row.created_by == actor:
                raise ApiError(403, "privacy_four_eyes", "A different administrator must approve this request")
            row.approved_by, row.policy_version = actor, policy.version
            if row.kind == "delete" and (policy.legal_hold or (policy.preserve_until and policy.preserve_until >= datetime.now(UTC).date())):
                row.state = "retention_hold"
            else:
                row.state = "approved"
            event(db, tenant, actor, "privacy_approved", row.id)
            return self.public(row)

    def fulfil(self, tenant: str, actor: str, identifier: str) -> dict:
        with self.sessions.begin() as db:
            db.execute(update(Tenant).where(Tenant.id == tenant).values(name=Tenant.name))
            row, policy = self.owned(db, tenant, identifier), db.get(DataPolicy, tenant)
            if row.state in {"files_pending", "awaiting_external_erasure", "live_deleted"}:
                retry_files = True
                kind, payload, execution = row.kind, {}, row.execution_id
            else:
                retry_files = False
                if row.state != "approved" or policy is None or policy.version != row.policy_version:
                    raise ApiError(409, "privacy_state", "Approval must match the current processing policy")
                if row.kind == "delete" and (policy.legal_hold or (policy.preserve_until and policy.preserve_until >= datetime.now(UTC).date())):
                    raise ApiError(409, "privacy_retention_hold", "Records remain subject to a retention hold")
                row.state, row.execution_id, row.processing_at = "processing", str(uuid.uuid4()), datetime.now(UTC)
                kind, payload, execution = row.kind, self.payload(row), row.execution_id
        if retry_files:
            self.write_registry()
            self.delete_files(tenant, identifier)
        else:
            assert execution is not None
            try:
                if kind == "export":
                    self.make_export(tenant, actor, identifier, payload["patient_id"], execution)
                else:
                    self.delete_live(tenant, actor, identifier, payload["patient_id"], execution)
                    self.delete_files(tenant, identifier)
            except Exception:
                with self.sessions.begin() as db:
                    row = self.owned(db, tenant, identifier)
                    if row.state == "processing" and row.execution_id == execution:
                        row.state = "approved"
                raise
        with self.sessions() as db:
            return self.public(self.owned(db, tenant, identifier))

    def make_export(self, tenant: str, actor: str, identifier: str, patient: str, execution: str) -> None:
        member, history = keys(patient, tenant, secret_value(self.settings.hash_secret))
        with self.sessions() as db:
            found, gaps = groups(db, tenant, member, history), coverage(db, tenant)
            rows = export_rows(found)
            files = file_keys(found, tenant)
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
            encoded = json.dumps(jsonable_encoder({"patient_id": patient, "records": rows, "coverage_gaps": gaps}), ensure_ascii=False).encode()
            if len(encoded) > self.settings.privacy_export_max_bytes:
                raise ApiError(413, "privacy_export_size", "Arrange a protected offline export for this volume")
            archive.writestr("records.json", encoded)
            total = len(encoded)
            for index, file_key in enumerate(files):
                if not self.store.exists(file_key):
                    continue  # text-only documents have their complete sections in records.json
                content = self.store.get_bytes(file_key)
                total += len(content)
                if total > self.settings.privacy_export_max_bytes:
                    raise ApiError(413, "privacy_export_size", "Arrange a protected offline export for this volume")
                # Uploaded objects can be sealed by the clinical file layer. Deliver the original only after decryption.
                from rcm.platform.sealing import MAGIC

                if content.startswith(MAGIC):
                    content = self.cipher().decrypt(content[len(MAGIC):])
                archive.writestr(f"attachments/{index + 1}.bin", content)
        key = f"privacy/exports/{identifier}-{execution}.bin"
        self.store.put_bytes(key, self.cipher().encrypt(output.getvalue()))
        with self.sessions.begin() as db:
            row = self.owned(db, tenant, identifier)
            if row.state != "processing" or row.execution_id != execution:
                self.store.delete(key)
                raise ApiError(409, "privacy_state", "This export attempt was superseded")
            row.export_key, row.export_expires_at = key, datetime.now(UTC) + timedelta(hours=24)
            row.summary = {"records": {name: len(value) for name, value in rows.items()}, "coverage_gaps": gaps}
            row.state = "export_partial" if any(gaps.values()) else "export_ready"
            event(db, tenant, actor, "privacy_export_prepared", row.id)

    def delete_live(self, tenant: str, actor: str, identifier: str, patient: str, execution: str) -> None:
        member, history = keys(patient, tenant, secret_value(self.settings.hash_secret))
        with self.sessions.begin() as db:
            db.execute(update(Tenant).where(Tenant.id == tenant).values(name=Tenant.name))
            row, policy = self.owned(db, tenant, identifier), db.get(DataPolicy, tenant)
            if row.state != "processing" or row.execution_id != execution:
                raise ApiError(409, "privacy_state", "This deletion attempt was superseded")
            if not policy or policy.version != row.policy_version or policy.legal_hold or (
                    policy.preserve_until and policy.preserve_until >= datetime.now(UTC).date()):
                raise ApiError(409, "privacy_retention_hold", "The current policy does not permit this deletion")
            gaps = coverage(db, tenant)
            if any(gaps.values()):
                raise ApiError(409, "privacy_coverage", "Shared or unindexed artifacts require manual reconciliation",
                               [{"coverage_gaps": gaps}])
            found = groups(db, tenant, member, history)
            request_hashes = [hash_identifier(c.claim_ref, secret_value(self.settings.hash_secret)) for c in found["claims"]]
            counts, files = erase(db, tenant, member, history, row.subject_hash, request_hashes)
            # Invalidate all earlier exports of this subject; encrypted evidence of the request is no longer needed.
            related = db.scalars(select(PrivacyRequest).where(PrivacyRequest.tenant_id == tenant,
                                                             PrivacyRequest.subject_hash == row.subject_hash))
            for previous in related:
                if previous.export_key:
                    files.append(previous.export_key)
                    previous.export_key = None
                    if previous.id != identifier:
                        previous.state = "expired"
                previous.subject_ciphertext = None
            for key in sorted(set(files)):
                db.add(FileDeletion(request_id=identifier, tenant_id=tenant,
                                   key_ciphertext=self.cipher().encrypt(key.encode()).decode()))
            tombstone = db.get(DeletionTombstone, (tenant, row.subject_hash))
            if tombstone is None:
                tombstone = DeletionTombstone(tenant_id=tenant, subject_hash=row.subject_hash, member_key=member,
                                             history_key=history, request_id=identifier, request_hashes=request_hashes)
                db.add(tombstone)
            else:
                tombstone.request_id, tombstone.deleted_at = identifier, datetime.now(UTC)
                tombstone.request_hashes = sorted(set(tombstone.request_hashes + request_hashes))
            row.state, row.live_deleted_at, row.summary = "files_pending", datetime.now(UTC), {"deleted": counts}
            event(db, tenant, actor, "privacy_live_records_deleted", row.id)
        self.write_registry()

    def delete_files(self, tenant: str, identifier: str) -> None:
        with self.sessions() as db:
            pending = [(t.id, t.key_ciphertext) for t in db.scalars(select(FileDeletion).where(
                FileDeletion.tenant_id == tenant, FileDeletion.request_id == identifier, FileDeletion.done.is_(False)))]
        for task_id, encrypted in pending:
            key = self.cipher().decrypt(encrypted.encode()).decode()
            self.store.delete(key)  # failure remains a durable pending task; no false completion
            with self.sessions.begin() as db:
                task = db.get(FileDeletion, task_id)
                task.done = True
        with self.sessions.begin() as db:
            row = self.owned(db, tenant, identifier)
            if row.state in {"files_pending", "live_deleted", "awaiting_external_erasure"}:
                row.state = "awaiting_external_erasure"

    def acknowledge_external_erasure(self, tenant: str, actor: str, identifier: str, evidence: str) -> dict:
        with self.sessions.begin() as db:
            db.execute(update(Tenant).where(Tenant.id == tenant).values(name=Tenant.name))
            row = self.owned(db, tenant, identifier)
            if row.state != "awaiting_external_erasure" or not row.live_deleted_at:
                raise ApiError(409, "privacy_state", "Complete live deletion first")
            old = db.scalar(select(func.count()).select_from(BackupRun).where(
                BackupRun.started_at <= row.live_deleted_at, BackupRun.state.in_(["completed", "running", "failed"]))) or 0
            if old:
                raise ApiError(409, "privacy_backups_pending", "Backups predating deletion are still retained")
            if not evidence.strip():
                raise ApiError(422, "privacy_evidence", "Record the controller's external erasure verification")
            row.summary = {**row.summary, "external_erasure_evidence": self.cipher().encrypt(evidence.encode()).decode()}
            row.state, row.completed_at = "completed", datetime.now(UTC)
            event(db, tenant, actor, "privacy_erasure_completed", row.id)
            return self.public(row)

    def download(self, tenant: str, actor: str, identifier: str) -> bytes:
        with self.sessions.begin() as db:
            row = self.owned(db, tenant, identifier)
            if row.state not in {"export_ready", "export_partial"} or not row.export_key or not row.export_expires_at or utc(row.export_expires_at) <= datetime.now(UTC):
                raise ApiError(410, "privacy_export_expired", "This protected export is unavailable or expired")
            content = self.cipher().decrypt(self.store.get_bytes(row.export_key))
            event(db, tenant, actor, "privacy_export_downloaded", row.id)
            return content

    def write_registry(self) -> None:
        directory = self.settings.data_dir / "privacy"
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (directory / ".registry.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.sessions() as db:
                rows = db.scalars(select(DeletionTombstone)).all()
                payload = {"generated_at": datetime.now(UTC).isoformat(), "tombstones": [json_safe(
                    {c.name: getattr(row, c.name) for c in row.__table__.columns}) for row in rows]}
            encrypted = self.cipher().encrypt(json.dumps(jsonable_encoder(payload)).encode())
            self.store.put_bytes("privacy/deletion-registry.bin", encrypted)
            if self.settings.backup_replica_dir:
                import os

                replica = self.settings.backup_replica_dir
                replica.mkdir(parents=True, exist_ok=True, mode=0o700)
                pending = replica / ".deletion-registry.part"
                with os.fdopen(os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as handle:
                    handle.write(encrypted)
                pending.replace(replica / "deletion-registry.bin")

    def retry_file_deletions(self) -> None:
        with self.sessions() as db:
            pending = [(r.tenant_id, r.id) for r in db.scalars(select(PrivacyRequest).where(
                PrivacyRequest.state == "files_pending").limit(100))]
        if pending:
            self.write_registry()
        for tenant, identifier in pending:
            self.delete_files(tenant, identifier)

    def cleanup_exports(self) -> None:
        with self.sessions() as db:
            expired = [(r.id, r.tenant_id, r.export_key) for r in db.scalars(select(PrivacyRequest).where(
                PrivacyRequest.export_key.is_not(None), PrivacyRequest.export_expires_at <= datetime.now(UTC)))]
        for identifier, tenant, key in expired:
            self.store.delete(key)
            with self.sessions.begin() as db:
                row = self.owned(db, tenant, identifier)
                row.export_key, row.state = None, "export_expired"
                row.approved_by, row.policy_version = None, None

    def record_export_delivery(self, tenant: str, actor: str, identifier: str, evidence: str) -> dict:
        with self.sessions.begin() as db:
            db.execute(update(Tenant).where(Tenant.id == tenant).values(name=Tenant.name))
            row = self.owned(db, tenant, identifier)
            if row.kind != "export" or row.state != "export_ready":
                raise ApiError(409, "privacy_coverage", "Resolve all export coverage gaps before recording full delivery")
            if row.export_key:
                self.store.delete(row.export_key)
            row.export_key, row.subject_ciphertext = None, None
            row.summary = {**row.summary, "delivery_evidence": self.cipher().encrypt(evidence.encode()).decode()}
            row.state, row.completed_at = "completed", datetime.now(UTC)
            event(db, tenant, actor, "privacy_export_delivered", identifier)
            return self.public(row)
