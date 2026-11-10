"""Every route of the API, called the wrong way: no answer is ever a 500.

Each route is called with ids that do not exist, an empty or malformed body and odd query values, by an outsider
(another organization's admin), a viewer and an operator of the organization that holds the data, and the owner.
Whatever the route does with that, the answer must be a 2xx/3xx or a 4xx/503 in the API's error shape: an unhandled
exception (a KeyError, a None, a division by zero) shows up here as a 500.
"""

import importlib.util
import re
from pathlib import Path

import pytest

from rcm.config.settings import secret_value
from rcm.platform.identity import create_token
from rcm.subscriptions.access import clear_cache
from rcm.world import kb
from rcm.world.base import BasePopulation
from rcm.world.synthetic import WorldConfig, generate_world

pytestmark = pytest.mark.slow  # builds a world and calls every route

_spec = importlib.util.spec_from_file_location("world_fixtures", Path(__file__).parents[1] / "unit" / "world" / "conftest.py")
_fixtures = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fixtures)

# routes that leave the server (payment, calendar, an identity provider, the model) or record audio: their own
# tests use stand-ins; here they would only measure the network
SKIP = re.compile(r"^/v1/(booking|site|auth/sso/(start|callback)|dictation/process|dev/token)")
ODD = {"lang": "xx", "page": "-1", "limit": "0", "offset": "-5", "kind": "nope", "bucket": "nope", "view": "nope",
       "sort": "nope", "order": "sideways", "min_total": "-1", "from_month": "2026-13", "as_of": "not-a-date"}


@pytest.fixture(scope="module")
def small_world():
    base = BasePopulation.from_frame(_fixtures.make_clean_frame(400), source={"path": "synthetic test frame"})
    return generate_world(base, WorldConfig(seed=3, claims=60, rates=dict(_fixtures.BOOSTED)))


def _filled(path: str, value: str) -> str:
    return re.sub(r"\{[^}]+\}", value, path)


def test_no_route_answers_500_to_a_wrong_call(client, settings, small_world, monkeypatch):
    monkeypatch.setattr(client.app.state.settings, "platform_tenant", "teriaq")
    monkeypatch.setattr(client.app.state.settings, "demo_tenant", "sandbox")
    clear_cache()
    kb.write_world(client.app.state.sessions, small_world, "sandbox")
    claim = small_world.cases[0]["claim_ref"]

    def bearer(user, tenant, role, console="app"):
        return {"Authorization": "Bearer " + create_token(secret_value(settings.jwt_secret), user, tenant, role, 30, console=console)}

    callers = {
        "outsider": bearer("x.admin", "elsewhere", "admin", "admin"),
        "viewer": bearer("v", "sandbox", "viewer"),
        "operator": bearer("o", "sandbox", "operator"),
        "admin": bearer("a", "sandbox", "admin", "admin"),
        "owner": bearer("khaled", "teriaq", "admin", "admin"),
    }
    routes = [(m, r.path) for r in client.app.routes if hasattr(r, "methods")
              for m in sorted(r.methods - {"HEAD", "OPTIONS"}) if r.path.startswith("/v1/") and not SKIP.match(r.path)]
    assert len(routes) > 120
    failures: list[str] = []
    seen: dict[int, int] = {}
    for method, path in routes:
        for value in ("does-not-exist", "999999", claim):
            url = _filled(path, value)
            for who, headers in callers.items():
                # a GET with odd query values (validation) and with none (the route's own logic, on an unknown id)
                for params in ((ODD, {}) if method == "GET" else ({},)):
                    body = {} if method in ("POST", "PUT", "PATCH") else None
                    res = client.request(method, url, params=params, json=body, headers=headers)
                    seen[res.status_code] = seen.get(res.status_code, 0) + 1
                    if res.status_code >= 500 and res.status_code != 503:
                        failures.append(f"{method} {url} as {who}: {res.status_code} {res.text[:160]}")
                    elif res.status_code >= 400 and "error" not in res.json():
                        failures.append(f"{method} {url} as {who}: {res.status_code} not in the error shape")
            if "{" not in path:
                break  # one call per caller is enough for a path without ids
    clear_cache()
    print("answers by status:", dict(sorted(seen.items())))
    assert seen.get(200, 0) > 100  # the sweep reaches the routes' own logic, not only the guards
    assert not failures, "\n".join(failures[:40])
