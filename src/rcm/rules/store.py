"""Rules per tenant in the database: seeding from the shipped YAML, versions, the lifecycle and the audit trail.

Every tenant has its own copy of every rule, because whether a rule should be active depends on how precise it is on
that tenant's history. The shipped file (rules/rules.yaml) only seeds them:

* a tenant seen for the first time gets every shipped rule, active when the file enables it, paused otherwise;
* a rule added to the file later reaches existing tenants as a draft, so nothing starts firing without a decision.

Lifecycle of a version (VERSION_ACTIONS): draft -> measured (test on history) -> approved -> active, active <-> paused,
and anything not serving can be retired. A measured definition is frozen: editing it opens a new draft version, and
the active version keeps serving until the new one is activated. Every change writes a rule event; the newest event id
is the tenant's rule revision, which `active_ruleset` uses to know when its cached RuleSet is stale (also across the
API and worker processes, which share the database).
"""

from __future__ import annotations

import threading
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from rcm.db.models import RuleEventRecord, RuleRecord, RuleVersionRecord
from rcm.logging import get_logger
from rcm.rules.engine import (
    ACTION_HARD,
    PACK_CUSTOM,
    PACKS,
    RuleError,
    RuleSet,
    load_definitions,
    meets_hard_bar,
    rule_from_definition,
    rule_to_definition,
)

log = get_logger(__name__)

DRAFT, MEASURED, APPROVED, ACTIVE, PAUSED, RETIRED = "draft", "measured", "approved", "active", "paused", "retired"
STATUSES = (DRAFT, MEASURED, APPROVED, ACTIVE, PAUSED, RETIRED)
OPEN = (DRAFT, MEASURED, APPROVED)  # waiting for a decision
SERVING = (ACTIVE, PAUSED)  # the version that represents the rule in scoring (paused: present, switched off)
VERSION_ACTIONS: dict[str, tuple[tuple[str, ...], str]] = {
    "approve": ((MEASURED,), APPROVED),  # a `validation` rule may also be approved straight from draft
    "activate": ((APPROVED, PAUSED), ACTIVE),
    "pause": ((ACTIVE,), PAUSED),
    "retire": ((DRAFT, MEASURED, APPROVED, PAUSED), RETIRED),
}
MEASURE_RUNNING, MEASURE_DONE, MEASURE_FAILED = "running", "done", "failed"
SEED_USER = "system:seed"


class LifecycleError(ValueError):
    """The requested change is not allowed. The message is safe to show to the person who asked."""


