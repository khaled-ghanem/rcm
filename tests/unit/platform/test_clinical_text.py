"""The clinical-text guard: a real tenant's text never reaches an external model provider unless the deployment
allows it; the synthetic demo tenant may; the local model is never stopped."""

import functools
import json

import httpx
import pytest
from tests.unit.advice.test_advice import evidence

from rcm.advice.llm import GeminiClient
from rcm.advice.service import AdviceService
from rcm.dictation.service import DictationService
from rcm.platform.clinical_text import bind, external_allowed, tenant_scope
from rcm.recovery_agent import factory
from rcm.recovery_agent.llm_assist import LlmRemarkReader, polish

DEMO, REAL = "sandbox-demo", "hospital"
FORM = {"clinical_form": {"chief_complaint": "Chest pain."}, "diagnoses": [], "procedures": []}


def counting_gemini(sent: list, answer: dict | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request.url.host)
        text = json.dumps(answer or {"note": "x"})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})
    return functools.partial(GeminiClient, transport=httpx.MockTransport(handler), sleep=lambda s: None)


@pytest.fixture()
def guarded(platform_settings):
    def make(**updates):
        return platform_settings.model_copy(update={"demo_tenant": DEMO, "llm_provider": "gemini",
                                                    "gemini_api_key": "synthetic-key", **updates})
    return make


class Transcriber:
    def transcribe(self, path, language=None):
        return {"text": "", "language": None, "duration_s": None}


def dictate(settings, sessions, tenant, sent):
    client = counting_gemini(sent, FORM)("synthetic-key", guard=settings)
    service = DictationService(sessions, settings, lambda: None, client, transcriber=Transcriber())
    return service.process(tenant, "doctor", text="Patient with chest pain for two hours.")


def test_dictation_of_a_real_tenant_sends_nothing_and_the_demo_tenant_may(guarded, sessions):
    sent: list = []
    out = dictate(guarded(), sessions, REAL, sent)
    assert sent == [] and out["structured_by"] != "gemini-2.5-flash"
    dictate(guarded(), sessions, DEMO, sent)
    assert sent  # the synthetic demo tenant's text may reach the provider


def test_the_recovery_agents_reading_and_letter_polish_send_nothing_for_a_real_tenant(guarded, sessions, monkeypatch):
    sent: list = []
    monkeypatch.setattr("rcm.services.llm_engine.GeminiClient", counting_gemini(sent, {"code": "", "confidence": 0}))
    settings = guarded()
    agent = factory.refiner_factory(settings)(sessions, REAL)
    assert LlmRemarkReader(agent.reader).read("Not medically necessary per policy") is None
    assert polish(agent.writer, "Dear payer, please reconsider.") == "Dear payer, please reconsider."
    assert sent == []
    demo = factory.refiner_factory(settings)(sessions, DEMO)
    LlmRemarkReader(demo.reader).read("Not medically necessary per policy")
    assert len(sent) == 1


def test_line_advice_sends_nothing_for_a_real_tenant_unless_the_deployment_allows_it(guarded, sessions):
    sent: list = []
    with sessions() as db:
        advice = AdviceService(counting_gemini(sent)("synthetic-key", guard=guarded())).advise(db, REAL, evidence())
        assert sent == [] and advice.source != "llm"
        AdviceService(counting_gemini(sent)("synthetic-key", guard=guarded(allow_external_llm_clinical=True))).advise(
            db, REAL, evidence())
    assert sent  # the deployment's explicit setting lets every tenant's text out


def test_no_tenant_in_scope_is_refused_and_the_local_model_is_never_stopped(guarded, caplog):
    sent: list = []
    client = counting_gemini(sent)("synthetic-key", guard=guarded())
    with pytest.raises(Exception, match="external model refused: no_tenant"):
        client.generate_json("system", "a dictation")
    with tenant_scope(REAL), pytest.raises(Exception, match="clinical_text_guard"):
        client.generate_json("system", "a dictation")
    assert sent == [] and "a dictation" not in caplog.text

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
    assert external_allowed(guarded(), DEMO) and not external_allowed(guarded(), REAL)
    assert not external_allowed(guarded(demo_tenant=""), "")
