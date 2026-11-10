"""A fully synthetic hospital export for the demo (docs/OPERATIONS.md, "Stacks"): no row, text or patient of a real hospital.

    python ml/make_demo_export.py [--requests 12000] [--seed 11] [--out data/demo/demo_export.csv]

then, as with a real export:

    python -m rcm.data.clean_cli --raw data/demo/demo_export.csv --out data/demo/demo_clean.parquet
    python ml/build_world.py --source data/demo/demo_clean.parquet --tenant sandbox

So the demo matches the prediction model, the names come from the production model's reference profile (payers,
departments, service names and categories: names only, already part of the model files) and each unit price is drawn
below that service's price ceiling. Everything else is written here: the encounters, the diagnoses and complaints
(templates per department), the members' ages and grades, and the payers' answers (approval rates per payer and
service category, with CHI reason codes and texts). The same seed gives the same file.
"""

from __future__ import annotations

import argparse
import csv
import json
import zlib
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from rcm.config import get_settings

HEADER = ["VisitDateTime", "CategoryName", "CompanyName", "Grade", "DoctorDepartmentName", "ServiceCategory", "SubRequest",
          "SubRequestFollowupFrequency", "ServiceCode", "ServiceName", "ServiceDate", "RequestQuantity", "RequestAmount",
          "ApprovedQuantity", "ApprovedAmount", "LastStatus", "LastApprovalDateTime", "LastApprovalStaffRemarks",
          "rejection_reason", "ICDCODE", "ChiefComplains", "Age"]

# the commercial payers of the demo, each with how often it approves a line in full (the rest is cut)
PAYERS = {"BUPA": 0.80, "TAWUNIYA": 0.74, "MEDGULF": 0.70, "AL RAJHI": 0.76, "MALATH COOPERATIVE INSURANCE AND REINSURANCE COMPANY": 0.72,
          "ARABIAN SHIELD": 0.75, "GULF UNION": 0.71, "AXA": 0.78, "GLOBEMED": 0.73, "SAUDI NEXTCARE": 0.77}
COMPANIES = ["NORTH STAR TRADING", "AL WAHA CONTRACTING", "BLUE HARBOR LOGISTICS", "CEDAR RETAIL GROUP", "SUMMIT FOODS",
             "FALCON ENGINEERING", "OASIS HOSPITALITY", "DUNE TECHNOLOGIES"]
GRADES = ["CLASS A (20% - 100)", "CLASS B   - 10%  - 100", "20% UP TO 100", "VIP", "NIL"]
CATEGORY_CUT = {"INVESTIGATIONS": 1.0, "PHARMACY": 1.25, "OTHER PROCEDURES": 1.15, "CONSULTATION": 0.6}

