from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from rcm.db.models import AuditLog
from rcm.db.session import create_schema, make_engine, make_session_factory
from rcm.db.world_models import Claim, ClaimDocument, Contract, ContractPrice, PayerSetting, RegulationSection
from rcm.platform.sandbox import is_sandbox
from rcm.world import kb


@pytest.fixture()
def sessions(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'kb.db'}")
    create_schema(engine)
    return make_session_factory(engine)


def _count(db, model, **where):
    query = select(func.count()).select_from(model)
    for key, value in where.items():
        query = query.where(getattr(model, key) == value)
    return db.scalar(query)


def test_write_world_writes_the_visible_world_and_replaces_it(sessions, world):
    first = kb.write_world(sessions, world, "sandbox")
    again = kb.write_world(sessions, world, "sandbox")
    assert first == again and first["claims"] == len(world.claims)
    with sessions() as db:
        assert _count(db, Claim, tenant_id="sandbox") == len(world.claims)
        assert _count(db, Contract, tenant_id="sandbox") == len(world.contracts_on_file) < len(world.contracts)
        assert _count(db, PayerSetting, tenant_id="sandbox") == len(world.settings_on_file)
        sections = db.scalars(select(ClaimDocument.sections)).first()
        assert sections and all(set(s) == {"ref", "heading", "text"} for s in sections)  # no answer-key facts
        assert is_sandbox(db, "sandbox") and kb.summary(db, "sandbox")["sandbox"] is True


def test_synthetic_and_uploaded_never_mix(sessions, world):
    kb.write_world(sessions, world, "sandbox")
    with sessions() as db:
        with pytest.raises(kb.SandboxConflict):
            kb.set_payer_settings(db, "sandbox", "admin", "BUPA", {"filing_window_days": 30})
        kb.set_payer_settings(db, "hospital", "admin", "Bupa Arabia - NCCI", {"filing_window_days": 45})
    with pytest.raises(kb.SandboxConflict):
        kb.write_world(sessions, world, "hospital")


def test_contract_price_follows_the_amendment(sessions, world):
    kb.write_world(sessions, world, "sandbox")
    contract = world.contracts[world.contracts_on_file[0]]
    code = contract.terms["amendment"]["services"][0]
    with sessions() as db:
        before = kb.contract_price(db, "sandbox", contract.payer, code, contract.amendment_date - timedelta(days=1))
        after = kb.contract_price(db, "sandbox", contract.payer, code, contract.amendment_date)
        assert before["price"] < after["price"] and after["reference"] == contract.reference
        missing = next(p for p in world.payers if p not in world.contracts_on_file)
        assert kb.contract_for(db, "sandbox", missing, contract.amendment_date) is None  # not on file: never guessed


def _contract_payload(**extra):
    return {"payer": "TAWUNIYA", "reference": "TAW-2025", "title": "Tawuniya agreement 2025",
            "effective_from": date(2025, 1, 1), "effective_to": None,
            "terms": {"filing_window_days": 60, "exclusions": ["X1"]},
            "clauses": [{"ref": "5.1", "title": "Submission", "text_en": "Claims are submitted within 60 days."}],
            "prices": [{"service_code": "A1", "price": 100}], **extra}


