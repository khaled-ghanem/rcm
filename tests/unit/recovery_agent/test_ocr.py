"""Scanned papers (rcm.recovery_agent.ocr, backlog #8): a clear scan is read and says so, an unclear one is refused with
a request for a clearer copy, a server without the engine says that plainly, and printed PDFs give their letters back.

The engine's answers are faked here (no tesseract on most machines); `test_the_real_engine_reads_a_synthetic_scan`
runs the real one when it is installed (CI installs it)."""

from __future__ import annotations

from pathlib import Path

import pytest

from rcm.recovery_agent import extract, ocr
from rcm.recovery_agent.evaluation import bench

SCAN = Path(__file__).resolve().parents[2] / "data" / "ocr" / "clinic_note_scan.png"


@pytest.fixture
def engine(monkeypatch):
    """A fake engine: `words` is [(text, confidence, line)] the next image reads as."""
    pytest.importorskip("PIL")
    pytesseract = pytest.importorskip("pytesseract")
    state: dict[str, list[tuple[str, float, int]]] = {"words": []}

    def image_to_data(_image, lang, output_type):
        assert lang == ocr.LANGS
        words = state["words"]
        return {"text": [w for w, _c, _l in words], "conf": [c for _w, c, _l in words],
                "block_num": [1] * len(words), "par_num": [1] * len(words), "line_num": [n for _w, _c, n in words]}

    monkeypatch.setattr(ocr, "available", lambda: None)
    monkeypatch.setattr(pytesseract, "image_to_data", image_to_data)
    return state


def _png() -> bytes:
    return bench.paper_file(next(p for c in bench.CASES for p in c.papers if p.kind == bench.PHOTO))[0]


def test_a_clear_scan_is_read_line_by_line_and_marked_as_a_scan(engine):
    line = "Complaint: low back pain radiating to the left leg for eight weeks with new weakness of the foot."
    engine["words"] = [(w, 93.0, 1) for w in line.split()[:9]] + [(w, 91.0, 2) for w in line.split()[9:]]
    engine["words"] += [("", -1, 2), ("الشكوى:", 88.0, 3), ("ألم", 90.0, 3)]
    paper = extract.read(_png(), "photo.png")
    # the long first line does not end a sentence: it is joined to the next, as for a printed PDF
    assert paper.sections == [("p1", f"{line}\nالشكوى: ألم")]
    assert paper.scan is not None and paper.scan["engine"] == "tesseract" and paper.scan["languages"] == "ara+eng"
    assert 88 < paper.scan["confidence"] < 93 and paper.scan["pages_read"] == paper.scan["pages_total"] == 1


def test_an_unclear_scan_is_refused_with_a_request_for_a_clearer_copy(engine):
    engine["words"] = [("Complalnt:", 41.0, 1), ("lcw", 30.0, 1), ("back", 55.0, 1), ("paln", 38.0, 1),
                       ("radiatlng", 44.0, 1), ("to", 60.0, 1), ("leg", 52.0, 1)]
    with pytest.raises(extract.Unreadable) as err:
        extract.read(_png(), "photo.jpg")
    assert "not clear enough" in str(err.value) and "غير واضح" in err.value.ar and "نسخة أوضح" in err.value.ar
    engine["words"] = [("ok", 99.0, 1)]  # clear but almost nothing on the page
    with pytest.raises(extract.Unreadable):
        extract.read(_png(), "photo.png")


def test_a_server_without_ocr_says_so_instead_of_calling_the_scan_blank():
    ocr.configure("off")
    try:
        assert ocr.available() == "off"
        for content, name in ((_png(), "photo.png"), (bench.paper_file(next(
                p for c in bench.CASES for p in c.papers if p.kind == bench.SCAN))[0], "scan.pdf")):
            with pytest.raises(extract.Unreadable) as err:
                extract.read(content, name)
            assert "not available on this server" in str(err.value) and "غير متاحة على هذا الخادم" in err.value.ar
    finally:
        ocr.configure("auto")


def test_bytes_that_are_not_an_image_are_refused_as_such(engine):
    with pytest.raises(extract.Unreadable) as err:
        extract.read(b"\xff\xd8\xff\xe0 not really a jpeg", "photo.jpg")
    assert err.value.ar == "تعذّر فتح ملف الصورة."


def test_printed_pdf_text_gets_its_letters_and_arabic_stops_back():
    # what pypdf gives for a Chrome-printed Arabic line: presentation forms, and the stop at the line's start
    assert extract._rtl_ends(".الشكوى: ألم منذ أسبوعين\nPlan: MRI.") == "الشكوى: ألم منذ أسبوعين.\nPlan: MRI."
    assert extract._rtl_ends(".5 mg") == ".5 mg"  # a Latin line is left as it is
    import unicodedata

    assert unicodedata.normalize("NFKC", "dorsiﬂexion ﺍﻟﺸﻜﻮﻯ") == "dorsiflexion الشكوى"
    assert extract.content_type("note.JPG") == "image/jpeg" and extract.content_type("a.tiff") == "image/tiff"


@pytest.mark.skipif(ocr.available() is not None, reason="tesseract with ara + eng is not installed here")
def test_the_real_engine_reads_a_synthetic_scan():
    paper = extract.read(SCAN.read_bytes(), SCAN.name)
    text = paper.sections[0][1]
    assert "straight leg raise" in text and "MRI LUMBAR SPINE requested because of the new weakness" in text
    assert "ألم أسفل الظهر" in text
    assert paper.scan is not None and paper.scan["confidence"] >= ocr.MIN_CONFIDENCE
