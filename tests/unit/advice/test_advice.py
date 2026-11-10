import json
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from rcm.advice.evidence import build_evidence, signature
from rcm.advice.llm import GeminiClient, LlmError
from rcm.advice.service import SOURCE_LLM, SOURCE_TEMPLATE, AdviceService
from rcm.advice.verifier import Rejected, parse_advice, verify
from rcm.db.models import AdviceCache, Base
from rcm.db.session import make_engine

LINE = {
    "service_code": "FMLAB-2046", "service_name": "HBA1C", "service_category": "investigations", "payer": "BUPA",
    "department": "INTERNAL MEDICINE", "light": "yellow", "borderline": False, "p_cut": 0.553,
    "reason_family": "MN", "reason_code": "MN-1-1", "rules": [{"id": "R1", "message": "No diagnosis on a lab test."}],
    "factors": json.dumps([
        {"label": "Diagnosis", "detail": "missing", "direction": "up", "kind": "actionable", "value": 0.4},
        {"label": "Payer BUPA", "detail": "BUPA", "direction": "up", "kind": "context", "value": 0.2},
        {"label": "Quantity", "detail": "1", "direction": "down", "kind": "actionable", "value": -0.1},
    ]),
    "explanation": {"next_steps": ["Document the clinical indication for this service."], "caveats": []},
    "notes": [],
}


def evidence(lang="en", **over):
    return build_evidence({**LINE, **over}, lang)


GOOD = {"headline": "Add the diagnosis before sending.", "steps": ["Add a supporting diagnosis for the HBA1C test."],
        "why": ["The diagnosis is missing, which raises the risk of reason MN-1-1."]}


class FakeClient:
    model = "fake-model"

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), 0

    def generate_json(self, system, prompt):
        self.calls += 1
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, str) else json.dumps(answer)


@pytest.fixture()
def db(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'a.db'}")
    Base.metadata.create_all(engine)
    with sessionmaker(engine)() as session:
        yield session


class TestEvidence:
    def test_carries_the_reason_the_changeable_factor_and_no_patient_or_money_fields(self):
        e = evidence()
        assert e["reason"]["code"] == "MN-1-1" and e["reason"]["official_name"]
        assert [f["label"] for f in e["changeable_factors"]] == ["Diagnosis"]  # only factors that raise risk and can change
        assert [f["label"] for f in e["context_factors"]] == ["Payer BUPA"]
        assert e["chance_of_cut_pct"] == 55
        # the contract is closed: no amount, age, diagnosis, complaint or id can slip in as a new key
        assert set(e) == {"lang", "service", "payer", "department", "light", "borderline", "chance_of_cut_pct", "reason", "rules",
                          "changeable_factors", "context_factors", "data_notes", "standard_steps", "standard_caveats"}
        assert set(e["service"]) == {"code", "name", "category"}

    def test_missing_probability_and_odd_inputs_do_not_break_it(self):
        e = build_evidence({"light": "grey", "p_cut": None, "factors": None, "rules": None, "explanation": None}, "en")
        assert e["chance_of_cut_pct"] is None and e["changeable_factors"] == [] and e["standard_steps"] == []
        assert build_evidence({"p_cut": float("nan"), "factors": "not json"}, "en")["chance_of_cut_pct"] is None

    def test_signature_ignores_line_identity_but_not_content_language_or_model(self):
        base = signature(evidence(), "m")
        assert signature(evidence(p_cut=0.5549), "m") == base  # rounded to 5 points
        assert signature(evidence(p_cut=0.70), "m") != base
        assert signature(evidence("ar"), "m") != base and signature(evidence(), "other") != base


class TestVerifier:
    def test_accepts_a_grounded_answer(self):
        verify(parse_advice(json.dumps(GOOD)), evidence())

    @pytest.mark.parametrize("raw", ["not json", "[]", json.dumps({"headline": "", "steps": ["x"]}),
                                     json.dumps({"headline": "h", "steps": []}), json.dumps({"headline": "h", "steps": ["a"] * 5}),
                                     json.dumps({"headline": "h" * 200, "steps": ["x"]}), json.dumps({"headline": "h", "steps": [1]}),
                                     json.dumps({"headline": "h", "steps": ["x"], "why": ["y"] * 4})])
    def test_rejects_wrong_shape(self, raw):
        with pytest.raises(Rejected):
            parse_advice(raw)

    @pytest.mark.parametrize("text,reason", [
        ("This will be approved after the fix.", "promises"),
        ("Check reason AD-2-4 on this line.", "code"),
        ("The chance of a cut is 90%.", "number"),
        ("See https://example.com for the policy.", "link"),
        ("هذه خدمة تحتاج مراجعة", "language"),
    ])
    def test_rejects_invented_or_unsafe_content(self, text, reason):
        advice = {"headline": "Fix it.", "steps": [text], "why": []}
        with pytest.raises(Rejected):
            verify(advice, evidence())

    def test_numbers_from_the_evidence_are_allowed_and_arabic_digits_are_normalised(self):
        verify({"headline": "Fix it.", "steps": ["Chance of a cut is about 55%."], "why": []}, evidence())
        ar = {"headline": "راجع الخط قبل الإرسال.", "steps": ["أضف تشخيصًا داعمًا. احتمال الرفض حوالي ٥٥٪."], "why": []}
        verify(ar, evidence("ar"))

    def test_arabic_evidence_requires_arabic_text(self):
        with pytest.raises(Rejected):
            verify({"headline": "Fix it.", "steps": ["Add a diagnosis."], "why": []}, evidence("ar"))


