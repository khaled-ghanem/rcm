"""The code-mapping review queue: a hospital's internal service codes mapped to SBS V3, proposed and then decided.

`suggest` runs the matcher (and, when a model is configured, lets it choose among the candidates) over a list of
internal services, or over every service the tenant's stored claims use; it never touches a mapping a person already
confirmed or rejected. `decide` records the person's answer, accepting only codes active in V3. The confirmed map is
what the claim check uses for items that carry an internal code only.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from rcm.codes.matcher import SbsMatcher, rerank
from rcm.codes.sbs import ACTIVE, SbsCatalog
from rcm.db.models import AuditLog
from rcm.db.world_models import Claim, ClaimItem, CodeMapping

SYSTEM = "SBS"
SUGGESTED, CONFIRMED, REJECTED, UNMATCHED = "suggested", "confirmed", "rejected", "unmatched"
DECIDED = (CONFIRMED, REJECTED)
MAX_ITEMS = 20_000


class MappingError(ValueError):
    pass


def services_from_claims(sessions: sessionmaker[Session], tenant_id: str) -> list[dict]:
    """Every internal service the tenant's stored claims bill, with how often, most frequent first."""
    with sessions() as db:
        rows = db.execute(
            select(ClaimItem.service_code, func.max(ClaimItem.service_name), func.max(ClaimItem.service_category),
                   func.count()).join(Claim, Claim.id == ClaimItem.claim_id).where(Claim.tenant_id == tenant_id)
            .group_by(ClaimItem.service_code).order_by(func.count().desc())).all()
    return [{"internal_code": code, "internal_name": name or code, "category": category, "lines": n}
            for code, name, category, n in rows]


def suggest(sessions: sessionmaker[Session], tenant_id: str, user: str, items: list[dict], matcher: SbsMatcher,
            client=None) -> dict:
    if len(items) > MAX_ITEMS:
        raise MappingError(f"at most {MAX_ITEMS} services per request")
    counts = {"suggested": 0, "unmatched": 0, "kept": 0, "drugs": 0}
    now = datetime.now(UTC)
    with sessions() as db:
        existing = {m.internal_code: m for m in db.scalars(select(CodeMapping).where(
            CodeMapping.tenant_id == tenant_id, CodeMapping.system == SYSTEM))}
        for item in items:
            code = str(item.get("internal_code") or "").strip()[:64]
            name = str(item.get("internal_name") or "").strip()[:300]
            if not code or not name:
                raise MappingError("every service needs internal_code and internal_name")
            row = existing.get(code)
            if row is not None and row.status in DECIDED:
                counts["kept"] += 1
                continue
            if "PHARM" in str(item.get("category") or "").upper():  # drugs are coded with SFDA / GTIN, not SBS
                if row is not None:
                    db.delete(row)
                    existing.pop(code)
                counts["drugs"] += 1
                continue
            cands = matcher.search(name, item.get("category"), k=5)
            picked = rerank(name, cands, client, item.get("category")) if client is not None else None
            codes = picked[0] if picked else [cands[0].code] if cands else []
            status = SUGGESTED if codes else UNMATCHED
            values = {"internal_name": name, "category": item.get("category"), "lines": int(item.get("lines") or 0),
                      "status": status, "standard_codes": codes, "confidence": matcher.confidence(cands),
                      "method": "llm" if picked else "matcher", "candidates": [c.as_dict() for c in cands],
                      "updated_by": user, "updated_at": now}
            if row is None:
                row = CodeMapping(tenant_id=tenant_id, system=SYSTEM, internal_code=code, **values)
                db.add(row)
                existing[code] = row
            else:
                for key, value in values.items():
                    setattr(row, key, value)
            counts["suggested" if codes else "unmatched"] += 1
        db.add(AuditLog(tenant_id=tenant_id, user_id=user, action="code_mappings_suggested", object_type="code_mappings",
                        object_id=str(len(items))))
        db.commit()
    return counts


def decide(sessions: sessionmaker[Session], tenant_id: str, user: str, internal_code: str, status: str,
           codes: list[str], sbs: SbsCatalog) -> dict:
    if status not in DECIDED:
        raise MappingError("status must be confirmed or rejected")
    clean: list[str] = []
    if status == CONFIRMED:
        for code in codes:
            found = sbs.validate(code)
            if found["status"] != ACTIVE:
                raise MappingError(f"{code} is not an active SBS V3 code")
            clean.append(found["code"])
        if not clean:
            raise MappingError("confirm at least one code")
    with sessions() as db:
        row = db.scalar(select(CodeMapping).where(CodeMapping.tenant_id == tenant_id, CodeMapping.system == SYSTEM,
                                                  CodeMapping.internal_code == internal_code))
        if row is None:
            raise LookupError(internal_code)
        row.status, row.standard_codes, row.method = status, clean, "person"
        row.updated_by, row.updated_at = user, datetime.now(UTC)
        db.add(AuditLog(tenant_id=tenant_id, user_id=user, action=f"code_mapping_{status}", object_type="code_mapping",
                        object_id=internal_code[:64]))
        db.commit()
        return as_dict(row)


def list_mappings(sessions: sessionmaker[Session], tenant_id: str, status: str | None = None, q: str | None = None,
                  limit: int = 100, offset: int = 0) -> dict:
    with sessions() as db:
        query = select(CodeMapping).where(CodeMapping.tenant_id == tenant_id, CodeMapping.system == SYSTEM)
        if status:
            query = query.where(CodeMapping.status == status)
        if q:
            like = q.strip()
            query = query.where(CodeMapping.internal_name.contains(like, autoescape=True)
                                | CodeMapping.internal_code.contains(like, autoescape=True))
        total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = db.scalars(query.order_by(CodeMapping.lines.desc(), CodeMapping.internal_code).limit(limit).offset(offset)).all()
        by_status = dict(db.execute(select(CodeMapping.status, func.count()).where(
            CodeMapping.tenant_id == tenant_id, CodeMapping.system == SYSTEM).group_by(CodeMapping.status)).all())
    return {"total": total, "by_status": by_status, "mappings": [as_dict(r) for r in rows]}


def confirmed(sessions: sessionmaker[Session], tenant_id: str) -> dict[str, list[str]]:
    """internal code -> the SBS codes a person confirmed (what the claim check uses)."""
    with sessions() as db:
        rows = db.execute(select(CodeMapping.internal_code, CodeMapping.standard_codes).where(
            CodeMapping.tenant_id == tenant_id, CodeMapping.system == SYSTEM, CodeMapping.status == CONFIRMED)).all()
    return {code: list(codes or []) for code, codes in rows}


def as_dict(row: CodeMapping) -> dict:
    return {"internal_code": row.internal_code, "internal_name": row.internal_name, "category": row.category,
            "lines": row.lines, "status": row.status, "standard_codes": list(row.standard_codes or []),
            "confidence": row.confidence, "method": row.method, "candidates": list(row.candidates or []),
            "updated_by": row.updated_by, "updated_at": row.updated_at}
