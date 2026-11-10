"""Admin routes for the rules of a tenant: list, read, create, edit, measure on history, and the lifecycle actions.

Reading needs the operator role; every change needs admin. A measurement runs in the background (it may score the
whole history the first time) and its result is stored on the version; poll GET /v1/admin/rules/{key}.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from typing import Any, Literal

from fastapi import BackgroundTasks, Depends, FastAPI, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.orm import Session

from rcm.adapters.canonical import CanonicalLine, CanonicalRequest, to_raw_frame
from rcm.data.schema import is_leaky
from rcm.jsonutil import json_safe
from rcm.logging import get_logger
from rcm.models.service import ScoringService
from rcm.platform.errors import ApiError
from rcm.platform.identity import User, require_role
from rcm.rules.engine import ACTIONS, FAMILIES, PACKS, RuleError, rule_from_definition
from rcm.rules.measure import HistoryUnavailable
from rcm.rules.operators import operator_names
from rcm.rules.store import STATUSES, VERSION_ACTIONS, LifecycleError, NotFound

log = get_logger(__name__)
RULE_ID = r"^[A-Z0-9][A-Z0-9-]{2,63}$"
CHI_CODE = r"^[A-Z]{2,3}-\d{1,2}-\d{1,2}$"


class ConditionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field: str = Field(min_length=1, max_length=64)
    op: str = Field(min_length=1, max_length=32)
    value: Any = None


class WhenIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    all: list[ConditionIn] = Field(min_length=1, max_length=20)


class ScopeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payers: list[str] = Field(default_factory=list, max_length=50)
    effective_from: date | None = None
    effective_to: date | None = None


class DefinitionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=RULE_ID)
    title: str = Field(min_length=1, max_length=200)
    title_ar: str | None = Field(default=None, max_length=200)
    family: Literal["MN", "SE", "CV", "BE", "AD"]
    action: Literal["soft", "hard", "info"]
    message: str = Field(min_length=1, max_length=500)
    message_ar: str | None = Field(default=None, max_length=500)
    chi_code: str | None = Field(default=None, pattern=CHI_CODE)
    when: WhenIn
    scope: ScopeIn | None = None
    validation: bool = False

    @model_validator(mode="after")
    def _id_and_code_match_the_family(self) -> DefinitionIn:
        if not self.id.startswith(self.family + "-"):
            raise ValueError("the rule id must start with its family, e.g. AD-...")
        if self.chi_code and not self.chi_code.startswith(self.family):
            raise ValueError("chi_code must belong to the rule's family")
        return self

    def as_dict(self) -> dict[str, Any]:
        out = self.model_dump(mode="json", exclude_none=True)
        out["when"] = {"all": [c.model_dump(mode="json") for c in self.when.all]}
        return out


class CreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pack: Literal["national", "payer", "learned", "custom"] = "custom"
    source: str | None = Field(default=None, max_length=200)
    definition: DefinitionIn


class DraftIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    definition: DefinitionIn


class ActionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str | None = Field(default=None, max_length=300)


def available_fields(service: ScoringService) -> list[str]:
    """Columns a rule may read: what `prepare` produces for any upload, minus the post-decision ones."""
    sample = CanonicalRequest(tenant_id="meta", lines=[CanonicalLine(
        line_id="1", request_id="1", request_datetime=datetime(2025, 1, 1, 10, 0), payer="X", service_category="X",
        service_code="X", quantity=1, amount=1,
    )])
    raw, _ = to_raw_frame(sample)
    return sorted(c for c in service.prepare(raw).columns if not is_leaky(c))


def register_rule_routes(app: FastAPI, get_db: Callable, get_service: Callable[[Request], ScoringService]) -> None:
    def store_of(request: Request):
        return request.app.state.rule_store

    def fields_of(request: Request) -> list[str]:
        cached = getattr(request.app.state, "rule_fields", None)
        if cached is None and request.app.state.service is not None:
            cached = available_fields(request.app.state.service)
            request.app.state.rule_fields = cached
        return cached or []

    def check_fields(request: Request, definition: DefinitionIn) -> None:
        known = set(fields_of(request))
        unknown = sorted({c.field for c in definition.when.all} - known) if known else []
        if unknown:
            raise ApiError(422, "invalid_rule", f"unknown field(s): {', '.join(unknown)}")

    def guarded(call: Callable[[], Any]) -> Any:
        try:
            return call()
        except NotFound as exc:
            raise ApiError(404, "not_found", "Rule or version not found") from exc
        except RuleError as exc:
            raise ApiError(422, "invalid_rule", str(exc)) from exc
        except LifecycleError as exc:
            raise ApiError(409, "lifecycle", str(exc)) from exc

    @app.get("/v1/admin/rules")
    def list_rules(request: Request, pack: Literal["national", "payer", "learned", "custom"] | None = None,
                   status: Literal["draft", "measured", "approved", "active", "paused", "retired"] | None = None,
                   user: User = Depends(require_role("operator")), db: Session = Depends(get_db)):
        return {"rules": store_of(request).list_rules(db, user.tenant_id, pack, status)}

    @app.get("/v1/admin/rules/meta")
    def rules_meta(request: Request, user: User = Depends(require_role("operator"))):
        """What the rule builder offers: packs, actions, families, operators, lifecycle and the readable fields."""
        return {
            "packs": list(PACKS), "actions": list(ACTIONS), "families": list(FAMILIES), "operators": operator_names(),
            "statuses": list(STATUSES), "version_actions": list(VERSION_ACTIONS), "fields": fields_of(request),
        }

    @app.get("/v1/admin/rules/{key}")
    def get_rule(key: str, request: Request, user: User = Depends(require_role("operator")), db: Session = Depends(get_db)):
        return json_safe(guarded(lambda: store_of(request).get_rule(db, user.tenant_id, key)))

    @app.post("/v1/admin/rules", status_code=201)
    def create_rule(body: CreateIn, request: Request, user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
        check_fields(request, body.definition)
        return guarded(lambda: store_of(request).create_rule(db, user.tenant_id, user.user_id, body.definition.as_dict(), body.pack, body.source))

    @app.put("/v1/admin/rules/{key}/draft")
    def save_draft(key: str, body: DraftIn, request: Request, user: User = Depends(require_role("admin")),
                   db: Session = Depends(get_db)):
        if body.definition.id != key:
            raise ApiError(422, "invalid_rule", "the definition id must be the rule's id")
        check_fields(request, body.definition)
        return guarded(lambda: store_of(request).save_draft(db, user.tenant_id, user.user_id, key, body.definition.as_dict()))

    @app.post("/v1/admin/rules/{key}/versions/{number}/measure", status_code=202)
    def measure(key: str, number: int, request: Request, background: BackgroundTasks,
                user: User = Depends(require_role("admin")), svc: ScoringService = Depends(get_service), db: Session = Depends(get_db)):
        """Test the version on history in the background. GET the rule to read `measure_state` and `stats`."""
        version = guarded(lambda: store_of(request).start_measurement(db, user.tenant_id, user.user_id, key, number))
        background.add_task(run_measurement, request.app, user.tenant_id, key, number, user.user_id)
        return version

    @app.post("/v1/admin/rules/{key}/versions/{number}/{action}")
    def version_action(key: str, number: int, action: Literal["approve", "activate", "pause", "retire"], request: Request,
                       body: ActionIn | None = None, user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
        note = body.note if body is not None else None
        return json_safe(guarded(lambda: store_of(request).transition(db, user.tenant_id, user.user_id, key, number, action, note)))


def run_measurement(app: FastAPI, tenant_id: str, key: str, number: int, user_id: str) -> None:
    """The background part of a measurement. Any failure is stored on the version, never raised."""
    store, measurer, service = app.state.rule_store, app.state.rule_measurer, app.state.service
    stats, error = None, None
    try:
        with app.state.sessions() as db:
            definition = store.definition_of(db, tenant_id, key, number)
        rule = rule_from_definition(definition, stats={}, enabled=True, require_hard_stats=False)
        stats = json_safe(measurer.measure(service, rule, store.active_ruleset(tenant_id)))
    except (RuleError, HistoryUnavailable) as exc:
        error = str(exc)
    except Exception as exc:
        log.error("rule measurement failed: %s", type(exc).__name__)
        error = "The measurement failed."
    with app.state.sessions() as db:
        store.finish_measurement(db, tenant_id, key, number, user_id, stats=stats, error=error)
