"""The clinical-text guard: no external model provider exists (owner decision 2026-11-13), and the guard stays as the
barrier any such client would have to pass: a real tenant's text never goes out, only the synthetic demo tenant's;
the local model is never stopped."""

import pytest

from rcm.config import Settings
from rcm.platform.clinical_text import ExternalRefused, bind, check_external, external_allowed, tenant_scope

DEMO, REAL = "sandbox-demo", "hospital"


class OutsideClient:
    """A stand-in for an external client: it asks the guard before every request, as one would have to."""

    external = True
    model = "outside"

    def __init__(self, settings) -> None:
        self.settings, self.sent = settings, []

    def generate_json(self, system, prompt, schema=None):
        check_external(self.settings)
        self.sent.append(prompt)
        return "{}"


def settings(**updates):
    return Settings(_env_file=None, **{"demo_tenant": DEMO, **updates})


def test_a_real_tenant_is_refused_and_nothing_is_sent_and_no_setting_lets_it_out(caplog):
    client = OutsideClient(settings())
    with pytest.raises(ExternalRefused, match="no_tenant"):
        client.generate_json("system", "a dictation")
    with tenant_scope(REAL), pytest.raises(ExternalRefused, match="clinical_text_guard"):
        client.generate_json("system", "a dictation")
    bound = bind(client, REAL)
    with pytest.raises(ExternalRefused):
        bound.generate_json("system", "a dictation")
    assert client.sent == [] and "a dictation" not in caplog.text
    # the old switch that let every tenant out is gone: setting it changes nothing
    assert not external_allowed(settings(allow_external_llm_clinical=True), REAL)
    assert not hasattr(settings(), "allow_external_llm_clinical")


def test_only_the_synthetic_demo_tenant_passes_and_the_local_model_is_never_stopped():
    client = OutsideClient(settings())
    with tenant_scope(DEMO):
        client.generate_json("system", "synthetic text")
    assert client.sent == ["synthetic text"]
    assert external_allowed(settings(), DEMO) and not external_allowed(settings(demo_tenant=""), "")

    class Local:  # the local model: not external, so neither bound nor checked
        model, calls = "qwen", 0

        def generate_json(self, system, prompt, schema=None):
            Local.calls += 1
            return "{}"

    local = Local()
    assert bind(local, REAL) is local and bind(None, REAL) is None
    with tenant_scope(REAL):
        local.generate_json("system", "a dictation")
    assert Local.calls == 1
