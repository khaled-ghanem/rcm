"""The printed round sheet (docs/recovery_change_plan.md C42): for doctors who will not open a link, one A4 sheet per
treating doctor with every question still open to them, ticked and signed on the ward round, photographed, and read.

**The sheet.** One row per question of the doctor's open links (rcm.recovery_agent.desk): the claim, the visit date,
the question in both languages, a QR code and four tick boxes (present / absent / not assessed / other), and a
signature box with its own QR code. A QR code holds no patient data: only the question's link and number, with a short
keyed signature that ties it to this organization, so a sheet of another hospital or a made-up code is not read.

**Reading the photo (OMR).** Each QR code is found and decoded (OpenCV); its four corners give the page's geometry
around it, so a tilted, turned or resized photo still lines up. The tick boxes sit at fixed distances from their QR code
(the same constants draw the sheet), and a box counts as ticked when enough of its inside is ink and clearly more than
the other boxes of that row; otherwise the row is "unclear". The signature box counts as signed when it holds ink.

**Nothing counts by itself.** The reading is shown to the claims physician, who confirms each answer and types the
words the doctor wrote by hand (handwriting is not read); only then does it become the link's answer (`confirm`), and
the late entry still goes through the "copied into the medical record" step of `desk.take`.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from datetime import UTC, datetime
from html import escape
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from rcm.db.models import AuditLog
from rcm.db.world_models import Clinician, ClinicianLink
from rcm.recovery_agent import links

# the geometry, in millimetres on the page; the reader works in units of one QR code's width
QR_MM = 16.0
GAP_MM = 4.0  # from the QR code to the first box
BOX_MM = 6.0
PITCH_MM = 27.0  # from one box to the next (its label sits between)
SIGN_W_MM, SIGN_H_MM = 80.0, 16.0
CHOICES = links.CHOICES  # present, absent, not_assessed, other
INK = 0.14  # share of a box's inside that is ink for a tick
MARGIN = 0.07  # and by how much more than the next box
SIGNED = 0.02  # share of the signature box's inside that is ink
PREFIX = "TQ1"
LABELS = {
    "present": ("Present", "موجود"), "absent": ("Absent", "غير موجود"),
    "not_assessed": ("Not assessed", "لم يُقيَّم"), "other": ("Other", "أخرى"),
}


class RoundError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def box_centre(index: int) -> tuple[float, float]:
    """The centre of tick box `index` (0..3), in QR widths from the QR code's top-left corner."""
    return (QR_MM + GAP_MM + BOX_MM / 2 + index * PITCH_MM) / QR_MM, 0.5


def sign_box() -> tuple[float, float, float, float]:
    """The signature box (x0, y0, x1, y1) in QR widths from its QR code's top-left corner."""
    x0 = (QR_MM + GAP_MM) / QR_MM
    return x0, 0.0, x0 + SIGN_W_MM / QR_MM, SIGN_H_MM / QR_MM


def _mac(secret: str, tenant: str, body: str) -> str:
    return hmac.new(f"{secret}:{tenant}:round".encode(), body.encode(), hashlib.sha256).hexdigest()[:10]


def question_code(secret: str, tenant: str, link_id: int, index: int) -> str:
    body = f"Q|{link_id}|{index}"
    return f"{PREFIX}|{body}|{_mac(secret, tenant, body)}"


def signature_code(secret: str, tenant: str, clinician_id: int, day: str) -> str:
    body = f"S|{clinician_id}|{day}"
    return f"{PREFIX}|{body}|{_mac(secret, tenant, body)}"


def parse(code: str, secret: str, tenant: str) -> tuple[str, int, int | str] | None:
    """("Q", link, index) or ("S", clinician, day) from a code of this organization; None for anything else."""
    parts = (code or "").split("|")
    if len(parts) != 5 or parts[0] != PREFIX or parts[1] not in ("Q", "S"):
        return None
    body = "|".join(parts[1:4])
    if not hmac.compare_digest(parts[4], _mac(secret, tenant, body)):
        return None
    try:
        return (parts[1], int(parts[2]), int(parts[3])) if parts[1] == "Q" else ("S", int(parts[2]), parts[3])
    except ValueError:
        return None


def _qr(code: str) -> str:
    import segno

    return segno.make(code, error="m").svg_data_uri(scale=4, border=0, dark="#000000", light="#ffffff")


