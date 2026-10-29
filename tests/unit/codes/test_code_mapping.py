import pytest
from sqlalchemy import select

from rcm.claims import ingest
from rcm.codes import mapping
from rcm.codes.matcher import default_matcher
from rcm.codes.sbs import catalog
from rcm.db.models import AuditLog
from rcm.db.session import create_schema, make_engine, make_session_factory


@pytest.fixture()
def sessions(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'codes.db'}")
    create_schema(engine)
    return make_session_factory(engine)


ITEMS = [{"internal_code": "LAB-1", "internal_name": "SGPT (ALT)", "category": "INVESTIGATIONS", "lines": 900},
         {"internal_code": "XR-1", "internal_name": "X-RAY CHEST PA VIEW", "category": "INVESTIGATIONS", "lines": 50},
         {"internal_code": "ZZ-1", "internal_name": "QWERTY ZXCV", "category": "OTHER", "lines": 3}]


def test_suggest_decide_and_never_overwrite(sessions):
    out = mapping.suggest(sessions, "h1", "u1", ITEMS, default_matcher())
    assert out == {"suggested": 2, "unmatched": 1, "kept": 0, "drugs": 0}
    listed = mapping.list_mappings(sessions, "h1")
    assert [m["internal_code"] for m in listed["mappings"]] == ["LAB-1", "XR-1", "ZZ-1"]  # biggest volume first
    lab = listed["mappings"][0]
    assert lab["standard_codes"] == ["73050-36-00"] and lab["status"] == "suggested" and len(lab["candidates"]) == 5
    with pytest.raises(mapping.MappingError, match="not an active"):
        mapping.decide(sessions, "h1", "coder", "XR-1", "confirmed", ["58500-00-99"], catalog())
    decided = mapping.decide(sessions, "h1", "coder", "XR-1", "confirmed", ["585000020"], catalog())
    assert decided["standard_codes"] == ["58500-00-20"] and decided["method"] == "person"
    mapping.decide(sessions, "h1", "coder", "ZZ-1", "rejected", [], catalog())
    again = mapping.suggest(sessions, "h1", "u1", ITEMS, default_matcher())
    assert again["kept"] == 2  # people's decisions stay
    assert mapping.confirmed(sessions, "h1") == {"XR-1": ["58500-00-20"]}
    assert mapping.list_mappings(sessions, "h1", status="suggested")["total"] == 1
    assert mapping.list_mappings(sessions, "other")["total"] == 0  # tenant-scoped
    with pytest.raises(LookupError):
        mapping.decide(sessions, "h1", "coder", "NOPE", "rejected", [], catalog())
    with sessions() as db:
        assert db.scalar(select(AuditLog).where(AuditLog.action == "code_mapping_confirmed")) is not None


def test_services_from_stored_claims(sessions):
    text = ("claim_ref,payer,service_date,service_code,service_name,quantity,amount\n"
            "C-1,BUPA,2026-02-01,LAB-1,SGPT (ALT),1,20\nC-2,BUPA,2026-02-02,LAB-1,SGPT (ALT),1,20\n"
            "C-2,BUPA,2026-02-02,XR-1,X-RAY CHEST PA VIEW,1,90\n")
    ingest.ingest_claims(sessions, "h1", "u1", ingest.read_table(text.encode(), "c.csv"), "s" * 32)
    services = mapping.services_from_claims(sessions, "h1")
    assert services[0] == {"internal_code": "LAB-1", "internal_name": "SGPT (ALT)", "category": None, "lines": 2}
    assert len(services) == 2