class NotFound(LookupError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def seeds_from_yaml(path: str | Path | None) -> list[dict[str, Any]]:
    """The shipped rule definitions (each validated). Empty when there is no file."""
    if path is None or not Path(path).exists():
        return []
    definitions = load_definitions(Path(path).read_text(encoding="utf-8"))
    for raw in definitions:
        rule_from_definition(raw)  # fail at start-up, not at the first request
    return definitions


def normalize_definition(raw: Mapping[str, Any], key: str, pack: str) -> dict[str, Any]:
    """The canonical stored form of a definition: checked, its id forced to the rule key and its pack to the rule's."""
    if not isinstance(raw, Mapping):
        raise RuleError("A rule definition must be a mapping")
    candidate = {**dict(raw), "id": key, "pack": pack}
    candidate.pop("stats", None)
    candidate.pop("enabled", None)
    return rule_to_definition(rule_from_definition(candidate, stats={}, require_hard_stats=False))


class RuleStore:
    def __init__(self, sessions: sessionmaker[Session], seeds: Sequence[Mapping[str, Any]] = ()) -> None:
        self.sessions = sessions
        self.seeds = [dict(s) for s in seeds]
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[int, RuleSet]] = {}
        self._seeded: set[str] = set()

    # ---- scoring -----------------------------------------------------------------------------
    def active_ruleset(self, tenant_id: str) -> RuleSet:
        """The tenant's active rules (one RuleSet per revision; rebuilt only after a change)."""
        with self.sessions() as db:
            self.ensure_seeded(db, tenant_id)
            revision = self.revision(db, tenant_id)
            cached = self._cache.get(tenant_id)
            if cached is not None and cached[0] == revision:
                return cached[1]
            ruleset = RuleSet(self._active_rules(db, tenant_id), version=f"db-{revision}")
        with self._lock:
            self._cache[tenant_id] = (revision, ruleset)
        return ruleset

    def _active_rules(self, db: Session, tenant_id: str) -> list:
        rows = db.execute(
            select(RuleRecord, RuleVersionRecord).join(RuleVersionRecord, RuleVersionRecord.rule_id == RuleRecord.id)
            .where(RuleRecord.tenant_id == tenant_id, RuleVersionRecord.status == ACTIVE).order_by(RuleRecord.id)
        ).all()
        rules = []
        for record, version in rows:
            try:
                rules.append(rule_from_definition(
                    {**version.definition, "pack": record.pack, "source": record.source}, stats=version.stats or {}, enabled=True,
                ))
            except RuleError as exc:  # never break scoring for one bad rule; the audit trail shows it was active
                log.error("active rule skipped: %s", exc)
        return rules

    @staticmethod
    def revision(db: Session, tenant_id: str) -> int:
        return int(db.scalar(select(func.max(RuleEventRecord.id)).where(RuleEventRecord.tenant_id == tenant_id)) or 0)

    # ---- seeding -----------------------------------------------------------------------------
    def ensure_seeded(self, db: Session, tenant_id: str) -> None:
        """Give the tenant every shipped rule it does not have yet (see the module docstring for the status)."""
        if tenant_id in self._seeded or not self.seeds:
            return
        existing = set(db.scalars(select(RuleRecord.key).where(RuleRecord.tenant_id == tenant_id)))
        first_time = not existing
        now = _now()
        for raw in self.seeds:
            key = str(raw["id"])
            if key in existing:
                continue
            pack = raw.get("pack", PACK_CUSTOM)
            record = RuleRecord(tenant_id=tenant_id, key=key, pack=pack, source=raw.get("source"), created_by=SEED_USER, created_at=now)
            db.add(record)
            db.flush()
            status = (ACTIVE if raw.get("enabled", True) else PAUSED) if first_time else DRAFT
            serving = status in SERVING
            db.add(RuleVersionRecord(
                rule_id=record.id, number=1, definition=normalize_definition(raw, key, pack), status=status,
                stats=dict(raw["stats"]) if raw.get("stats") else None, created_by=SEED_USER, created_at=now,
                approved_by=SEED_USER if serving else None, approved_at=now if serving else None,
                activated_at=now if serving else None,
            ))
            self._event(db, tenant_id, key, 1, "seeded", SEED_USER, {"status": status})
        try:
            db.commit()
        except IntegrityError:  # another process (API or worker) seeded the same tenant at the same moment
            db.rollback()
        with self._lock:
            self._seeded.add(tenant_id)

    # ---- reading -----------------------------------------------------------------------------
    def _record(self, db: Session, tenant_id: str, key: str) -> RuleRecord:
        self.ensure_seeded(db, tenant_id)  # whatever a tenant's first call is, its shipped rules exist by now
        record = db.scalar(select(RuleRecord).where(RuleRecord.tenant_id == tenant_id, RuleRecord.key == key))
        if record is None:
            raise NotFound(key)
        return record

    @staticmethod
    def _versions(db: Session, record: RuleRecord) -> list[RuleVersionRecord]:
        return list(db.scalars(select(RuleVersionRecord).where(RuleVersionRecord.rule_id == record.id).order_by(RuleVersionRecord.number)))

    def _version(self, db: Session, record: RuleRecord, number: int) -> RuleVersionRecord:
        version = db.scalar(select(RuleVersionRecord).where(RuleVersionRecord.rule_id == record.id, RuleVersionRecord.number == number))
        if version is None:
            raise NotFound(f"{record.key} v{number}")
        return version

    @staticmethod
    def version_payload(version: RuleVersionRecord) -> dict[str, Any]:
        return {
            "number": version.number, "status": version.status, "definition": version.definition, "stats": version.stats,
            "measure_state": version.measure_state, "measure_error": version.measure_error,
            "created_by": version.created_by, "created_at": _iso(version.created_at), "measured_at": _iso(version.measured_at),
            "approved_by": version.approved_by, "approved_at": _iso(version.approved_at), "activated_at": _iso(version.activated_at),
        }

    def _summary(self, record: RuleRecord, versions: list[RuleVersionRecord]) -> dict[str, Any]:
        serving = next((v for v in versions if v.status in SERVING), None)
        latest = versions[-1]
        shown = serving or latest
        return {
            "key": record.key, "pack": record.pack, "source": record.source,
            "title": shown.definition.get("title"), "title_ar": shown.definition.get("title_ar"),
            "family": shown.definition.get("family"), "action": shown.definition.get("action"),
            "status": serving.status if serving else latest.status,
            "serving_version": serving.number if serving else None,
            "latest_version": latest.number, "latest_status": latest.status,
            "stats": shown.stats, "measured_at": _iso(shown.measured_at),
        }

    def list_rules(self, db: Session, tenant_id: str, pack: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        self.ensure_seeded(db, tenant_id)
        query = select(RuleRecord).where(RuleRecord.tenant_id == tenant_id).order_by(RuleRecord.key)
        if pack:
            query = query.where(RuleRecord.pack == pack)
        out = []
        for record in db.scalars(query):
            versions = self._versions(db, record)
            if not versions:
                continue
            row = self._summary(record, versions)
            if status is None or row["status"] == status:
                out.append(row)
        return out

    def get_rule(self, db: Session, tenant_id: str, key: str, events: int = 50) -> dict[str, Any]:
        self.ensure_seeded(db, tenant_id)
        record = self._record(db, tenant_id, key)
        versions = self._versions(db, record)
        trail = db.scalars(
            select(RuleEventRecord).where(RuleEventRecord.tenant_id == tenant_id, RuleEventRecord.rule_key == key)
            .order_by(RuleEventRecord.id.desc()).limit(events)
        )
        return {
            **self._summary(record, versions),
            "versions": [self.version_payload(v) for v in versions],
            "events": [{"version": e.version, "action": e.action, "user": e.user_id, "detail": e.detail, "at": _iso(e.created_at)} for e in trail],
        }

    def definition_of(self, db: Session, tenant_id: str, key: str, number: int) -> dict[str, Any]:
        record = self._record(db, tenant_id, key)
        return {**self._version(db, record, number).definition, "pack": record.pack, "source": record.source}

    # ---- writing -----------------------------------------------------------------------------
    @staticmethod
    def _event(db: Session, tenant_id: str, key: str, version: int | None, action: str, user_id: str, detail: dict | None = None) -> None:
        db.add(RuleEventRecord(tenant_id=tenant_id, rule_key=key, version=version, action=action, user_id=user_id,
                               detail=detail or {}, created_at=_now()))

    def create_rule(self, db: Session, tenant_id: str, user_id: str, definition: Mapping[str, Any], pack: str = PACK_CUSTOM,
                    source: str | None = None) -> dict[str, Any]:
        """A new rule of the tenant, as a draft. Its key is the definition's id."""
        self.ensure_seeded(db, tenant_id)
        if pack not in PACKS:
            raise LifecycleError(f"pack must be one of {list(PACKS)}")
        key = str(definition.get("id") or "").strip()
        if not key:
            raise LifecycleError("the rule needs an id")
        if db.scalar(select(RuleRecord.id).where(RuleRecord.tenant_id == tenant_id, RuleRecord.key == key)) is not None:
            raise LifecycleError(f"a rule with the id {key} already exists")
        stored = normalize_definition(definition, key, pack)
        record = RuleRecord(tenant_id=tenant_id, key=key, pack=pack, source=source, created_by=user_id, created_at=_now())
        db.add(record)
        db.flush()
        db.add(RuleVersionRecord(rule_id=record.id, number=1, definition=stored, status=DRAFT, created_by=user_id, created_at=_now()))
        self._event(db, tenant_id, key, 1, "created", user_id)
        db.commit()
        return self.get_rule(db, tenant_id, key)

    def save_draft(self, db: Session, tenant_id: str, user_id: str, key: str, definition: Mapping[str, Any]) -> dict[str, Any]:
        """Edit the open draft, or open a new draft version. Older undecided versions are retired as superseded."""
        record = self._record(db, tenant_id, key)
        stored = normalize_definition(definition, key, record.pack)
        versions = self._versions(db, record)
        latest = versions[-1]
        if latest.status == DRAFT and latest.measure_state != MEASURE_RUNNING:
            latest.definition, latest.stats, latest.measure_state, latest.measure_error, latest.measured_at = stored, None, None, None, None
            self._event(db, tenant_id, key, latest.number, "edited", user_id)
            db.commit()
            return self.get_rule(db, tenant_id, key)
        number = latest.number + 1
        for old in versions:
            if old.status in OPEN:
                old.status = RETIRED
                self._event(db, tenant_id, key, old.number, "retired", user_id, {"reason": "superseded", "by": number})
        db.add(RuleVersionRecord(rule_id=record.id, number=number, definition=stored, status=DRAFT, created_by=user_id, created_at=_now()))
        self._event(db, tenant_id, key, number, "drafted", user_id, {"from_version": latest.number})
        db.commit()
        return self.get_rule(db, tenant_id, key)

    def start_measurement(self, db: Session, tenant_id: str, user_id: str, key: str, number: int) -> dict[str, Any]:
        version = self._version(db, self._record(db, tenant_id, key), number)
        if version.status == RETIRED:
            raise LifecycleError("a retired version cannot be measured")
        if version.measure_state == MEASURE_RUNNING:
            raise LifecycleError("this version is already being measured")
        version.measure_state, version.measure_error = MEASURE_RUNNING, None
        self._event(db, tenant_id, key, number, "measure_started", user_id)
        db.commit()
        return self.version_payload(version)

    def finish_measurement(self, db: Session, tenant_id: str, key: str, number: int, user_id: str,
                           stats: dict[str, Any] | None = None, error: str | None = None) -> None:
        """Store a measurement (or why it failed). A measured draft becomes `measured`; other statuses keep theirs."""
        version = self._version(db, self._record(db, tenant_id, key), number)
        if error is not None:
            version.measure_state, version.measure_error = MEASURE_FAILED, error[:500]
            self._event(db, tenant_id, key, number, "measure_failed", user_id, {"error": error[:200]})
        else:
            version.stats, version.measure_state, version.measure_error, version.measured_at = stats, MEASURE_DONE, None, _now()
            before = version.status
            if version.status == DRAFT:
                version.status = MEASURED
            self._event(db, tenant_id, key, number, "measured", user_id,
                        {"from": before, "to": version.status, "precision": (stats or {}).get("precision"), "support": (stats or {}).get("support")})
        db.commit()

    def transition(self, db: Session, tenant_id: str, user_id: str, key: str, number: int, action: str, note: str | None = None) -> dict[str, Any]:
        """Apply one lifecycle action (VERSION_ACTIONS) to a version, after checking it is allowed."""
        if action not in VERSION_ACTIONS:
            raise LifecycleError(f"unknown action {action!r}")
        record = self._record(db, tenant_id, key)
        version = self._version(db, record, number)
        allowed, target = VERSION_ACTIONS[action]
        definition = version.definition
        if action == "approve" and version.status == DRAFT and definition.get("validation"):
            allowed = (DRAFT,)
        if version.status not in allowed:
            raise LifecycleError(f"cannot {action} a version that is {version.status}")
        if version.measure_state == MEASURE_RUNNING and action in ("approve", "activate"):
            raise LifecycleError("wait for the measurement to finish")
        if action in ("approve", "activate") and definition.get("action") == ACTION_HARD and not meets_hard_bar(version.stats or {}):
            raise LifecycleError("a hard rule needs a measured precision of at least 0.98 on at least 200 lines")
        before = version.status
        now = _now()
        if action == "approve":
            version.approved_by, version.approved_at = user_id, now
        if action == "activate":
            for other in self._versions(db, record):
                if other.number != number and other.status in SERVING:
                    other.status = RETIRED
                    self._event(db, tenant_id, key, other.number, "retired", user_id, {"reason": "superseded", "by": number})
            version.activated_at = now
        version.status = target
        self._event(db, tenant_id, key, number, action, user_id, {"from": before, "to": target, **({"note": note[:300]} if note else {})})
        db.commit()
        return self.get_rule(db, tenant_id, key)