def test_contract_upload_validation_and_lifecycle(sessions):
    with sessions() as db:
        created = kb.create_contract(db, "hospital", "admin", _contract_payload())
        assert created["origin"] == "uploaded" and created["price_rows"] == 1
        assert created["clauses"][0]["topic"] == "submission"  # guessed from the text
        for bad, message in ((_contract_payload(reference="SYN-X"), "reserved"),
                             (_contract_payload(reference="TAW-2025"), "already exists"),
                             (_contract_payload(reference="a b"), "reference"),
                             (_contract_payload(reference="T2", terms={"windows": 3}), "unknown contract term"),
                             (_contract_payload(reference="T3", terms={"filing_window_days": -1}), "out of range"),
                             (_contract_payload(reference="T4", effective_to=date(2024, 1, 1)), "effective_to")):
            with pytest.raises(kb.KbError, match=message):
                kb.create_contract(db, "hospital", "admin", bad)
        rows = kb.read_price_table(b"service_code;price;effective_from\nA1;110;2025-07-01\nB2;55.5;\n", "prices.csv")
        out = kb.replace_prices(db, "hospital", "admin", "TAW-2025", rows, mode="append")
        assert out["total_rows"] == 3
        with pytest.raises(kb.KbError, match="already on file"):
            kb.replace_prices(db, "hospital", "admin", "TAW-2025", rows, mode="append")
        assert kb.contract_price(db, "hospital", "tawuniya", "A1", date(2025, 8, 1))["price"] == 110
        with pytest.raises(kb.KbError, match="ISO date"):
            kb.replace_prices(db, "hospital", "admin", "TAW-2025", [{"service_code": "A1", "price": 1, "effective_from": "01/07/2025"}])
        with pytest.raises(kb.KbError, match="appears twice"):
            kb.replace_prices(db, "hospital", "admin", "TAW-2025", [{"service_code": "A1", "price": 1}] * 2)
        with pytest.raises(kb.KbError, match="already on file"):
            kb.add_clauses(db, "hospital", "admin", "TAW-2025", [{"ref": "5.1", "text_en": "x"}])
        detail = kb.add_clauses(db, "hospital", "admin", "TAW-2025", [{"ref": "6.1", "text_ar": "تُستثنى الخدمات التجميلية"}])
        assert [c["ref"] for c in detail["clauses"]] == ["5.1", "6.1"] and detail["clauses"][1]["topic"] == "coverage"
        assert _count(db, AuditLog, tenant_id="hospital") == 3  # created, prices appended, clause added (refusals log nothing)
        kb.delete_contract(db, "hospital", "admin", "TAW-2025")
        assert _count(db, ContractPrice) == 0
        with pytest.raises(kb.NotFound):
            kb.get_contract(db, "hospital", "TAW-2025")


def test_read_price_table_needs_the_columns():
    with pytest.raises(kb.KbError, match="missing column"):
        kb.read_price_table(b"code,amount\nA,1\n", "p.csv")
    with pytest.raises(kb.KbError, match="supported"):
        kb.read_price_table(b"x", "p.pdf")


def test_payer_settings_are_checked_and_normalized(sessions):
    with sessions() as db:
        out = kb.set_payer_settings(db, "hospital", "admin", "AL-RAJHI COMPANY FOR COOPERATIVE INSURANCE",
                                    {"pa_threshold_sar": "400", "notes": "from the 2025 contract"})
        assert out["payer"] == "AL RAJHI" and out["settings"] == {"pa_threshold_sar": 400.0, "notes": "from the 2025 contract"}
        with pytest.raises(kb.KbError, match="unknown setting"):
            kb.set_payer_settings(db, "hospital", "admin", "BUPA", {"window": 3})
        assert [s["payer"] for s in kb.payer_settings(db, "hospital")] == ["AL RAJHI"]


def test_split_clauses_finds_numbered_clauses_in_english_and_arabic():
    english = "AGREEMENT\n5.1 Submission. Claims are submitted within 60 days\nof the service date.\n5.2 Resubmission\nWithin 30 days.\n"
    clauses = kb.split_clauses(english)
    assert [c["ref"] for c in clauses] == ["5.1", "5.2"]
    assert clauses[0]["topic"] == "submission" and "of the service date" in clauses[0]["text_en"]
    arabic = kb.split_clauses("البند 4 الحالات الطارئة\nلا تتطلب الحالات الطارئة موافقة مسبقة.\n")
    assert arabic[0]["ref"] == "4" and arabic[0]["topic"] == "emergency" and arabic[0]["text_ar"]


def test_seed_official_is_idempotent_and_tenant_text_cannot_take_a_shared_name(sessions):
    assert kb.seed_official(sessions) > 0 and kb.seed_official(sessions) == 0
    with sessions() as db:
        assert _count(db, RegulationSection, source="NPHIES-REASONS") == 71
        assert any(r["ref"] == "emergency" for r in kb.list_regulations(db, "hospital", q="emergency"))
        with pytest.raises(kb.KbError, match="shared"):
            kb.add_regulations(db, "hospital", "admin", [{"source": "NPHIES-IG", "ref": "x", "text": "y"}])
        kb.add_regulations(db, "hospital", "admin", [{"source": "BUPA-CIRCULAR", "ref": "2025-07", "text": "New price list."}])
        own = kb.list_regulations(db, "hospital", source="bupa-circular")
        assert own[0]["shared"] is False and own[0]["origin"] == "uploaded"
        assert kb.list_regulations(db, "other", source="BUPA-CIRCULAR") == []  # a tenant's text is its own


def test_summary_lists_payers_without_contract(sessions, world):
    kb.write_world(sessions, world, "sandbox")
    with sessions() as db:
        gaps = kb.summary(db, "sandbox")["gaps"]["payers_without_contract"]
    assert gaps == sorted(set(world.payers) - set(world.contracts_on_file))
