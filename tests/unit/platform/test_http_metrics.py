import logging

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from rcm.platform.http import install_http
from rcm.platform.operations.models import RequestMetric


def test_unexpected_failures_are_counted_without_logging_patient_urls_or_exception_text(sessions, platform_settings, caplog):
    app = FastAPI()
    app.state.sessions, app.state.settings = sessions, platform_settings
    install_http(app)

    @app.get("/v1/ask/{token}")
    def broken(token: str):
        raise ValueError("PRIVATE-PATIENT-TEXT")

    with caplog.at_level(logging.INFO, logger="rcm.http"), TestClient(app) as client:
        response = client.get("/v1/ask/SECRET-DOCTOR-LINK")
    assert response.status_code == 500
    assert response.headers["X-Request-ID"]
    assert "PRIVATE-PATIENT" not in response.text
    assert "SECRET-DOCTOR-LINK" not in "\n".join(r.getMessage() for r in caplog.records if r.name == "rcm.http")
    assert "PRIVATE-PATIENT" not in "\n".join(r.getMessage() for r in caplog.records if r.name == "rcm.http")
    with sessions() as db:
        row = db.scalar(select(RequestMetric))
        assert row.route == "/v1/ask/{token}" and row.status == 500 and row.requests == 1
