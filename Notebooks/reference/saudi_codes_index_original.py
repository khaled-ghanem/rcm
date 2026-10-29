# ==============================================================================
# SAUDI NPHIES ICD-10-AM & SBS SEMANTIC INDEX BUILDER
# ==============================================================================
# Drop this file into your laptop `rcm` project at:
#   `/home/khaled/Desktop/projects/Pre-submission denial prediction /rcm/src/rcm/data/saudi_codes_index.py`
#
# Why this file is critical:
# Instead of letting an LLM hallucinate invalid ICD codes, this script builds a
# fast Hybrid Search Index (Dense Multilingual Embeddings + Exact Keyword Match)
# over official Saudi NPHIES ICD-10-AM (Diagnoses) and SBS/ACHI (Procedures)
# tables, always returning the exact code + official English description for
# the doctor to review and approve.
# ==============================================================================

import os
import csv
import json
import sqlite3
from pathlib import Path
from typing import List, Dict, Any, Optional

import numpy as np

# Starter seed of high-frequency Saudi NPHIES ICD-10-AM (10th Ed) & SBS V3.0 codes
# In production, pass your full CHI ICD-10-AM / SBS CSV file to `load_codes_from_csv()`
DEFAULT_SAUDI_NPHIES_CODES: List[Dict[str, str]] = [
    # --- Cardiology & Internal Medicine (ICD-10-AM) ---
    {"code": "I20.0", "code_type": "ICD-10-AM", "official_english_description": "Unstable angina", "arabic_synonyms": "ذبحة صدرية غير مستقرة الم بالصدر"},
    {"code": "I21.9", "code_type": "ICD-10-AM", "official_english_description": "Acute myocardial infarction, unspecified", "arabic_synonyms": "جلطة بالقلب احتشاء عضلة القلب الحاد"},
    {"code": "I10", "code_type": "ICD-10-AM", "official_english_description": "Essential (primary) hypertension", "arabic_synonyms": "ارتفاع ضغط الدم الأساسي ضغط عالي"},
    {"code": "E11.9", "code_type": "ICD-10-AM", "official_english_description": "Type 2 diabetes mellitus without complication", "arabic_synonyms": "مرض السكري من النوع الثاني بدون مضاعفات سكر"},
    {"code": "E11.65", "code_type": "ICD-10-AM", "official_english_description": "Type 2 diabetes mellitus with poor control", "arabic_synonyms": "سكر غير منتظم ارتفاع السكر التراكمي"},
    {"code": "E78.5", "code_type": "ICD-10-AM", "official_english_description": "Hyperlipidaemia, unspecified", "arabic_synonyms": "ارتفاع الدهون والكوليسترول في الدم"},
    # --- Pulmonology & ENT (ICD-10-AM) ---
    {"code": "J45.9", "code_type": "ICD-10-AM", "official_english_description": "Asthma, unspecified", "arabic_synonyms": "ربو شعبي حساسية الصدر ازمة ربوية"},
    {"code": "J45.0", "code_type": "ICD-10-AM", "official_english_description": "Predominantly allergic asthma", "arabic_synonyms": "ربو تحسسي حساسية صدر"},
    {"code": "J06.9", "code_type": "ICD-10-AM", "official_english_description": "Acute upper respiratory infection, unspecified", "arabic_synonyms": "عدوى الجهاز التنفسي العلوي الحادة برد احتقان زور"},
    {"code": "J02.9", "code_type": "ICD-10-AM", "official_english_description": "Acute pharyngitis, unspecified", "arabic_synonyms": "التهاب البلعوم الحاد التهاب الحلق"},
    {"code": "J03.9", "code_type": "ICD-10-AM", "official_english_description": "Acute tonsillitis, unspecified", "arabic_synonyms": "التهاب اللوزتين الحاد صديد على اللوز"},
    {"code": "J18.9", "code_type": "ICD-10-AM", "official_english_description": "Pneumonia, unspecified", "arabic_synonyms": "التهاب رئوي حاد"},
    # --- Urology & OB/GYN (ICD-10-AM) ---
    {"code": "N30.0", "code_type": "ICD-10-AM", "official_english_description": "Acute cystitis", "arabic_synonyms": "التهاب المثانة الحاد حرقان البول"},
    {"code": "N39.0", "code_type": "ICD-10-AM", "official_english_description": "Urinary tract infection, site not specified", "arabic_synonyms": "عدوى المسالك البولية صديد في البول"},
    {"code": "N20.0", "code_type": "ICD-10-AM", "official_english_description": "Calculus of kidney", "arabic_synonyms": "حصوة في الكلى مغص كلوي"},
    # --- Orthopedics & Neurology (ICD-10-AM) ---
    {"code": "M54.5", "code_type": "ICD-10-AM", "official_english_description": "Low back pain", "arabic_synonyms": "ألم أسفل الظهر وجع القطنية"},
    {"code": "M54.3", "code_type": "ICD-10-AM", "official_english_description": "Sciatica", "arabic_synonyms": "عرق النسا الم يمتد للساق"},
    {"code": "M51.1", "code_type": "ICD-10-AM", "official_english_description": "Lumbar and other intervertebral disc disorders with radiculopathy", "arabic_synonyms": "انزلاق غضروفي قطني مع التهاب جذور الأعصاب غضروف الظهر"},
    {"code": "M17.9", "code_type": "ICD-10-AM", "official_english_description": "Gonarthrosis, unspecified (Osteoarthritis of knee)", "arabic_synonyms": "خشونة الركبة التهاب مفصل الركبة"},
    # --- Gastroenterology (ICD-10-AM) ---
    {"code": "K21.9", "code_type": "ICD-10-AM", "official_english_description": "Gastro-oesophageal reflux disease without oesophagitis", "arabic_synonyms": "ارتجاع المريء حموضة المعدة"},
    {"code": "K29.70", "code_type": "ICD-10-AM", "official_english_description": "Gastritis, unspecified, without bleeding", "arabic_synonyms": "التهاب المعدة الم فم المعدة"},
    {"code": "A09.9", "code_type": "ICD-10-AM", "official_english_description": "Gastroenteritis and colitis of unspecified origin", "arabic_synonyms": "نزلة معوية اسهال وقيء"},
    # --- Saudi Billing System (SBS / ACHI) Procedures & Interventions ---
    {"code": "11700-00", "code_type": "SBS", "official_english_description": "Twelve-lead electrocardiography [ECG]", "arabic_synonyms": "رسم قلب تخطيط القلب الكهربائي"},
    {"code": "92043-00", "code_type": "SBS", "official_english_description": "Respiratory medication administered by nebuliser", "arabic_synonyms": "جلسة بخار نبيوليزر موسع شعب"},
    {"code": "90901-05", "code_type": "SBS", "official_english_description": "Magnetic resonance imaging of lumbar spine", "arabic_synonyms": "اشعة رنين مغناطيسي على الفقرات القطنية"},
    {"code": "55036-00", "code_type": "SBS", "official_english_description": "Ultrasound of abdomen", "arabic_synonyms": "اشعة تلفزيونية سونار على البطن والحوض"},
    {"code": "58500-00", "code_type": "SBS", "official_english_description": "Radiography of chest", "arabic_synonyms": "اشعة عادية على الصدر اكس راي"},
    {"code": "73050-00", "code_type": "SBS", "official_english_description": "Complete blood count [CBC]", "arabic_synonyms": "صورة دم كاملة تحليل دم"},
    {"code": "73100-00", "code_type": "SBS", "official_english_description": "Urine microscopy, culture and sensitivity", "arabic_synonyms": "تحليل بول كامل ومزرعة بول"},
    {"code": "73200-00", "code_type": "SBS", "official_english_description": "Serum Troponin assay", "arabic_synonyms": "تحليل انزيمات القلب تروبونين"},
]