# ---- the sheet -----------------------------------------------------------------------------------------------------------
def waiting(db: Session, tenant: str, now: datetime | None = None) -> list[dict[str, Any]]:
    """The doctors with open questions, and how many."""
    now = now or datetime.now(UTC)
    counts: dict[int, int] = {}
    for row in _open(db, tenant, now):
        if row.clinician_id is not None:
            counts[row.clinician_id] = counts.get(row.clinician_id, 0) + len((row.card or {}).get("questions") or [])
    names = {c.id: c for c in db.scalars(select(Clinician).where(Clinician.tenant_id == tenant))}
    return sorted(({"clinician_id": cid, "name": names[cid].name, "department": names[cid].department, "questions": n}
                   for cid, n in counts.items() if cid in names), key=lambda r: (-r["questions"], r["name"]))


def _open(db: Session, tenant: str, now: datetime) -> list[ClinicianLink]:
    rows = db.scalars(select(ClinicianLink).where(ClinicianLink.tenant_id == tenant, ClinicianLink.status == "open")
                      .order_by(ClinicianLink.id)).all()
    return [r for r in rows if links.state(r.status, _aware(r.expires_at), now) == "open"]


def _aware(when: datetime) -> datetime:
    return when if when.tzinfo else when.replace(tzinfo=UTC)


def sheet(db: Session, tenant: str, clinician_id: int, secret: str, now: datetime | None = None) -> dict[str, Any]:
    """The rows of one doctor's sheet: every question of their open links."""
    now = now or datetime.now(UTC)
    who = db.get(Clinician, clinician_id)
    if who is None or who.tenant_id != tenant:
        raise RoundError("not_found", "No such doctor")
    rows: list[dict[str, Any]] = []
    for link in (r for r in _open(db, tenant, now) if r.clinician_id == clinician_id):
        visit = (link.card or {}).get("visit") or {}
        for i, q in enumerate((link.card or {}).get("questions") or []):
            rows.append({"link_id": link.id, "index": i, "key": q["key"], "claim_ref": link.claim_ref,
                         "item_seq": link.item_seq, "date": visit.get("date"), "service": visit.get("service"),
                         "mrn": visit.get("mrn"), "en": q.get("en", ""), "ar": q.get("ar", ""),
                         "code": question_code(secret, tenant, link.id, i)})
    if not rows:
        raise RoundError("nothing_open", "This doctor has no open questions")
    day = now.date().isoformat()
    return {"clinician_id": clinician_id, "doctor": who.name, "department": who.department, "day": day, "rows": rows,
            "signature_code": signature_code(secret, tenant, clinician_id, day)}


