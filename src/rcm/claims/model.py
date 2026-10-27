"""The decomposed claims-denial model: one head per reason family, each on its own mechanism columns.

    P(item paid in full) = product over heads of (1 - p_head);  P(cut) = 1 - that;  the largest head names the reason.

Heads and their columns (`HEADS`) come from `claims.context`; none sees payer or service identity, so what a head
learns on the synthetic world is a mechanism that transfers to a client's contracts. Each head records its provenance:
`synthetic` (trained on the world), and the necessity head's main signal (`mn_rate`) is the payer's own history, which
on the world is drawn from the real prior-authorization data (`transferred`). When a client's answered claims exist,
each head is retrained on them and switches to `real` once it beats the synthetic version on the client's held-out
months (the readiness gate in the architecture document).

Saved as models/registry/claims/<version>/{heads.joblib, metadata.json, metrics.json} with aliases (latest, production).
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, roc_auc_score

from rcm.claims.context import ItemContext
from rcm.recovery_agent.intake import read_code

HEADS: dict[str, dict] = {
    "authorization": {"codes": ("BE-1-4", "BE-1-5", "AD-2-6"),
                      "columns": ("pa_needed", "pa_linked", "pa_unlinked", "pa_expired", "pa_qty_short", "emergency",
                                  "has_pa_category")},
    "billing": {"codes": ("BE-1-3", "BE-1-6"), "columns": ("price_known", "price_ratio", "price_changed")},
    "coverage": {"codes": ("CV-1-4", "CV-2-1", "AD-2-3"), "columns": ("member_covered", "excluded", "not_covered_rate")},
    "administrative": {"codes": ("AD-2-4", "AD-2-5", "CV-1-9"),
                       "columns": ("days_left_to_file", "filing_window_known", "duplicate_same_day", "repeat_within_days",
                                   "followup_within_window")},
    "documentation": {"codes": ("SE",), "columns": ("required_docs_missing", "required_docs_count")},
    "necessity": {"codes": ("MN",), "columns": ("mn_rate", "justified_in_attachments", "justified_in_record", "pa_linked",
                                                "emergency")},
}
PROVENANCE = {h: "synthetic" for h in HEADS} | {"necessity": "synthetic + transferred (mn_rate from history)"}


def trained_on_real_claims() -> bool:
    """Whether the heads learned from an organization's own answered claims. Until then (the synthetic world) the
    check shows no risk number at all (docs/service_review.md: real numbers only), only the rules' problems."""
    return not any(p.startswith("synthetic") for p in PROVENANCE.values())
MIN_POSITIVES = 20
PARAMS: dict[str, Any] = {"n_estimators": 200, "learning_rate": 0.05, "num_leaves": 15, "min_child_samples": 20, "verbose": -1,
          "random_state": 42}


def head_of(code: str | None) -> str | None:
    if not code:
        return None
    for name, spec in HEADS.items():
        if any(code == c or code.startswith(c + "-") or (len(c) == 2 and code.startswith(c)) for c in spec["codes"]):
            return name
    return None


def frame(contexts: list[ItemContext]) -> pd.DataFrame:
    rows = []
    for c in contexts:
        row = c.as_row()
        row["has_pa_category"] = c.pa_category is not None
        row["required_docs_count"] = len(c.required_docs)
        rows.append(row)
    df = pd.DataFrame(rows)
    for spec in HEADS.values():
        for col in spec["columns"]:
            df[col] = pd.to_numeric(df[col].map(lambda v: np.nan if v is None else float(v)), errors="coerce")
    return df


