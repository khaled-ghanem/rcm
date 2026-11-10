import io

import pandas as pd
import pytest

from rcm.batch.report import report_paths
from rcm.data.claims_parser import read_raw
from rcm.products.prior_auth.batches import filter_lines, sort_lines


@pytest.fixture()
def done(client, token, synthetic_csv, tmp_path):
    client.app.state.settings.data_dir = tmp_path
    raw = read_raw(str(synthetic_csv), nrows=600)
    raw.loc[raw.index[:60], "CategoryName"] = "SOME BRAND NEW PAYER"  # not assessed
    raw.loc[raw.index[60:100], "RequestQuantity"] = "0"  # a rule flags these whatever the model says
    buf = io.BytesIO()
    raw.to_excel(buf, index=False)
    content = buf.getvalue()
    bid = client.post("/v1/batches", files={"file": ("a.xlsx", content, "application/octet-stream")}, headers=token()).json()["batch_id"]
    return bid


@pytest.mark.slow
def test_summary_is_consistent_and_has_no_patient_fields(client, token, done, tmp_path):
    s = client.get(f"/v1/batches/{done}/summary", headers=token("viewer")).json()
    t = s["totals"]
    assert t["lines"] == 600 and t["flagged"] == t["red"] + t["yellow"]
    assert t["red"] + t["yellow"] + t["green"] <= t["lines"] and t["not_assessed"] >= 60
    assert any(r["id"] == "BE-INVALID-QUANTITY" for r in s["rules"])
    assert 0 < s["amounts"]["flagged"] <= s["amounts"]["requested"] and s["amounts"]["expected_cut"] >= 0
    assert len(s["by_payer"]) <= 10 and s["by_payer"] == sorted(s["by_payer"], key=lambda g: -g["flagged_amount"])
    assert all(0 <= g["flagged_share"] <= 1 for g in s["by_payer"])
    assert t["not_assessed"] > 0 and any(u["name"] == "SOME BRAND NEW PAYER" for u in s["unmapped"])
    # not assessed = an unseen payer/service (to be mapped) or a hospital internal account (never mapped, never scored)
    assert s["quality"]["unmapped_names"] == len(s["unmapped"])
    assert s["quality"]["unmapped_lines"] + t["internal_account"] >= t["not_assessed"] > 0
    internal = {"CHARITY", "DIRECT ACCOUNT", "EXPENSE ACCOUNT", "RED CRESCENT / EMERGENCY", "PRINCE CATEGORY"}
    assert not internal & {u["name"] for u in s["unmapped"]}
    assert s["period"]["from"] <= s["period"]["to"]
    summary_path, lines_path = report_paths(tmp_path / "batches", done)
    stored = pd.read_parquet(lines_path)
    forbidden = {"age", "icd", "complaint", "patient_id", "member_key", "icd_text", "complaint_text"}
    assert not forbidden & {c.lower() for c in stored.columns}
    assert "member_key" not in summary_path.read_text() and "p:" not in "".join(stored["request_id"].astype(str).head(50))


@pytest.mark.slow
def test_lines_views_filters_sort_and_paging(client, token, done):
    h = token("viewer")
    page = client.get(f"/v1/batches/{done}/lines", params={"view": "needs_action", "page_size": 25}, headers=h).json()
    assert page["total"] > 0 and len(page["lines"]) == min(25, page["total"])
    assert all(line["light"] in ("red", "yellow") for line in page["lines"])
    amounts = [line["amount"] for line in page["lines"]]
    assert amounts == sorted(amounts, reverse=True)
    first = page["lines"][0]
    assert not any(k.endswith(("_en", "_ar")) for k in first)
    assert isinstance(first["rules"], list) and isinstance(first["notes"], list)
    assert first["explanation"] is None or "headline" in first["explanation"]
    na = client.get(f"/v1/batches/{done}/lines", params={"view": "not_assessed", "page_size": 200}, headers=h).json()
    assert na["total"] > 0 and all(line["assessment"] == "not_assessed" and line["p_cut"] is None for line in na["lines"])
    allv = client.get(f"/v1/batches/{done}/lines", params={"view": "all", "page_size": 200}, headers=h).json()
    assert allv["total"] == 600 > page["total"]
    p2 = client.get(f"/v1/batches/{done}/lines", params={"view": "all", "page_size": 200, "page": 2}, headers=h).json()
    assert {x["row"] for x in allv["lines"]}.isdisjoint({x["row"] for x in p2["lines"]})
    one = client.get(f"/v1/batches/{done}/lines", params={"view": "all", "payer": first["payer"], "page_size": 200}, headers=h).json()
    assert one["total"] > 0 and {x["payer"] for x in one["lines"]} == {first["payer"]}
    none = client.get(f"/v1/batches/{done}/lines", params={"view": "all", "q": "zzzz-no-such-text"}, headers=h).json()
    assert none["total"] == 0 and none["lines"] == []
    beyond = client.get(f"/v1/batches/{done}/lines", params={"view": "all", "page": 10_000}, headers=h).json()
    assert beyond["lines"] == [] and beyond["total"] == allv["total"]


