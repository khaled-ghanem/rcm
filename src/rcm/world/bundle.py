"""The world folder: everything about one world, readable without the database.

    data/world/<world_id>/
      manifest.json      what the world is (config, source, sizes, file hashes, where it was written)
      world.json.gz      the whole world, truth included (contracts not on file, document facts, missed defects)
      case_bank.json     the answer key, one case per claim with a cut item, split dev / test / sealed
      validation.md      the validation report (also validation.json)

Only the evaluation harness reads this folder. The recovery agent's tools read the tenant's tables, never these files,
so nothing here can leak into an appeal.
"""

from __future__ import annotations

import gzip
import hashlib
import json
from dataclasses import asdict, fields
from datetime import UTC, date, datetime
from pathlib import Path

from rcm.world.contracts import Clause, PriceRow, WorldContract
from rcm.world.documents import WorldDocument
from rcm.world.synthetic import (
    WORLD_VERSION,
    World,
    WorldClaim,
    WorldConfig,
    WorldDecision,
    WorldItem,
    WorldMember,
    WorldPA,
)

FILES = ("manifest.json", "world.json.gz", "case_bank.json", "validation.md", "validation.json")


def _jsonable(value):
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(type(value).__name__)


def world_to_dict(world: World) -> dict:
    return {
        "world_id": world.world_id, "version": WORLD_VERSION, "config": asdict(world.config), "source": world.source,
        "payers": world.payers, "contracts_on_file": world.contracts_on_file, "settings_on_file": world.settings_on_file,
        "contracts": {p: {**{f.name: getattr(c, f.name) for f in fields(c) if f.name not in ("clauses", "prices")},
                          "clauses": [asdict(x) for x in c.clauses], "prices": [asdict(x) for x in c.prices]}
                      for p, c in world.contracts.items()},
        "members": [asdict(m) for m in world.members], "pas": [asdict(p) for p in world.pas],
        "claims": [asdict(c) for c in world.claims], "undetected": world.undetected, "hidden_pas": world.hidden_pas,
    }


def _d(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _day(value: str) -> date:
    return date.fromisoformat(value)


def world_from_dict(data: dict) -> World:
    cfg = dict(data["config"])
    for key in ("contract_start", "contract_end", "price_change_on"):
        cfg[key] = _d(cfg[key])
    contracts = {}
    for payer, c in data["contracts"].items():
        contracts[payer] = WorldContract(
            reference=c["reference"], payer=c["payer"], title=c["title"], effective_from=_day(c["effective_from"]),
            effective_to=_d(c["effective_to"]), terms=c["terms"], clauses=[Clause(**x) for x in c["clauses"]],
            prices=[PriceRow(x["service_code"], x["service_name"], x["price"], _day(x["effective_from"]), _d(x["effective_to"]))
                    for x in c["prices"]],
        )
    members = [WorldMember(m["member_key"], m["payer"], m["policy_class"], _day(m["policy_start"]), _day(m["policy_end"]))
               for m in data["members"]]
    pas = [WorldPA(**{**p, "decided_on": _day(p["decided_on"]), "valid_until": _day(p["valid_until"])}) for p in data["pas"]]
    claims = []
    for c in data["claims"]:
        claims.append(WorldClaim(**{
            **c, "service_date": _day(c["service_date"]), "submitted_on": _day(c["submitted_on"]),
            "items": [WorldItem(**i) for i in c["items"]],
            "decisions": [WorldDecision(**{**d, "decided_on": _day(d["decided_on"])}) for d in c["decisions"]],
            "documents": [WorldDocument(**d) for d in c["documents"]],
        }))
    return World(data["world_id"], WorldConfig(**cfg), data["source"], data["payers"], contracts,
                 data["contracts_on_file"], data["settings_on_file"], members, pas, claims, undetected=data["undetected"],
                 hidden_pas=data.get("hidden_pas", []))


def save_world(world: World, root: Path, report: dict, report_md: str, written_to: dict | None = None) -> Path:
    folder = Path(root) / world.world_id
    folder.mkdir(parents=True, exist_ok=True)
    with gzip.open(folder / "world.json.gz", "wt", encoding="utf-8") as fh:
        json.dump(world_to_dict(world), fh, default=_jsonable)
    bank = {"world_id": world.world_id, "version": WORLD_VERSION, "cases": world.cases}
    (folder / "case_bank.json").write_text(json.dumps(bank, ensure_ascii=False, indent=1, default=_jsonable), "utf-8")
    (folder / "validation.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=_jsonable), "utf-8")
    (folder / "validation.md").write_text(report_md, "utf-8")
    manifest = {
        "world_id": world.world_id, "version": WORLD_VERSION, "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "config": asdict(world.config), "source": world.source, "size": report.get("size", {}),
        "written_to": written_to or {},
        "sha256": {name: hashlib.sha256((folder / name).read_bytes()).hexdigest() for name in FILES if name != "manifest.json"},
    }
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=1, default=_jsonable), "utf-8")
    return folder


def load_world(folder: Path) -> World:
    """The world and its answer key, as saved by `save_world`."""
    folder = Path(folder)
    with gzip.open(folder / "world.json.gz", "rt", encoding="utf-8") as fh:
        world = world_from_dict(json.load(fh))
    world.cases = json.loads((folder / "case_bank.json").read_text("utf-8"))["cases"]
    return world
