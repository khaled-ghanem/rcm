"""Network ranges per branch: which addresses a hospital's people and keys may come from (docs/SECURITY.md).

Off by default. A hospital (or the owner) sets ranges on its branches and a mode:

    off       nothing is checked
    monitor   nothing is refused; what would be refused is written to the audit log (once an hour per person/address)
    enforce   a call from outside the person's (or key's) branches' ranges gets 403 `network_blocked`

A person limited to some branches may come from those branches' ranges; a person on all branches, from any branch's.
A key bound to a branch, from that branch's; otherwise from any branch's. A branch without ranges adds none (to let
people work from home, add a branch for the VPN's address). Teriaq's owner, support sessions and the demo are not
checked here. The address is the one our proxy reports (nginx overwrites X-Forwarded-For), never one a client writes.
"""

from __future__ import annotations

import ipaddress
import time
from collections.abc import Iterable
from dataclasses import dataclass

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from rcm.db.models import ApiKey, AuditLog, Site, Tenant, UserAccount

MODES = ("off", "monitor", "enforce")
CACHE_SECONDS = 60.0
MONITOR_EVERY = 3600.0  # one audit row per person and address an hour in monitor mode

Network = ipaddress.IPv4Network | ipaddress.IPv6Network


class RangeError(ValueError):
    pass


def normalise(ranges: Iterable[str]) -> list[str]:
    """CIDR ranges as the canonical network ("10.1.2.3/16" -> "10.1.0.0/16"); a bare address is one host. Dotted quads
    only for IPv4 (no shorthand like "10.1"), duplicates dropped, order kept."""
    out: list[str] = []
    for raw in ranges:
        text = str(raw).strip()
        if not text:
            continue
        host = text.split("/", 1)[0]
        if ":" not in host and host.count(".") != 3:
            raise RangeError(f"{text!r} is not an address range (e.g. 10.20.0.0/16)")
        try:
            net = ipaddress.ip_network(text, strict=False)
        except ValueError as exc:
            raise RangeError(f"{text!r} is not an address range (e.g. 10.20.0.0/16)") from exc
        if net.prefixlen == 0:
            raise RangeError(f"{text!r} would allow every address")
        if str(net) not in out:
            out.append(str(net))
    return out


def address(value: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    if not value:
        return None
    try:
        ip = ipaddress.ip_address(value.strip())
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:  # ::ffff:10.1.2.3 is 10.1.2.3
        return ip.ipv4_mapped
    return ip


def client_ip(request: Request) -> str | None:
    """The caller's address as our proxy reported it (uvicorn applied X-Forwarded-For from trusted proxies only)."""
    return request.client.host if request.client else None


def covered(ip: str | None, networks: Iterable[Network]) -> bool:
    addr = address(ip)
    return addr is not None and any(addr in net for net in networks if addr.version == net.version)


@dataclass(frozen=True)
class Policy:
    mode: str
    sites: dict[int, tuple[Network, ...]]  # active branch id -> its ranges

    def allowed(self, site_ids: list[int] | None) -> tuple[Network, ...]:
        chosen = self.sites if site_ids is None else {i: n for i, n in self.sites.items() if i in site_ids}
        return tuple(net for nets in chosen.values() for net in nets)


def mode_of(config: dict | None) -> str:
    mode = ((config or {}).get("network") or {}).get("mode", "off")
    return mode if mode in MODES else "off"


def load_policy(db: Session, tenant_id: str) -> Policy:
    tenant = db.get(Tenant, tenant_id)
    sites = db.scalars(select(Site).where(Site.tenant_id == tenant_id, Site.active.is_(True))).all()
    return Policy(mode=mode_of(tenant.config_json if tenant else None),
                  sites={s.id: tuple(ipaddress.ip_network(r) for r in (s.ip_ranges or [])) for s in sites})


_cache: dict[tuple[str, str], tuple[float, object]] = {}
_monitored: dict[tuple[str, str, str], float] = {}


def clear_cache() -> None:
    _cache.clear()


def _cached(kind: str, key: str, load):
    hit = _cache.get((kind, key))
    if hit is None or time.monotonic() - hit[0] > CACHE_SECONDS:
        hit = (time.monotonic(), load())
        _cache[(kind, key)] = hit
    return hit[1]


def _person_sites(db: Session, username: str) -> list[int] | None:
    listed = db.scalar(select(UserAccount.sites).where(UserAccount.username == username))
    return [int(i) for i in listed] if isinstance(listed, list) else None


def _key_site(db: Session, prefix: str) -> list[int] | None:
    site = db.scalar(select(ApiKey.site_id).where(ApiKey.prefix == prefix, ApiKey.revoked_at.is_(None)))
    return [site] if site is not None else None


def check(request: Request, user) -> None:
    """Refuse (enforce) or note (monitor) a call from outside the caller's branches' ranges."""
    from rcm.api.security import ApiError  # the security module imports this one

    platform = request.app.state.settings.platform_tenant
    if user.tenant_id == platform or user.support or user.user_id.startswith("demo:"):
        return
    sessions: sessionmaker[Session] = request.app.state.sessions
    policy: Policy = _cached("policy", user.tenant_id, lambda: _load(sessions, user.tenant_id))
    if policy.mode == "off":
        return
    if getattr(user, "key_id", None) is not None:
        site_ids = [user.site_id] if user.site_id is not None else None
    elif user.user_id.startswith("key:"):
        prefix = user.user_id.split(":", 1)[1]
        site_ids = _cached("key", prefix, lambda: _with(sessions, lambda db: _key_site(db, prefix)))
    else:
        site_ids = _cached("person", user.user_id, lambda: _with(sessions, lambda db: _person_sites(db, user.user_id)))
    ip = client_ip(request)
    if covered(ip, policy.allowed(site_ids)):
        return
    if policy.mode == "enforce":
        raise ApiError(403, "network_blocked", "Your organization allows sign-in only from its branches' networks",
                       [{"address": ip}])
    seen = (user.tenant_id, user.user_id, ip or "")
    if time.monotonic() - _monitored.get(seen, 0.0) > MONITOR_EVERY:  # monitor: note it, at most hourly
        _monitored[seen] = time.monotonic()
        with sessions() as db:
            db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="network_would_block",
                            object_type="network", object_id=user.tenant_id, ip=ip))
            db.commit()


def _load(sessions: sessionmaker[Session], tenant_id: str) -> Policy:
    with sessions() as db:
        return load_policy(db, tenant_id)


def _with(sessions: sessionmaker[Session], read):
    with sessions() as db:
        return read(db)


def would_lock_out(db: Session, tenant_id: str, username: str, ip: str | None, mode: str,
                   sites: dict[int, list[str]] | None = None) -> bool:
    """True when saving `mode` (and, if given, the branches' new ranges) would refuse this admin's own address."""
    if mode != "enforce":
        return False
    policy = load_policy(db, tenant_id)
    ranges = dict(policy.sites)
    for site_id, cidrs in (sites or {}).items():
        ranges[site_id] = tuple(ipaddress.ip_network(r) for r in cidrs)
    return not covered(ip, Policy(mode, ranges).allowed(_person_sites(db, username)))
