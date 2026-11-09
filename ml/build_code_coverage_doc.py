"""Rewrite section D of docs/reports/rule_coverage.md (every NPHIES code) from rcm.explain.code_coverage."""

from pathlib import Path

from rcm.explain.code_coverage import COVERAGE, KINDS
from rcm.explain.nphies import reason_name

DOC = Path("docs/reports/rule_coverage.md")
MARK = "## D. Every NPHIES adjudication-reason code"
MEANING = {
    "covered": "a rule checks it from the file today",
    "model": "learned model only; no exact rule without more data",
    "reference": "rule possible with a static reference table supplied once",
    "needs_data": "rule possible only if the upload carries more data",
    "history": "needs the member's earlier claims (real PatientID across files)",
    "payer_side": "decided by the payer; not preventable before submission",
}


def section() -> str:
    lines = [MARK, "", "Names are the official NPHIES ones (src/rcm/explain/data/nphies_reasons.json). Kinds:", ""]
    lines += [f"- **{k}**: {MEANING[k]} ({sum(v[0] == k for v in COVERAGE.values())} codes)" for k in KINDS]
    lines += ["", "| Code | Official name | Kind | What handles it / what is needed |", "|---|---|---|---|"]
    for code in sorted(COVERAGE, key=lambda c: [int(x) if x.isdigit() else x for x in c.split("-")]):
        kind, note = COVERAGE[code]
        lines.append(f"| {code} | {reason_name(code, 'en')} | {kind} | {note} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    text = DOC.read_text(encoding="utf-8")
    head = text.split(MARK)[0].rstrip() + "\n\n"
    DOC.write_text(head + section(), encoding="utf-8")


if __name__ == "__main__":
    main()
