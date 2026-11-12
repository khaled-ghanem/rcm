"""Demo keys: after the introductory meeting the admin gives a prospect a key that opens the synthetic demo.

The public "try the demo" door is gone: a visitor books a meeting (the booking page), meets the founder, and then gets
a key from the admin console (`/v1/admin/demo-invites`). The key is `tq_demo_` + random characters, shown once; the
database keeps its HMAC, who it is for and when it expires. `POST /v1/auth/demo {key}` (auth_routes) turns a valid key
into a session in `settings.demo_tenant`, never longer than the key has left.

When the demo pulls its keys from Control (rcm.platform.operations.demo_keys) the owner issues and revokes them there:
the routes below answer 409 `managed_by_control` for POST and DELETE, GET stays. A key made in Control is kept as the
SHA-256 of the key (Control's rule, no shared secret); a key made here before is kept as an HMAC. A typed key is
looked up by both, so each kind keeps working until it expires or is revoked.
"""

from __future__ import annotations

import csv
import io
import json
import secrets
import zipfile
from datetime import UTC, date, datetime, time, timedelta

from fastapi import Depends, FastAPI, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from rcm.api import demo_trials
from rcm.api.demo_spaces import _aware, invite_hash, invite_hashes, invite_state  # noqa: F401
from rcm.config.settings import secret_value
from rcm.db.dictation_models import ClinicalDictationEncounter
from rcm.db.models import AuditLog, DemoInvite, TrialFile
from rcm.jsonutil import json_safe
from rcm.platform.errors import ApiError
from rcm.platform.identity import User, require_role
from rcm.platform.operations.demo_keys import pulls, refuse_if_managed

PREFIX = "tq_demo_"


class InviteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    organization: str = Field(default="", max_length=150)
    email: str = Field(default="", max_length=200)
    days: int | None = Field(default=None, ge=1, le=60)


def _row(row: DemoInvite) -> dict:
    return json_safe({"id": row.id, "name": row.name, "organization": row.organization, "email": row.email,
                      "prefix": row.prefix, "state": invite_state(row), "expires_at": row.expires_at,
                      "created_by": row.created_by, "created_at": row.created_at, "last_used_at": row.last_used_at,
                      "uses": row.uses})


