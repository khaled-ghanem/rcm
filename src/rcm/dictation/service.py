"""The dictation product: a doctor's recording or text in, a faithful coded form out, then the check before submission.

`process`: the audio goes to the store (S3 on EC2, encrypted with RCM_DATA_KEY first) under
`uploads/doctor_audio/<tenant>/<encounter>.<ext>`, is transcribed, structured into the form, verified, coded with
suggestions (none approved), and the encounter is saved (clinical content encrypted, the patient id as an HMAC).

`approve_and_predict`: the doctor's edited form and the codes they ticked are saved, the approved services become a
prior-authorization request scored by the same `ScoringService` as `/v1/score` (an SBS code a person mapped to a hospital
service is scored as that service), and the answer gives the risk per service, what to change, and the documentation
gaps. When the risk is high, a medical-necessity note is drafted from the approved form only (the local model, checked
against the form like every model output; else a template); the doctor edits and signs it, nothing is sent by itself.
"""

from __future__ import annotations

import json
import tempfile
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from rcm.adapters.canonical import CanonicalLine, CanonicalRequest
from rcm.advice.llm import LlmClient, LlmError
from rcm.batch.storage import seal, unseal
from rcm.codes import mapping
from rcm.codes.icd import VALID, icd_catalog
from rcm.codes.matcher import INVESTIGATION_CHAPTERS
from rcm.codes.sbs import ACTIVE, catalog
from rcm.config.settings import secret_value
from rcm.db.dictation_models import APPROVED, CHECKED, DRAFT, FAILED, PROCESSING, ClinicalDictationEncounter
from rcm.db.models import AuditLog
from rcm.dictation import review
from rcm.dictation.engine import Transcriber, structure, suggest_codes
from rcm.dictation.form import (
    BOILERPLATE,
    NON_LATIN,
    NOT_DOCUMENTED,
    SECTIONS,
    clean_section,
    documentation_gaps,
    numbers_in,
    verify_form,
)
from rcm.dictation.lexicon import speech_prompt
from rcm.logging import get_logger
from rcm.models.service import ScoringService
from rcm.platform.clinical_text import tenant_scope
from rcm.platform.hashing import hash_identifier
from rcm.services.s3_storage import appeal_key, audio_key

log = get_logger(__name__)
AUDIO_TYPES = {".wav": "audio/wav", ".webm": "audio/webm", ".ogg": "audio/ogg", ".mp3": "audio/mpeg", ".m4a": "audio/mp4",
               ".mp4": "audio/mp4", ".flac": "audio/flac"}
MAX_AUDIO_BYTES = 25_000_000
MAX_TEXT = 20_000
HIGH_RISK = 0.5  # a cut more likely than not: draft the necessity note
PENDING_NOTE = {"text": "", "source": "pending"}
STALE_PROCESSING = timedelta(minutes=30)
NOTE_SYSTEM = (
    "Write a short medical necessity statement in formal English for a health insurer, from the clinical form given. "
    "Use only facts in the form: no new finding, number, test, drug, dose or diagnosis. At most five sentences. "
    "English only."
)
NOTE_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["note"],
               "properties": {"note": {"type": "string"}}}


class DictationError(ValueError):
    """A request that cannot be processed; the message is safe to show."""


class NotFound(LookupError):
    pass


def _category(chapter) -> str:
    return "INVESTIGATIONS" if chapter in INVESTIGATION_CHAPTERS else "OTHER PROCEDURES"


