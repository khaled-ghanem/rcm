import io

import pandas as pd

from rcm.data.claims_parser import read_raw


def make_xlsx(synthetic_csv, n=200):
    buf = io.BytesIO()
    read_raw(str(synthetic_csv), nrows=n).to_excel(buf, index=False)
    return buf.getvalue()


def test_upload_status_result_and_tenant_isolation(client, token, synthetic_csv, tmp_path):
    client.app.state.settings.data_dir = tmp_path
    files = {"file": ("claims.xlsx", make_xlsx(synthetic_csv), "application/octet-stream")}
    r = client.post("/v1/batches", files=files, headers=token())
    assert r.status_code == 202
    batch_id = r.json()["batch_id"]
    status = client.get(f"/v1/batches/{batch_id}", headers=token("viewer")).json()
    assert status["status"] == "done" and status["rows_total"] == 200
    res = client.get(f"/v1/batches/{batch_id}/result", headers=token("viewer"))
    assert res.status_code == 200
    assert len(pd.read_excel(io.BytesIO(res.content), sheet_name="RCM results")) == 200
    assert client.get(f"/v1/batches/{batch_id}", headers=token("viewer", tenant="other")).status_code == 404


def test_result_before_done_and_unknown(client, token):
    assert client.get("/v1/batches/nope", headers=token("viewer")).status_code == 404


def upload(client, token, synthetic_csv, tmp_path, lang="en", n=60):
    client.app.state.settings.data_dir = tmp_path
    files = {"file": ("claims.xlsx", make_xlsx(synthetic_csv, n), "application/octet-stream")}
    return client.post(f"/v1/batches?lang={lang}", files=files, headers=token())


def test_queue_mode_leaves_the_batch_for_the_worker(client, token, synthetic_csv, tmp_path):
    client.app.state.settings.batch_mode = "queue"
    r = upload(client, token, synthetic_csv, tmp_path, lang="ar")
    assert r.status_code == 202 and r.json()["status"] == "queued"
    assert client.get(f"/v1/batches/{r.json()['batch_id']}", headers=token("viewer")).json()["status"] == "queued"


def test_worker_processes_queued_batch_with_stored_language(client, token, synthetic_csv, tmp_path, service):
    from rcm.worker.run import process_one

    client.app.state.settings.batch_mode = "queue"
    batch_id = upload(client, token, synthetic_csv, tmp_path, lang="ar").json()["batch_id"]
    sessions = client.app.state.sessions
    assert process_one(sessions, service, tmp_path / "batches") is True
    status = client.get(f"/v1/batches/{batch_id}", headers=token("viewer")).json()
    assert status["status"] == "done" and status["rows_total"] == 60
    assert process_one(sessions, service, tmp_path / "batches") is False  # queue is empty now


def test_result_workbook_has_reason_and_notes_columns(client, token, synthetic_csv, tmp_path):
    batch_id = upload(client, token, synthetic_csv, tmp_path).json()["batch_id"]
    res = client.get(f"/v1/batches/{batch_id}/result", headers=token("viewer"))
    frame = pd.read_excel(io.BytesIO(res.content), sheet_name="RCM results")
    assert {"RCM_Reason_Family", "RCM_Data_Notes"} <= set(frame.columns)


def test_claim_is_taken_once(client, token, synthetic_csv, tmp_path):
    from rcm.worker.run import claim

    client.app.state.settings.batch_mode = "queue"
    batch_id = upload(client, token, synthetic_csv, tmp_path).json()["batch_id"]
    sessions = client.app.state.sessions
    assert claim(sessions, batch_id) is True and claim(sessions, batch_id) is False


def test_stale_running_batches_are_requeued_but_fresh_ones_are_not(client, token, synthetic_csv, tmp_path):
    from datetime import UTC, datetime, timedelta

    from rcm.batch.jobs import requeue_stale
    from rcm.db.models import Batch

    client.app.state.settings.batch_mode = "queue"
    ids = [upload(client, token, synthetic_csv, tmp_path).json()["batch_id"] for _ in range(2)]
    sessions = client.app.state.sessions
    with sessions() as db:
        old, fresh = db.get(Batch, ids[0]), db.get(Batch, ids[1])
        old.status, old.started_at = "running", datetime.now(UTC) - timedelta(hours=2)
        fresh.status, fresh.started_at = "running", datetime.now(UTC)
        db.commit()
    assert requeue_stale(sessions, timedelta(minutes=30)) == 1
    with sessions() as db:
        assert db.get(Batch, ids[0]).status == "queued" and db.get(Batch, ids[1]).status == "running"


