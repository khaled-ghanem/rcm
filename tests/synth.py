"""Synthetic claims generator with the same quirks as the real export (no real data).

Used by the tests and for scale / timing checks:
    python tests/synth.py --out /tmp/synth.csv --requests 100000
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timedelta

import numpy as np

HEADER = [
    "VisitDateTime", "CategoryName", "CompanyName", "Grade", "DoctorDepartmentName", "ServiceCategory",
    "SubRequest", "SubRequestFollowupFrequency", "ServiceCode", "ServiceName", "ServiceDate",
    "RequestQuantity", "RequestAmount", "ApprovedQuantity", "ApprovedAmount", "LastStatus",
    "LastApprovalDateTime", "LastApprovalStaffRemarks", "rejection_reason", "ICDCODE",
    "ChiefComplains", "Age",
]
PAYERS = ["TAWUNIYA - THE COOPERATIVE COMPANY FOR COOPERATIVE INSURANCE - NCCI", "BUPA ARABIA - NCCI",
          "MEDGULF - NCCI", "NCCI - SGH STAFF POLICY",
          "AL-RAJHI COMPANY FOR COOPERATIVE INSURANCE (AL RAJHI TAKAFUL) - NCCI", "CHARITY", "MOH"]
RAJHI_RENAMED = "AL-RAJHI COMPANY FOR COOPERATIVE INSURANCE - NCCI"  # used from RENAME_FROM on, with no ICD
RENAME_FROM = datetime(2025, 9, 1)
DEFECT_FROM = datetime(2025, 11, 1)  # from here ICD, complaint text and age are empty for every payer
GRADES = ["CLASS B   - 10%  - 100", "20% UP TO 100", "CLASS A (20% - 100)", "20% UP TO 100 SAR", "NIL", "VIP"]
DEPTS = ["INTERNAL MEDICINE", "PAEDIATRICS", "CARDIOLOGY", "DENTAL"]
SERVICES = [("FMLAB-2023", "CREATININE ( SERUM )", "Investigations", 67.25),
            ("FMLAB-2040", "RANDOM BLOOD SUGAR(RBS)", "Investigations", 51.82),
            ("FMPDT00001", "RBS", "Other Procedures", 51.82),
            ("FMXRAY1289", "US. ABDOMEN AND PELVIS (VISCERA)", "Investigations", 764.03),
            ("P09OZEME3JC", "OZEMPEC PRE-FILLED PEN 1MG X1", "Pharmacy", 418.60),
            ("FMENDE0004", "COLONOSCOPY FULL COLON", "Other Procedures", 1354.97)]
SECRET_TEXT = "PATIENT COMPLAINS OF CHEST PAIN AND DIZZINESS"


def _fmt_dt(dt: datetime) -> str:
    return dt.strftime("%m/%d/%Y %I:%M:%S %p").lstrip("0").replace("/0", "/")


def write_synthetic_csv(path: str, n_requests: int = 1000, seed: int = 0) -> int:
    """Write a CSV in the real export's layout. Returns the number of service lines written."""
    rng = np.random.default_rng(seed)
    base = datetime(2025, 1, 1)
    lines = 0
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(HEADER)
        for r in range(n_requests):
            visit = base + timedelta(minutes=int(rng.integers(0, 60 * 24 * 330)))
            payer = PAYERS[rng.integers(len(PAYERS))]
            grade = GRADES[rng.integers(len(GRADES))]
            company = f"NCCI - COMPANY {rng.integers(50)} - {rng.integers(10_000, 99_999)}"
            dept = DEPTS[rng.integers(len(DEPTS))]
            if "RAJHI" in payer and visit >= RENAME_FROM:
                payer = RAJHI_RENAMED
            has_clin = rng.random() < 0.3 and payer != RAJHI_RENAMED and visit < DEFECT_FROM
            icd = "E11.9" if has_clin else ""
            text = SECRET_TEXT if has_clin else ""
            age = ""
            if has_clin:
                n_age = int(rng.integers(1, 90))
                age = rng.choice([str(n_age), f"{n_age} Years", f"{n_age % 11 + 1} Months"])
            fast = rng.random() < 0.6
            reject_p = 0.05 if has_clin else 0.25
            for _ in range(int(rng.integers(1, 6))):
                code, name, cat, price = SERVICES[rng.integers(len(SERVICES))]
                qty = int(rng.choice([1, 1, 1, 3, 12])) if cat == "Pharmacy" else 1
                req = round(price * qty, 2)
                service = visit + timedelta(seconds=int(rng.integers(30, 120)))
                decision = service + timedelta(minutes=int(rng.integers(5, 12) if fast else rng.integers(60, 400)))
                u = rng.random()
                if u < reject_p:
                    status, appr_q, appr = "REJECTED", 0.0, 0.0
                    remark = "not justified" if rng.random() < 0.6 else f"SECRETREMARK {r}-{lines}"
                    reason = ""
                elif u < reject_p + 0.03:
                    status, appr_q, appr = "PARTIALLY APPROVED", float(qty), round(req * 0.5, 2)
                    remark, reason = "", "MN-1-1: No indication for requested services"
                else:
                    status, appr_q, appr = "APPROVED", float(qty), req
                    remark = "not justified" if rng.random() < 0.05 else ""
                    reason = "APPROVED SUBJECT TO POLICY, CONTRACTS, CONDITIONS, LIMITS." if rng.random() < 0.7 else ""
                    if rng.random() < 0.02:  # stale denial: approved after an appeal, old code still there
                        reason = "MN-1-1; MN-1-1 - No indication for requested services"
                    if reason == "" and rng.random() < 0.02:  # stale text: old wording, no code
                        reason = "Service is not clinically indicated based on good clinical practice"
                    if rng.random() < 0.1:  # co-pay: paid less than requested
                        appr = round(req * 0.9, 2)
                req_s = f"{req:,.2f}"  # thousands separator like the real export
                w.writerow([
                    _fmt_dt(visit), payer, company, grade, dept, f"{cat}" + " " * 40, f"{30000 + r}-{cat[:3].upper()}", 1,
                    code, name, _fmt_dt(service), qty, req_s, appr_q, appr, status, _fmt_dt(decision),
                    remark, reason, icd, text, age,
                ])
                lines += 1
    return lines


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--requests", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    print(f"wrote {write_synthetic_csv(a.out, a.requests, a.seed):,} lines to {a.out}")
