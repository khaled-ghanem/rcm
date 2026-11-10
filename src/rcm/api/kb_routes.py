"""Admin routes of the knowledge base: what the tenant has on file for its payers (settings, contracts with their
clauses and price lists) and its own regulation text, next to the shared NPHIES / CHI sections.

Reading needs the operator role; every change needs admin and is audit-logged. A sandbox tenant (one holding a
synthetic world) refuses uploads with 409 `sandbox_tenant`, so real and synthetic knowledge never mix. Price lists
are uploaded as Excel or CSV (`.../prices/upload`, up to 20 MB); everything else is JSON.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any, Literal

from fastapi import Depends, FastAPI, File, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from rcm.jsonutil import json_safe
from rcm.platform.errors import ApiError
from rcm.platform.identity import User, require_role
from rcm.world import kb

MAX_PRICE_FILE = 20_000_000
Topic = Literal["general", "pricing", "authorization", "emergency", "submission", "resubmission", "disputes", "coverage",
                "followup", "documents"]


class SettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    settings: dict[str, Any] = Field(max_length=20)


class ClauseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ref: str = Field(min_length=1, max_length=32)
    topic: Topic | None = None
    title: str | None = Field(default=None, max_length=300)
    text_en: str | None = Field(default=None, max_length=20_000)
    text_ar: str | None = Field(default=None, max_length=20_000)
    meaning: dict[str, Any] | None = None


class PriceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    service_code: str = Field(min_length=1, max_length=64)
    service_name: str | None = Field(default=None, max_length=300)
    price: float = Field(gt=0)
    effective_from: date | None = None
    effective_to: date | None = None


class ContractIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payer: str = Field(min_length=1, max_length=200)
    reference: str = Field(min_length=1, max_length=100)
    title: str | None = Field(default=None, max_length=300)
    effective_from: date
    effective_to: date | None = None
    terms: dict[str, Any] = Field(default_factory=dict)
    clauses: list[ClauseIn] = Field(default_factory=list, max_length=500)
    prices: list[PriceIn] = Field(default_factory=list, max_length=5000)
    source_name: str | None = Field(default=None, max_length=255)


class ClausesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    clauses: list[ClauseIn] = Field(min_length=1, max_length=500)
    replace: bool = False


class SplitIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=200_000)


class RegulationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = Field(min_length=1, max_length=64)
    ref: str = Field(min_length=1, max_length=64)
    title: str | None = Field(default=None, max_length=300)
    text: str = Field(min_length=1, max_length=20_000)
    text_ar: str | None = Field(default=None, max_length=20_000)
    url: str | None = Field(default=None, max_length=500)


class RegulationsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sections: list[RegulationIn] = Field(min_length=1, max_length=500)


def register_kb_routes(app: FastAPI, get_db: Callable) -> None:
    def guarded(call: Callable[[], Any]) -> Any:
        try:
            return json_safe(call())
        except kb.SandboxConflict as exc:
            raise ApiError(409, "sandbox_tenant", str(exc)) from exc
        except kb.NotFound as exc:
            raise ApiError(404, "not_found", "Contract not found") from exc
        except kb.KbError as exc:
            raise ApiError(422, "invalid_upload", str(exc)) from exc

    @app.get("/v1/admin/kb/summary")
    def kb_summary(user: User = Depends(require_role("operator")), db: Session = Depends(get_db)):
        """What is on file for the tenant, and the payers it deals with that have no contract or settings yet."""
        return guarded(lambda: kb.summary(db, user.tenant_id))

    @app.get("/v1/admin/kb/payers")
    def list_payers(user: User = Depends(require_role("operator")), db: Session = Depends(get_db)):
        return {"payers": guarded(lambda: kb.payer_settings(db, user.tenant_id)), "keys": sorted(kb.SETTING_TYPES)}

    @app.put("/v1/admin/kb/payers/{payer}")
    def put_payer(payer: str, body: SettingsIn, user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
        return guarded(lambda: kb.set_payer_settings(db, user.tenant_id, user.user_id, payer, body.settings))

    @app.get("/v1/admin/kb/contracts")
    def list_contracts(user: User = Depends(require_role("operator")), db: Session = Depends(get_db)):
        return {"contracts": guarded(lambda: kb.list_contracts(db, user.tenant_id))}

    @app.post("/v1/admin/kb/contracts", status_code=201)
    def create_contract(body: ContractIn, user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
        payload = body.model_dump()
        return guarded(lambda: kb.create_contract(db, user.tenant_id, user.user_id, payload))

    @app.get("/v1/admin/kb/contracts/{reference}")
    def get_contract(reference: str, prices: int = 50, user: User = Depends(require_role("operator")),
                     db: Session = Depends(get_db)):
        return guarded(lambda: kb.get_contract(db, user.tenant_id, reference, max(0, min(prices, 1000))))

    @app.delete("/v1/admin/kb/contracts/{reference}", status_code=204)
    def delete_contract(reference: str, user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
        guarded(lambda: kb.delete_contract(db, user.tenant_id, user.user_id, reference))

    @app.post("/v1/admin/kb/contracts/{reference}/prices/upload")
    async def upload_prices(reference: str, file: UploadFile = File(...), mode: Literal["replace", "append"] = "replace",
                            user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
        """A price list as Excel or CSV: service_code, price, optional service_name, effective_from, effective_to (ISO)."""
        content = await file.read(MAX_PRICE_FILE + 1)
        if len(content) > MAX_PRICE_FILE:
            raise ApiError(413, "payload_too_large", "The price list is larger than 20 MB")
        return guarded(lambda: kb.replace_prices(db, user.tenant_id, user.user_id, reference,
                                                 kb.read_price_table(content, file.filename or ""), mode))

    @app.post("/v1/admin/kb/contracts/{reference}/clauses")
    def add_clauses(reference: str, body: ClausesIn, user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
        clauses = [c.model_dump() for c in body.clauses]
        return guarded(lambda: kb.add_clauses(db, user.tenant_id, user.user_id, reference, clauses, body.replace))

    @app.post("/v1/admin/kb/clauses/split")
    def split_clauses(body: SplitIn, user: User = Depends(require_role("operator"))):
        """Numbered clauses found in pasted contract text, with a guessed topic. Nothing is saved."""
        return {"clauses": kb.split_clauses(body.text)}

    @app.get("/v1/admin/kb/regulations")
    def list_regulations(source: str | None = None, q: str | None = None, limit: int = 100,
                         user: User = Depends(require_role("operator")), db: Session = Depends(get_db)):
        return {"sections": guarded(lambda: kb.list_regulations(db, user.tenant_id, source, q, max(1, min(limit, 500))))}

    @app.post("/v1/admin/kb/regulations", status_code=201)
    def add_regulations(body: RegulationsIn, user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
        sections = [s.model_dump() for s in body.sections]
        return guarded(lambda: kb.add_regulations(db, user.tenant_id, user.user_id, sections))
