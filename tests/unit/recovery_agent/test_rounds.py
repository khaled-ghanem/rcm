"""The printed round sheet (C42): a sheet per doctor whose codes carry no patient data and belong to one organization,
a photo of it read for the ticks and the signature even when tilted, and nothing counted until the physician confirms."""

import io
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from rcm.db.session import create_schema, make_session_factory
from rcm.db.world_models import Clinician, ClinicianLink
from rcm.recovery_agent import links, rounds

pytest.importorskip("cv2")
Image = pytest.importorskip("PIL.Image")
ImageDraw = pytest.importorskip("PIL.ImageDraw")
SECRET, TENANT = "s3cret", "h1"
PX = 12  # pixels per millimetre of the drawn sheet (about 300 dpi)


@pytest.fixture()
def sessions():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    create_schema(engine)
    return make_session_factory(engine)


def _link(db, clinician_id, claim="CLM-7", questions=None):
    asked = questions or links.questions([{"key": "exam", "type": "exam"}, {"key": "red_flags", "type": "red_flags"}])
    visit = {"date": "2026-10-12", "service": "MRI LUMBAR SPINE", "mrn": "MRN884213", "doctor": "Dr. Sara Ali"}
    row = ClinicianLink(tenant_id=TENANT, claim_ref=claim, item_seq=1, clinician_id=clinician_id, token_hash=claim,
                        pin_hash="x", status="open", card=links.card(visit, None, asked), created_by="phys",
                        expires_at=datetime.now(UTC) + timedelta(hours=48))
    db.add(row)
    db.flush()
    return row


def _qr_image(code):
    import segno

    buf = io.BytesIO()
    segno.make(code, error="m").save(buf, kind="png", scale=10, border=0)
    return Image.open(io.BytesIO(buf.getvalue())).convert("L").resize((int(rounds.QR_MM * PX),) * 2, Image.NEAREST)