class DictationService:
    def __init__(self, sessions: sessionmaker[Session], settings, scoring: Callable[[], ScoringService | None],
                 client: LlmClient | None, store=None, transcriber: Transcriber | None = None, *,
                 predict: bool = True) -> None:
        # predict=False: a deployment without the prior-authorization service; the check never scores ("not_assessed")
        self.sessions, self.settings, self.scoring, self.predict = sessions, settings, scoring, predict
        self.client, self.store = client, store
        self.transcriber = transcriber or Transcriber(settings.whisper_model, settings.whisper_device,
                                                      settings.whisper_compute_type)

    # ---- process ----------------------------------------------------------------------------------------------------
    def process(self, tenant_id: str, user: str, *, text: str | None = None, audio: bytes | None = None,
                filename: str | None = None, payer: str | None = None, department: str | None = None,
                member_id: str | None = None, provider_id: str | None = None, language: str | None = None) -> dict:
        """The whole pipeline now: `start` then `complete` (the synchronous path: nobody polls, so no early save)."""
        started = self.start(tenant_id, user, text=text, audio=audio, filename=filename, payer=payer,
                             department=department, member_id=member_id, provider_id=provider_id)
        return self.complete(started["encounter_id"], audio=audio, language=language, raise_errors=True,
                             show_transcript=False)

    def start(self, tenant_id: str, user: str, *, text: str | None = None, audio: bytes | None = None,
              filename: str | None = None, payer: str | None = None, department: str | None = None,
              member_id: str | None = None, provider_id: str | None = None) -> dict:
        """Check the input, keep the recording, and record the encounter as `processing` (fast: no model runs here)."""
        if not text and not audio:
            raise DictationError("send the dictation as audio or as text")
        encounter_id = f"ENC-{uuid.uuid4().hex[:12].upper()}"
        key = None
        if audio:
            suffix = Path(filename or "audio.wav").suffix.lower()
            if suffix not in AUDIO_TYPES:
                raise DictationError(f"audio must be one of {', '.join(sorted(AUDIO_TYPES))}")
            if len(audio) > MAX_AUDIO_BYTES:
                raise DictationError("the recording is larger than 25 MB")
            if self.store is not None:
                key = self.store.put_bytes(audio_key(tenant_id, encounter_id, suffix), seal(audio), AUDIO_TYPES[suffix])
        with self.sessions() as db:
            row = ClinicalDictationEncounter(
                encounter_id=encounter_id, tenant_id=tenant_id, member_id=self._member(member_id, tenant_id),
                provider_id=(provider_id or None) and provider_id[:100], payer_id=(payer or None) and payer[:200],
                department=(department or None) and department[:200], audio_s3_key=key,
                raw_transcription={"text": (text or "").strip()[:MAX_TEXT], "audio_suffix": Path(filename or "").suffix.lower()
                                   if audio else None},
                verification_json={"stage": "transcribing" if audio else "structuring"},
                status=PROCESSING, created_by=user)
            db.add(row)
            db.add(AuditLog(tenant_id=tenant_id, user_id=user, action="dictation_started", object_type="dictation",
                            object_id=encounter_id))
            db.commit()
            return self.payload(row)

    def complete(self, encounter_id: str, audio: bytes | None = None, language: str | None = None,
                 raise_errors: bool = False, show_transcript: bool = True) -> dict:
        """Transcribe (when there is audio), structure, verify and code a started encounter; `failed` with a reason
        when it cannot (or the error is raised, on the synchronous path). `show_transcript`: save the transcript as
        soon as it is heard (stage "structuring"), so the page shows it while the form is being written."""
        with self.sessions() as db:
            row = db.get(ClinicalDictationEncounter, encounter_id)
            if row is None:
                raise NotFound(encounter_id)
            typed = (row.raw_transcription or {}).get("text", "")
            suffix = (row.raw_transcription or {}).get("audio_suffix")
            key = row.audio_s3_key
            tenant_id, department = row.tenant_id, row.department
        heard: dict = {"low_confidence": [], "corrections": []}  # what the recognizer was unsure of, what was fixed
        timings: dict = {}
        try:
            transcription = {"text": typed, "language": None, "duration_s": None}
            if suffix:
                if audio is None and key is not None and self.store is not None:
                    audio = unseal(self.store.get_bytes(key))
                if audio is not None:
                    began = time.perf_counter()
                    transcription = self._transcribe(audio, suffix, language, department)
                    timings["stt_s"] = round(time.perf_counter() - began, 1)
                    if typed:  # the doctor's typed text wins over the recognizer, and is never changed
                        transcription["text"] = typed
                    else:
                        transcription["text"], heard["corrections"] = review.normalize(transcription["text"])
                        heard["low_confidence"] = review.low_confidence(transcription.get("words"))
            transcript = transcription["text"]
            if not transcript:
                raise DictationError("nothing could be heard in the recording")
            if show_transcript:
                self._heard(encounter_id, transcription, heard, timings)
            began = time.perf_counter()
            with tenant_scope(tenant_id):
                structured = structure(transcript, self.client)
            timings["structure_s"] = round(time.perf_counter() - began, 1)
            log.info("dictation timings: speech %s s, form %s s", timings.get("stt_s"), timings["structure_s"])
            verified = verify_form(structured["clinical_form"], transcript)
            codes = suggest_codes(structured, self.settings.icd_catalog_path)
        except DictationError as exc:
            if raise_errors:
                self._fail(encounter_id, str(exc))
                raise
            return self._fail(encounter_id, str(exc))
        except Exception as exc:
            log.error("dictation failed: %s", type(exc).__name__)
            if raise_errors:
                self._fail(encounter_id, "processing failed")
                raise
            return self._fail(encounter_id, "processing failed")
        # a condition from the history is coded but is not the working diagnosis the gap asks for
        first = [d["suggestions"][0] for d in codes["diagnoses"] if d["suggestions"] and d.get("source") != "history"]
        with self.sessions() as db:
            row = db.get(ClinicalDictationEncounter, encounter_id)
            assert row is not None
            row.language, row.duration_s = transcription.get("language"), transcription.get("duration_s")
            row.raw_transcription = {"text": transcript, "timings": timings, **heard}
            row.clinical_form_json = verified.form
            row.verification_json = {"flags": [f.as_dict() for f in verified.flags],
                                     "gaps": documentation_gaps(verified.form, first), "needs_review": verified.needs_review}
            row.suggested_diagnoses_json, row.suggested_procedures_json = codes["diagnoses"], codes["procedures"]
            row.status, row.structured_by = DRAFT, structured["structured_by"]
            db.commit()
            return self.payload(row)

    def _fail(self, encounter_id: str, reason: str) -> dict:
        with self.sessions() as db:
            row = db.get(ClinicalDictationEncounter, encounter_id)
            assert row is not None
            row.status, row.verification_json = FAILED, {"error": reason[:300]}
            db.commit()
            return self.payload(row)

    def _heard(self, encounter_id: str, transcription: dict, heard: dict, timings: dict) -> None:
        """The transcript saved before the form is written: the encounter stays `processing`, at stage
        "structuring"."""
        with self.sessions() as db:
            row = db.get(ClinicalDictationEncounter, encounter_id)
            assert row is not None
            row.language, row.duration_s = transcription.get("language"), transcription.get("duration_s")
            row.raw_transcription = {"text": transcription["text"], "timings": dict(timings), **heard}
            row.verification_json = {"stage": "structuring"}
            db.commit()

    def _transcribe(self, audio: bytes, suffix: str, language: str | None, department: str | None = None) -> dict:
        tmp_root = Path(self.settings.data_dir) / "tmp"
        tmp_root.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(suffix=suffix, dir=tmp_root) as f:  # deleted as soon as it is read
            f.write(unseal(seal(audio)))
            f.flush()
            prompt, hotwords = speech_prompt(department)  # English terms stay in Latin letters
            try:
                return self.transcriber.transcribe(f.name, language, prompt=prompt, hotwords=hotwords)
            except ImportError as exc:
                raise DictationError("speech recognition is not installed on this server; send the text") from exc
            except Exception as exc:
                log.error("transcription failed: %s", type(exc).__name__)
                raise DictationError("the recording could not be transcribed") from None

    def _member(self, member_id: str | None, tenant_id: str) -> str | None:
        if not member_id or not str(member_id).strip():
            return None
        return hash_identifier(str(member_id).strip(), f"{secret_value(self.settings.hash_secret)}:{tenant_id}")

    # ---- approve and check ------------------------------------------------------------------------------------------
    def approve_and_predict(self, tenant_id: str, user: str, encounter_id: str, *, form: dict | None,
                            diagnoses: list[str], procedures: list[dict], payer: str | None = None,
                            department: str | None = None, age_years: float | None = None, lang: str = "en",
                            aliases=None, defer_note: bool = False) -> dict:
        """`defer_note`: leave the necessity note `pending` for `write_note` (a background task on a slow CPU model)."""
        approved_dx = self._approved_icd(diagnoses)
        approved_px = self._approved_sbs(procedures)
        with self.sessions() as db:
            row = self._row(db, tenant_id, encounter_id)
            transcript = (row.raw_transcription or {}).get("text", "")
            final = {s: clean_section((form or row.clinical_form_json or {}).get(s)) for s in SECTIONS}
            verified = verify_form(final, transcript)
            payer = payer or row.payer_id
            department = department or row.department
            row.clinical_form_json = verified.form
            row.approved_codes_json = {"diagnoses": approved_dx, "procedures": approved_px}
            row.payer_id, row.department = payer, department
            row.status, row.approved_by, row.approved_at = APPROVED, user, datetime.now(UTC)
            check = self._check(tenant_id, encounter_id, verified.form, approved_dx, approved_px, payer, department,
                                age_years, lang, aliases)
            gaps = documentation_gaps(verified.form, approved_dx)
            risk = check.get("risk")
            note = None
            if risk is not None and risk >= HIGH_RISK:
                note = (dict(PENDING_NOTE) if defer_note and self.client is not None
                        else self._stored_note(tenant_id, encounter_id, verified.form, approved_dx, approved_px))
            row.verification_json = {"flags": [f.as_dict() for f in verified.flags], "gaps": gaps,
                                     "needs_review": verified.needs_review}
            row.check_json = check
            row.denial_risk_score = risk
            row.recovery_appeal_text = note
            row.status = CHECKED if check.get("lines") else APPROVED
            db.add(AuditLog(tenant_id=tenant_id, user_id=user, action="dictation_approved", object_type="dictation",
                            object_id=encounter_id))
            db.commit()
            return self.payload(row)

    def write_note(self, tenant_id: str, encounter_id: str) -> dict:
        """Write a pending necessity note (the background half of `approve_and_predict(defer_note=True)`)."""
        with self.sessions() as db:
            row = self._row(db, tenant_id, encounter_id)
            if (row.recovery_appeal_text or {}).get("source") != PENDING_NOTE["source"]:
                return self.payload(row)
            form, codes = row.clinical_form_json or {}, row.approved_codes_json or {}
        try:
            note = self._stored_note(tenant_id, encounter_id, {s: clean_section(form.get(s)) for s in SECTIONS},
                                     codes.get("diagnoses", []), codes.get("procedures", []))
        except Exception as exc:  # the note must never stay pending: the template is always possible
            log.error("necessity note failed: %s", type(exc).__name__)
            note = {"text": self._template_note({s: clean_section(form.get(s)) for s in SECTIONS},
                                                codes.get("diagnoses", []), codes.get("procedures", [])),
                    "source": "template"}
        with self.sessions() as db:
            row = self._row(db, tenant_id, encounter_id)
            row.recovery_appeal_text = note
            db.commit()
            return self.payload(row)

    def _stored_note(self, tenant_id: str, encounter_id: str, form: dict, dx: list[dict], px: list[dict]) -> dict:
        with tenant_scope(tenant_id):
            note = self._necessity_note(form, dx, px)
        if self.store is not None:
            key = appeal_key(tenant_id, f"{encounter_id}-necessity.json")
            self.store.put_bytes(key, seal(json.dumps(note, ensure_ascii=False).encode()), "application/json")
            note["s3_key"] = key
        return note

    def _approved_icd(self, codes: list[str]) -> list[dict]:
        icd = icd_catalog(self.settings.icd_catalog_path)
        out = []
        for code in codes[:12]:
            if icd is None:
                raise DictationError("the ICD-10-AM catalogue is not built on this server")
            found = icd.validate(code)
            if found["status"] != VALID:
                raise DictationError(f"{code} is not an assignable ICD-10-AM code ({found['status']})")
            out.append({"code": found["code"], "code_type": "ICD-10-AM", "official_english_description": found["description"],
                        "doctor_approved": True})
        return out

    def _approved_sbs(self, items: list[dict]) -> list[dict]:
        sbs = catalog()
        out = []
        for item in items[:30]:
            found = sbs.validate(str(item.get("code") or ""))
            if found["status"] != ACTIVE:
                raise DictationError(f"{item.get('code')} is not an active SBS V3 code")
            quantity = float(item.get("quantity") or 1)
            amount = float(item.get("amount") or 0)
            if quantity <= 0 or amount < 0:
                raise DictationError(f"{found['code']}: quantity must be positive and amount not negative")
            out.append({"code": found["code"], "code_type": "SBS", "official_english_description": found["description"],
                        "chapter": found.get("chapter"), "quantity": quantity, "amount": amount, "doctor_approved": True})
        return out

    def _check(self, tenant_id: str, encounter_id: str, form: dict, dx: list[dict], px: list[dict], payer, department,
               age_years, lang: str, aliases) -> dict:
        if not px:
            return {"lines": [], "risk": None, "note": "no_services"}
        if not self.predict:
            return {"lines": [], "risk": None, "note": "not_assessed"}
        service = self.scoring()
        if service is None:
            return {"lines": [], "risk": None, "note": "model_unavailable"}
        if not payer:
            raise DictationError("choose the payer to check the request")
        internal = self._internal_codes(tenant_id)
        complaint = " ".join(form[s] for s in ("chief_complaint", "history_of_present_illness") if form[s] != NOT_DOCUMENTED)
        now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
        lines = []
        for i, p in enumerate(px, 1):
            code, name = internal.get(p["code"], (p["code"], p["official_english_description"]))
            lines.append(CanonicalLine(
                line_id=str(i), request_id=encounter_id, request_datetime=now, payer=payer, department=department,
                service_category=_category(p.get("chapter")), service_code=code, service_name=name[:300],
                quantity=p["quantity"], amount=p["amount"], age_years=age_years,
                icd_codes=[d["code"] for d in dx][:20], chief_complaint=complaint[:5000] or None))
        response = service.score_request(CanonicalRequest(tenant_id=tenant_id, lines=lines), lang, aliases)
        out_lines, risks = [], []
        for p, line in zip(px, response.lines, strict=True):
            explanation = line.explanation
            if line.p_cut is not None and (line.assessment or "scored") == "scored":
                risks.append(float(line.p_cut))
            out_lines.append({"code": p["code"], "description": p["official_english_description"], "light": line.light,
                              "assessment": line.assessment, "p_cut": line.p_cut, "reason_family": line.reason_family,
                              "headline": explanation.headline if explanation else None,
                              "next_steps": list(explanation.next_steps) if explanation else [],
                              "rules": [{"id": r.id, "message": r.message} for r in line.rules_fired]})
        return {"lines": out_lines, "risk": max(risks) if risks else None, "model": response.model.version}

    def _internal_codes(self, tenant_id: str) -> dict[str, tuple[str, str]]:
        """SBS code -> (internal code, internal name) from the mappings a person confirmed (the model knows those)."""
        out: dict[str, tuple[str, str]] = {}
        for row in mapping.list_mappings(self.sessions, tenant_id, status="confirmed", limit=20_000)["mappings"]:
            for code in row["standard_codes"]:
                out.setdefault(code, (row["internal_code"], row["internal_name"]))
        return out

    def _necessity_note(self, form: dict, dx: list[dict], px: list[dict]) -> dict:
        facts = "\n".join(f"{s}: {form[s]}" for s in SECTIONS if form[s] != NOT_DOCUMENTED)
        facts += "\nDiagnoses: " + "; ".join(f"{d['official_english_description']} ({d['code']})" for d in dx)
        facts += "\nRequested: " + "; ".join(f"{p['official_english_description']} ({p['code']})" for p in px)
        if self.client is not None:
            try:
                note = json.loads(self.client.generate_json(NOTE_SYSTEM, facts, NOTE_SCHEMA))["note"].strip()
                if note and self._faithful(note, facts):
                    return {"text": note, "source": "model", "model": getattr(self.client, "model", "model")}
            except (LlmError, json.JSONDecodeError, KeyError, TypeError) as exc:
                log.warning("necessity note fell back: %s", type(exc).__name__)
        return {"text": self._template_note(form, dx, px), "source": "template"}

    @staticmethod
    def _faithful(note: str, facts: str) -> bool:
        return (not NON_LATIN.search(note) and not any(rx.search(note) for rx in BOILERPLATE)
                and numbers_in(note) <= numbers_in(facts))

    @staticmethod
    def _template_note(form: dict, dx: list[dict], px: list[dict]) -> str:
        parts = []
        if form["chief_complaint"] != NOT_DOCUMENTED:
            parts.append(f"The patient presented with {form['chief_complaint'].rstrip('.')}.")
        if form["physical_examination"] != NOT_DOCUMENTED:
            parts.append(f"Examination: {form['physical_examination'].rstrip('.')}.")
        if dx:
            parts.append("Diagnosis: " + "; ".join(f"{d['official_english_description']} ({d['code']})" for d in dx) + ".")
        if px:
            parts.append("The following are requested for this presentation: "
                         + "; ".join(f"{p['official_english_description']} ({p['code']})" for p in px) + ".")
        return " ".join(parts)

    # ---- reads ------------------------------------------------------------------------------------------------------
    def _row(self, db: Session, tenant_id: str, encounter_id: str) -> ClinicalDictationEncounter:
        row = db.get(ClinicalDictationEncounter, encounter_id)
        if row is None or row.tenant_id != tenant_id:
            raise NotFound(encounter_id)
        return row

    def get(self, tenant_id: str, encounter_id: str) -> dict:
        with self.sessions() as db:
            row = self._row(db, tenant_id, encounter_id)
            created = row.created_at.replace(tzinfo=UTC) if row.created_at and row.created_at.tzinfo is None else row.created_at
            if row.status == PROCESSING and created and datetime.now(UTC) - created > STALE_PROCESSING:
                # the process that held it stopped (a restart): say so instead of "processing" forever
                row.status, row.verification_json = FAILED, {"error": "processing was interrupted; send it again"}
                db.commit()
            return self.payload(row)

    def list(self, tenant_id: str, limit: int = 50) -> list[dict]:
        with self.sessions() as db:
            rows = db.scalars(select(ClinicalDictationEncounter).where(ClinicalDictationEncounter.tenant_id == tenant_id)
                              .order_by(ClinicalDictationEncounter.created_at.desc()).limit(limit)).all()
            return [{"encounter_id": r.encounter_id, "status": r.status, "payer": r.payer_id, "department": r.department,
                     "denial_risk_score": r.denial_risk_score, "created_at": r.created_at, "structured_by": r.structured_by}
                    for r in rows]

    @staticmethod
    def payload(row: ClinicalDictationEncounter) -> dict:
        return {
            "encounter_id": row.encounter_id, "status": row.status, "payer": row.payer_id, "department": row.department,
            "provider_id": row.provider_id, "has_member": bool(row.member_id), "audio_stored": bool(row.audio_s3_key),
            "language": row.language, "duration_s": row.duration_s,
            "transcription": (row.raw_transcription or {}).get("text", ""), "clinical_form": row.clinical_form_json,
            "stage": (row.verification_json or {}).get("stage") if row.status == PROCESSING else None,
            "timings": (row.raw_transcription or {}).get("timings"),
            "low_confidence": (row.raw_transcription or {}).get("low_confidence") or [],
            "corrections": (row.raw_transcription or {}).get("corrections") or [],
            "verification": row.verification_json or {}, "suggested_diagnoses": row.suggested_diagnoses_json or [],
            "suggested_procedures": row.suggested_procedures_json or [], "approved": row.approved_codes_json,
            "check": row.check_json, "denial_risk_score": row.denial_risk_score, "necessity_note": row.recovery_appeal_text,
            "structured_by": row.structured_by, "created_at": row.created_at, "approved_at": row.approved_at,
            "claim_ref": row.claim_ref,
        }