# department -> (words a service name of the department contains, [(ICD-10 code, complaint)])
DEPARTMENTS: dict[str, tuple[list[str], list[tuple[str, str]]]] = {
    "INTERNAL MEDICINE": (["CBC", "CREATININE", "GLUCOSE", "HBA1C", "LIPID", "TSH", "UREA", "SODIUM", "POTASSIUM", "LIVER"],
                          [("E11.9", "fatigue and frequent urination for two weeks"), ("I10", "headache with raised blood pressure"),
                           ("E78.5", "follow up of high cholesterol"), ("K21.9", "burning chest discomfort after meals")]),
    "CARDIOLOGY": (["ECG", "E C G", "ECHO", "TROPONIN", "HOLTER", "STRESS", "LIPID", "CK-MB"],
                   [("I20.0", "chest pain on exertion for two days"), ("I48.9", "palpitations and shortness of breath"),
                    ("I10", "uncontrolled blood pressure"), ("R07.4", "chest pain at rest since this morning")]),
    "PAEDIATRICS": (["CBC", "CRP", "URINE", "STOOL", "X-RAY", "CHEST"],
                    [("J06.9", "fever and cough for three days"), ("A09.9", "vomiting and diarrhoea since yesterday"),
                     ("J45.9", "wheezing at night"), ("H66.9", "ear pain and fever")]),
    "ORTHOPAEDIC": (["X-RAY", "MRI", "KNEE", "SPINE", "SHOULDER", "PHYSIO", "VITAMIN D"],
                    [("M17.1", "knee pain on walking for months"), ("M54.5", "low back pain radiating to the leg"),
                     ("S93.4", "ankle twisted during football"), ("M75.1", "shoulder pain lifting the arm")]),
    "OB & GYNE": (["US.", "ULTRASOUND", "PREGNANCY", "HCG", "PAP", "PELVIS"],
                  [("Z34.9", "routine antenatal follow up"), ("N92.0", "heavy menstrual bleeding"),
                   ("O21.0", "nausea and vomiting in pregnancy"), ("N76.0", "vaginal discharge and itching")]),
    "E.N.T.": (["AUDIO", "NASAL", "SINUS", "THROAT", "CT"],
               [("J32.9", "nasal blockage and facial pain"), ("H91.9", "reduced hearing in the left ear"),
                ("J03.9", "sore throat and fever")]),
    "OPHTHALMOLOGY": (["EYE", "OCT", "VISUAL", "FUNDUS", "REFRACTION"],
                      [("H52.1", "blurred vision for distance"), ("H10.9", "red itchy eyes"),
                       ("E11.3", "diabetic eye screening")]),
    "DERMATOLOGY": (["SKIN", "BIOPSY", "IGE", "FUNGAL"],
                    [("L20.9", "itchy dry skin on the arms"), ("L70.0", "acne on the face"), ("B35.4", "scaly rash on the body")]),
    "UROLOGY": (["URINE", "PSA", "KIDNEY", "US.", "CULTURE"],
                [("N20.0", "severe flank pain"), ("N40", "difficulty passing urine at night"), ("N39.0", "burning on urination")]),
    "EMERGENCY": (["CBC", "TROPONIN", "X-RAY", "CT", "ECG", "E C G", "GLUCOSE"],
                  [("R10.4", "acute abdominal pain since four hours"), ("S01.8", "cut on the forehead after a fall"),
                   ("R07.4", "sudden chest pain"), ("J18.9", "high fever and productive cough")]),
    "FAMILY MEDICINE": (["CBC", "GLUCOSE", "VITAMIN", "TSH", "LIPID", "URINE"],
                        [("Z00.0", "general check up"), ("E55.9", "tiredness and body aches"), ("J06.9", "runny nose and sore throat")]),
    "NEUROLOGY": (["MRI", "EEG", "NERVE", "CT", "BRAIN"],
                  [("G43.9", "recurrent severe headaches"), ("G40.9", "a seizure episode last week"), ("R42", "dizziness on standing")]),
}
# the reasons a payer cuts a line: (code, text, weight); MN and SE dominate as in the market
REASONS = [("MN-1-1", "Service is not clinically justified based on clinical practice guideline", 0.38),
           ("SE-1-6", "Supporting documents are not provided or not sufficient", 0.17),
           ("AD-2-4", "Duplicate of a service already approved for the same patient", 0.08),
           ("CV-1-3", "Service is not covered under the patient's policy", 0.09),
           ("BE-1-4", "Price is above the agreed contract price", 0.08),
           ("CV-1-9", "Service limit for the policy period has been reached", 0.07),
           ("AD-1-4", "Diagnosis does not support the requested service", 0.13)]


def _fmt(dt: datetime) -> str:
    return dt.strftime("%m/%d/%Y %I:%M:%S %p")


def load_vocabulary(registry: Path, alias: str = "production") -> tuple[dict, dict]:
    version = json.loads((registry / "full" / "aliases.json").read_text())[alias]
    folder = registry / "full" / version
    profile = json.loads((folder / "reference_profile.json").read_text())
    code_map = json.loads((folder / "service_code_map.json").read_text())
    return profile, code_map


