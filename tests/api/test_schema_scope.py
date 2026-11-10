"""RCM_SCHEMA_SCOPE=profile: a single-service database holds only the kernel and its own tables (rcm.db.session).

A table a profile needs but the map misses fails here, by a sweep of every route the profile publishes, not in
production. With "all" (the default) nothing changes.
"""

import re

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import inspect

from rcm.api.app import create_app
from rcm.config.settings import secret_value
from rcm.control.app import create_control_app
from rcm.db.models import Base
from rcm.db.session import CONTROL_IDENTITY, KERNEL_TABLES, PROFILE_TABLES
from rcm.platform.identity import create_token
from rcm.subscriptions.access import clear_cache

SERVICES = ("recovery", "insights", "prior_auth", "claims", "documentation")
PRODUCT_TABLES = {t for t in Base.metadata.tables if not t.startswith("control_")}
SKIP = re.compile(r"^/v1/(booking|site|auth/sso/(start|callback)|dictation/process|dev/token)")


def tables(app) -> set[str]:
    return set(inspect(app.state.sessions.kw["bind"]).get_table_names())


@pytest.fixture()
def deployment(settings):
    def make(profile, scope="profile"):
        clear_cache()
        config = settings.model_copy(update={"product_profile": profile, "schema_scope": scope,
                                            "platform_tenant": "teriaq", "registry_dir": settings.data_dir / "none"})
        if profile == "control":
            return create_control_app(config.model_copy(update={
                "control_database_url": f"sqlite:///{settings.data_dir / 'control.db'}"}))
        return create_app(config)
    yield make
    clear_cache()


def test_the_map_names_real_tables_and_covers_every_product_table():
    named = KERNEL_TABLES.union(*PROFILE_TABLES.values())
    assert named <= PRODUCT_TABLES, sorted(named - PRODUCT_TABLES)
    assert PRODUCT_TABLES <= named, sorted(PRODUCT_TABLES - named)


@pytest.mark.parametrize("profile", [*SERVICES, "suite", "control"])
def test_each_profile_creates_exactly_its_tables_and_answers_readyz(deployment, profile):
    app = deployment(profile)
    expected = {"control": CONTROL_IDENTITY | {t for t in Base.metadata.tables if t.startswith("control_")},
                "suite": PRODUCT_TABLES}.get(profile) or KERNEL_TABLES | PROFILE_TABLES[profile]
    assert tables(app) == expected, (sorted(tables(app) - expected), sorted(expected - tables(app)))
    with TestClient(app) as client:
        ready = client.get("/readyz")
        # prior_auth and the suite have no model in the test registry: not ready for that reason, never for the database
        assert ready.status_code == 200 or (profile in {"prior_auth", "suite"}
                                            and ready.json()["error"]["message"] == "Model not loaded")


@pytest.mark.parametrize("profile", SERVICES)
def test_with_all_every_product_table_is_created_as_before(deployment, profile):
    assert tables(deployment(profile, "all")) == PRODUCT_TABLES


@pytest.mark.slow
@pytest.mark.parametrize("profile", SERVICES)
def test_no_published_route_of_a_scoped_profile_misses_a_table(deployment, profile):
    app = deployment(profile)
    secret = secret_value(app.state.settings.jwt_secret)
    callers = [{"Authorization": "Bearer " + create_token(secret, user, tenant, role, 30, console=console)}
               for user, tenant, role, console in (("owner", "teriaq", "admin", "admin"),
                                                   ("admin", "hospital", "admin", "admin"),
                                                   ("operator", "hospital", "operator", "app"))]
    routes = [(m, r.path) for r in app.routes if isinstance(r, APIRoute) for m in sorted(r.methods)
              if r.path.startswith("/v1/") and not SKIP.match(r.path)]
    failures = []
    with TestClient(app, raise_server_exceptions=False) as client:
        for method, path in routes:
            url = re.sub(r"\{[^}]+\}", "does-not-exist", path)
            for headers in callers:
                answer = client.request(method, url, json={} if method in ("POST", "PUT", "PATCH") else None,
                                        headers=headers)
                if answer.status_code >= 500 and answer.status_code != 503:
                    failures.append(f"{method} {path}: {answer.status_code} {answer.text[:120]}")
    assert not failures, "\n".join(failures[:30])


@pytest.mark.parametrize("profile", SERVICES)
def test_privacy_and_the_operations_report_work_on_a_scoped_database(deployment, profile):
    from rcm.platform.operations.agent import collect
    from rcm.platform.privacy.subjects import coverage, erase, groups

    app = deployment(profile)
    with app.state.sessions() as db:
        found = groups(db, "hospital", "member-hash", "p:history")
        assert all(rows == [] for rows in found.values())
        counts, files = erase(db, "hospital", "member-hash", "p:history", "subject-hash", ["request-hash"])
        assert files == [] and counts["claims"] == 0
        assert set(coverage(db, "hospital").values()) == {0}
    app.state.settings.data_dir.mkdir(parents=True, exist_ok=True)  # the report measures its disk
    report = collect(app.state.settings, app.state.sessions)
    assert report["database"]["reachable"] is True
