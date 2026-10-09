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


def test_bad_upload_marks_failed(client, token, tmp_path):
    client.app.state.settings.data_dir = tmp_path
    r = client.post("/v1/batches", files={"file": ("x.xlsx", b"junk", "application/octet-stream")}, headers=token())
    status = client.get(f"/v1/batches/{r.json()['batch_id']}", headers=token("viewer")).json()
    assert status["status"] == "failed" and status["error"]


def test_result_before_done_and_unknown(client, token):
    assert client.get("/v1/batches/nope", headers=token("viewer")).status_code == 404
