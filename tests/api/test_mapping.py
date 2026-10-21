import io

import pandas as pd

from rcm.data.claims_parser import read_raw
from rcm.data.name_mapping import normalize_key


def known(service, field, i=0):
    return service.reference.known[field][i]


def score_body(payer, tenant="demo"):
    return {"tenant_id": tenant, "lines": [{
        "line_id": "L1", "request_id": "R1", "request_datetime": "2025-05-03T10:00:00", "payer": payer,
        "service_category": "Investigations", "service_code": "FMLAB-2023", "service_name": "CREATININE ( SERUM )",
        "quantity": 1, "amount": 67.25,
    }]}


def test_options_search_and_roles(client, token, service):
    payer = known(service, "payer")
    r = client.get("/v1/reference/options?field=payer&q=" + payer[:4].lower(), headers=token("viewer"))
    assert r.status_code == 200 and payer in [o["value"] for o in r.json()["options"]]
    assert client.get("/v1/reference/options?field=grade", headers=token("viewer")).status_code == 422
    assert client.get("/v1/reference/options?field=payer").status_code in (401, 403)


def test_service_options_carry_codes_and_limit(client, token, service):
    r = client.get("/v1/reference/options?field=service&limit=3", headers=token("viewer")).json()["options"]
    assert 1 <= len(r) <= 3 and all({"value", "codes", "category"} <= set(o) for o in r)


def test_alias_changes_scoring_and_is_tenant_scoped(client, token, service):
    target = known(service, "payer")
    before = client.post("/v1/score", json=score_body("MY HOSPITAL PAYER NAME"), headers=token()).json()["lines"][0]
    assert before["assessment"] == "not_assessed" and before["p_cut"] is None

    saved = client.put("/v1/mapping", json={"field": "payer", "source": "My Hospital Payer Name", "target": target}, headers=token())
    assert saved.status_code == 200
    after = client.post("/v1/score", json=score_body("MY HOSPITAL PAYER NAME"), headers=token()).json()["lines"][0]
    assert after["assessment"] == "scored" and after["p_cut"] is not None
    assert any(n["code"] == "mapped_payer" for n in after["data_notes"])
    # another tenant does not inherit the alias
    other = client.post("/v1/score", json=score_body("MY HOSPITAL PAYER NAME", "t2"), headers=token(tenant="t2")).json()["lines"][0]
    assert other["assessment"] == "not_assessed"


def test_alias_is_validated(client, token, service):
    target = known(service, "payer")
    bad = [
        {"field": "payer", "source": "X", "target": "NOT A KNOWN PAYER"},
        {"field": "payer", "source": "   ", "target": target},
        {"field": "payer", "source": target.lower(), "target": target},  # already matches: no alias needed
        {"field": "grade", "source": "X", "target": target},
    ]
    for body in bad:
        assert client.put("/v1/mapping", json=body, headers=token()).status_code == 422, body
    assert client.put("/v1/mapping", json={"field": "payer", "source": "Y", "target": target}, headers=token("viewer")).status_code == 403


def test_alias_can_be_replaced_listed_and_deleted_only_by_its_tenant(client, token, service):
    first, second = known(service, "payer", 0), known(service, "payer", 1)
    for target in (first, second):
        client.put("/v1/mapping", json={"field": "payer", "source": "Typed Name", "target": target}, headers=token())
    aliases = client.get("/v1/mapping", headers=token()).json()["aliases"]
    assert len(aliases) == 1 and aliases[0]["target"] == second  # replaced, not duplicated
    alias_id = aliases[0]["id"]
    assert client.delete(f"/v1/mapping/{alias_id}", headers=token(tenant="t2")).status_code == 404
    assert client.delete(f"/v1/mapping/{alias_id}", headers=token()).status_code == 200
    assert client.get("/v1/mapping", headers=token()).json()["aliases"] == []
    assert client.delete(f"/v1/mapping/{alias_id}", headers=token()).status_code == 404