def services_by_department(profile: dict, code_map: dict) -> dict[str, list[tuple[str, str, str, float]]]:
    """Per department, the services whose names carry its words: (code, name, category, price ceiling)."""
    limits = profile["unit_price_limit"]
    categories = profile["service_category"]
    codes: dict[str, str] = {}
    for code, name in code_map.items():
        codes.setdefault(name, code)
    pool = [(n, categories[n], float(limits[n])) for n in limits if n and n in categories and limits[n] > 5]
    out = {}
    for dept, (words, _) in DEPARTMENTS.items():
        found = [(codes.get(n, f"DEMO-{zlib.crc32(n.encode()) % 100000:05d}"), n, c, lim) for n, c, lim in pool
                 if any(w in n for w in words)]
        out[dept] = sorted(found)[:40]
    return {d: s for d, s in out.items() if s}


def make_rows(n_requests: int, seed: int, by_dept: dict, today: datetime) -> list[list[str]]:
    rng = np.random.default_rng(seed)
    depts = list(by_dept)
    payers = list(PAYERS)
    rows = []
    start = today - timedelta(days=470)
    codes, texts, weights = zip(*REASONS, strict=True)
    weights_arr = np.array(weights) / sum(weights)
    for r in range(n_requests):
        dept = depts[rng.integers(len(depts))]
        payer = payers[rng.integers(len(payers))]
        visit = start + timedelta(days=int(rng.integers(0, 455)), minutes=int(rng.integers(8 * 60, 21 * 60)))
        icd, complaint = DEPARTMENTS[dept][1][rng.integers(len(DEPARTMENTS[dept][1]))]
        age = int(rng.integers(1, 85)) if dept != "PAEDIATRICS" else int(rng.integers(1, 14))
        grade = GRADES[rng.integers(len(GRADES))]
        company = COMPANIES[rng.integers(len(COMPANIES))]
        services = by_dept[dept]
        n_lines = int(rng.choice([1, 1, 2, 2, 3, 4]))
        picks = rng.choice(len(services), size=min(n_lines, len(services)), replace=False)
        for i in picks:
            code, name, category, ceiling = services[i]
            unit = round(float(ceiling * rng.uniform(0.18, 0.5)), 2)
            qty = 1 if category != "PHARMACY" else int(rng.integers(1, 4))
            amount = round(unit * qty, 2)
            cut_rate = (1 - PAYERS[payer]) * CATEGORY_CUT.get(category, 1.0) * (1.25 if age > 60 else 1.0)
            answered = visit + timedelta(hours=int(rng.integers(1, 40)))
            roll = rng.random()
            if roll >= cut_rate:
                status, aq, aa, reason, remark = "APPROVED", qty, amount, "", ""
            else:
                k = int(rng.choice(len(codes), p=weights_arr))
                if qty > 1 and rng.random() < 0.35:
                    status, aq = "PARTIALLY APPROVED", max(1, qty - 1)
                    aa = round(unit * aq, 2)
                else:
                    status, aq, aa = "REJECTED", 0, 0.0
                reason, remark = f"{codes[k]} {texts[k]}", texts[k]
            rows.append([_fmt(visit), payer, company, grade, dept, category, f"{100000 + r}-OTH", "", code, name,
                         _fmt(visit), str(qty), f"{amount:.2f}", str(aq), f"{aa:.2f}", status, _fmt(answered), remark,
                         reason, icd, complaint, f"{age} Y"])
    return rows


def main(argv: list[str] | None = None) -> int:
    s = get_settings()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--requests", type=int, default=12000)
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--registry", default=str(s.registry_dir))
    ap.add_argument("--out", default=str(Path(s.data_dir) / "demo" / "demo_export.csv"))
    ap.add_argument("--today", default=None, help="YYYY-MM-DD (default: today), so a file can be made again exactly")
    args = ap.parse_args(argv)
    profile, code_map = load_vocabulary(Path(args.registry))
    by_dept = services_by_department(profile, code_map)
    today = datetime.fromisoformat(args.today) if args.today else datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    rows = make_rows(args.requests, args.seed, by_dept, today)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(HEADER)
        writer.writerows(rows)
    print(f"wrote {len(rows)} lines of {args.requests} requests over {len(by_dept)} departments to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
