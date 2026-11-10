"""Routes for matching names to what the model knows: dropdown options, saved aliases, a file pre-check."""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, File, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from rcm.batch.excel import UploadError, read_upload
from rcm.batch.jobs import suffix_for
from rcm.data.name_mapping import FIELDS, codes_by_service, search_known
from rcm.db.aliases import AliasError, delete_alias, list_aliases, load_aliases, save_alias
from rcm.db.models import AuditLog
from rcm.models.service import ScoringService
from rcm.platform.errors import ApiError
from rcm.platform.identity import User, require_role

MAX_UPLOAD = 50_000_000
Field_ = Literal["payer", "department", "service"]


class AliasIn(BaseModel):
    field: Field_
    source: str = Field(min_length=1, max_length=200)
    target: str = Field(min_length=1, max_length=200)


def register_mapping_routes(
    app: FastAPI, get_db: Callable, get_service: Callable[[Request], ScoringService]
) -> None:
    def profile_of(svc: ScoringService):
        if svc.reference is None:
            raise ApiError(409, "no_reference", "This model version has no name list; retrain it to enable name matching")
        return svc.reference

    @app.get("/v1/reference/options")
    def reference_options(field: Field_, q: str = "", limit: int = 50, user: User = Depends(require_role("viewer")),
                          svc: ScoringService = Depends(get_service)):
        """Known names for a dropdown. For services each option carries its codes and usual category."""
        profile = profile_of(svc)
        codes = codes_by_service(svc.service_map) if field == "service" else None
        return {"field": field, "options": search_known(profile, field, q, limit, codes)}

    @app.get("/v1/mapping")
    def mapping_list(user: User = Depends(require_role("operator")), db: Session = Depends(get_db)):
        return {"aliases": list_aliases(db, user.tenant_id)}

    @app.put("/v1/mapping")
    def mapping_save(body: AliasIn, request: Request, user: User = Depends(require_role("operator")),
                     svc: ScoringService = Depends(get_service), db: Session = Depends(get_db)):
        try:
            saved = save_alias(db, profile_of(svc), user.tenant_id, user.user_id, body.field, body.source, body.target)
        except AliasError as exc:
            raise ApiError(422, "invalid_alias", str(exc)) from exc
        db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="alias_saved", object_type="alias",
                        object_id=str(saved["id"]), ip=request.client.host if request.client else None))
        db.commit()
        return saved

    @app.delete("/v1/mapping/{alias_id}")
    def mapping_delete(alias_id: int, request: Request, user: User = Depends(require_role("operator")),
                       db: Session = Depends(get_db)):
        if not delete_alias(db, user.tenant_id, alias_id):
            raise ApiError(404, "not_found", "Alias not found")
        db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="alias_deleted", object_type="alias",
                        object_id=str(alias_id), ip=request.client.host if request.client else None))
        db.commit()
        return {"status": "deleted"}

    @app.post("/v1/mapping/check")
    async def mapping_check(request: Request, file: UploadFile = File(...), user: User = Depends(require_role("operator")),
                            svc: ScoringService = Depends(get_service), db: Session = Depends(get_db)):
        """Read an upload WITHOUT scoring it and list the names that are still unknown (with suggestions)."""
        profile_of(svc)
        content = await file.read(MAX_UPLOAD + 1)
        if len(content) > MAX_UPLOAD:
            raise ApiError(413, "payload_too_large", "File is larger than 50 MB")
        with tempfile.TemporaryDirectory(dir=_tmp_dir(request)) as folder:
            path = Path(folder) / f"upload{suffix_for(file.filename)}"
            path.write_bytes(content)
            try:
                raw = read_upload(path)
            except UploadError as exc:
                raise ApiError(422, "bad_upload", str(exc)) from exc
        return svc.mapping_report(raw, load_aliases(db, user.tenant_id), user.tenant_id)

    def _tmp_dir(request: Request) -> Path:
        folder = request.app.state.settings.data_dir / "tmp"
        folder.mkdir(parents=True, exist_ok=True)
        return folder


__all__ = ["register_mapping_routes", "FIELDS"]