@dataclass
class ClaimsModel:
    heads: dict[str, Any]  # head -> fitted LGBMClassifier, or a float base rate when it had too few denials
    version: str
    metadata: dict = field(default_factory=dict)
    metrics: dict = field(default_factory=dict)

    def predict(self, contexts: list[ItemContext]) -> list[dict]:
        if not contexts:
            return []
        df = frame(contexts)
        per_head = {}
        for name, model in self.heads.items():
            cols = list(HEADS[name]["columns"])
            per_head[name] = (np.full(len(df), float(model)) if isinstance(model, float)
                              else model.predict_proba(df[cols])[:, 1])
        out = []
        for i, c in enumerate(contexts):
            risks = {h: round(float(p[i]), 4) for h, p in per_head.items()}
            p_paid = math.prod(1 - r for r in risks.values())
            top = max(risks, key=lambda h: risks[h])
            out.append({"seq": c.seq, "p_cut": round(1 - p_paid, 4), "reason": top if risks[top] >= 0.05 else None,
                        "heads": risks, "provenance": {h: PROVENANCE[h] for h in risks}})
        return out

    def save(self, root: Path) -> Path:
        folder = Path(root) / "claims" / self.version
        folder.mkdir(parents=True, exist_ok=True)
        joblib.dump(self.heads, folder / "heads.joblib")
        (folder / "metadata.json").write_text(json.dumps(self.metadata, indent=1, default=str), "utf-8")
        (folder / "metrics.json").write_text(json.dumps(self.metrics, indent=1, default=str), "utf-8")
        aliases = folder.parent / "aliases.json"
        current = json.loads(aliases.read_text()) if aliases.exists() else {}
        current.update(latest=self.version, production=self.version)
        aliases.write_text(json.dumps(current, indent=2), "utf-8")
        return folder

    @classmethod
    def load(cls, root: Path, alias: str = "production") -> ClaimsModel:
        base = Path(root) / "claims"
        version = json.loads((base / "aliases.json").read_text())[alias]
        folder = base / version
        return cls(joblib.load(folder / "heads.joblib"), version, json.loads((folder / "metadata.json").read_text()),
                   json.loads((folder / "metrics.json").read_text()))


def labels(decisions: list[dict]) -> tuple[int, str | None]:
    """(cut, head) of an item's first decision; the head is None when the reason cannot be read."""
    d = decisions[0]
    if d["outcome"] == "approved":
        return 0, None
    codes = [c for c in d.get("reason_codes") or []]
    code = codes[0] if codes else read_code(d.get("remark"))
    return 1, head_of(code)


def train(df: pd.DataFrame, train_mask: np.ndarray, test_mask: np.ndarray, source: dict) -> ClaimsModel:
    """df: `frame()` columns plus `cut` and `head` (labels)."""
    heads: dict[str, Any] = {}
    metrics: dict = {"heads": {}}
    test_probs = {}
    for name, spec in HEADS.items():
        cols = list(spec["columns"])
        y = ((df["cut"] == 1) & (df["head"] == name)).astype(int).to_numpy()
        known = (df["cut"] == 0) | df["head"].notna()  # a cut whose reason cannot be read teaches no head
        fit = train_mask & known.to_numpy()
        positives = int(y[fit].sum())
        if positives < MIN_POSITIVES:
            heads[name] = float(y[fit].mean()) if fit.any() else 0.0
        else:
            model = lgb.LGBMClassifier(**PARAMS)
            model.fit(df.loc[fit, cols], y[fit])
            heads[name] = model
        p = (np.full(int(test_mask.sum()), float(heads[name])) if isinstance(heads[name], float)
             else heads[name].predict_proba(df.loc[test_mask, cols])[:, 1])
        test_probs[name] = p
        yt = y[test_mask]
        metrics["heads"][name] = {"train_positives": positives, "test_positives": int(yt.sum()),
                                  "test_auc": _auc(yt, p), "test_pr_auc": _ap(yt, p), "provenance": PROVENANCE[name]}
    combined = 1 - np.prod([1 - p for p in test_probs.values()], axis=0)
    yc = df.loc[test_mask, "cut"].to_numpy()
    metrics["combined"] = {"test_items": int(test_mask.sum()), "test_cut_rate": round(float(yc.mean()), 4),
                           "test_auc": _auc(yc, combined), "test_pr_auc": _ap(yc, combined),
                           "brier": round(float(np.mean((combined - yc) ** 2)), 4)}
    every = sorted({c for spec in HEADS.values() for c in spec["columns"]})
    single = lgb.LGBMClassifier(**PARAMS).fit(df.loc[train_mask, every], df.loc[train_mask, "cut"])
    ps = np.asarray(single.predict_proba(df.loc[test_mask, every]))[:, 1]
    metrics["single_model"] = {"test_auc": _auc(yc, ps), "test_pr_auc": _ap(yc, ps)}
    version = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    metadata = {"version": version, "heads": {h: list(s["columns"]) for h, s in HEADS.items()}, "provenance": PROVENANCE,
                "source": source, "params": PARAMS, "created_at": datetime.now(UTC).isoformat(timespec="seconds")}
    return ClaimsModel(heads, version, metadata, metrics)


def _auc(y, p) -> float | None:
    return round(float(roc_auc_score(y, p)), 4) if 0 < y.sum() < len(y) else None


def _ap(y, p) -> float | None:
    return round(float(average_precision_score(y, p)), 4) if 0 < y.sum() < len(y) else None
