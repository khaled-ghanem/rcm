"""Where each service runs on the main server: its loopback ports, memory, public hostname and web build.

One deployment per service, shared by every client of it (MASTER_PLAN.md, "Target architecture"). Recovery and
Insights have their own hosts, served by the service's nginx (web port); the three APIs sit behind one gateway at
api.teriaqhealth.com, each under its own prefix (docs/ARCHITECTURE.md, "Service split"). The same table is written in
scripts/server/teriaq-action (provision writes deployment.env from it) and in docker/deployments/gateway/nginx.conf;
tests/unit/server/test_deployment_templates.py checks that the three agree.
"""

from __future__ import annotations

from dataclasses import dataclass

DOMAIN = "teriaqhealth.com"
GATEWAY_HOST = f"api.{DOMAIN}"
GATEWAY_PORT = 8190
ROOT = "/srv/teriaq"


@dataclass(frozen=True)
class Slot:
    service: str
    api_port: int
    memory: str
    hostname: str  # the public host: its own for recovery and insights, the gateway's for the APIs
    web_port: int | None = None  # recovery and insights: the nginx that serves the pages and /v1
    web_mode: str | None = None  # the web build (npm run build:<mode>)
    prefix: str | None = None  # the APIs: the path under the gateway

    @property
    def folder(self) -> str:
        return f"{ROOT}/{self.service}"

    @property
    def project(self) -> str:
        return "teriaq-" + self.service.replace("_", "-")

    @property
    def origin_port(self) -> int:
        """What cloudflared reaches for this hostname: the service's nginx, or the gateway."""
        return self.web_port if self.web_port is not None else GATEWAY_PORT


SLOTS: dict[str, Slot] = {
    "recovery": Slot("recovery", 8111, "1600m", f"recovery.{DOMAIN}", 8211, "recovery"),
    "insights": Slot("insights", 8112, "900m", f"insights.{DOMAIN}", 8212, "insights"),
    "prior_auth": Slot("prior_auth", 8113, "1200m", GATEWAY_HOST, prefix="/prior-auth/"),
    "claims": Slot("claims", 8114, "1000m", GATEWAY_HOST, prefix="/claims/"),
    "documentation": Slot("documentation", 8115, "900m", GATEWAY_HOST, prefix="/documentation/"),
}
SERVICES = tuple(SLOTS)
API_SERVICES = tuple(s for s, slot in SLOTS.items() if slot.prefix)


def deployment_env(service: str, root: str = ROOT) -> dict[str, str]:
    """The non-secret variables of a service's deployment.env (what teriaq-action writes at provision)."""
    slot = SLOTS[service]
    values = {"RCM_DEPLOYMENT_NAME": slot.project, "RCM_SERVICE": service, "RCM_PRODUCT_PROFILE": service,
              "RCM_SERVICE_DIR": f"{root}/{service}", "RCM_API_PORT": str(slot.api_port), "RCM_API_MEMORY": slot.memory,
              "RCM_HOSTNAME": slot.hostname}
    if slot.web_port is not None:
        values.update(RCM_WEB_PORT=str(slot.web_port), RCM_WEB_MODE=str(slot.web_mode), COMPOSE_PROFILES="web")
    return values
