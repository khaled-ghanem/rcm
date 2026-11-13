import json

import httpx
import pytest

from rcm.advice.llm import LlmError
from rcm.config.settings import Settings
from rcm.recovery_agent.agent import PlaybookAgent
from rcm.recovery_agent.factory import agent_factory, model_clients
from rcm.services.llm_engine import LocalLlmClient, UnifiedRCMModelEngine, clients


class FakeLlama:
    """Answers like llama_cpp.Llama.create_chat_completion."""

    def __init__(self, content='{"ok": true}', finish="stop"):
        self.content, self.finish, self.calls = content, finish, []

    def create_chat_completion(self, **kw):
        self.calls.append(kw)
        return {"choices": [{"message": {"content": self.content}, "finish_reason": self.finish}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 5}}


@pytest.fixture(autouse=True)
def fresh_engine():
    UnifiedRCMModelEngine.reset()
    yield
    UnifiedRCMModelEngine.reset()


def test_in_process_engine_passes_the_schema_as_a_grammar_and_counts_usage():
    llama = FakeLlama()
    client = LocalLlmClient(UnifiedRCMModelEngine(llama=llama))
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}}
    assert json.loads(client.generate_json("sys", "hi", schema)) == {"ok": True}
    call = llama.calls[0]
    assert call["response_format"] == {"type": "json_object", "schema": schema}
    assert call["messages"][0] == {"role": "system", "content": "sys"}
    assert client.usage == {"calls": 1, "input_tokens": 12, "output_tokens": 5}


@pytest.mark.parametrize("content, finish, message", [("not json", "stop", "not JSON"), ("{}", "length", "cut off"),
                                                      ("", "stop", "no text")])
def test_bad_answers_are_errors_without_their_text(content, finish, message):
    client = LocalLlmClient(UnifiedRCMModelEngine(llama=FakeLlama(content, finish)))
    with pytest.raises(LlmError, match=message):
        client.generate_json("sys", "secret patient text")


def test_server_mode_speaks_the_openai_chat_api():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"a": 1}'}, "finish_reason": "stop"}]})

    engine = UnifiedRCMModelEngine(base_url="http://llm:8080/", transport=httpx.MockTransport(handler))
    assert engine.mode == "server"
    assert LocalLlmClient(engine).generate_json("s", "p", {"type": "object"}) == '{"a": 1}'
    assert seen["url"] == "http://llm:8080/v1/chat/completions"
    assert seen["body"]["response_format"]["type"] == "json_schema"
    down = UnifiedRCMModelEngine(base_url="http://llm:8080", transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    with pytest.raises(LlmError, match="http 503"):
        LocalLlmClient(down).generate_json("s", "p")


def test_no_weights_means_no_engine_and_the_rule_only_agent(tmp_path):
    settings = Settings(_env_file=None, llm_provider="local_qwen", llm_gguf_path=str(tmp_path / "missing.gguf"))
    assert UnifiedRCMModelEngine.from_settings(settings) is None
    assert clients(settings) == (None, None)
    assert agent_factory(settings) is PlaybookAgent


def test_one_engine_per_process_and_a_server_url_needs_no_weights():
    settings = Settings(_env_file=None, llm_provider="local_qwen", local_llm_base_url="http://llm:8080")
    first, second = clients(settings)
    assert isinstance(first, LocalLlmClient) and first.engine is second.engine
    assert UnifiedRCMModelEngine.from_settings(settings) is first.engine


def test_only_the_local_model_exists_and_an_external_provider_is_refused_by_name():
    """Owner decision 2026-11-13: no external model provider in the project, and no setting that brings one back."""
    import rcm.advice.llm as llm

    assert not hasattr(llm, "GeminiClient") and not hasattr(llm, "ClaudeClient")
    for name in ("gemini", "anthropic", "claude", "openai"):
        with pytest.raises(ValueError, match="external model providers were removed"):
            Settings(_env_file=None, llm_provider=name)
        with pytest.raises(ValueError, match="external model providers were removed"):
            Settings(_env_file=None, recovery_llm=name)
    assert clients(Settings(_env_file=None, llm_provider="none")) == (None, None)
    local = Settings(_env_file=None, llm_provider="local_qwen", local_llm_base_url="http://llm:8080")
    assert isinstance(model_clients(local)[0], LocalLlmClient)
    rules_only = Settings(_env_file=None, llm_provider="local_qwen", recovery_llm="none",
                          local_llm_base_url="http://llm:8080")
    assert model_clients(rules_only) == (None, None)  # the product deployments' baseline: the agent keeps to its rules
