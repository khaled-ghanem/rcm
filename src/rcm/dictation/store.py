"""Dictation data in the database: the labelled samples (the measuring set) and the encounters doctors dictate.

Samples come from two places, never mixed in one tenant (the same rule as the claims world): `seed_synthetic` writes the
generated dictations into a sandbox tenant, and `upload_samples` loads a hospital's real dictations with the form and
codes a person wrote for them (CSV or Excel; refused in a sandbox tenant). Columns of an upload:

    ref, transcript, chief_complaint, history_of_present_illness, physical_examination, investigations_and_labs,
    treatment_plan, icd_codes (;), procedures (;)

From the written form the checks are derived the same way as for synthetic samples: an empty section (or "Not
documented") must stay "Not documented", the others must be filled, and every number the form keeps that the doctor
said is a fact to keep. Every row is validated (row numbers in the message) and nothing is half-loaded.
"""

from __future__ import annotations

import re

import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from rcm.codes.icd import normalize
from rcm.db.dictation_models import DictationSample
from rcm.db.models import AuditLog
from rcm.db.world_models import ORIGIN_SYNTHETIC, ORIGIN_UPLOADED
from rcm.dictation.form import NOT_DOCUMENTED, SECTIONS, clean_section, numbers_in
from rcm.dictation.synthetic import samples as synthetic_samples
from rcm.platform.sandbox import is_sandbox
from rcm.world.kb import KbError, SandboxConflict

MAX_SAMPLES = 5_000
REQUIRED = ("ref", "transcript")


def _split(value) -> list[str]:
    return [p.strip() for p in re.split(r"[;,\n]", str(value or "")) if p.strip()]


def checks_from_form(form: dict[str, str], transcript: str, icd: list[str], procedures: list[str]) -> dict:
    said = numbers_in(transcript)
    documented = [s for s in SECTIONS if form.get(s, NOT_DOCUMENTED) != NOT_DOCUMENTED]
    missing = [s for s in SECTIONS if s not in documented and s != "history_of_present_illness"]
    facts = sorted({f"{n:g}" for s in documented for n in numbers_in(form[s]) if n in said})
    return {"documented": documented, "missing": missing, "facts": facts, "icd": icd, "procedures": procedures}


def upload_samples(sessions: sessionmaker[Session], tenant_id: str, user: str, frame: pd.DataFrame,
                   replace: bool = False) -> dict:
    frame = frame.copy()
    frame.columns = [str(c).strip().lower().replace(" ", "_") for c in frame.columns]
    missing = [c for c in REQUIRED if c not in frame.columns]
    if missing:
        raise KbError(f"missing columns: {', '.join(missing)}")
    if len(frame) > MAX_SAMPLES:
        raise KbError(f"at most {MAX_SAMPLES} samples per upload")
    rows = []
    for i, r in enumerate(frame.astype(object).where(frame.notna(), None).to_dict("records"), start=2):
        ref, transcript = str(r.get("ref") or "").strip(), str(r.get("transcript") or "").strip()
        if not ref or not transcript:
            raise KbError(f"row {i}: ref and transcript are required")
        icd = []
        for code in _split(r.get("icd_codes")):
            norm = normalize(code)
            if norm is None:
                raise KbError(f"row {i}: {code} is not an ICD-10-AM code")
            icd.append(norm)
        form = {s: clean_section(r.get(s)) for s in SECTIONS}
        rows.append({"ref": ref[:100], "transcript": transcript, "form": form,
                     "checks": checks_from_form(form, transcript, icd, _split(r.get("procedures")))})
    refs = [r["ref"] for r in rows]
    if len(set(refs)) != len(refs):
        raise KbError("refs must be unique within the file")
    with sessions() as db:
        if is_sandbox(db, tenant_id):
            raise SandboxConflict("this tenant holds a synthetic world; upload real dictations to a real tenant")
        existing = set(db.scalars(select(DictationSample.ref).where(DictationSample.tenant_id == tenant_id)))
        clash = sorted(existing & set(refs))
        if clash and not replace:
            raise KbError(f"already loaded: {', '.join(clash[:5])} (send replace=true to reload them)")
        if clash:
            db.execute(delete(DictationSample).where(DictationSample.tenant_id == tenant_id, DictationSample.ref.in_(clash)))
        for r in rows:
            db.add(DictationSample(tenant_id=tenant_id, ref=r["ref"], origin=ORIGIN_UPLOADED, transcript={"text": r["transcript"]},
                                   gold_form=r["form"], checks=r["checks"], created_by=user))
        db.add(AuditLog(tenant_id=tenant_id, user_id=user, action="dictation_samples_uploaded", object_type="dictation_samples",
                        object_id=str(len(rows))))
        db.commit()
    return {"loaded": len(rows), "replaced": len(clash)}


def seed_synthetic(sessions: sessionmaker[Session], tenant_id: str) -> int:
    """The generated dictations, into a sandbox tenant only (a real tenant measures on its own uploads)."""
    with sessions() as db:
        if not is_sandbox(db, tenant_id):
            raise SandboxConflict("synthetic dictations go into a sandbox tenant only")
        db.execute(delete(DictationSample).where(DictationSample.tenant_id == tenant_id, DictationSample.origin == ORIGIN_SYNTHETIC))
        items = synthetic_samples()
        for s in items:
            db.add(DictationSample(tenant_id=tenant_id, ref=s["ref"], origin=ORIGIN_SYNTHETIC, transcript={"text": s["transcript"]},
                                   gold_form=None, checks={k: s[k] for k in ("documented", "missing", "facts", "icd", "procedures", "gaps")},
                                   created_by="system:seed"))
        db.commit()
    return len(items)


def load_samples(sessions: sessionmaker[Session], tenant_id: str) -> list[dict]:
    """The tenant's samples in the shape `ml/evaluate_dictation.py` reads (like `rcm.dictation.synthetic.samples`)."""
    with sessions() as db:
        rows = db.scalars(select(DictationSample).where(DictationSample.tenant_id == tenant_id).order_by(DictationSample.ref)).all()
        return [{"ref": r.ref, "origin": r.origin, "transcript": r.transcript["text"], **{"gaps": [], **(r.checks or {})}}
                for r in rows]


def sample_summary(sessions: sessionmaker[Session], tenant_id: str) -> dict:
    with sessions() as db:
        rows = db.execute(select(DictationSample.origin, DictationSample.ref, DictationSample.created_at)
                          .where(DictationSample.tenant_id == tenant_id).order_by(DictationSample.created_at.desc())).all()
    by_origin: dict[str, int] = {}
    for origin, _, _ in rows:
        by_origin[origin] = by_origin.get(origin, 0) + 1
    return {"total": len(rows), "by_origin": by_origin, "latest": [{"ref": r, "origin": o, "created_at": c} for o, r, c in rows[:20]]}
