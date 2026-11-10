"""The price book and quotes (docs/ARCHITECTURE.md, "Subscriptions and prices").

Every service has a monthly "from" price per branch. A quote for a selection (each service with its number of
branches, paid monthly or annually) applies, in this order:

1. branches, graduated like tax brackets: the first branch at the full price, the next ones cheaper by band
   (default: 2nd-5th -10%, 6th-10th -15%, 11th on -20%);
2. the bundle: more services, a larger discount on all of them (default: 2 services -10%, 3 -15%, 4 or more -20%);
3. the offer: a selection that is exactly one of the site's two offers, "recover" (Denial Recovery + Denial Insights)
   or "prevent" (Claim Auditor + Claim Check + Documentation & coding), takes that offer's own extra percentage
   (default 0: the bundle discount already applies; the owner raises it to make an offer the obvious choice);
4. paying a year ahead (default -15%).

The book is data the owner edits (`platform_settings["pricing"]`), never code: the numbers start the conversation and
the contract (`subscriptions.monthly_price`) settles it. Each service's monthly price is rounded to a whole unit
before anything is added up, so the lines, the total and twelve months of it always agree.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

from sqlalchemy.orm import Session

from rcm.db.models import PlatformSetting

KEY = "pricing"
SERVICES = ("recovery", "prior_auth", "claims", "documentation", "insights")
DEFAULT_BUNDLE = [(2, 10.0), (3, 15.0), (4, 20.0)]  # (services at least, % off)
DEFAULT_BRANCHES = [(2, 10.0), (6, 15.0), (11, 20.0)]  # (from this branch on, % off that branch)
DEFAULT_ANNUAL = 15.0
# the site's two offers (web/src/shared/products.ts OFFERS): recover what was denied, prevent the next denial
OFFERS: dict[str, tuple[str, ...]] = {"recover": ("recovery", "insights"), "prevent": ("prior_auth", "claims", "documentation")}


def _whole(amount: float) -> int:
    """Half up, like the web's Math.round (Python's round would take 1912.5 down to 1912)."""
    return math.floor(amount + 0.5)


class PricingError(ValueError):
    """The book or a selection cannot be priced (the message says why)."""


@dataclass
class PriceBook:
    currency: str = "SAR"
    prices: dict[str, float | None] = field(default_factory=lambda: dict.fromkeys(SERVICES))  # per branch per month
    bundle: list[tuple[int, float]] = field(default_factory=lambda: list(DEFAULT_BUNDLE))
    branches: list[tuple[int, float]] = field(default_factory=lambda: list(DEFAULT_BRANCHES))
    annual: float = DEFAULT_ANNUAL
    offers: dict[str, float] = field(default_factory=lambda: dict.fromkeys(OFFERS, 0.0))  # extra % off per offer

    def as_dict(self) -> dict:
        out = asdict(self)
        out["bundle"] = [list(b) for b in self.bundle]
        out["branches"] = [list(b) for b in self.branches]
        return out

    @classmethod
    def from_dict(cls, raw: dict | None) -> PriceBook:
        raw = raw or {}
        book = cls()
        book.currency = str(raw.get("currency") or "SAR")[:3].upper()
        prices = raw.get("prices") or {}
        book.prices = {s: (float(prices[s]) if prices.get(s) not in (None, "") else None) for s in SERVICES}
        book.bundle = _bands(raw.get("bundle"), DEFAULT_BUNDLE, "bundle")
        book.branches = _bands(raw.get("branches"), DEFAULT_BRANCHES, "branches")
        book.annual = _percent(raw.get("annual", DEFAULT_ANNUAL), "annual")
        offers = raw.get("offers") or {}
        book.offers = {name: _percent(offers.get(name, 0.0) or 0.0, f"the {name} offer") for name in OFFERS}
        for service, price in book.prices.items():
            if price is not None and price < 0:
                raise PricingError(f"the {service} price cannot be negative")
        return book


def _percent(value, what: str) -> float:
    try:
        pct = float(value)
    except (TypeError, ValueError) as exc:
        raise PricingError(f"{what}: a percentage is a number") from exc
    if not 0 <= pct < 100:
        raise PricingError(f"{what}: a percentage is between 0 and 99")
    return pct


def _bands(raw, default, what: str) -> list[tuple[int, float]]:
    if raw is None:
        return list(default)
    bands = []
    for item in raw:
        try:
            start, pct = int(item[0]), _percent(item[1], what)
        except (TypeError, ValueError, IndexError) as exc:
            raise PricingError(f"{what}: each band is [from, percent]") from exc
        if start < 2:
            raise PricingError(f"{what}: bands start at 2")
        bands.append((start, pct))
    bands.sort()
    if len({b[0] for b in bands}) != len(bands):
        raise PricingError(f"{what}: two bands start at the same number")
    return bands


def load(db: Session) -> PriceBook:
    row = db.get(PlatformSetting, KEY)
    return PriceBook.from_dict(row.value if row is not None else None)


def save(db: Session, book: PriceBook, by: str) -> None:
    row = db.get(PlatformSetting, KEY)
    if row is None:
        row = PlatformSetting(key=KEY, value={})
        db.add(row)
    row.value, row.updated_by = book.as_dict(), by


def _band_pct(bands: list[tuple[int, float]], n: int) -> float:
    """The discount for the n-th item (bands are sorted by their start)."""
    pct = 0.0
    for start, value in bands:
        if n >= start:
            pct = value
    return pct


def offer_of(services) -> str | None:
    """The offer a set of services is exactly, if any."""
    wanted = set(services)
    return next((name for name, members in OFFERS.items() if wanted == set(members)), None)


def offer_selection(offer: str, branches: int = 1) -> dict[str, int]:
    """An offer as a selection: each of its services for the same number of branches."""
    if offer not in OFFERS:
        raise PricingError(f"{offer} is not an offer")
    if branches < 1:
        raise PricingError("an offer covers at least one branch")
    return dict.fromkeys(OFFERS[offer], branches)


def quote(book: PriceBook, selection: dict[str, int], billing: str = "monthly") -> dict:
    """The price of some services, each for a number of branches: per service and in total, per month (an annual
    payment is twelve of those months)."""
    chosen = {s: int(n) for s, n in selection.items() if int(n or 0) > 0}
    if not chosen:
        raise PricingError("choose at least one service")
    unknown = [s for s in chosen if s not in SERVICES]
    if unknown:
        raise PricingError(f"{unknown[0]} is not a service")
    missing = [s for s in chosen if book.prices.get(s) is None]
    if missing:
        raise PricingError(f"the price book has no price for {missing[0]} yet")
    bundle_pct = _band_pct(book.bundle, len(chosen))
    offer = offer_of(chosen)
    offer_pct = book.offers.get(offer, 0.0) if offer else 0.0
    annual_pct = book.annual if billing == "annual" else 0.0
    lines, list_total, net_total = [], 0, 0
    for service, branches in chosen.items():
        price = float(book.prices[service] or 0.0)
        listed = _whole(price * branches)
        after_branches = sum(price * (1 - _band_pct(book.branches, n) / 100) for n in range(1, branches + 1))
        net = _whole(after_branches * (1 - bundle_pct / 100) * (1 - offer_pct / 100) * (1 - annual_pct / 100))
        lines.append({"service": service, "branches": branches, "price_from": price, "list_monthly": listed,
                      "branches_saving": _whole(price * branches - after_branches), "net_monthly": net})
        list_total += listed
        net_total += net
    months = 12 if billing == "annual" else 1
    return {"currency": book.currency, "billing": billing, "lines": lines, "bundle_pct": bundle_pct,
            "offer": offer, "offer_pct": offer_pct, "annual_pct": annual_pct, "list_monthly": list_total, "net_monthly": net_total,
            "saving_monthly": list_total - net_total, "due_per_period": net_total * months}
