"""A small cleaned-export frame with the variety the world needs (no real data), and a world built from it.

Rates are raised so every mechanism appears in a few hundred claims.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from rcm.world.base import BasePopulation
from rcm.world.synthetic import DEFAULT_RATES, WorldConfig, generate_world

SERVICES = {  # code: (name, category, unit price)
    "FMLAB-2019": ("LIPID PROFILE", "INVESTIGATIONS", 400.0),
    "FMLAB-7043": ("HBA1C", "INVESTIGATIONS", 120.0),
    "FMLAB-3016": ("BETA HCG", "INVESTIGATIONS", 300.0),
    "FMXRAY1060": ("MRI LUMBER SPINE WITHOUT CONTRAST", "INVESTIGATIONS", 1500.0),
    "FMXRAY1214": ("X-RAY WRIST PA & LAT", "INVESTIGATIONS", 200.0),
    "FMDNT-CONS": ("DENTAL CONSULTATION", "OTHER PROCEDURES", 150.0),
    "FMDNTN0092": ("PORCELAIN CROWN", "OTHER PROCEDURES", 900.0),
    "FMPHY0001": ("PHYSIOTHERAPY SESSION", "OTHER PROCEDURES", 250.0),
    "P09METF": ("METFORMIN 500MG TAB X 30", "PHARMACY", 20.0),
    "P09OZEM": ("OZEMPIC PEN 1MG", "PHARMACY", 450.0),
}
DEPARTMENTS = {  # department: (services, ICD, complaint)
    "INTERNAL MEDICINE": (["FMLAB-2019", "FMLAB-7043", "FMLAB-3016", "P09METF"], "E11.9;E78.5;", "// generalized fatigue"),
    "EMERGENCY": (["FMXRAY1214", "FMXRAY1060", "FMLAB-2019"], "S62.5;", "// fall on outstretched hand"),
    "DENTAL": (["FMDNT-CONS", "FMDNTN0092"], "K02.9;", "// dental pain # 46"),
    "ORTHOPAEDIC": (["FMXRAY1060", "FMXRAY1214"], "M54.5;", "// lower back pain\nsince 3 months"),
    "PHYSIOTHERAPY": (["FMPHY0001"], "M54.5;", ""),
    "JEDDAH ENDOCRAINOLOGY": (["FMLAB-7043", "P09OZEM", "P09METF"], "E11.9;", "// 1-1-25"),
}
PAYERS = (("BUPA", 0.5), ("TAWUNIYA", 0.3), ("MEDGULF", 0.2))


def make_clean_frame(n_requests: int = 2500, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    depts = list(DEPARTMENTS)
    for r in range(n_requests):
        payer = str(rng.choice([p for p, _ in PAYERS], p=[w for _, w in PAYERS]))
        dept = depts[r % len(depts)]
        codes, icd, complaint = DEPARTMENTS[dept]
        visit = datetime(2025, 1, 2) + timedelta(days=int(rng.integers(0, 360)), minutes=int(rng.integers(0, 600)))
        key = f"{10000 + r}|{visit:%Y%m%d%H%M%S}"
        for code in codes[: int(rng.integers(1, len(codes) + 1))]:
            name, category, price = SERVICES[code]
            qty = 3.0 if code in ("FMPHY0001", "P09OZEM") else 1.0
            outcome, chi, family, group = "approved_full", None, None, "not_cut"
            u = rng.random()
            if code == "FMLAB-3016" and (payer == "BUPA" and u < 0.7 or payer == "TAWUNIYA" and u < 0.2):
                outcome, chi, family, group = "rejected", "CV-1-4", "CV", "coverage_billing_admin"
            elif u < {"BUPA": 0.12, "TAWUNIYA": 0.25, "MEDGULF": 0.06}[payer]:
                outcome, chi, family, group = "rejected", "MN-1-1", "MN", "medical_necessity"
            elif u > 0.97:
                outcome = "approved_partial"
            rows.append({
                "payer": payer, "payer_type": "commercial", "department": dept, "service_category": category,
                "service_code": code, "service_name": name, "service_key": name, "request_qty": qty,
                "request_amount": price * qty, "approved_qty": qty - 1 if outcome == "approved_partial" else qty,
                "outcome": outcome, "chi_code": chi, "chi_family": family, "reason_group": group, "request_key": key,
                "event_dt": visit, "grade_class": str(rng.choice(["A", "B", "VIP"])), "age": float(rng.integers(5, 80)),
                "icd_text": icd, "chief_complains": complaint, "train_eligible": True,
            })
    rows.append({**rows[0], "payer": "CHARITY", "payer_type": "internal", "request_key": "internal|1"})  # filtered out
    return pd.DataFrame(rows)


BOOSTED = {k: min(1.0, v * 4) for k, v in DEFAULT_RATES.items()}


@pytest.fixture(scope="session")
def base() -> BasePopulation:
    return BasePopulation.from_frame(make_clean_frame(), source={"path": "synthetic test frame"})


@pytest.fixture(scope="session")
def world_config() -> WorldConfig:
    return WorldConfig(seed=11, claims=600, rates=dict(BOOSTED))


@pytest.fixture(scope="session")
def world(base, world_config):
    return generate_world(base, world_config)