class TestGeminiClient:
    def client(self, handler, **kw):
        # the clinical-text guard is passed every time; here the deployment allows external models
        guard = SimpleNamespace(allow_external_llm_clinical=True, demo_tenant="")
        return GeminiClient("key", transport=httpx.MockTransport(handler), sleep=lambda s: None, guard=guard, **kw)

    def answer(self, text):
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})

    def test_sends_key_in_header_not_url_and_returns_text(self):
        seen = {}

        def handler(request):
            seen.update(url=str(request.url), key=request.headers["x-goog-api-key"], body=json.loads(request.content))
            return self.answer('{"ok": 1}')

        assert self.client(handler).generate_json("sys", "hello") == '{"ok": 1}'
        assert "key" not in seen["url"].replace("x-goog", "") and seen["key"] == "key"
        assert seen["body"]["generationConfig"]["responseMimeType"] == "application/json"

    def test_retries_a_rate_limit_then_succeeds(self):
        codes = iter([429, 503, 200])
        calls = []

        def handler(request):
            calls.append(1)
            code = next(codes)
            return self.answer("{}") if code == 200 else httpx.Response(code)

        assert self.client(handler).generate_json("s", "p") == "{}" and len(calls) == 3

    def test_gives_up_with_a_message_that_has_no_content(self):
        with pytest.raises(LlmError, match="http 429"):
            self.client(lambda r: httpx.Response(429)).generate_json("secret system", "secret prompt")
        with pytest.raises(LlmError, match="http 400"):
            self.client(lambda r: httpx.Response(400)).generate_json("s", "p")

    def test_network_error_and_bad_shape(self):
        def boom(request):
            raise httpx.ConnectError("no route")

        with pytest.raises(LlmError, match="network error"):
            self.client(boom).generate_json("s", "p")
        with pytest.raises(LlmError, match="unexpected"):
            self.client(lambda r: httpx.Response(200, json={"candidates": []})).generate_json("s", "p")

    def test_empty_key_is_refused(self):
        with pytest.raises(ValueError):
            GeminiClient("")


class TestAdviceService:
    def test_no_client_gives_the_standard_wording(self, db):
        advice = AdviceService(None).advise(db, "t", evidence())
        assert advice.source == SOURCE_TEMPLATE and advice.steps == ["Document the clinical indication for this service."]
        assert advice.fallback_reason == "llm_disabled"

    def test_verified_answer_is_returned_cached_and_reused(self, db):
        client = FakeClient(GOOD, {"grounded": True, "problems": []})
        service = AdviceService(client)
        first = service.advise(db, "t", evidence())
        assert first.source == SOURCE_LLM and first.steps == GOOD["steps"] and not first.cached and client.calls == 2  # writer + judge
        second = service.advise(db, "t", evidence())
        assert second.cached and client.calls == 2
        assert db.scalar(select(AdviceCache.id).where(AdviceCache.tenant_id == "t")) is not None

    def test_cache_is_per_tenant(self, db):
        client = FakeClient(GOOD, {"grounded": True}, GOOD, {"grounded": True})
        service = AdviceService(client)
        service.advise(db, "a", evidence())
        assert not service.advise(db, "b", evidence()).cached

    def test_failed_verification_falls_back_and_is_not_cached(self, db):
        bad = {**GOOD, "steps": ["This will be approved."]}
        client = FakeClient(bad)
        advice = AdviceService(client).advise(db, "t", evidence())
        assert advice.source == SOURCE_TEMPLATE and advice.fallback_reason == "promises an insurer decision"
        assert db.scalar(select(AdviceCache.id)) is None

    def test_judge_can_veto_a_clean_looking_answer(self, db):
        advice = AdviceService(FakeClient(GOOD, {"grounded": False, "problems": ["invented"]})).advise(db, "t", evidence())
        assert advice.source == SOURCE_TEMPLATE and advice.fallback_reason == "judge: not grounded"

    def test_judge_garbage_is_a_veto_and_judge_can_be_switched_off(self, db):
        assert AdviceService(FakeClient(GOOD, "not json")).advise(db, "t", evidence()).source == SOURCE_TEMPLATE
        assert AdviceService(FakeClient(GOOD), judge=False).advise(db, "t", evidence()).source == SOURCE_LLM

    def test_model_outage_falls_back_without_raising(self, db):
        advice = AdviceService(FakeClient(LlmError("http 503"))).advise(db, "t", evidence())
        assert advice.source == SOURCE_TEMPLATE and advice.fallback_reason == "http 503"