def html(data: dict[str, Any], lang: str = "ar") -> str:
    """The sheet as a printable A4 page (the browser prints it to paper or PDF). The tick area is laid out left to
    right in both languages so the boxes sit where the reader looks for them."""
    ar = lang == "ar"
    t = {"title": ("ورقة المرور: أسئلة التوثيق", "Round sheet: documentation questions"),
         "lede": ("ضع علامة في مربع واحد لكل سؤال، واكتب ما وجدته عند اختيار «موجود» أو «أخرى»، ثم وقّع.",
                  "Tick one box for each question, write what you found when you tick Present or Other, then sign."),
         "claim": ("المطالبة", "Claim"), "visit": ("الزيارة", "Visit"), "found": ("ما وُجد:", "Found:"),
         "sign": ("توقيع الطبيب والتاريخ", "Doctor's signature and date"),
         "foot": ("لا تُحتسب أي إجابة قبل أن يراجعها طبيب المطالبات، ويُنسخ الملحق في السجل الطبي قبل استخدامه.",
                  "No answer counts until the claims physician reviews it; the addendum is copied into the medical record "
                  "before it is used.")}

    def w(key: str) -> str:
        return escape(t[key][0] if ar else t[key][1])

    boxes = "".join(f'<span class="box" style="left:{(QR_MM + GAP_MM + i * PITCH_MM):.1f}mm"></span>'
                    f'<span class="lbl" style="left:{(QR_MM + GAP_MM + BOX_MM + 1.5 + i * PITCH_MM):.1f}mm">'
                    f"{escape(LABELS[c][1] if ar else LABELS[c][0])}</span>" for i, c in enumerate(CHOICES))
    rows = []
    for r in data["rows"]:
        question = escape(r["ar"] if ar else r["en"])
        rows.append(
            f'<section class="q"><p class="meta"><b>{w("claim")}</b> <bdi>{escape(r["claim_ref"])}</bdi> / {r["item_seq"]}'
            f' · {w("visit")} <bdi>{escape(str(r.get("date") or ""))}</bdi> · <bdi>{escape(str(r.get("service") or ""))}</bdi>'
            f'{" · MRN <bdi>" + escape(str(r["mrn"])) + "</bdi>" if r.get("mrn") else ""}</p>'
            f'<p class="text">{question}</p><div class="ticks" dir="ltr"><img class="qr" alt="" src="{_qr(r["code"])}">'
            f'{boxes}</div><p class="found">{w("found")} ____________________________________________</p></section>')
    sign = (f'<div class="ticks sign" dir="ltr"><img class="qr" alt="" src="{_qr(data["signature_code"])}">'
            f'<span class="signbox"></span></div><p class="small">{w("sign")}</p>')
    style = (f"@page{{size:A4;margin:12mm}}body{{font-family:'IBM Plex Sans Arabic',Arial,sans-serif;font-size:11pt;"
             f"color:#000;margin:0}}h1{{font-size:15pt;margin:0 0 2mm}}.small,.meta{{font-size:9pt;color:#333}}"
             f".q{{border-block-end:0.3mm solid #999;padding-block:2mm;break-inside:avoid}}.text{{margin:1mm 0}}"
             f".ticks{{position:relative;height:{QR_MM}mm;margin:1mm 0}}"
             f".qr{{position:absolute;left:0;top:0;width:{QR_MM}mm;height:{QR_MM}mm}}"
             f".box{{position:absolute;top:{(QR_MM - BOX_MM) / 2:.1f}mm;width:{BOX_MM}mm;height:{BOX_MM}mm;"
             f"border:0.5mm solid #000;box-sizing:border-box}}"
             f".lbl{{position:absolute;top:{(QR_MM - BOX_MM) / 2:.1f}mm;font-size:9pt;line-height:{BOX_MM}mm}}"
             f".signbox{{position:absolute;left:{QR_MM + GAP_MM}mm;top:0;width:{SIGN_W_MM}mm;height:{SIGN_H_MM}mm;"
             f"border:0.5mm solid #000;box-sizing:border-box}}.found{{margin:1mm 0;font-size:9pt}}")
    head = (f'<h1>{w("title")}</h1><p><b><bdi>{escape(data["doctor"])}</bdi></b>'
            f'{" · " + escape(data["department"]) if data.get("department") else ""} · <bdi>{data["day"]}</bdi></p>'
            f'<p class="small">{w("lede")}</p>')
    return (f'<!doctype html><html lang="{"ar" if ar else "en"}" dir="{"rtl" if ar else "ltr"}"><head><meta charset="utf-8">'
            f'<title>{w("title")}</title><style>{style}</style></head><body>{head}{"".join(rows)}{sign}'
            f'<p class="small">{w("foot")}</p></body></html>')


# ---- reading the photo -----------------------------------------------------------------------------------------------
def _ink(gray: Any, quad: Any) -> float:
    """The share of dark pixels inside a quadrilateral of the image."""
    import cv2
    import numpy as np

    mask = np.zeros(gray.shape, dtype=np.uint8)
    cv2.fillConvexPoly(mask, quad.astype(np.int32), 255)
    inside = gray[mask == 255]
    return float((inside < 128).mean()) if inside.size else 0.0


