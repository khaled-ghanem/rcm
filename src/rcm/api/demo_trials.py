"""A prospect's own trial space in the demo (owner decision, 2026-11-12).

Beside the shared synthetic demo (`settings.demo_tenant`, which refuses uploads), each demo key may open a private
space: the tenant `trial-<demo key id>`, made on first use. It holds no synthetic world, so every service accepts the
prospect's own test files there; nobody else's key reaches it, and the shared demo never sees it. A trial tenant is a
real tenant for the clinical-text guard: no external model provider reads it.

Every file uploaded into a trial space is also kept, encrypted, in the deployment's file store under
`trial-files/<tenant>/` and listed in `trial_files`, so the owner can download it after the trial. One ASGI
middleware does this for every upload route (a multipart POST or PUT whose session belongs to a trial tenant), so a
new upload route is covered without touching it. Any other tenant's uploads are untouched: they are still deleted
after processing.

A trial space is purged (tables, kept files) `demo_trial_keep_days` after its key expired or was revoked, by a
thread of the demo's API process that looks every six hours.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
import shutil
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.requests import Request

from rcm.api.demo_spaces import PREFIX, ensure_trial, invite_of, is_trial, trial_tenant  # noqa: F401
from rcm.batch.storage import read_file, write_file
from rcm.config.settings import secret_value
from rcm.db.models import DemoInvite, Tenant, TrialFile
from rcm.platform.errors import ApiError
from rcm.platform.identity import decode_token

log = logging.getLogger(__name__)

FOLDER = "trial-files"
LOOK_EVERY_SECONDS = 6 * 3600
MAX_FILES_PER_REQUEST = 50
# which service a file came through, by the route's first segments (the batch kind decides prior_auth or insights)
SERVICES = (("/v1/claims", "claims"), ("/v1/recovery", "recovery"), ("/v1/admin/kb", "recovery"),
            ("/v1/dictation", "documentation"), ("/v1/mapping", "prior_auth"), ("/v1/desk", "recovery"))


def folder(settings, tenant_id: str) -> Path:
    return Path(settings.data_dir) / FOLDER / tenant_id


def service_of(path: str, query: str) -> str:
    if path.startswith("/v1/batches"):
        return "insights" if "kind=adjudicated" in query else "prior_auth"
    return next((service for prefix, service in SERVICES if path.startswith(prefix)), "other")


def keep(settings, sessions, tenant_id: str, user_id: str, path: str, query: str,
         files: list[tuple[str, bytes]]) -> None:
    """Store each original encrypted and list it; called from the middleware's thread pool."""
    target = folder(settings, tenant_id)
    target.mkdir(parents=True, exist_ok=True)
    route = "/".join(path.split("/")[:4])[:300]  # the route's first segments: never an id or a claim reference
    with sessions() as db:
        for filename, content in files:
            stored = target / f"{datetime.now(UTC):%Y%m%dT%H%M%S}-{secrets.token_hex(6)}.bin"
            write_file(stored, content)
            db.add(TrialFile(tenant_id=tenant_id, invite_id=invite_of(tenant_id), service=service_of(path, query),
                             path=route, filename=(filename or "upload")[:255], size=len(content),
                             sha256=hashlib.sha256(content).hexdigest(),
                             stored_as=str(stored.relative_to(Path(settings.data_dir))), created_by=user_id))
        db.commit()


def read_kept(settings, row: TrialFile) -> bytes:
    return read_file(Path(settings.data_dir) / row.stored_as)


class KeepTrialUploads:
    """ASGI middleware: a copy of every file a trial space uploads, before the route reads it (the body is replayed
    to the route unchanged). A failure to keep a copy is logged by its type and never fails the upload."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in ("POST", "PUT"):
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers") or [])
        auth = headers.get(b"authorization", b"").decode("latin-1")
        if not headers.get(b"content-type", b"").startswith(b"multipart/form-data") \
                or not auth.lower().startswith("bearer "):
            return await self.app(scope, receive, send)
        state = scope["app"].state
        try:
            user = decode_token(secret_value(state.settings.jwt_secret), auth[7:].strip())
        except ApiError:
            return await self.app(scope, receive, send)
        if not is_trial(user.tenant_id):
            return await self.app(scope, receive, send)

        chunks, more = [], True
        while more:
            message = await receive()
            if message["type"] != "http.request":
                return await self.app(scope, receive, send)  # the client left: nothing to keep
            chunks.append(message.get("body", b""))
            more = message.get("more_body", False)
        body = b"".join(chunks)

        def replay():
            sent = False

            async def next_message():
                nonlocal sent
                if not sent:
                    sent = True
                    return {"type": "http.request", "body": body, "more_body": False}
                return await receive()
            return next_message

        try:
            form = await Request(scope, receive=replay()).form(max_files=MAX_FILES_PER_REQUEST)
            try:
                files = [(v.filename or "upload", await v.read()) for _, v in form.multi_items()
                         if isinstance(v, UploadFile)]
            finally:
                await form.close()
            if files:
                query = scope.get("query_string", b"").decode("latin-1")
                await run_in_threadpool(keep, state.settings, state.sessions, user.tenant_id, user.user_id,
                                        scope["path"], query, files)
        except Exception as exc:  # the upload goes on; the owner sees fewer kept files
            log.warning("trial upload not kept: %s", type(exc).__name__)
        return await self.app(scope, replay(), send)


def purge_expired(settings, sessions, now: datetime | None = None) -> list[str]:
    """Purge every trial space whose key ended more than `demo_trial_keep_days` ago; the purged tenant ids."""
    from rcm.platform.privacy import purge as purging

    now = now or datetime.now(UTC)
    keep_for = timedelta(days=settings.demo_trial_keep_days)
    with sessions() as db:
        tenants = [t for t in db.scalars(select(Tenant.id).where(Tenant.id.like(f"{PREFIX}%"))) if is_trial(t)]
        due = []
        for tenant_id in tenants:
            invite = db.get(DemoInvite, invite_of(tenant_id))
            if invite is None:
                due.append(tenant_id)
                continue
            ended = min(t if t.tzinfo else t.replace(tzinfo=UTC) for t in (invite.revoked_at, invite.expires_at) if t)
            if ended + keep_for <= now:
                due.append(tenant_id)
    purged = []
    for tenant_id in due:
        try:
            purging.purge(settings, sessions, tenant_id, dry_run=False)
        except purging.Refused as exc:
            log.warning("trial space not purged: %s", type(exc).__name__)
            continue
        shutil.rmtree(folder(settings, tenant_id), ignore_errors=True)
        purged.append(tenant_id)
    return purged


def run_retention(settings, sessions, stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            gone = purge_expired(settings, sessions)
            if gone:
                log.info("trial spaces purged: %d", len(gone))
        except Exception as exc:
            log.error("trial retention failure: %s", type(exc).__name__)
        stop.wait(LOOK_EVERY_SECONDS)