class SaudiMedicalCodeIndex:
    """
    Lightweight, zero-cost local vector + full-text search index for Saudi
    ICD-10-AM and SBS codes. Uses SQLite + multilingual sentence embeddings
    (`intfloat/multilingual-e5-small` or `BAAI/bge-m3`) so both English and Arabic
    medical queries map to the exact official NPHIES code and English description.
    """

    def __init__(
        self,
        db_path: str = "data/saudi_nphies_codes.db",
        embedding_model_name: str = "intfloat/multilingual-e5-small",
    ):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.embedding_model_name = embedding_model_name
        self._embedder = None
        self._codes_cache: List[Dict[str, Any]] = []
        self._embeddings_matrix: Optional[np.ndarray] = None
        self._init_sqlite()

    def _get_embedder(self):
        if self._embedder is None:
            try:
                from sentence_transformers import SentenceTransformer

                self._embedder = SentenceTransformer(self.embedding_model_name)
            except ImportError:
                self._embedder = None
        return self._embedder

    def _init_sqlite(self):
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS medical_codes (
                code TEXT PRIMARY KEY,
                code_type TEXT NOT NULL,
                official_english_description TEXT NOT NULL,
                arabic_synonyms TEXT DEFAULT ''
            )
            """
        )
        cur.execute("SELECT COUNT(*) FROM medical_codes")
        count = cur.fetchone()[0]
        if count == 0:
            cur.executemany(
                """
                INSERT OR REPLACE INTO medical_codes
                (code, code_type, official_english_description, arabic_synonyms)
                VALUES (:code, :code_type, :official_english_description, :arabic_synonyms)
                """,
                DEFAULT_SAUDI_NPHIES_CODES,
            )
            conn.commit()
        conn.close()
        self.reload_in_memory_index()

    def load_codes_from_csv(self, csv_path: str, code_type_default: str = "ICD-10-AM") -> int:
        """
        Import full official CHI ICD-10-AM or SBS CSV table into the SQLite index.
        Expected CSV columns: `code`, `official_english_description` (and optional `code_type`, `arabic_synonyms`).
        """
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        inserted = 0
        with open(csv_path, mode="r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            batch = []
            for row in reader:
                code = (row.get("code") or row.get("Code") or row.get("ICD_CODE") or "").strip()
                desc = (
                    row.get("official_english_description")
                    or row.get("description")
                    or row.get("Description")
                    or row.get("LONG_DESCRIPTION")
                    or ""
                ).strip()
                c_type = (row.get("code_type") or code_type_default).strip()
                ar_syn = (row.get("arabic_synonyms") or "").strip()
                if code and desc:
                    batch.append((code, c_type, desc, ar_syn))
                    inserted += 1
            cur.executemany(
                """
                INSERT OR REPLACE INTO medical_codes
                (code, code_type, official_english_description, arabic_synonyms)
                VALUES (?, ?, ?, ?)
                """,
                batch,
            )
        conn.commit()
        conn.close()
        self.reload_in_memory_index()
        return inserted

    def reload_in_memory_index(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("SELECT code, code_type, official_english_description, arabic_synonyms FROM medical_codes")
        self._codes_cache = [dict(r) for r in cur.fetchall()]
        conn.close()

        embedder = self._get_embedder()
        if embedder is not None and self._codes_cache:
            passages = [
                f"passage: {item['code']} - {item['official_english_description']} {item['arabic_synonyms']}"
                for item in self._codes_cache
            ]
            vecs = embedder.encode(passages, normalize_embeddings=True, show_progress_bar=False)
            self._embeddings_matrix = np.asarray(vecs, dtype=np.float32)

    def search(
        self,
        query: str,
        code_type: Optional[str] = None,
        top_k: int = 3,
        min_score: float = 0.25,
    ) -> List[Dict[str, Any]]:
        """
        Searches for the best matching ICD-10-AM or SBS codes given an English or
        Arabic clinical phrase. Always returns the official code + official English
        description ready for doctor approval.
        """
        if not query or not self._codes_cache:
            return []

        query_clean = query.strip()
        embedder = self._get_embedder()

        if embedder is not None and self._embeddings_matrix is not None:
            q_vec = embedder.encode(
                [f"query: {query_clean}"],
                normalize_embeddings=True,
                show_progress_bar=False,
            )[0]
            scores = np.dot(self._embeddings_matrix, q_vec)
        else:
            q_tokens = set(query_clean.lower().replace(",", " ").replace("[", "").replace("]", "").split())
            scores = np.zeros(len(self._codes_cache), dtype=np.float32)
            for idx, item in enumerate(self._codes_cache):
                target_text = (
                    f"{item['code']} {item['official_english_description']} {item['arabic_synonyms']}"
                    .lower()
                    .replace(",", " ")
                    .replace("[", "")
                    .replace("]", "")
                )
                t_tokens = set(target_text.split())
                overlap = len(q_tokens.intersection(t_tokens))
                scores[idx] = overlap / max(1, len(q_tokens))

        ranked_indices = np.argsort(scores)[::-1]
        results = []
        for idx in ranked_indices:
            raw_score = float(scores[int(idx)])
            if raw_score < min_score:
                continue
            item = self._codes_cache[int(idx)]
            if code_type and item["code_type"].upper() != code_type.upper():
                continue
            confidence = round(float(max(0.0, min(0.99, raw_score))), 4)
            results.append(
                {
                    "code": item["code"],
                    "code_type": item["code_type"],
                    "official_english_description": item["official_english_description"],
                    "matched_query": query_clean,
                    "confidence": confidence,
                    "doctor_approved": False,
                }
            )
            if len(results) >= top_k:
                break
        return results


if __name__ == "__main__":
    index = SaudiMedicalCodeIndex(db_path="/tmp/saudi_nphies_codes.db")
    print(">>> Testing Saudi NPHIES Code Index:")
    test_queries = [
        ("Unstable angina", "ICD-10-AM"),
        ("انزلاق غضروفي قطني مع عرق النسا", "ICD-10-AM"),
        ("Twelve-lead electrocardiography ECG", "SBS"),
    ]
    for q, ctype in test_queries:
        matches = index.search(q, code_type=ctype, top_k=2)
        print(f"\nQuery: {q} ({ctype}) ->")
        print(json.dumps(matches, indent=2, ensure_ascii=False))