def test_saving_an_alias_clears_the_review_queue_entry(client, token, service):
    from rcm.db.review import record_unseen

    target = known(service, "payer")
    record_unseen(client.app.state.sessions, "demo", {("payer", "Queue Name"): 3})
    assert [n["name"] for n in client.get("/v1/review/names", headers=token()).json()["names"]] == ["Queue Name"]
    client.put("/v1/mapping", json={"field": "payer", "source": "Queue Name", "target": target}, headers=token())
    assert client.get("/v1/review/names", headers=token()).json()["names"] == []


def xlsx_with(synthetic_csv, payer):
    raw = read_raw(str(synthetic_csv), nrows=40)
    raw["CategoryName"] = payer
    buf = io.BytesIO()
    raw.to_excel(buf, index=False)
    return buf.getvalue()


def test_check_lists_unknown_names_and_respects_aliases(client, token, service, synthetic_csv, tmp_path):
    client.app.state.settings.data_dir = tmp_path
    files = {"file": ("claims.xlsx", xlsx_with(synthetic_csv, "SOME BRAND NEW PAYER"), "application/octet-stream")}
    report = client.post("/v1/mapping/check", files=files, headers=token()).json()
    unresolved = [u for u in report["unresolved"] if u["field"] == "payer"]
    assert report["total_lines"] == 40 and unresolved[0]["name"] == "SOME BRAND NEW PAYER" and unresolved[0]["lines"] == 40

    client.put("/v1/mapping", json={"field": "payer", "source": "SOME BRAND NEW PAYER", "target": known(service, "payer")}, headers=token())
    files = {"file": ("claims.xlsx", xlsx_with(synthetic_csv, "SOME BRAND NEW PAYER"), "application/octet-stream")}
    again = client.post("/v1/mapping/check", files=files, headers=token()).json()
    assert [u for u in again["unresolved"] if u["field"] == "payer"] == [] and again["matched_lines"] == 40


def test_check_rejects_bad_files_and_viewers(client, token, tmp_path):
    client.app.state.settings.data_dir = tmp_path
    junk = {"file": ("x.xlsx", b"junk", "application/octet-stream")}
    assert client.post("/v1/mapping/check", files=junk, headers=token()).status_code == 422
    assert client.post("/v1/mapping/check", files=junk, headers=token("viewer")).status_code == 403


def test_batch_uses_saved_aliases_and_writes_an_unmapped_sheet(client, token, service, synthetic_csv, tmp_path):
    client.app.state.settings.data_dir = tmp_path
    content = xlsx_with(synthetic_csv, "SOME BRAND NEW PAYER")
    first = client.post("/v1/batches", files={"file": ("a.xlsx", content, "application/octet-stream")}, headers=token()).json()["batch_id"]
    result = pd.ExcelFile(io.BytesIO(client.get(f"/v1/batches/{first}/result", headers=token("viewer")).content))
    assert "Unmapped names" in result.sheet_names
    sheet, rows = result.parse("Unmapped names"), result.parse("RCM results")
    assert sheet.iloc[0]["Name in the file"] == "SOME BRAND NEW PAYER"
    # no probability for any line of an unknown payer; a line a rule already flagged keeps its light
    assert (rows["RCM_Light"] == "NOT ASSESSED").any() and rows["RCM_P_Cut"].isna().all()

    client.put("/v1/mapping", json={"field": "payer", "source": "SOME BRAND NEW PAYER", "target": known(service, "payer")}, headers=token())
    second = client.post("/v1/batches", files={"file": ("b.xlsx", content, "application/octet-stream")}, headers=token()).json()["batch_id"]
    result = pd.ExcelFile(io.BytesIO(client.get(f"/v1/batches/{second}/result", headers=token("viewer")).content))
    assert "Unmapped names" not in result.sheet_names and normalize_key(known(service, "payer"))
    assert not (result.parse("RCM results")["RCM_Light"] == "NOT ASSESSED").any()
