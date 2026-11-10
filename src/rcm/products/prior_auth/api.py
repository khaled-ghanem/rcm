"""Prior authorization API: one scoring path, tenant models, history and audited model reloads."""
from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from fastapi import Depends, FastAPI, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from rcm.adapters.canonical import CanonicalRequest
from rcm.config.settings import secret_value
from rcm.db.aliases import load_aliases
from rcm.db.member_history import MemberHistory
from rcm.db.models import AuditLog, MemberEvent
from rcm.db.review import list_unseen
from rcm.jsonutil import json_safe
from rcm.logging import get_logger
from rcm.models.schemas import PayerMemory, ScoreResponse
from rcm.models.service import ScoringService
from rcm.outcomes.memory import tenant_memory
from rcm.platform.errors import ApiError
from rcm.platform.identity import User, require_role
from rcm.platform.privacy.policy import require_processing

log = get_logger(__name__)


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def register_routes(app: FastAPI, get_db: Callable, get_service: Callable, store: Callable) -> None:
    settings = app.state.settings
    @app.post("/v1/score", response_model=ScoreResponse)
    def score(body: CanonicalRequest, request: Request, lang: Literal["en", "ar"] = "en",
              user: User = Depends(require_role("operator")),
              svc: ScoringService = Depends(get_service), db: Session = Depends(get_db)):
        if user.key_id is None:  # a hospital system's key is limited per minute by the SQL meter (rcm.platform.metering)
            request.app.state.score_limiter.check(user.user_id)
        if body.tenant_id != user.tenant_id:
            raise ApiError(403, "forbidden", "Tenant mismatch")
        require_processing(app.state.sessions, settings, user.tenant_id)
        hold = request.app.state.meter.begin(user.tenant_id, "prior_auth", user.user_id,
                   {"body": body.model_dump(mode="json"), "lang": lang}, len(body.lines),
                   request.headers.get("idempotency-key"), site_id=user.site_id,
                   key_id=user.key_id,
                   subjects=[ln.patient_id for ln in body.lines if ln.patient_id])
        if hold.replay is not None:
            return hold.replay
        try:
            result = svc.score_request(body, lang, load_aliases(db, user.tenant_id))
            memory = tenant_memory(db, user.tenant_id, settings.data_dir / "batches")
            if memory is not None:
                asked = {line.line_id: line for line in body.lines}
                for out in result.lines:
                    line = asked.get(out.line_id)
                    found = memory.recall(line.payer, line.service_code, line.service_name) if line else None
                    out.payer_memory = PayerMemory(**found) if found else None
            try:
                store(db, secret_value(settings.hash_secret), body, result)
            except Exception as exc:
                db.rollback()
                log.error("audit write failed: %s", type(exc).__name__)
            request.app.state.meter.complete(hold, result.model_dump(mode="json"), result.model.version)
            return result
        except Exception:
            request.app.state.meter.fail(hold)
            raise

    @app.get("/v1/review/names")
    def review_names(limit: int = 100, user: User = Depends(require_role("operator")), db: Session = Depends(get_db)):
        """Names the model has not seen (payer, department, service), most frequent first."""
        return {"names": list_unseen(db, user.tenant_id, limit)}

    @app.get("/v1/models")
    def models(user: User = Depends(require_role("viewer")), svc: ScoringService = Depends(get_service)):
        """The model this hospital is scored with (its own when it has one, else the general one), its rules."""
        with svc.for_tenant(user.tenant_id) as active:
            full = active.predictor.full
            rules = svc.rules_for(user.tenant_id)
            return {
                "model": svc.info_for(rules).model_dump(), "metrics": json_safe(full.metrics),
                "thresholds": json_safe(full.thresholds), "defect_months": sorted(active.defect_months),
                "own_model": active.key != svc.alias,
                "rules": [{"id": r.id, "title": r.title, "action": r.action, "family": r.family,
                           "stats": json_safe(r.stats)} for r in rules.rules],
            }

    @app.get("/v1/admin/member-history")
    def member_history_summary(user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
        """How much cross-request history the tenant keeps (rows, members, oldest date) and for how long."""
        query = select(func.count(), func.count(func.distinct(MemberEvent.member_key)), func.min(MemberEvent.event_date)).where(
            MemberEvent.tenant_id == user.tenant_id)
        rows, members, first = db.execute(query).one()
        oldest = first.isoformat() if hasattr(first, "isoformat") else first  # SQLite gives MIN(date) back as text
        return {"rows": int(rows), "members": int(members), "oldest": oldest,
                "keep_days": settings.member_history_days}

    @app.delete("/v1/admin/member-history")
    def forget_member_history(request: Request, user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
        """Delete the tenant's whole cross-request history (repeat rules start again from the next request)."""
        count = MemberHistory(app.state.sessions, secret_value(settings.hash_secret)).forget(user.tenant_id)
        db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="member_history_deleted",
                        object_type="member_history", object_id=str(count), ip=_ip(request)))
        db.commit()
        return {"deleted": count}

    @app.post("/v1/admin/reload")
    def reload(request: Request, user: User = Depends(require_role("admin")), svc: ScoringService = Depends(get_service),
               db: Session = Depends(get_db)):
        try:
            svc.reload()
        except Exception as exc:
            db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="reload_failed",
                            object_type="model", object_id="-", ip=_ip(request)))
            db.commit()
            raise ApiError(500, "reload_failed", "Reload failed; the previous model keeps serving") from exc
        db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="reload", object_type="model",
                        object_id=svc.model_info.version, ip=_ip(request)))
        db.commit()
        return {"status": "reloaded", "version": svc.model_info.version}
