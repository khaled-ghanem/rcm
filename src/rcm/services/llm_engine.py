"""The unified local language model: one Qwen2.5-7B GGUF loaded once, used by every language task of the suite.

The recovery agent (reading records, polishing letters), the advice wording and the dictation structurer all go through
`LocalLlmClient`, which implements the same `LlmClient.generate_json` as the paid clients (`rcm.advice.llm`), so a task
never knows which model answers and the verifiers after it stay the same. Two ways to run the model:

* in this process with `llama-cpp-python` (`RCM_LLM_GGUF_PATH`), loaded on first use and shared, calls serialized by a
  lock (a llama.cpp context is not thread-safe);
* a model server speaking the OpenAI chat API, llama.cpp `llama-server` or vLLM (`RCM_LOCAL_LLM_BASE_URL`): the API
  processes stay small and one GPU machine serves them all (the way to run it on EC2).

When neither is usable (no weights downloaded yet, no package, no server) `engine()` is None and every task falls back
to its deterministic path, as it does today without an API key. A JSON schema is passed as a grammar, so the answer
always parses; it is still checked by the task's verifier.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import httpx

from rcm.advice.llm import ClaudeClient, GeminiClient, LlmClient, LlmError, json_text, new_usage
from rcm.config.settings import secret_value
from rcm.logging import get_logger

log = get_logger(__name__)
LOCAL_MODEL_NAME = "local-qwen2.5-7b"
DEFAULT_MAX_TOKENS = 1500


class UnifiedRCMModelEngine:
    """One model for the whole process. Use `engine(settings)`; constructing it directly is for tests and scripts."""

    _instance: UnifiedRCMModelEngine | None = None
    _instance_key: tuple | None = None
    _guard = threading.Lock()

    def __init__(self, gguf_path: str = "", base_url: str = "", n_ctx: int = 8192, n_gpu_layers: int = 0,
                 n_threads: int = 0, timeout: float = 300.0, llama=None, transport: httpx.BaseTransport | None = None) -> None:
        self.gguf_path = gguf_path
        self.base_url = base_url.rstrip("/")
        self.n_ctx, self.n_gpu_layers, self.n_threads = n_ctx, n_gpu_layers, n_threads
        self._llama = llama  # a loaded llama_cpp.Llama (or a stand-in in tests)
        self._lock = threading.Lock()
        self._http = httpx.Client(timeout=timeout, transport=transport) if self.base_url else None
        self.usage = new_usage()

    @property
    def mode(self) -> str:
        return "server" if self.base_url else "in_process"

    @classmethod
    def from_settings(cls, settings) -> UnifiedRCMModelEngine | None:
        """The shared engine for these settings, or None when the local model cannot run here."""
        key = (settings.llm_gguf_path, settings.local_llm_base_url, settings.llm_n_ctx, settings.llm_n_gpu_layers,
               settings.llm_threads)
        with cls._guard:
            if cls._instance is not None and cls._instance_key == key:
                return cls._instance
            if not settings.local_llm_base_url and not _can_load(settings.llm_gguf_path):
                return None
            cls._instance = cls(settings.llm_gguf_path, settings.local_llm_base_url, settings.llm_n_ctx,
                                settings.llm_n_gpu_layers, settings.llm_threads)
            cls._instance_key = key
            return cls._instance

    @classmethod
    def reset(cls) -> None:
        with cls._guard:
            cls._instance, cls._instance_key = None, None

    def _model(self):
        if self._llama is None:
            from llama_cpp import Llama  # optional dependency, imported when the model is first needed

            started = time.perf_counter()
            self._llama = Llama(model_path=self.gguf_path, n_ctx=self.n_ctx, n_gpu_layers=self.n_gpu_layers,
                                n_threads=self.n_threads or None, verbose=False)
            log.info("local model loaded in %.1f s", time.perf_counter() - started)
        return self._llama

    def chat(self, system: str, prompt: str, schema: dict | None = None, max_tokens: int = DEFAULT_MAX_TOKENS,
             temperature: float = 0.1) -> str:
        """The model's answer text. With a schema the answer is constrained to it (JSON)."""
        messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        if self._http is not None:
            return self._chat_server(messages, schema, max_tokens, temperature)
        response_format: dict[str, Any] | None = None
        if schema is not None:
            response_format = {"type": "json_object", "schema": schema}
        with self._lock:
            try:
                answer = self._model().create_chat_completion(messages=messages, response_format=response_format,
                                                              temperature=temperature, max_tokens=max_tokens)
            except (ValueError, RuntimeError) as exc:
                raise LlmError(f"local model failed: {type(exc).__name__}") from None
        return self._text(answer)

    def _chat_server(self, messages: list[dict], schema: dict | None, max_tokens: int, temperature: float) -> str:
        assert self._http is not None
        body: dict[str, Any] = {"model": LOCAL_MODEL_NAME, "messages": messages, "max_tokens": max_tokens,
                                "temperature": temperature}
        if schema is not None:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema, "strict": True}}
        try:
            response = self._http.post(f"{self.base_url}/v1/chat/completions", json=body)
        except httpx.HTTPError as exc:
            raise LlmError(f"network error: {type(exc).__name__}") from None
        if response.status_code != 200:
            raise LlmError(f"http {response.status_code}")
        return self._text(response.json())

    def _text(self, answer: dict) -> str:
        usage = answer.get("usage") or {}
        self.usage["calls"] += 1
        self.usage["input_tokens"] += int(usage.get("prompt_tokens", 0) or 0)
        self.usage["output_tokens"] += int(usage.get("completion_tokens", 0) or 0)
        choice = (answer.get("choices") or [{}])[0]
        if choice.get("finish_reason") == "length":
            raise LlmError("the answer was cut off")
        text = ((choice.get("message") or {}).get("content") or "").strip()
        if not text:
            raise LlmError("no text in the answer")
        return text