def _rectangles(image: Any) -> list[tuple[float, float, Any, float]]:
    """Every printed square or rectangle in the photo: (centre x, centre y, its four corners, the square root of its
    area). A tick inside a box joins its border, but the outer edge of that ink is still the box."""
    import cv2
    import numpy as np

    binary = (image < 128).astype(np.uint8) * 255
    contours, _ = cv2.findContours(binary, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in contours:
        area = cv2.contourArea(c)
        if area < 60:
            continue
        approx = cv2.approxPolyDP(c, 0.04 * cv2.arcLength(c, True), True)
        if len(approx) != 4 or not cv2.isContourConvex(approx):
            continue
        quad = approx.reshape(4, 2).astype(np.float32)
        cx, cy = quad.mean(axis=0)
        out.append((float(cx), float(cy), quad, float(area) ** 0.5))
    return out


def _snap(rects: list[tuple[float, float, Any, float]], x: float, y: float, size: float, tol: float) -> Any | None:
    """The detected rectangle whose centre is nearest (x, y) and whose size is about `size`, or None."""
    best, best_d = None, tol
    for cx, cy, quad, side in rects:
        d = ((cx - x) ** 2 + (cy - y) ** 2) ** 0.5
        if d <= best_d and abs(side - size) <= 0.45 * size:
            best, best_d = quad, d
    return best


def _shrunk(quad: Any, factor: float) -> Any:
    centre = quad.mean(axis=0)
    return centre + (quad - centre) * factor


def _placed(rects: list, pts: Any, kind: str) -> list[Any] | None:
    """The printed boxes of one code, found where the code says they are: for each of the code's four corner orders
    (the detectors do not always start from the same corner), the boxes snapped to the rectangles in the photo; an
    order under which every box is found wins. None when no order finds them all: nothing is read then."""
    import cv2
    import numpy as np

    unit = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], dtype=np.float32)
    corners = np.asarray(pts, dtype=np.float32).reshape(4, 2)
    side = float(np.mean([np.linalg.norm(corners[i] - corners[(i + 1) % 4]) for i in range(4)]))
    if kind == "S":
        x0, y0, x1, y1 = sign_box()
        wanted, size, tol = [((x0 + x1) / 2, (y0 + y1) / 2)], side * ((x1 - x0) * (y1 - y0)) ** 0.5, side * 1.2
    else:
        wanted, size, tol = [box_centre(i) for i in range(len(CHOICES))], side * BOX_MM / QR_MM, side * BOX_MM / QR_MM * 0.8
    for turn in range(4):
        transform = cv2.getPerspectiveTransform(unit, np.roll(corners, -turn, axis=0))
        where = cv2.perspectiveTransform(np.array([[w] for w in wanted], dtype=np.float32), transform).reshape(-1, 2)
        # the first box from the code's geometry; each next one stepped from the box before it, by the spacing the boxes
        # found so far show (a code's corners come back a little inside it, so its own scale drifts along the row)
        # one box of a row may hide (a heavy tick over its border): it is placed from its neighbours' spacing; two
        # missing, or a missing first box, and the orientation is not trusted
        boxes: list[Any] = []
        missing = 0
        step_scale = 1.0
        for i, (x, y) in enumerate(where):
            if i == 0:
                guess = np.array([x, y])
            else:
                prev = boxes[-1].mean(axis=0)
                guess = prev + (where[i] - where[i - 1]) * step_scale
            box = _snap(rects, float(guess[0]), float(guess[1]), size, tol)
            if box is None:
                if i == 0 or kind == "S":
                    break
                missing += 1
                h = size / 2
                box = np.array([[guess[0] - h, guess[1] - h], [guess[0] + h, guess[1] - h], [guess[0] + h, guess[1] + h],
                                [guess[0] - h, guess[1] + h]], dtype=np.float32)
            elif i == 1:
                planned = float(np.linalg.norm(where[1] - where[0]))
                step_scale = float(np.linalg.norm(box.mean(axis=0) - boxes[0].mean(axis=0))) / planned if planned else 1.0
            boxes.append(box)
        if len(boxes) == len(where) and missing <= 1:
            return boxes
    return None