def register_demo_invite_routes(app: FastAPI) -> None:
    @app.get("/v1/admin/demo-invites")
    def list_invites(request: Request, user: User = Depends(require_role("admin"))):
        with request.app.state.sessions() as db:
            rows = db.scalars(select(DemoInvite).where(DemoInvite.tenant_id == user.tenant_id)
                              .order_by(DemoInvite.id.desc())).all()
            settings = request.app.state.settings
            return {"invites": [_row(r) for r in rows], "demo_tenant": settings.demo_tenant or None,
                    "managed_by_control": pulls(settings)}

    @app.post("/v1/admin/demo-invites", status_code=201)
    def create_invite(body: InviteIn, request: Request, user: User = Depends(require_role("admin"))):
        """The key is in this answer only; send it to the person after the meeting."""
        settings = request.app.state.settings
        refuse_if_managed(settings)
        if not settings.demo_tenant:
            raise ApiError(409, "no_demo", "Set RCM_DEMO_TENANT to the synthetic tenant the demo opens")
        key = PREFIX + secrets.token_urlsafe(18)
        days = body.days or settings.demo_invite_days
        with request.app.state.sessions() as db:
            row = DemoInvite(tenant_id=user.tenant_id, name=body.name.strip(), organization=body.organization.strip(),
                             email=body.email.strip(), prefix=key[:12], key_hash=invite_hash(key, secret_value(settings.hash_secret)),
                             expires_at=datetime.now(UTC) + timedelta(days=days), created_by=user.user_id)
            db.add(row)
            db.flush()
            db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="demo_key_created",
                            object_type="demo_invite", object_id=str(row.id)))
            db.commit()
            return {**_row(row), "key": key}

    @app.delete("/v1/admin/demo-invites/{invite_id}", status_code=204)
    def revoke_invite(invite_id: int, request: Request, user: User = Depends(require_role("admin"))):
        refuse_if_managed(request.app.state.settings)
        with request.app.state.sessions() as db:
            row = db.get(DemoInvite, invite_id)
            if row is None or row.tenant_id != user.tenant_id:
                raise ApiError(404, "not_found", "Demo key not found")
            if row.revoked_at is None:
                row.revoked_at = datetime.now(UTC)
                db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="demo_key_revoked",
                                object_type="demo_invite", object_id=str(invite_id)))
                db.commit()

    @app.get("/v1/admin/demo-invites/dictations")
    def export_dictations(request: Request, start: date, end: date, key: str | None = None,
                          user: User = Depends(require_role("admin"))):
        """The dictations prospects made in the demo between two dates, as a CSV file (Excel opens it in Arabic).

        Only the demo tenant's dictations made by this organization's demo keys come out, each with the key's name
        and organization, so the owner can follow up a trial (step: the KLIMA trial, 2026-11-12). The audit records
        who downloaded which period and how many rows, never their content."""
        settings = request.app.state.settings
        if not settings.demo_tenant:
            raise ApiError(404, "no_demo", "No demo is offered on this server")
        if end < start or (end - start).days > 92:
            raise ApiError(422, "bad_period", "Choose a period of at most 92 days, the end not before the start")
        since = datetime.combine(start, time.min, UTC)
        until = datetime.combine(end + timedelta(days=1), time.min, UTC)
        with request.app.state.sessions() as db:
            keys = {f"demo:{k.prefix}": k for k in db.scalars(
                select(DemoInvite).where(DemoInvite.tenant_id == user.tenant_id))}
            if key is not None:
                keys = {who: k for who, k in keys.items() if k.prefix == key}
            spaces = [settings.demo_tenant] + [demo_trials.trial_tenant(k.id) for k in keys.values()]
            rows = db.scalars(select(ClinicalDictationEncounter).where(
                ClinicalDictationEncounter.tenant_id.in_(spaces),
                ClinicalDictationEncounter.created_by.in_(list(keys) or [""]),
                ClinicalDictationEncounter.created_at >= since, ClinicalDictationEncounter.created_at < until,
            ).order_by(ClinicalDictationEncounter.created_at)).all()
            out = io.StringIO()
            sheet = csv.writer(out)
            sheet.writerow(["created_at", "demo_key", "person", "organization", "space", "status", "language", "duration_s",
                            "payer", "department", "dictation", "clinical_form", "suggested_diagnoses",
                            "suggested_procedures", "approved_codes", "structured_by"])
            for e in rows:
                k = keys[e.created_by]
                sheet.writerow([
                    _aware(e.created_at).isoformat(), k.prefix, k.name, k.organization,
                    "own" if demo_trials.is_trial(e.tenant_id) else "sample", e.status, e.language or "",
                    "" if e.duration_s is None else round(e.duration_s, 1), e.payer_id or "", e.department or "",
                    (e.raw_transcription or {}).get("text", ""),
                    json.dumps(e.clinical_form_json or {}, ensure_ascii=False),
                    " ".join(str(c.get("code", "")) for c in (e.suggested_diagnoses_json or []) if isinstance(c, dict)),
                    " ".join(str(c.get("code", "")) for c in (e.suggested_procedures_json or []) if isinstance(c, dict)),
                    json.dumps(e.approved_codes_json or {}, ensure_ascii=False), e.structured_by or "",
                ])
            db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="demo_dictations_exported",
                            object_type="demo_invite", object_id=key or "all",
                            detail={"start": start.isoformat(), "end": end.isoformat(), "rows": len(rows)}))
            db.commit()
        name = f"teriaq-demo-dictations-{start.isoformat()}-to-{end.isoformat()}.csv"
        return Response("﻿" + out.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})

    def _own_invite(request: Request, user: User, invite_id: int) -> DemoInvite:
        if not request.app.state.settings.demo_tenant:
            raise ApiError(404, "no_demo", "No demo is offered on this server")
        with request.app.state.sessions() as db:
            invite = db.get(DemoInvite, invite_id)
            if invite is None or invite.tenant_id != user.tenant_id:
                raise ApiError(404, "not_found", "Demo key not found")
            db.expunge(invite)
            return invite

    def _audit(request: Request, user: User, invite_id: int, what: str, files: int) -> None:
        with request.app.state.sessions() as db:
            db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="demo_trial_files_downloaded",
                            object_type="demo_invite", object_id=str(invite_id), detail={"what": what, "files": files}))
            db.commit()

    def _filename(row: TrialFile) -> str:
        name = "".join(c if c.isalnum() or c in "._- " else "_" for c in row.filename).strip() or "upload"
        return f"{row.id}-{name}"[:150]

    @app.get("/v1/admin/demo-invites/{invite_id}/files")
    def list_trial_files(invite_id: int, request: Request, user: User = Depends(require_role("admin"))):
        """The files a key's own trial space uploaded, newest first (their names and sizes, not their content)."""
        _own_invite(request, user, invite_id)
        with request.app.state.sessions() as db:
            rows = db.scalars(select(TrialFile).where(TrialFile.invite_id == invite_id,
                                                      TrialFile.tenant_id == demo_trials.trial_tenant(invite_id))
                              .order_by(TrialFile.id.desc())).all()
            return {"files": [json_safe({"id": r.id, "service": r.service, "filename": r.filename, "size": r.size,
                                         "created_at": r.created_at}) for r in rows]}

    @app.get("/v1/admin/demo-invites/{invite_id}/files/all")
    def download_all_trial_files(invite_id: int, request: Request, user: User = Depends(require_role("admin"))):
        """Every file of a key's trial space in one zip, each in a folder named after its service."""
        invite = _own_invite(request, user, invite_id)
        settings = request.app.state.settings
        with request.app.state.sessions() as db:
            rows = db.scalars(select(TrialFile).where(TrialFile.invite_id == invite_id,
                                                      TrialFile.tenant_id == demo_trials.trial_tenant(invite_id))
                              .order_by(TrialFile.id)).all()
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            for row in rows:
                archive.writestr(f"{row.service}/{_filename(row)}", demo_trials.read_kept(settings, row))
        _audit(request, user, invite_id, "all", len(rows))
        label = "".join(c if c.isalnum() else "-" for c in (invite.organization or invite.name)).strip("-") or "trial"
        return Response(out.getvalue(), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="teriaq-trial-{label}.zip"',
                                 "Cache-Control": "no-store"})

    @app.get("/v1/admin/demo-invites/{invite_id}/files/{file_id}")
    def download_trial_file(invite_id: int, file_id: int, request: Request,
                            user: User = Depends(require_role("admin"))):
        _own_invite(request, user, invite_id)
        with request.app.state.sessions() as db:
            row = db.get(TrialFile, file_id)
            if row is None or row.invite_id != invite_id or row.tenant_id != demo_trials.trial_tenant(invite_id):
                raise ApiError(404, "not_found", "File not found")
            db.expunge(row)
        content = demo_trials.read_kept(request.app.state.settings, row)
        _audit(request, user, invite_id, str(file_id), 1)
        return Response(content, media_type="application/octet-stream",
                        headers={"Content-Disposition": f'attachment; filename="{_filename(row)}"',
                                 "Cache-Control": "no-store"})
