"""The world validation report: what is real, what is assumed, how the world compares with the export, and the checks.

Written with every world (`validation.md` and `validation.json` in the world folder). Real-data columns come from
`BasePopulation.real`; world columns are computed from the generated claims (companion claims, which exist only to be
pointed at, are left out of the comparisons).
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
from statistics import median

import numpy as np

from rcm.localize.glossary import PAYERS as PAYER_NAMES_AR
from rcm.world.checks import CHECKS
from rcm.world.mechanisms import MECHANISMS
from rcm.world.synthetic import DEFAULT_RATES, WORLD_VERSION, World

LIMITATIONS = (
    "Outpatient and emergency encounters only; inpatient claims (DRG) are not simulated.",
    "Contracts are generated: terms come from assumed ranges, prices from the real export. Their reference starts "
    "with SYN- and their first clause says they are not the payer's real contract; they exist only in the sandbox tenant.",
    "Clinical documents are English templates around the real complaint line, diagnoses and services; the facts that "
    "decide an appeal are written by template so the answer key is exact.",
    "One round of adjudication. Later rounds (the payer's answer to a resubmission or a dispute) belong to the simulated "
    "payer of the evaluation harness.",
    "Mechanism rates other than medical necessity are assumptions; replace them with a client's real denial mix.",
)


def _quantiles(values: list[float]) -> dict:
    if not values:
        return {"median": None, "p90": None}
    return {"median": round(float(median(values)), 2), "p90": round(float(np.quantile(values, 0.9)), 2)}


def build_report(world: World, base_real: dict, problems: list[str]) -> dict:
    cfg = world.config
    main = [c for c in world.claims if not c.companion_of]
    items = [(c, i) for c in main for i in c.items]
    issues = [(case, i) for case in world.cases for i in case["issues"]]
    category = Counter(i.service_category for _c, i in items)
    unit: defaultdict[str, list[float]] = defaultdict(list)
    for _c, i in items:
        unit[i.service_category].append(i.unit_price)
    reviewed: defaultdict[str, list[int]] = defaultdict(lambda: [0, 0])  # payer -> [MN-reviewed without approval, MN denials]
    for c, i in items:
        if i.mn_documented is not None and not i.needs_pa:
            reviewed[c.payer][0] += 1
            reviewed[c.payer][1] += i.mechanism in ("necessity_documented", "necessity_undocumented")
    by_mech: dict[str, dict] = {}
    for case, i in issues:
        row = by_mech.setdefault(i["mechanism"], {"issues": 0, "cases": set(), "at_stake": 0.0, "recoverable": 0,
                                                   "payer_error": 0, "free_text": 0, "on_file": 0})
        row["issues"] += 1
        row["cases"].add(case["case_id"])
        row["at_stake"] += i["at_stake"]
        row["recoverable"] += i["recoverable"]
        row["payer_error"] += i["payer_error"]
        row["free_text"] += i["free_text"]
        row["on_file"] += i["winnable_with_file"]
    mechanisms = []
    for key, m in MECHANISMS.items():
        if key not in by_mech:
            continue
        row = by_mech[key]
        mechanisms.append({
            "mechanism": key, "family": m.family, "codes": list(m.codes), "route": m.route, "issues": row["issues"],
            "cases": len(row["cases"]), "at_stake": round(row["at_stake"], 2),
            "recoverable_share": round(row["recoverable"] / row["issues"], 3),
            "winnable_on_file_share": round(row["on_file"] / row["issues"], 3),
            "payer_error_share": round(row["payer_error"] / row["issues"], 3),
            "free_text_share": round(row["free_text"] / row["issues"], 3), "what": m.title,
        })
    coded = Counter(code for _case, i in issues for code in i["reason_codes"][:1])
    total_coded = sum(coded.values()) or 1
    payers = []
    for p in world.payers:
        contract = world.contracts[p]
        t = contract.terms
        payers.append({
            "payer": p, "name_ar": PAYER_NAMES_AR.get(p), "real_request_share": base_real.get("payer_request_share", {}).get(p),
            "world_claims": sum(1 for c in main if c.payer == p), "contract": contract.reference,
            "contract_on_file": p in world.contracts_on_file, "settings_on_file": p in world.settings_on_file,
            "pa_threshold_sar": t["pa_threshold_sar"], "filing_window_days": t["filing_window_days"],
            "resubmission_window_days": t["resubmission_window_days"], "dispute_window_days": t["dispute_window_days"],
            "pa_validity_days": t["pa_validity_days"], "exclusions": len(t["exclusions"]),
            "amended_services": len(t["amendment"]["services"]), "price_rows": len(contract.prices),
            "real_mn_rate": base_real.get("mn_rate_by_payer", {}).get(p),
            "world_mn_rate_without_approval": round(reviewed[p][1] / reviewed[p][0], 4) if reviewed[p][0] else None,
        })
    n_items = len(items) or 1
    claims_only = sum(1 for c in main if not any(i.needs_pa for i in c.items))
    totals = [sum(i.amount for i in c.items) for c in main]
    return {
        "world_id": world.world_id, "version": WORLD_VERSION, "generated_on": date.today().isoformat(),
        "source": world.source, "config": _config(cfg),
        "size": {
            "claims": len(main), "companion_claims": len(world.claims) - len(main), "items": len(items),
            "members": len(world.members), "approvals": len(world.pas),
            "documents": sum(len(c.documents) for c in world.claims), "cases": len(world.cases), "issues": len(issues),
            "cases_by_split": dict(Counter(c["split"] for c in world.cases)),
            "cases_by_difficulty": dict(Counter(c["difficulty"] for c in world.cases)),
            "undetected_defects": len(world.undetected),
        },
        "money": {
            "billed": round(sum(i.amount for _c, i in items), 2),
            "at_stake": round(sum(c["at_stake"] for c in world.cases), 2),
            "recoverable": round(sum(c["recoverable_amount"] for c in world.cases), 2),
        },
        "realism": {
            "category_share": {k: {"world": round(v / n_items, 4), "real": base_real.get("category_line_share", {}).get(k)}
                               for k, v in category.most_common()},
            "unit_price": {k: {"world": _quantiles(v), "real": base_real.get("unit_price_by_category", {}).get(k)}
                           for k, v in unit.items()},
            "items_per_claim": {"world": _quantiles([len(c.items) for c in main]), "real": base_real.get("items_per_request")},
            "claim_total": {"world": _quantiles(totals), "real": base_real.get("request_total")},
            "cut_item_share": round(sum(1 for _c, i in items if _c.decision(i.seq).outcome != "approved") / n_items, 4),
            "real_cut_rate_prior_auth": base_real.get("cut_rate"),
            "free_text_share": {"world": round(sum(i["free_text"] for _c, i in issues) / (len(issues) or 1), 4),
                                "real": base_real.get("free_text_share")},
            "claims_only_share": {"world": round(claims_only / (len(main) or 1), 4), "configured": cfg.claims_only_share},
            "first_codes": [{"code": k, "world": round(v / total_coded, 4), "real": base_real.get("reason_code_share", {}).get(k)}
                            for k, v in coded.most_common(15)],
        },
        "payers": payers,
        "mechanisms": mechanisms,
        "routes": dict(Counter(i["route"] for _case, i in issues)),
        "knowledge": {
            "cases_with_contract_on_file": sum(c["knowledge"]["contract_on_file"] for c in world.cases),
            "cases_without_contract_on_file": sum(not c["knowledge"]["contract_on_file"] for c in world.cases),
            "recoverable_issues": sum(i["recoverable"] for _c, i in issues),
            "recoverable_but_not_winnable_with_file": sum(i["recoverable"] and not i["winnable_with_file"] for _c, i in issues),
        },
        "checks": {"run": list(CHECKS), "problems": len(problems), "first_problems": problems[:20]},
        "limitations": list(LIMITATIONS),
    }


def _config(cfg) -> dict:
    out = {k: (v.isoformat() if isinstance(v, date) else v) for k, v in vars(cfg).items() if k != "rates"}
    out["rates"] = dict(cfg.rates)
    out["rates_changed_from_default"] = {k: v for k, v in cfg.rates.items() if DEFAULT_RATES.get(k) != v}
    return out


ASSUMPTIONS = (  # (config key, what it stands for); each is a guess until a client's data replaces it
    ("claims_only_share", "share of claims with no service under prior authorization"),
    ("payer_detection", "chance the payer catches a defect of the claim"),
    ("mn_scale", "MN denial rate of a claim service relative to the payer's real MN cut rate (prior authorization)"),
    ("mn_documented_share", "share of MN-reviewed services whose record documents the need"),
    ("mn_attached_factor", "MN denial chance when the justification was sent, relative to not sent"),
    ("mn_with_approval_factor", "MN denial chance of a service already approved, relative to one not approved"),
    ("attach_rate", "chance a document nobody required is sent with the claim"),
    ("free_text_share", "share of denials with free text and no code (real export: about 14.5%)"),
    ("arabic_remark_share", "share of free-text remarks written in Arabic"),
    ("contracts_on_file", "share of payers whose contract the admin uploaded"),
)


def render_markdown(report: dict) -> str:
    r = report
    lines = [f"# Synthetic world {r['world_id']}", "",
             f"Generated {r['generated_on']} by `ml/build_world.py` (world version {r['version']}). Source: "
             f"`{r['source'].get('path', '?')}` ({r['source'].get('eligible_lines', '?')} eligible lines of "
             f"{r['source'].get('rows', '?')}, {r['source'].get('first_date')} to {r['source'].get('last_date')}, "
             f"signature {r['source'].get('signature')}).", "",
             "**What is real:** payer names, departments, services, quantities, ICD codes, complaint lines, prices "
             "(median billed unit price per payer and service) and each payer's medical-necessity behaviour per service. "
             "**What is generated:** contracts and their terms, members, approvals, documents, injected defects and payer "
             "errors, and the decisions. Everything generated lives only in the sandbox tenant.", "",
             "## Size", "", "| | |", "|---|---|"]
    s = r["size"]
    lines += [f"| {k.replace('_', ' ')} | {v} |" for k, v in s.items()]
    m = r["money"]
    lines += [f"| billed SAR | {m['billed']:,.0f} |", f"| at stake SAR | {m['at_stake']:,.0f} |",
              f"| recoverable SAR | {m['recoverable']:,.0f} |", "",
              "## Payers (real names, generated contracts)", "",
              "| payer | Arabic | real share of requests | world claims | contract on file | PA threshold | filing / "
              "resubmission / dispute days | approval valid days | exclusions | amended prices | real MN rate | world MN "
              "rate (no approval) |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for p in r["payers"]:
        lines.append(f"| {p['payer']} | {p['name_ar'] or ''} | {_pct(p['real_request_share'])} | {p['world_claims']} | "
                     f"{'yes' if p['contract_on_file'] else 'no'} | {p['pa_threshold_sar']} | {p['filing_window_days']} / "
                     f"{p['resubmission_window_days']} / {p['dispute_window_days']} | {p['pa_validity_days']} | "
                     f"{p['exclusions']} | {p['amended_services']} | {_pct(p['real_mn_rate'])} | "
                     f"{_pct(p['world_mn_rate_without_approval'])} |")
    re_ = r["realism"]
    lines += ["", "## Compared with the export", "", "| measure | world | real |", "|---|---|---|"]
    for cat, v in re_["category_share"].items():
        lines.append(f"| share of items: {cat} | {_pct(v['world'])} | {_pct(v['real'])} |")
    for cat, v in re_["unit_price"].items():
        real = v["real"] or {}
        lines.append(f"| unit price {cat}, median / p90 SAR | {v['world']['median']} / {v['world']['p90']} | "
                     f"{_num(real.get('median'))} / {_num(real.get('p90'))} |")
    ipc, tot = re_["items_per_claim"], re_["claim_total"]
    lines += [f"| items per claim, median / p90 | {ipc['world']['median']} / {ipc['world']['p90']} | "
              f"{_num((ipc['real'] or {}).get('median'))} / {_num((ipc['real'] or {}).get('p90'))} |",
              f"| claim total SAR, median / p90 | {tot['world']['median']} / {tot['world']['p90']} | "
              f"{_num((tot['real'] or {}).get('median'))} / {_num((tot['real'] or {}).get('p90'))} |",
              f"| share of items cut | {_pct(re_['cut_item_share'])} | {_pct(re_['real_cut_rate_prior_auth'])} (prior "
              "authorization, not comparable) |",
              f"| denials with free text only | {_pct(re_['free_text_share']['world'])} | {_pct(re_['free_text_share']['real'])} |",
              f"| claims with no service under approval | {_pct(re_['claims_only_share']['world'])} | configured "
              f"{_pct(re_['claims_only_share']['configured'])} (the export cannot tell) |",
              "", "Items per claim are capped at the configured maximum and duplicate codes are merged, so they run "
              "lower than the export's requests.", "",
              "First reason code of coded denials (the world's mix follows the mechanism rates; only MN follows real data):",
              "", "| code | world | real (prior authorization) |", "|---|---|---|"]
    lines += [f"| {x['code']} | {_pct(x['world'])} | {_pct(x['real'])} |" for x in re_["first_codes"]]
    lines += ["", "## Mechanisms (the answer key)", "",
              "| mechanism | family | codes | route | issues | cases | at stake SAR | recoverable | winnable with what is "
              "on file | payer error | free text |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for x in r["mechanisms"]:
        lines.append(f"| {x['mechanism']} | {x['family']} | {', '.join(x['codes'])} | {x['route']} | {x['issues']} | "
                     f"{x['cases']} | {x['at_stake']:,.0f} | {_pct(x['recoverable_share'])} | "
                     f"{_pct(x['winnable_on_file_share'])} | {_pct(x['payer_error_share'])} | {_pct(x['free_text_share'])} |")
    lines += ["", "Routes: " + ", ".join(f"{k} {v}" for k, v in sorted(r["routes"].items(), key=lambda kv: -kv[1])), "",
              "Knowledge on file: " + ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in r["knowledge"].items()), "",
              "## Assumptions (no real data yet)", "", "| setting | value | meaning |", "|---|---|---|"]
    cfg = r["config"]
    lines += [f"| {k} | {cfg[k]} | {meaning} |" for k, meaning in ASSUMPTIONS]
    lines += ["", "Mechanism rates (chance per eligible unit, see `rcm/world/synthetic.py`): "
              + ", ".join(f"{k} {v}" for k, v in cfg["rates"].items()) + ".", "",
              "Contract terms are drawn per payer from the ranges in `rcm/world/contracts.py` (`TERM_CHOICES`).", "",
              "## Checks", "", f"Run: {', '.join(r['checks']['run'])}. Problems: **{r['checks']['problems']}**."]
    lines += [f"- {p}" for p in r["checks"]["first_problems"]]
    lines += ["", "## Limitations", ""] + [f"- {x}" for x in r["limitations"]]
    return "\n".join(lines) + "\n"


def _pct(value) -> str:
    return "" if value is None else f"{100 * float(value):.1f}%"


def _num(value) -> str:
    return "" if value is None else f"{float(value):,.1f}"