def read_photo(content: bytes, secret: str, tenant: str) -> dict[str, Any]:
    """The ticks and the signature read from a photo of a signed sheet: per question the choice (or None when unclear)
    with the ink of each box, and whether the signature box holds ink. Raises RoundError when it is not an image or no
    code of this organization is on it."""
    try:
        import cv2
        import numpy as np
    except ImportError as exc:
        raise RoundError("no_reader", "Reading sheets is not available on this server") from exc
    image = cv2.imdecode(np.frombuffer(content, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise RoundError("unreadable", "The photo could not be opened")
    if max(image.shape) > 3000:  # big phone photos: the codes are found faster and as well at this size
        scale = 3000 / max(image.shape)
        image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    found_codes: dict[str, Any] = {}
    # the Aruco-based detector finds tilted codes the classic one misses; whatever either finds is read once
    for detector in (cv2.QRCodeDetectorAruco(), cv2.QRCodeDetector()):
        ok, codes, corners, _ = detector.detectAndDecodeMulti(image)
        for code, pts in zip(codes if ok else [], corners if ok else [], strict=False):
            if code and code not in found_codes:
                found_codes[code] = pts
    rects = _rectangles(image)
    answers: list[dict[str, Any]] = []
    signed: bool | None = None
    foreign = 0
    for code, pts in found_codes.items():
        found = parse(code, secret, tenant)
        if found is None:
            foreign += int(bool(code))
            continue
        boxes = _placed(rects, pts, found[0])
        if found[0] == "S":
            signed = None if boxes is None else _ink(image, _shrunk(boxes[0], 0.85)) >= SIGNED
            continue
        if boxes is None:  # the boxes are not where the code says: read nothing rather than the wrong box
            answers.append({"link_id": found[1], "index": found[2], "choice": None, "ink": {}})
            continue
        inks = [round(_ink(image, _shrunk(b, 0.55)), 3) for b in boxes]  # the inside, clear of the printed border
        order = sorted(range(len(inks)), key=lambda i: -inks[i])
        best, second = order[0], order[1]
        sure = inks[best] >= INK and inks[best] - inks[second] >= MARGIN
        answers.append({"link_id": found[1], "index": found[2], "choice": CHOICES[best] if sure else None,
                        "ink": dict(zip(CHOICES, inks, strict=True))})
    if not answers and signed is None:
        raise RoundError("no_codes", "No question of this organization was found on the photo: photograph the whole "
                                     "sheet, flat and in good light")
    answers.sort(key=lambda a: (a["link_id"], a["index"]))
    return {"answers": answers, "signed": signed, "foreign_codes": foreign}


def describe(db: Session, tenant: str, reading: dict[str, Any]) -> dict[str, Any]:
    """The reading with each question's words and claim, for the physician who confirms it."""
    out = []
    for a in reading["answers"]:
        link = db.get(ClinicianLink, a["link_id"])
        if link is None or link.tenant_id != tenant:
            continue
        questions = (link.card or {}).get("questions") or []
        if a["index"] >= len(questions):
            continue
        q = questions[a["index"]]
        out.append({**a, "key": q["key"], "en": q.get("en", ""), "ar": q.get("ar", ""), "claim_ref": link.claim_ref,
                    "item_seq": link.item_seq, "state": links.state(link.status, _aware(link.expires_at))})
    return {**reading, "answers": out}


def confirm(db: Session, tenant: str, link_id: int, user: str, answers: list[dict[str, Any]], words: str,
            signed: bool) -> dict[str, Any]:
    """The claims physician confirms what the signed sheet says for one question link: the answer is checked against
    the card like a link's answer and the late entry is written from it; the link then waits to be taken."""
    if not signed:
        raise RoundError("unsigned", "Only a signed sheet can be confirmed")
    link = db.get(ClinicianLink, link_id)
    if link is None or link.tenant_id != tenant:
        raise RoundError("not_found", "No such question")
    if links.state(link.status, _aware(link.expires_at)) != "open":
        raise RoundError("link_state", "This question is no longer open")
    card = link.card or {}
    try:
        cleaned = links.clean_answers(card.get("questions") or [], answers)
    except links.LinkError as exc:
        raise RoundError(exc.code, str(exc)) from exc
    if not cleaned:
        raise RoundError("invalid_answer", "Confirm at least one answer")
    words = " ".join((words or "").split())[:1500]
    visit = card.get("visit") or {}
    today = datetime.now(UTC).date()
    note = links.addendum(visit, cleaned, words, visit.get("doctor"), today)
    link.answer = {"answers": cleaned, "words": words, "none_assessed": note is None, "addendum": note,
                   "source": "round_sheet", "confirmed_by": user}
    link.status, link.answered_at = "answered", datetime.now(UTC)
    db.add(AuditLog(tenant_id=tenant, user_id=user, action="doctor_sheet_confirmed", object_type="claim",
                    object_id=link.claim_ref, detail={"item": link.item_seq, "answers": len(cleaned)}))
    db.commit()
    return {"answered": True, "addendum": note is not None, "link_id": link_id}


def photo_digest(content: bytes) -> str:
    """A short fingerprint of a photo for the audit trail (the photo itself is not kept)."""
    return base64.urlsafe_b64encode(hashlib.sha256(content).digest()[:9]).decode()
