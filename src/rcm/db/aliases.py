"""Saved name aliases per tenant: load them for scoring, add and remove them from the mapping screen."""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from rcm.data.name_mapping import FIELDS, normalize_key
from rcm.db.models import NameAlias, UnseenName
from rcm.models.reference import ReferenceProfile


class AliasError(ValueError):
    """The request is not a valid alias (unknown field, empty name, or a target the model does not know)."""


def load_aliases(db: Session, tenant_id: str) -> dict[str, dict[str, str]]:
    """{field: {source_key: target}} for scoring. Empty when the tenant has none."""
    out: dict[str, dict[str, str]] = {}
    for row in db.scalars(select(NameAlias).where(NameAlias.tenant_id == tenant_id)):
        out.setdefault(row.field, {})[row.source_key] = row.target
    return out


def list_aliases(db: Session, tenant_id: str) -> list[dict]:
    rows = db.scalars(select(NameAlias).where(NameAlias.tenant_id == tenant_id).order_by(NameAlias.field, NameAlias.source_name))
    return [
        {"id": r.id, "field": r.field, "source": r.source_name, "target": r.target, "created_by": r.created_by,
         "created_at": r.created_at.isoformat()}
        for r in rows
    ]


def save_alias(db: Session, profile: ReferenceProfile, tenant_id: str, user_id: str, field: str, source: str, target: str) -> dict:
    """Create or replace the alias for `source`. The target must be a name the model was trained on.

    Saving also clears the matching entry of the unseen-names queue: the question has been answered.
    """
    if field not in FIELDS:
        raise AliasError(f"field must be one of {list(FIELDS)}")
    source = (source or "").strip()
    key = normalize_key(source)
    if not key:
        raise AliasError("the name to map is empty")
    if target not in set(profile.known.get(field, [])):
        raise AliasError("the target is not a name the model knows")
    if key == normalize_key(target):
        raise AliasError("the name already matches the target; no alias is needed")
    row = db.scalar(select(NameAlias).where(NameAlias.tenant_id == tenant_id, NameAlias.field == field, NameAlias.source_key == key))
    if row is None:
        row = NameAlias(tenant_id=tenant_id, field=field, source_key=key, source_name=source[:200], target=target, created_by=user_id)
        db.add(row)
    else:
        row.target, row.created_by = target, user_id
    db.execute(delete(UnseenName).where(UnseenName.tenant_id == tenant_id, UnseenName.field == field, UnseenName.name == source))
    db.commit()
    return {"id": row.id, "field": field, "source": row.source_name, "target": target}


def delete_alias(db: Session, tenant_id: str, alias_id: int) -> bool:
    """True when an alias of this tenant was removed (another tenant's alias is never touched)."""
    row = db.get(NameAlias, alias_id)
    if row is None or row.tenant_id != tenant_id:
        return False
    db.delete(row)
    db.commit()
    return True
