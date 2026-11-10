"""An organization's security settings as the admin console and the sign-in steps show them (network, support, MFA).

Here, not in the admin routes, so the sign-in pieces Control uses (rcm.api.mfa_routes) need no product route.
"""

from __future__ import annotations

from sqlalchemy import select

from rcm.admin import mfa, network, support
from rcm.db.models import Tenant, UserAccount


def settings_payload(tenant: Tenant, db=None, mfa_on: bool = True) -> dict:
    """The hospital's security settings; with a database session also how many people use two-step sign-in (and how
    many who must have not set it up yet; `mfa_on` is the server's switch)."""
    support_cfg = (tenant.config_json or {}).get("support") or {}
    out: dict[str, dict] = {"network": {"mode": network.mode_of(tenant.config_json)},
           "support": {"allowed": bool(support_cfg.get("allowed")), "until": support_cfg.get("until"),
                       "open_now": support.allowed_now(tenant.config_json)},
           "mfa": {"policy": mfa.policy_of(tenant.config_json)}}
    if db is not None:
        people = db.scalars(select(UserAccount).where(UserAccount.tenant_id == tenant.id,
                                                      UserAccount.active.is_(True))).all()
        out["mfa"].update({"people": len(people), "enabled": sum(1 for p in people if mfa.enabled(p)),
                           "missing": sum(1 for p in people if not mfa.enabled(p)
                                          and mfa.required(p, tenant.config_json, mfa_on))})
    return out
