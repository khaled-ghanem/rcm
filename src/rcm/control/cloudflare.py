"""A service's public hostname on Cloudflare: a route on the main server's tunnel and a DNS CNAME to it.

Control calls Cloudflare's API with RCM_CONTROL_CLOUDFLARE_TOKEN (a token limited to that tunnel's configuration and
the zone's DNS, docs/SECURITY.md). Adding a route rewrites the tunnel's ingress list with every other route kept and
the catch-all last; removing one takes out that hostname only. A DNS record is created only when none exists, and
removed only when it points at this tunnel. Failures come back as a short code (an HTTP status or Cloudflare's error
number), never the token or a response body. Without a token, `manual_steps` says what the owner does by hand.
"""

from __future__ import annotations

from typing import Any

import httpx

from rcm.config.settings import secret_value

API = "https://api.cloudflare.com/client/v4"
CATCH_ALL = {"service": "http_status:404"}


class CloudflareError(Exception):
    """A failed Cloudflare call; `code` is safe to show and audit."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code[:64]


def configured(settings) -> bool:
    return bool(secret_value(settings.control_cloudflare_token) and settings.control_cloudflare_account_id
                and settings.control_cloudflare_zone_id and settings.control_cloudflare_tunnel_id)


def origin(port: int) -> str:
    return f"http://localhost:{port}"


def manual_steps(settings, action: str, hostname: str, port: int) -> dict:
    """What the owner does by hand without a token: the hostname, where it goes, and the tunnel's name."""
    return {"action": action, "hostname": hostname, "origin": origin(port), "tunnel": "teriaq-app"}


class Cloudflare:
    def __init__(self, settings, http: httpx.Client | None = None) -> None:
        self.account = settings.control_cloudflare_account_id
        self.zone = settings.control_cloudflare_zone_id
        self.tunnel = settings.control_cloudflare_tunnel_id
        self.http = http or httpx.Client(timeout=20, follow_redirects=False)
        self.headers = {"Authorization": f"Bearer {secret_value(settings.control_cloudflare_token)}"}

    def _call(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            answer = self.http.request(method, API + path, headers=self.headers, **kwargs)
        except httpx.HTTPError as exc:
            raise CloudflareError(type(exc).__name__) from None
        try:
            body = answer.json()
        except ValueError:
            body = {}
        if answer.status_code >= 400 or not body.get("success", False):
            errors = body.get("errors") if isinstance(body, dict) else None
            number = errors[0].get("code") if isinstance(errors, list) and errors and isinstance(errors[0], dict) else None
            raise CloudflareError(f"http_{answer.status_code}" + (f"_{number}" if number else ""))
        return body.get("result")

    @property
    def _config_path(self) -> str:
        return f"/accounts/{self.account}/cfd_tunnel/{self.tunnel}/configurations"

    def _config(self) -> dict:
        result = self._call("GET", self._config_path) or {}
        return dict(result.get("config") or {})

    def _save(self, config: dict, ingress: list[dict]) -> None:
        rules = [r for r in ingress if r.get("hostname")]
        catch_all = next((r for r in ingress if not r.get("hostname")), CATCH_ALL)
        self._call("PUT", self._config_path, json={"config": {**config, "ingress": [*rules, catch_all]}})

    def routes(self) -> list[dict]:
        return list(self._config().get("ingress") or [])

    def add_route(self, hostname: str, port: int) -> None:
        """The hostname to the service's loopback port; every other route kept, the catch-all last."""
        config = self._config()
        ingress = [r for r in config.get("ingress") or [] if r.get("hostname") != hostname]
        rules = [r for r in ingress if r.get("hostname")] + [{"hostname": hostname, "service": origin(port)}]
        self._save(config, rules + [r for r in ingress if not r.get("hostname")])
        target = f"{self.tunnel}.cfargotunnel.com"
        if not self._call("GET", f"/zones/{self.zone}/dns_records", params={"type": "CNAME", "name": hostname}):
            self._call("POST", f"/zones/{self.zone}/dns_records", json={
                "type": "CNAME", "name": hostname, "content": target, "proxied": True, "comment": "Teriaq Control"})

    def remove_route(self, hostname: str) -> None:
        """That hostname's route and its CNAME to this tunnel; nothing else."""
        config = self._config()
        ingress = list(config.get("ingress") or [])
        if any(r.get("hostname") == hostname for r in ingress):
            self._save(config, [r for r in ingress if r.get("hostname") != hostname])
        target = f"{self.tunnel}.cfargotunnel.com"
        for record in self._call("GET", f"/zones/{self.zone}/dns_records", params={"type": "CNAME", "name": hostname}) or []:
            if record.get("content") == target:
                self._call("DELETE", f"/zones/{self.zone}/dns_records/{record['id']}")