def _can_load(path: str) -> bool:
    if not path or not Path(path).is_file():
        return False
    try:
        import llama_cpp  # noqa: F401
    except ImportError:
        log.error("the local model is configured but llama-cpp-python is not installed (pip install '.[local-llm]')")
        return False
    return True


class LocalLlmClient:
    """`LlmClient` over the shared engine: what the recovery agent, the advice layer and dictation call."""

    def __init__(self, engine: UnifiedRCMModelEngine, max_tokens: int = DEFAULT_MAX_TOKENS, temperature: float = 0.1) -> None:
        self.engine = engine
        self.model = LOCAL_MODEL_NAME
        self.max_tokens, self.temperature = max_tokens, temperature
        self.usage = engine.usage

    def generate_json(self, system: str, prompt: str, schema: dict | None = None) -> str:
        text = json_text(self.engine.chat(system, prompt, schema or {"type": "object"}, self.max_tokens, self.temperature))
        try:
            json.loads(text)
        except json.JSONDecodeError:
            raise LlmError("the answer is not JSON") from None
        return text


def engine(settings) -> UnifiedRCMModelEngine | None:
    return UnifiedRCMModelEngine.from_settings(settings)


def local_client(settings, max_tokens: int = DEFAULT_MAX_TOKENS) -> LocalLlmClient | None:
    shared = engine(settings)
    return LocalLlmClient(shared, max_tokens) if shared is not None else None


def clients(settings, provider: str | None = None) -> tuple[LlmClient | None, LlmClient | None]:
    """(reader, writer) of a provider: the reader for many short reads (records, remarks, advice), the writer for letters.

    `local_qwen` (the default) is one local model for both. An external provider is used only when it is named and its
    key is set, and then only for the tenants the clinical-text guard allows (rcm.platform.clinical_text); with none
    usable both are None and every task keeps to its rules and templates.
    """
    provider = provider or settings.llm_provider
    if provider in ("local_qwen", "local"):
        client = local_client(settings)
        return client, client
    if provider == "anthropic" and secret_value(settings.anthropic_api_key):
        try:
            key = secret_value(settings.anthropic_api_key)
            return (ClaudeClient(key, settings.recovery_reader_model, effort="low", guard=settings),
                    ClaudeClient(key, settings.recovery_writer_model, effort="medium", guard=settings))
        except ImportError:
            log.error("the anthropic package is not installed (pip install '.[claude]')")
    if provider == "gemini" and secret_value(settings.gemini_api_key):
        gemini = GeminiClient(secret_value(settings.gemini_api_key), settings.llm_model, guard=settings)
        return gemini, gemini
    return None, None
