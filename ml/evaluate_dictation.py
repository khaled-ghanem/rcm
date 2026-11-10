"""Measure the dictation structurer: is the form faithful, complete and correctly coded?

    python ml/evaluate_dictation.py                                    # synthetic dictations, the configured model
    python ml/evaluate_dictation.py --gguf models/other.gguf --label base --limit 20
    python ml/evaluate_dictation.py --tenant demo                      # the tenant's uploaded dictation samples

Writes docs/reports/dictation_eval.md (and .json; `--out` for another path). The release rule for a model is the
fabrication test first: a section the doctor did not dictate must come back "Not documented" (`missing_ok` 100%), no
unsupported number may survive the verifier unflagged, and only then completeness and coding count.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from rcm.config.settings import secret_value

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from rcm.config import get_settings  # noqa: E402
from rcm.dictation.engine import structure, suggest_codes  # noqa: E402
from rcm.dictation.form import NOT_DOCUMENTED, documentation_gaps, verify_form  # noqa: E402
from rcm.dictation.synthetic import samples as synthetic_samples  # noqa: E402
from rcm.services.llm_engine import LocalLlmClient, UnifiedRCMModelEngine, clients  # noqa: E402


def score(sample: dict, result: dict) -> dict:
    form = result["form"]
    text = " ".join(form.values()).lower()
    first = [d["suggestions"][0]["code"] for d in result["codes"]["diagnoses"] if d["suggestions"]]
    top3 = {s["code"] for d in result["codes"]["diagnoses"] for s in d["suggestions"][:3]}
    gold = set(sample.get("icd") or [])
    return {
        "ref": sample["ref"], "variant": sample.get("variant"),
        "missing_ok": all(form[s] == NOT_DOCUMENTED for s in sample.get("missing", [])),
        "documented_ok": all(form[s] != NOT_DOCUMENTED for s in sample.get("documented", [])),
        "facts_kept": (sum(f.lower() in text for f in sample.get("facts", [])) / len(sample["facts"])) if sample.get("facts") else None,
        "flags": [f["kind"] for f in result["flags"]],
        "icd_hit1": bool(gold & set(first)) if gold else None,
        "icd_recall3": (len(gold & top3) / len(gold)) if gold else None,
        "gaps_found": all(g in [x["key"] for x in result["gaps"]] for g in sample.get("gaps", [])),
        "seconds": result["seconds"], "structured_by": result["structured_by"],
        # the written form, kept for reading the misses (synthetic samples only: a hospital's real ones stay out)
        "form": form if sample.get("origin", "synthetic") == "synthetic" else None,
    }


def run_one(sample: dict, client, icd_path) -> dict:
    started = time.perf_counter()
    structured = structure(sample["transcript"], client)
    verified = verify_form(structured["clinical_form"], sample["transcript"])
    codes = suggest_codes(structured, icd_path)
    flat = [s for d in codes["diagnoses"] for s in d["suggestions"][:1]]
    return {"form": verified.form, "flags": [f.as_dict() for f in verified.flags], "codes": codes,
            "gaps": documentation_gaps(verified.form, flat), "structured_by": structured["structured_by"],
            "seconds": round(time.perf_counter() - started, 1)}


def summary(rows: list[dict]) -> dict:
    def share(key):
        values = [r[key] for r in rows if r[key] is not None]
        return round(sum(values) / len(values), 3) if values else None
    flags: dict[str, int] = {}
    for r in rows:
        for kind in r["flags"]:
            flags[kind] = flags.get(kind, 0) + 1
    return {"samples": len(rows), "missing_ok": share("missing_ok"), "documented_ok": share("documented_ok"),
            "facts_kept": share("facts_kept"), "icd_hit1": share("icd_hit1"), "icd_recall3": share("icd_recall3"),
            "gaps_found": share("gaps_found"), "flags": flags,
            "mean_seconds": round(sum(r["seconds"] for r in rows) / max(len(rows), 1), 1)}


def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--gguf", default=None, help="a GGUF to measure instead of RCM_LLM_GGUF_PATH")
    ap.add_argument("--label", default=None)
    ap.add_argument("--no-model", action="store_true", help="the deterministic path only")
    ap.add_argument("--tenant", default=None, help="measure the tenant's uploaded samples instead of the synthetic ones")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--every-scenario", type=int, default=1, help="every Nth scenario, all its versions (a faster subset)")
    ap.add_argument("--out", default=str(settings.reports_dir / "dictation_eval.md"))
    args = ap.parse_args(argv)
    if args.tenant:
        from rcm.db.session import make_engine, make_session_factory
        from rcm.dictation.store import load_samples

        items = load_samples(make_session_factory(make_engine(secret_value(settings.database_url))), args.tenant)
    else:
        items = synthetic_samples()
    if args.every_scenario > 1:
        order = list(dict.fromkeys(s.get("scenario", s["ref"]) for s in items))
        keep = set(order[:: args.every_scenario])
        items = [s for s in items if s.get("scenario", s["ref"]) in keep]
    items = items[: args.limit] if args.limit else items
    client = None
    if not args.no_model:
        if args.gguf:
            client = LocalLlmClient(UnifiedRCMModelEngine(gguf_path=args.gguf, n_ctx=settings.llm_n_ctx,
                                                          n_gpu_layers=settings.llm_n_gpu_layers, n_threads=settings.llm_threads))
        else:
            client = clients(settings)[0]
    label = args.label or ("none" if client is None else Path(args.gguf or settings.llm_gguf_path).stem)
    rows = []
    for i, sample in enumerate(items, 1):
        rows.append(score(sample, run_one(sample, client, settings.icd_catalog_path)))
        print(f"[{i}/{len(items)}] {sample['ref']}: missing_ok={rows[-1]['missing_ok']} hit1={rows[-1]['icd_hit1']} "
              f"{rows[-1]['seconds']}s", flush=True)
    result = {"model": label, "samples_source": args.tenant or "synthetic", "summary": summary(rows), "rows": rows}
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.with_suffix(".json").write_text(json.dumps(result, indent=2, ensure_ascii=False))
    s = result["summary"]
    lines = [f"# Dictation evaluation: {label}", "",
             f"Samples: {s['samples']} ({result['samples_source']}). Mean time per dictation: {s['mean_seconds']} s.", "",
             "| check | result |", "|---|---|",
             f"| missing sections left \"Not documented\" (fabrication test) | {s['missing_ok']} |",
             f"| dictated sections filled | {s['documented_ok']} |", f"| facts kept (numbers, drugs, doses) | {s['facts_kept']} |",
             f"| ICD-10-AM: a stated diagnosis is the first suggestion | {s['icd_hit1']} |",
             f"| ICD-10-AM: stated diagnoses in the top 3 | {s['icd_recall3']} |",
             f"| documentation gaps found | {s['gaps_found']} |",
             f"| verifier flags | {', '.join(f'{k} {v}' for k, v in sorted(s['flags'].items())) or 'none'} |", ""]
    out.write_text("\n".join(lines))
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
