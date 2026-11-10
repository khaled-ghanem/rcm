"""The clinical-text guard: a tenant's text reaches an external model provider only when that is allowed.

Dictations, papers, remarks and claim notes are clinical text. The local model (in-process or on the internal network)
may always read them. An external provider (Anthropic, Gemini) may read text of a tenant only when the tenant is the
synthetic demo tenant (`RCM_DEMO_TENANT`) or the deployment sets `RCM_ALLOW_EXTERNAL_LLM_CLINICAL`.

The external clients (rcm.advice.llm) call `check_external` before every request; the tenant comes from
`tenant_scope`, set by the code that knows whose text it sends, or from a client bound to a tenant (`bind`). With no
tenant in scope the request is refused unless the setting allows every tenant. A refusal sends nothing: it raises
`ExternalRefused`, the client turns it into its own error, and the caller falls back to its template or empty
answer. The log carries the reason code only.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

log = logging.getLogger(__name__)

_TENANT: ContextVar[str | None] = ContextVar("clinical_text_tenant", default=None)


class ExternalRefused(RuntimeError):
    """An external provider may not read this tenant's text; `reason` is a fixed code, safe to log."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@contextmanager
def tenant_scope(tenant_id: str | None) -> Iterator[None]:
    """Whose text the model calls inside this block send (the same thread; a new thread starts with no tenant)."""
    token = _TENANT.set(tenant_id)
    try:
        yield
    finally:
        _TENANT.reset(token)


def current_tenant() -> str | None:
    return _TENANT.get()


def external_allowed(settings, tenant_id: str | None) -> bool:
    if getattr(settings, "allow_external_llm_clinical", False):
        return True
    demo = getattr(settings, "demo_tenant", "")
    return bool(tenant_id) and bool(demo) and tenant_id == demo


def check_external(settings) -> None:
    """Called by every external client before it sends anything; raises ExternalRefused when not allowed."""
    tenant = current_tenant()
    if external_allowed(settings, tenant):
        return
    reason = "no_tenant" if tenant is None else "clinical_text_guard"
    log.warning("external model request refused: %s", reason)
    raise ExternalRefused(reason)


class TenantBound:
    """A client whose calls always run in one tenant's scope (for objects that keep a client, such as an agent)."""

    def __init__(self, client: Any, tenant_id: str) -> None:
        self._client, self._tenant = client, tenant_id

    def __getattr__(self, name: str) -> Any:  # model, usage, effort: whatever the wrapped client has
        return getattr(self._client, name)

    def generate_json(self, system: str, prompt: str, schema: dict | None = None) -> str:
        with tenant_scope(self._tenant):
            return self._client.generate_json(system, prompt, schema)


def bind(client: Any, tenant_id: str) -> Any:
    """The client, bound to a tenant when it is an external one; the local model and None pass unchanged."""
    if client is None or not getattr(client, "external", False):
        return client
    return TenantBound(client, tenant_id)
