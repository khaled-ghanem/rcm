"""Insights reads a payers' answer file exactly as the suite does: the served model's service map and reference names,
and the tenant's saved aliases, load without the prediction model (rcm.outcomes.ingest.clean_answers)."""

import io

import pandas as pd
from fastapi.testclient import TestClient

from rcm.api.app import create_app
from rcm.data.claims_parser import read_raw
from rcm.data.name_mapping import normalize_key
from rcm.db.models import NameAlias

VARIANT = "ZZ Variant Ward"


def answer_file(synthetic_csv) -> tuple[bytes, str]:
    raw = read_raw(str(synthetic_csv), nrows=300)
    target = str(raw["DoctorDepartmentName"].dropna().iloc[0]).strip().upper()
    raw.loc[raw.index[:40], "DoctorDepartmentName"] = VARIANT  # a spelling only the saved alias explains
    buffer = io.BytesIO()
    raw.to_excel(buffer, index=False)
    return buffer.getvalue(), target


def outcomes(app, token, content: bytes, target: str) -> pd.DataFrame:
    with app.state.sessions.begin() as db:
        db.add(NameAlias(tenant_id="demo", field="department", source_key=normalize_key(VARIANT.upper()),
                         source_name=VARIANT, target=target, created_by="test"))
    with TestClient(app) as client:
        made = client.post("/v1/batches?kind=adjudicated", headers=token(),
                           files={"file": ("answers.xlsx", content, "application/octet-stream")})
        assert made.status_code == 202, made.text
        batch = made.json()["batch_id"]
        assert client.get(f"/v1/batches/{batch}", headers=token("viewer")).json()["status"] == "done"
    frame = pd.read_parquet(app.state.settings.data_dir / "batches" / f"{batch}_outcomes.parquet")
    return frame[[c for c in frame.columns if not c.startswith("auditor_")]]


def test_insights_groups_an_answer_file_exactly_as_the_suite(settings, service, registry_with_models, token,
                                                             synthetic_csv, tmp_path):
    # the suite serves this version; production is the alias every deployment reads
    registry_with_models.set_alias("full", registry_with_models.resolve("full", "latest"), "production")
    content, target = answer_file(synthetic_csv)
    suite = create_app(settings, service)
    insights = create_app(settings.model_copy(update={
        "product_profile": "insights", "registry_dir": registry_with_models.root,
        "database_url": f"sqlite:///{tmp_path / 'insights.db'}", "data_dir": tmp_path / "insights-data"}))
    assert insights.state.service is None and insights.state.answer_names.reference is not None
    on_suite, on_insights = outcomes(suite, token, content, target), outcomes(insights, token, content, target)
    pd.testing.assert_frame_equal(on_suite.reset_index(drop=True), on_insights.reset_index(drop=True))
    assert VARIANT.upper() not in set(on_insights["department"]) and target in set(on_insights["department"])
