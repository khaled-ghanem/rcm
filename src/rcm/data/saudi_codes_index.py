"""`SaudiMedicalCodeIndex`: code search under the name the first dictation prototype used.

Diagnoses are matched against the ICD-10-AM catalogue (`rcm.codes.icd`, built by ml/build_icd10am.py) and services
against the official SBS V3 catalogue (`rcm.codes.sbs`); every result carries the official English description, the
code type, a confidence and `doctor_approved` False. The first version (31 seed codes and an embedding index) is kept as
Notebooks/reference/saudi_codes_index_original.py.
"""

from __future__ import annotations

from rcm.codes import search
from rcm.config import get_settings


class SaudiMedicalCodeIndex:
    def __init__(self, icd_path: str | None = None) -> None:
        self.icd_path = icd_path or str(get_settings().icd_catalog_path)

    def search(self, query: str, code_type: str | None = None, top_k: int = 3) -> list[dict]:
        systems = {"ICD-10-AM": ["icd10am"], "SBS": ["sbs"]}.get((code_type or "").upper(), ["icd10am", "sbs"])
        out: list[dict] = []
        for system in systems:
            out += search.suggest(query, system, self.icd_path, top_k)["suggestions"]
        return sorted(out, key=lambda s: -s["score"])[:top_k]