@pytest.mark.slow
def test_errors_and_isolation(client, token, done):
    assert client.get(f"/v1/batches/{done}/summary", headers=token("viewer", tenant="other")).status_code == 404
    assert client.get(f"/v1/batches/{done}/lines", headers=token("viewer", tenant="other")).status_code == 404
    assert client.get("/v1/batches/nope/summary", headers=token("viewer")).status_code == 404
    assert client.get(f"/v1/batches/{done}/lines", params={"page_size": 500}, headers=token("viewer")).status_code == 422
    assert client.get(f"/v1/batches/{done}/lines", params={"sort": "bogus"}, headers=token("viewer")).status_code == 422
    assert client.get(f"/v1/batches/{done}/summary").status_code in (401, 403)


@pytest.mark.slow
def test_history_is_tenant_scoped_newest_first_and_capped(client, token, done):
    mine = client.get("/v1/batches", headers=token("viewer")).json()["batches"]
    assert mine[0]["batch_id"] == done and len(mine) <= 20
    assert client.get("/v1/batches", headers=token("viewer", tenant="other")).json()["batches"] == []


@pytest.mark.slow
def test_not_ready_when_report_files_are_missing(client, token, done, tmp_path):
    for path in report_paths(tmp_path / "batches", done):
        path.unlink()
    r = client.get(f"/v1/batches/{done}/summary", headers=token("viewer"))
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_ready"


def lines_frame():
    return pd.DataFrame({
        "row": [2, 3, 4, 5], "request_id": ["a1", "a2", "b1", "b2"], "payer": ["P", "P", "Q", "Q"], "department": ["D", None, "D", "D"],
        "service_name": ["Xray", "Blood", "xray", "Scan"], "service_code": ["1", "2", "3", None],
        "amount": [10.0, 50.0, 50.0, 5.0], "p_cut": [0.5, None, 0.9, 0.1],
        "light": ["yellow", "grey", "red", "green"], "assessment": ["scored", "not_assessed", "scored", "scored"],
        "reason_family": ["MN", None, "AD", None], "reason_code": ["MN-1-1", None, None, None],
    })


def test_filter_and_sort_edge_cases():
    f = lines_frame()
    assert filter_lines(f, "needs_action")["row"].tolist() == [2, 4]
    assert filter_lines(f, "all", q="XRAY")["row"].tolist() == [2, 4]  # case-insensitive, and the code column can be empty
    assert filter_lines(f, "all", q=".*")["row"].tolist() == []  # a search is text, never a regex
    assert filter_lines(f, "all", family="MN", code="MN-1-1")["row"].tolist() == [2]
    assert sort_lines(f, "p_cut", "desc")["row"].tolist() == [4, 2, 5, 3]  # missing probability always last
    assert sort_lines(f, "p_cut", "asc")["row"].tolist() == [5, 2, 4, 3]
    assert sort_lines(f, "amount", "desc")["row"].tolist() == [3, 4, 2, 5]  # ties keep file order
    assert sort_lines(f, "department", "asc")["row"].tolist() == [2, 4, 5, 3]


@pytest.mark.slow
def test_texts_follow_the_requested_language_without_reupload(client, token, done):
    h = token("viewer")
    params = {"view": "needs_action", "page_size": 200}
    english = client.get(f"/v1/batches/{done}/lines", params=params, headers=h).json()["lines"]
    arabic = client.get(f"/v1/batches/{done}/lines", params={**params, "lang": "ar"}, headers=h).json()["lines"]
    assert [x["row"] for x in english] == [x["row"] for x in arabic]
    flagged = [(e, a) for e, a in zip(english, arabic, strict=True) if e["explanation"]]
    assert flagged and all(a["explanation"]["headline"] != e["explanation"]["headline"] for e, a in flagged)
    assert any("\u0600" <= ch <= "\u06ff" for ch in arabic[0]["explanation"]["headline"]) if arabic[0]["explanation"] else True
    with_rule = [(e, a) for e, a in zip(english, arabic, strict=True) if e["rules"]]
    assert with_rule and all(a["rules"][0]["message"] != e["rules"][0]["message"] for e, a in with_rule)
    assert client.get(f"/v1/batches/{done}/lines", params={"lang": "fr"}, headers=h).status_code == 422


