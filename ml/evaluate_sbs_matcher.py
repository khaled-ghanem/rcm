"""Measure the SBS matcher on the labelled service names and write docs/reports/sbs_mapping.md.

    python ml/evaluate_sbs_matcher.py               # ranked candidates only
    python ml/evaluate_sbs_matcher.py --rerank      # plus the local model's rerank (needs the local model)

The four sets are frequent SGH service names labelled from the official SBS texts (tests/data/sbs_*.csv). The matcher
was tuned on `gold` and `holdout`, one round of general fixes came from `test`, and `final` was evaluated once, so
`final` is the honest figure for names it has never seen.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from rcm.codes.matcher import SbsMatcher, rerank
from rcm.config import get_settings
from rcm.logging import configure_logging, get_logger
from rcm.recovery_agent.factory import model_clients

log = get_logger("evaluate_sbs_matcher")
SETS = (("gold", "development (tuned on)"), ("holdout", "development (tuned on after a first look)"),
        ("test", "test used for one round of general fixes"), ("final", "untouched test, evaluated once"))


def evaluate(matcher: SbsMatcher, rows: list[dict], client=None) -> dict:
    n = len(rows)
    out = {"names": n, "lines": 0, "top1": 0, "top5": 0, "top1_lines": 0, "top5_lines": 0, "confidence": {},
           "rerank_top1": 0, "rerank_lines": 0, "rerank_answered": 0, "misses": []}
    for r in rows:
        gold, lines = set(r["codes"].split(";")), int(r["lines"])
        cands = matcher.search(r["name"], r["category"], k=5)
        codes = [c.code for c in cands]
        hit1, hit5 = bool(codes) and codes[0] in gold, bool(gold & set(codes))
        conf = matcher.confidence(cands)
        bucket = out["confidence"].setdefault(conf, {"names": 0, "top1": 0})
        bucket["names"] += 1
        bucket["top1"] += hit1
        out["lines"] += lines
        out["top1"] += hit1
        out["top5"] += hit5
        out["top1_lines"] += lines * hit1
        out["top5_lines"] += lines * hit5
        if client is not None:
            picked = rerank(r["name"], cands, client, r["category"])
            if picked:
                out["rerank_answered"] += 1
            good = bool(picked) and picked[0][0] in gold
            out["rerank_top1"] += good
            out["rerank_lines"] += lines * good
        if not hit1:
            out["misses"].append({"name": r["name"], "confidence": conf, "ranked": codes[:3], "expected": sorted(gold)})
    return out


def main(argv: list[str] | None = None) -> int:
    s = get_settings()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", default="tests/data")
    ap.add_argument("--rerank", action="store_true")
    ap.add_argument("--report", default=str(s.reports_dir / "sbs_mapping.md"))
    args = ap.parse_args(argv)
    configure_logging(s.log_level)
    client = model_clients(s)[0] if args.rerank else None
    if args.rerank and client is None:
        raise SystemExit("--rerank needs the local model (RCM_LLM_GGUF_PATH or RCM_LOCAL_LLM_BASE_URL)")
    matcher = SbsMatcher()
    results = {}
    for name, _role in SETS:
        with open(Path(args.data) / f"sbs_{name}.csv", encoding="utf-8") as f:
            results[name] = evaluate(matcher, list(csv.DictReader(f)), client)
    meta = matcher.sbs.meta
    lines = ["# Matching hospital service names to SBS V3", "",
             f"Catalogue: SBS {meta['version']} from CHI's official Tabular List ({meta['codes']:,} active codes, "
             f"{meta['with_description']:,} with a description, {meta.get('partial_descriptions', 0)} flagged as scrambled by "
             "the PDF layout). Names: the most frequent non-pharmacy services of the SGH export, labelled from the official "
             "SBS texts (a code is right when it is one of the label's acceptable codes; panels list their component tests). "
             "Labels are the assistant's reading of the SBS texts and should be reviewed by a certified coder.", "",
             "| set | role | names | top-1 | top-5 | top-1 by volume | top-5 by volume |", "|---|---|---|---|---|---|---|"]
    for name, role in SETS:
        r = results[name]
        lines.append(f"| {name} | {role} | {r['names']} | {r['top1'] / r['names']:.1%} | {r['top5'] / r['names']:.1%} | "
                     f"{r['top1_lines'] / r['lines']:.1%} | {r['top5_lines'] / r['lines']:.1%} |")
    conf: dict[str, list[int]] = {}
    for r in results.values():
        for k, v in r["confidence"].items():
            c = conf.setdefault(k, [0, 0])
            c[0], c[1] = c[0] + v["names"], c[1] + v["top1"]
    lines += ["", "Confidence of the first candidate (all sets): " + "; ".join(
        f"{k}: {v[1]} of {v[0]} right" for k, v in sorted(conf.items())) + ".", ""]
    if client is not None:
        lines += ["| set | rerank top-1 | rerank top-1 by volume | answered |", "|---|---|---|---|"]
        for name, _role in SETS:
            r = results[name]
            lines.append(f"| {name} | {r['rerank_top1'] / r['names']:.1%} | {r['rerank_lines'] / r['lines']:.1%} | "
                         f"{r['rerank_answered']} |")
        lines.append("")
    lines += ["What it means: on names it has never seen, the right code is in the first five candidates about nine "
              "times in ten and first about seven in ten; so the matcher proposes and a person confirms (the review "
              "queue), and nothing is mapped automatically. Misses on the untouched set:", ""]
    lines += [f"- {m['name']} ({m['confidence']}): ranked {', '.join(m['ranked'])}; expected {', '.join(m['expected'][:3])}"
              for m in results["final"]["misses"]]
    Path(args.report).write_text("\n".join(lines) + "\n", "utf-8")
    Path(args.report).with_suffix(".json").write_text(json.dumps(results, indent=1), "utf-8")
    log.info("final set: top-1 %.3f, top-5 %.3f; report %s", results["final"]["top1"] / results["final"]["names"],
             results["final"]["top5"] / results["final"]["names"], args.report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