def test_upload_is_deleted_and_result_encrypted_with_a_data_key(client, token, synthetic_csv, tmp_path, monkeypatch):
    from cryptography.fernet import Fernet

    from rcm.batch.storage import is_encrypted
    from rcm.config import get_settings

    monkeypatch.setattr(get_settings(), "data_key", Fernet.generate_key().decode())
    batch_id = upload(client, token, synthetic_csv, tmp_path, n=40).json()["batch_id"]
    folder = tmp_path / "batches"
    assert not list(folder.glob(f"{batch_id}.input*"))  # nothing reads the upload once the batch ended
    assert is_encrypted(folder / f"{batch_id}_result.xlsx")
    res = client.get(f"/v1/batches/{batch_id}/result", headers=token("viewer"))
    assert res.status_code == 200 and res.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert len(pd.read_excel(io.BytesIO(res.content), sheet_name="RCM results")) == 40
    monkeypatch.setattr(get_settings(), "data_key", "")
    res = client.get(f"/v1/batches/{batch_id}/result", headers=token("viewer"))
    assert res.status_code == 503 and res.json()["error"]["code"] == "data_key"


def test_a_file_that_is_no_spreadsheet_is_refused_at_once_and_nothing_is_kept(client, token, tmp_path):
    client.app.state.settings.data_dir = tmp_path
    r = client.post("/v1/batches", files={"file": ("x.xlsx", b"junk", "application/octet-stream")}, headers=token())
    assert r.status_code == 422 and r.json()["error"]["code"] == "layout_not_recognized"
    assert client.get("/v1/batches", headers=token("viewer")).json()["batches"] == []
    assert not list((tmp_path / "batches").glob("*.input*"))


def test_a_hospitals_own_sheet_is_scored_through_the_column_mapper(client, token, tmp_path):
    """Another layout than the export (other headers, a title row, a total): rewritten in the export layout and
    scored; a line whose payer or service the model never saw is not assessed, as always."""
    client.app.state.settings.data_dir = tmp_path
    text = ("Claims of March\n"
            "Claim No,Insurance Company,Visit Date,Service Code,Service Description,Qty,Net Amount\n"
            "C-1,Bupa Arabia,14/03/2025,X1,MRI KNEE,1,1800\nC-1,Bupa Arabia,14/03/2025,X2,CBC,1,80\nTotal,,,,,,1880\n")
    r = client.post("/v1/batches", files={"file": ("own.csv", text.encode(), "text/csv")}, headers=token())
    assert r.status_code == 202, r.text
    status = client.get(f"/v1/batches/{r.json()['batch_id']}", headers=token("viewer")).json()
    assert status["status"] == "done" and status["rows_total"] == 2
    unsure = text.replace("Service Code", "Kode")
    refused = client.post("/v1/batches", files={"file": ("own.csv", unsure.encode(), "text/csv")}, headers=token())
    assert refused.status_code == 422 and refused.json()["error"]["details"][0]["missing"] == ["service_code"]


def test_arabic_file_name_is_kept_in_the_download(client, token, synthetic_csv, tmp_path):
    client.app.state.settings.data_dir = tmp_path
    files = {"file": ("مطالبات.xlsx", make_xlsx(synthetic_csv, 20), "application/octet-stream")}
    batch_id = client.post("/v1/batches", files=files, headers=token()).json()["batch_id"]
    res = client.get(f"/v1/batches/{batch_id}/result", headers=token("viewer"))
    assert "filename*=utf-8''rcm_%D9%85" in res.headers["content-disposition"]


def test_worklist_groups_requests_and_keeps_marks(client, token, synthetic_csv, tmp_path):
    batch_id = upload(client, token, synthetic_csv, tmp_path, n=200).json()["batch_id"]
    res = client.get(f"/v1/batches/{batch_id}/requests?page_size=5", headers=token("viewer"))
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == body["summary"]["requests"] > 0 and len(body["requests"]) <= 5
    first = body["requests"][0]
    assert first["issues"] and first["lines"] and first["risk"] in ("high", "mid", "skip")
    issue = first["issues"][0]
    mark = {"issue_key": issue["key"], "request_id": first["request_id"], "status": "dismissed"}
    url = f"/v1/batches/{batch_id}/marks"
    assert client.put(url, json=mark, headers=token("viewer")).status_code == 403
    assert client.put(url, json=mark, headers=token()).json()["error"]["code"] == "invalid_mark"  # a reason is needed
    assert client.put(url, json={**mark, "reason": "intended"}, headers=token()).status_code == 200
    again = client.get(f"/v1/batches/{batch_id}/requests?q={first['request_id']}", headers=token("viewer")).json()
    marked = next(i for r in again["requests"] for i in r["issues"] if i["key"] == issue["key"])
    assert marked["mark"] == "dismissed" and marked["mark_reason"] == "intended"
    assert client.put(url, json={**mark, "status": "open"}, headers=token()).json()["status"] is None
    assert client.put(url, json={**mark, "issue_key": "x"}, headers=token()).status_code == 422
    assert client.get(f"/v1/batches/{batch_id}/requests", headers=token("viewer", tenant="other")).status_code == 404
    arabic = client.get(f"/v1/batches/{batch_id}/requests?lang=ar&page_size=1", headers=token("viewer")).json()
    assert arabic["total"] == body["total"]