def _scored(n, fired_share, **extra):
    k = int(n * fired_share)
    frame = pd.DataFrame({"rules_fired": [["R1"]] * k + [[]] * (n - k)})
    for name, values in extra.items():
        frame[name] = values
    return frame


def test_suspect_checks_flag_only_what_fires_on_most_lines():
    from rcm.batch.report import suspect_checks

    rules = {"R1": object(), "R2": object()}
    assert suspect_checks(_scored(100, 0.51), rules)[0] == {"kind": "rule", "id": "R1", "lines": 51, "share": 0.51}
    assert suspect_checks(_scored(100, 0.5), rules) == []  # exactly half is not "most"
    assert suspect_checks(_scored(100, 0.0), rules) == []
    assert suspect_checks(_scored(10, 1.0), rules) == []  # too small a file to say


def test_suspect_checks_cover_reference_checks_but_not_internal_payers():
    from rcm.batch.report import suspect_checks

    n = 100
    novel = [True] * 80 + [False] * 20
    plain = suspect_checks(_scored(n, 0, novel_payer=novel), {})
    assert plain == [{"kind": "check", "id": "novel_payer", "lines": 80, "share": 0.8}]
    internal = [True] * 80 + [False] * 20  # the unseen payer lines are the internal ones: unseen by design
    assert suspect_checks(_scored(n, 0, novel_payer=novel, internal_account=internal), {}) == []


def test_suspect_checks_are_sorted_most_widespread_first():
    from rcm.batch.report import suspect_checks

    found = suspect_checks(_scored(100, 0.6, novel_service=[True] * 90 + [False] * 10), {"R1": object()})
    assert [f["id"] for f in found] == ["novel_service", "R1"]


@pytest.mark.slow
def test_summary_carries_the_suspect_list(client, token, done):
    s = client.get(f"/v1/batches/{done}/summary", headers=token("viewer")).json()
    assert isinstance(s["quality"]["suspect_checks"], list)
    assert "internal_account" in s["totals"]


@pytest.mark.slow
def test_a_synthetic_tenant_sees_the_models_real_hold_out_not_a_back_test_on_random_answers(client, token, done):
    from rcm.db.world_models import ORIGIN_SYNTHETIC, PayerSetting

    with client.app.state.sessions() as db:  # the tenant holds a synthetic world (as the demo's does)
        db.add(PayerSetting(tenant_id="demo", payer="BUPA", settings={}, origin=ORIGIN_SYNTHETIC, updated_by="world"))
        db.commit()
    s = client.get(f"/v1/batches/{done}/summary", headers=token("viewer")).json()
    assert s["actual"] is None and "measured" in s
    if s["measured"] is not None:  # the test models record their hold-out like the production ones
        assert set(s["measured"]) == {"lines", "precision", "recall", "alert_share"}


@pytest.mark.slow
def test_lines_and_live_scores_carry_what_each_payer_did_here_before(client, token, done, synthetic_csv, tmp_path):
    """Payer memory: nothing before the organization's answers are uploaded; then, beside each line whose payer answered
    enough lines of the service, the count, the rate and the codes (rcm.outcomes.memory)."""
    from tests.api.test_outcome_routes import upload_adjudicated

    h = token("viewer")
    before = client.get(f"/v1/batches/{done}/lines", params={"view": "all", "page_size": 200}, headers=h).json()["lines"]
    assert all(line["payer_memory"] is None for line in before)
    assert upload_adjudicated(client, token, synthetic_csv, tmp_path, n=3000).status_code == 202
    after = client.get(f"/v1/batches/{done}/lines", params={"view": "all", "page_size": 200}, headers=h).json()["lines"]
    known = [line for line in after if line["payer_memory"]]
    assert known, "some payer answered at least 20 lines of a service in the answers file"
    memory = known[0]["payer_memory"]
    assert memory["lines"] >= 20 and 0 <= memory["rate_low"] <= memory["rate"] <= memory["rate_high"] <= 1
    assert all(set(c) == {"code", "share"} for c in memory["codes"])
    line = known[0]
    asked = {"tenant_id": "demo", "lines": [{"line_id": "L0", "request_id": "R1", "request_datetime": "2025-05-03T10:00:00",
                                              "payer": line["payer"], "service_category": line["service_category"] or "INVESTIGATIONS",
                                              "service_code": line["service_code"], "quantity": 1, "amount": 100.0}]}
    scored = client.post("/v1/score", json=asked, headers=token()).json()["lines"][0]
    assert scored["payer_memory"]["lines"] == memory["lines"] and scored["payer_memory"]["rate"] == memory["rate"]
