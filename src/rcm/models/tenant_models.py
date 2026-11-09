"""A hospital's own models (docs/services/prior_auth.md, "Per-hospital models"): a candidate trained on the hospital's history, compared with the general
model on the hospital's own latest months, and served only if it is better.

Aliases per model (full, no_clinical, reason): `candidate@<tenant>` (the last one trained), `production@<tenant>`
(served; rcm.models.service routes the hospital to it) and `previous_production@<tenant>` (for a rollback). The
comparison is written next to the registry, in `<registry>/tenants/<tenant>/report-<version>.json`, without patient
data (aggregate metrics only).

The promotion gate: enough held-out lines, a PR-AUC gain over the general model on the same lines, and calibration no
worse than allowed. The owner promotes from the console (or the training script with --promote); a rollback puts the
previous version back, or the general model when there is none.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rcm.models.reason import MODEL_NAME as REASON_NAME
from rcm.models.registry import Registry

HEADS = ("full", "no_clinical")
MODELS = (*HEADS, REASON_NAME)


@dataclass(frozen=True)
class Gate:
    min_lines: int = 5000  # held-out lines the comparison needs to mean anything
    min_gain: float = 0.01  # PR-AUC the candidate must add over the general model
    max_ece: float = 0.05  # the candidate's calibration error may not exceed this ...
    max_ece_loss: float = 0.01  # ... nor the general model's by more than this


def alias(tenant_id: str, kind: str = "production") -> str:
    return f"{kind}@{tenant_id}"


def judge(candidate: dict[str, float], general: dict[str, float], n: int, gate: Gate = Gate()) -> tuple[bool, list[str]]:
    """Whether the candidate may replace the general model for this hospital, and why not when it may not."""
    reasons = []
    if n < gate.min_lines:
        reasons.append(f"only {n} held-out lines (needs {gate.min_lines})")
    gain = candidate["pr_auc"] - general["pr_auc"]
    if gain < gate.min_gain:
        reasons.append(f"PR-AUC gain {gain:+.4f} is below {gate.min_gain}")
    if candidate["ece"] > gate.max_ece:
        reasons.append(f"calibration error {candidate['ece']:.4f} is above {gate.max_ece}")
    if candidate["ece"] > general["ece"] + gate.max_ece_loss:
        reasons.append("calibration is worse than the general model's")
    return not reasons, reasons


def report_dir(registry: Registry, tenant_id: str) -> Path:
    return Path(registry.root) / "tenants" / tenant_id


def write_report(registry: Registry, tenant_id: str, report: dict[str, Any]) -> Path:
    folder = report_dir(registry, tenant_id)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"report-{report['candidate']['full']}.json"
    path.write_text(json.dumps(report, indent=2, default=float), encoding="utf-8")
    return path


def latest_report(registry: Registry, tenant_id: str) -> dict[str, Any] | None:
    folder = report_dir(registry, tenant_id)
    reports = sorted(folder.glob("report-*.json")) if folder.is_dir() else []
    return json.loads(reports[-1].read_text(encoding="utf-8")) if reports else None


def versions(registry: Registry, tenant_id: str, kind: str) -> dict[str, str] | None:
    """The versions an alias points to for this hospital, by model; None unless both heads have it."""
    found = {m: registry.aliases(m).get(alias(tenant_id, kind)) for m in MODELS}
    if not all(found[h] for h in HEADS):
        return None
    return {m: v for m, v in found.items() if v}


def status(registry: Registry, tenant_id: str) -> dict[str, Any]:
    production = versions(registry, tenant_id, "production")
    return {"own": production is not None, "production": production,
            "candidate": versions(registry, tenant_id, "candidate"),
            "previous": versions(registry, tenant_id, "previous_production"),
            "report": latest_report(registry, tenant_id)}


def promote(registry: Registry, tenant_id: str) -> dict[str, str]:
    """Serve the candidate; the version it replaces becomes `previous_production`. Raises ValueError without one."""
    candidate = versions(registry, tenant_id, "candidate")
    if candidate is None:
        raise ValueError("no candidate model for this hospital")
    current = versions(registry, tenant_id, "production")
    for model, version in candidate.items():
        if current and current.get(model):
            registry.set_alias(model, current[model], alias(tenant_id, "previous_production"))
        registry.set_alias(model, version, alias(tenant_id))
    if REASON_NAME not in candidate:  # a candidate without a reason model must not keep serving an older one
        registry.remove_alias(REASON_NAME, alias(tenant_id))
    return candidate


def rollback(registry: Registry, tenant_id: str) -> dict[str, str] | None:
    """Back to the previous own version, or to the general model when there is none (returns what serves now)."""
    previous = versions(registry, tenant_id, "previous_production")
    for model in MODELS:
        registry.remove_alias(model, alias(tenant_id))
        if previous and previous.get(model):
            registry.set_alias(model, previous[model], alias(tenant_id))
            registry.remove_alias(model, alias(tenant_id, "previous_production"))
    return previous


def new_report(tenant_id: str, candidate: dict[str, str], general: dict[str, str], n: int,
               cand_metrics: dict[str, float], gen_metrics: dict[str, float], gate: Gate = Gate()) -> dict[str, Any]:
    passed, reasons = judge(cand_metrics, gen_metrics, n, gate)
    return {"tenant_id": tenant_id, "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "candidate": candidate, "general": general, "held_out_lines": n,
            "candidate_metrics": cand_metrics, "general_metrics": gen_metrics,
            "passed": passed, "reasons": reasons, "gate": asdict(gate)}