def _drawn(data, ticks, signed=True, angle=4.0):
    """A photo of the filled sheet: the same geometry as the printed page, ticked, signed, turned and shrunk."""
    rows = len(data["rows"]) + 1
    page = Image.new("L", (int(190 * PX), int((rows * 30 + 10) * PX)), 255)
    pen = ImageDraw.Draw(page)
    for n, (code, tick) in enumerate([(r["code"], ticks.get((r["link_id"], r["index"]))) for r in data["rows"]]
                                     + [(data["signature_code"], None)]):
        x, y = 10 * PX, (10 + n * 30) * PX
        page.paste(_qr_image(code), (x, y))
        if code == data["signature_code"]:
            x0 = x + (rounds.QR_MM + rounds.GAP_MM) * PX
            pen.rectangle([x0, y, x0 + rounds.SIGN_W_MM * PX, y + rounds.SIGN_H_MM * PX], outline=0, width=6)
            if signed:
                pen.line([(x0 + 60, y + 120), (x0 + 300, y + 60), (x0 + 520, y + 140)], fill=0, width=10)
            continue
        for i in range(4):
            cx, cy = rounds.box_centre(i)
            bx, by = x + cx * rounds.QR_MM * PX, y + cy * rounds.QR_MM * PX
            half = rounds.BOX_MM * PX / 2
            pen.rectangle([bx - half, by - half, bx + half, by + half], outline=0, width=6)
            if tick == rounds.CHOICES[i]:
                pen.line([(bx - half + 10, by - half + 10), (bx + half - 10, by + half - 10)], fill=0, width=14)
                pen.line([(bx - half + 10, by + half - 10), (bx + half - 10, by - half + 10)], fill=0, width=14)
    photo = page.rotate(angle, expand=True, fillcolor=255).resize((page.width * 2 // 3, page.height * 2 // 3))
    out = io.BytesIO()
    photo.save(out, format="JPEG", quality=85)
    return out.getvalue()


def test_the_codes_carry_no_patient_data_and_belong_to_one_organization():
    code = rounds.question_code(SECRET, TENANT, 41, 2)
    assert code.startswith("TQ1|Q|41|2|") and "MRN" not in code
    assert rounds.parse(code, SECRET, TENANT) == ("Q", 41, 2)
    assert rounds.parse(code, SECRET, "another-hospital") is None
    assert rounds.parse(code.replace("|41|", "|42|"), SECRET, TENANT) is None  # a changed number fails its signature
    assert rounds.parse("hello", SECRET, TENANT) is None


def test_a_doctors_sheet_lists_every_open_question_in_both_languages(sessions):
    with sessions() as db:
        doc = Clinician(tenant_id=TENANT, name="Dr. Sara Ali", department="ORTHOPEDICS", created_by="phys")
        db.add(doc)
        db.flush()
        _link(db, doc.id, "CLM-7")
        _link(db, doc.id, "CLM-9")
        db.commit()
        assert rounds.waiting(db, TENANT) == [{"clinician_id": doc.id, "name": "Dr. Sara Ali",
                                                "department": "ORTHOPEDICS", "questions": 4}]
        data = rounds.sheet(db, TENANT, doc.id, SECRET)
    assert [(r["claim_ref"], r["index"]) for r in data["rows"]] == [("CLM-7", 0), ("CLM-7", 1), ("CLM-9", 0), ("CLM-9", 1)]
    page_ar, page_en = rounds.html(data, "ar"), rounds.html(data, "en")
    assert 'dir="rtl"' in page_ar and "موجود" in page_ar and "لم يُقيَّم" in page_ar and "data:image/svg+xml" in page_ar
    assert "Not assessed" in page_en and "CLM-9" in page_en and "Dr. Sara Ali" in page_en
    with sessions() as db, pytest.raises(rounds.RoundError):
        rounds.sheet(db, "another-hospital", doc.id, SECRET)


def test_a_photo_of_the_signed_sheet_is_read_tilted_and_nothing_counts_until_confirmed(sessions):
    with sessions() as db:
        doc = Clinician(tenant_id=TENANT, name="Dr. Sara Ali", created_by="phys")
        db.add(doc)
        db.flush()
        link = _link(db, doc.id)
        db.commit()
        data = rounds.sheet(db, TENANT, doc.id, SECRET)
        link_id = link.id
    photo = _drawn(data, {(link_id, 0): "present", (link_id, 1): "absent"})
    reading = rounds.read_photo(photo, SECRET, TENANT)
    assert reading["signed"] is True
    assert [(a["index"], a["choice"]) for a in reading["answers"]] == [(0, "present"), (1, "absent")]
    with sessions() as db:
        shown = rounds.describe(db, TENANT, reading)
        assert shown["answers"][0]["claim_ref"] == "CLM-7" and shown["answers"][0]["en"]
        assert db.get(ClinicianLink, link_id).status == "open"  # read, not counted
        with pytest.raises(rounds.RoundError):  # an unsigned sheet is not confirmed
            rounds.confirm(db, TENANT, link_id, "phys", [], "", signed=False)
        with pytest.raises(rounds.RoundError):  # "present" needs the doctor's words, typed from the sheet
            rounds.confirm(db, TENANT, link_id, "phys", [{"key": "exam", "choice": "present"}], "", signed=True)
        done = rounds.confirm(db, TENANT, link_id, "phys", [
            {"key": "exam", "choice": "present", "words": "tenderness at L4-L5, SLR positive at 40 degrees"},
            {"key": "red_flags", "choice": "absent"}], "", signed=True)
        row = db.get(ClinicianLink, link_id)
        assert done["addendum"] and row.status == "answered" and row.answer["source"] == "round_sheet"
        assert "tenderness at L4-L5" in row.answer["addendum"]["en"]


def test_an_unclear_or_unsigned_sheet_or_another_hospitals_is_not_read_as_an_answer(sessions):
    with sessions() as db:
        doc = Clinician(tenant_id=TENANT, name="Dr. Sara Ali", created_by="phys")
        db.add(doc)
        db.flush()
        link = _link(db, doc.id)
        db.commit()
        data = rounds.sheet(db, TENANT, doc.id, SECRET)
    blank = rounds.read_photo(_drawn(data, {}, signed=False, angle=-3.0), SECRET, TENANT)
    assert blank["signed"] is False and all(a["choice"] is None for a in blank["answers"])
    with pytest.raises(rounds.RoundError) as err:  # the same sheet read as another organization: no code is its own
        rounds.read_photo(_drawn(data, {(link.id, 0): "present"}), SECRET, "another-hospital")
    assert err.value.code == "no_codes"
    with pytest.raises(rounds.RoundError):
        rounds.read_photo(b"not an image", SECRET, TENANT)
