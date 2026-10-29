"""What the synthetic world takes from the real export: payers, encounters, services, prices and payer behaviour.

Everything here is read from the cleaned hospital data (`clean_claims` output, e.g. data/processed/claims_clean.parquet),
so the world's payers, departments, service mix, diagnoses, prices and medical-necessity behaviour are real:

* payers: the largest commercial payers by line count, under their canonical names (BUPA, TAWUNIYA, ...);
* encounters: real requests (department, date, services, quantities, amounts, ICD codes, the complaint's first line);
* contract prices: the median requested unit price per payer and service (the hospital bills each payer at its
  contract price, so this is the payer's price list as the hospital applies it);
* medical-necessity behaviour: the share of lines each payer cut with an MN code, per service, smoothed toward the
  service and global rates (the "transferred" signal of the prior-authorization data);
* exclusions: services a payer cut as "not covered" (CV-1-4) at least half the time.

Only aggregates and sampled encounters leave this module; no patient identifier exists in the export.
"""

from __future__ import annotations

import hashlib
import html
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from rcm.data.claims_parser import payer_type
from rcm.world.official import pa_categories

COLUMNS = (
    "payer", "payer_type", "department", "service_category", "service_code", "service_name", "service_key",
    "request_qty", "request_amount", "approved_qty", "outcome", "chi_code", "chi_family", "reason_group", "request_key",
    "event_dt", "grade_class", "age", "icd_text", "chief_complains", "train_eligible",
)
EXCLUDED_PAYERS: tuple[str, ...] = ()  # payers never sampled (NCCI is merged into TAWUNIYA by the cleaner)
MIN_PRICE_LINES = 3
SMOOTH_SERVICE, SMOOTH_PAYER = 20.0, 20.0
EXCLUSION_RATE, EXCLUSION_MIN_LINES, MAX_EXCLUSIONS = 0.5, 10, 40
COMPLAINT_CHARS = 120
EMERGENCY_DEPARTMENTS = re.compile(r"EMERGENCY|\bER\b")


@dataclass
class BasePopulation:
    lines: pd.DataFrame  # one row per real service line of the chosen payers
    requests: pd.DataFrame  # one row per real request (encounter), indexed by request_key
    prices: pd.DataFrame  # payer x service_code -> price, service name, category, key, lines
    mn_rate: pd.Series  # (payer, service_key) -> smoothed share of lines cut for medical necessity
    mn_rate_service: pd.Series  # service_key -> smoothed share (fallback for pairs not seen)
    exclusions: dict[str, list[str]]  # payer -> service codes the payer treats as not covered
    exclusion_prone: list[str]  # service codes some payer cut as not covered (but not always)
    payers: list[str]
    source: dict = field(default_factory=dict)
    real: dict = field(default_factory=dict)  # real-data statistics the validation report compares with

    @classmethod
    def from_parquet(cls, path: str | Path, payers: list[str] | None = None, max_payers: int = 8) -> BasePopulation:
        path = Path(path)
        rows = int(pq.ParquetFile(path).metadata.num_rows)
        source = {"path": str(path), "rows": rows, "bytes": int(path.stat().st_size)}
        return cls.from_frame(_read_parquet(path), payers=payers, max_payers=max_payers, source=source)

    @classmethod
    def from_frame(cls, frame: pd.DataFrame, payers: list[str] | None = None, max_payers: int = 8,
                   source: dict | None = None) -> BasePopulation:
        code = frame["service_code"].fillna("").astype(str).str.strip()
        df = frame.loc[frame["train_eligible"].astype(bool) & frame["payer"].map(payer_type).eq("commercial")
                       & (frame["request_qty"] > 0) & (frame["request_amount"] > 0) & code.ne("")].copy()
        del frame  # the caller's frame may be the only other reference (from_parquet): free it early
        if payers is None:
            counts = df["payer"].value_counts()
            payers = [p for p in counts.index if p not in EXCLUDED_PAYERS][:max_payers]
        df = df.loc[df["payer"].isin(payers)].copy()
        if df.empty:
            raise ValueError("no eligible commercial lines for the chosen payers")
        df["unit_price"] = (df["request_amount"] / df["request_qty"]).round(2)
        df["service_date"] = pd.to_datetime(df["event_dt"]).dt.normalize()
        df["is_mn"] = df["chi_family"].eq("MN") & df["outcome"].ne("approved_full")
        df["is_nc"] = df["chi_code"].eq("CV-1-4") & df["outcome"].ne("approved_full")
        for col in ("department", "service_category", "service_name", "grade_class"):
            df[col] = df[col].fillna("").astype(str)
        source = dict(source or {})
        source.update(signature=_signature(df), first_date=str(df["service_date"].min().date()),
                      last_date=str(df["service_date"].max().date()), eligible_lines=int(len(df)))
        prices = _prices(df)
        mn_rate, mn_service = _mn_rates(df)
        exclusions, prone = _exclusions(df)
        df["pa_category"] = pa_categories(df["service_name"], df["service_category"], df["department"], df["request_qty"])
        requests = _requests(df)
        lines = df[["request_key", "payer", "department", "service_category", "service_code", "service_name",
                    "service_key", "request_qty", "unit_price", "request_amount", "approved_qty", "outcome", "pa_category"]]
        return cls(lines=lines.set_index("request_key").sort_index(), requests=requests, prices=prices, mn_rate=mn_rate,
                   mn_rate_service=mn_service, exclusions=exclusions, exclusion_prone=prone, payers=list(payers),
                   source=source, real=_real_stats(df, requests))

    def price(self, payer: str, service_code: str) -> float | None:
        try:
            return float(self.prices.at[(payer, service_code), "price"])
        except KeyError:
            return None

    def p_mn(self, payer: str, service_key: str) -> float:
        value = self.mn_rate.get((payer, service_key))
        if value is None:
            value = self.mn_rate_service.get(service_key, self.real["mn_rate"])
        return float(value)


def _read_parquet(path: Path) -> pd.DataFrame:
    """Only the needed columns, batch by batch; complaint texts are cut in Arrow (whole narratives need GBs)."""
    parts = []
    for batch in pq.ParquetFile(path).iter_batches(batch_size=200_000, columns=list(COLUMNS)):
        table = pa.Table.from_batches([batch])
        table = table.filter(pc.equal(table["train_eligible"], True))
        for name in ("chief_complains", "icd_text"):
            index = table.schema.get_field_index(name)
            table = table.set_column(index, name, pc.utf8_slice_codeunits(table[name], 0, 400))
        parts.append(table)
    table = pa.concat_tables(parts)
    del parts
    return table.to_pandas()


def _signature(df: pd.DataFrame) -> str:
    digest = hashlib.sha256()
    digest.update(str(len(df)).encode())
    for col in ("payer", "service_code", "request_key"):
        digest.update(pd.util.hash_pandas_object(df[col], index=False).values.tobytes())
    return digest.hexdigest()[:12]


def _prices(df: pd.DataFrame) -> pd.DataFrame:
    grouped = df.groupby(["payer", "service_code"], sort=True)
    prices = grouped.agg(price=("unit_price", "median"), lines=("unit_price", "size"),
                         service_name=("service_name", "first"), service_category=("service_category", "first"),
                         service_key=("service_key", "first"))
    overall = df.groupby("service_code")["unit_price"].median()
    thin = prices["lines"] < MIN_PRICE_LINES
    if thin.any():  # too few lines for the pair: the service's price across payers
        codes = prices.index[thin].get_level_values("service_code")
        prices.loc[thin, "price"] = codes.map(overall).to_numpy(dtype=float)
    prices["price"] = prices["price"].round(2)
    return prices


def _mn_rates(df: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    overall = float(df["is_mn"].mean())
    by_service = df.groupby("service_key")["is_mn"].agg(["sum", "size"])
    service = (by_service["sum"] + SMOOTH_SERVICE * overall) / (by_service["size"] + SMOOTH_SERVICE)
    pair = df.groupby(["payer", "service_key"])["is_mn"].agg(["sum", "size"])
    prior = pair.index.get_level_values("service_key").map(service).to_numpy()
    rate = (pair["sum"] + SMOOTH_PAYER * prior) / (pair["size"] + SMOOTH_PAYER)
    return rate.rename("p_mn"), service.rename("p_mn")


def _exclusions(df: pd.DataFrame) -> tuple[dict[str, list[str]], list[str]]:
    stats = df.groupby(["payer", "service_code"])["is_nc"].agg(["mean", "size"])
    strong = stats[(stats["size"] >= EXCLUSION_MIN_LINES) & (stats["mean"] >= EXCLUSION_RATE)]
    out: dict[str, list[str]] = {}
    for payer, code in strong.sort_values("size", ascending=False).index:
        if len(out.setdefault(payer, [])) < MAX_EXCLUSIONS:
            out[payer].append(code)
    prone = stats[(stats["size"] >= EXCLUSION_MIN_LINES) & (stats["mean"] > 0.05) & (stats["mean"] < EXCLUSION_RATE)]
    return out, sorted(set(prone.index.get_level_values("service_code")))


def first_line(text: object, limit: int = COMPLAINT_CHARS) -> str:
    """The opening of a complaint (lines joined with '; '), without the export's '//' and HTML entities, cut at a word.
    Text with fewer than three letters in a word ("1-1-25", "0") is no complaint and gives ""."""
    value = html.unescape(str(text or ""))
    value = re.sub(r"^\s*//\s*", "", value)
    value = "; ".join(part.strip(" :-") for part in value.splitlines() if part.strip(" :-"))
    if not re.search(r"[A-Za-z\u0600-\u06ff]{3}", value):
        return ""
    if len(value) > limit:
        value = value[:limit].rsplit(" ", 1)[0].rstrip(",;:-") + " ..."
    return value


def _requests(df: pd.DataFrame) -> pd.DataFrame:
    df = df.sort_values(["request_key", "service_date"])
    text = df["chief_complains"].map(first_line).replace("", np.nan)
    icd = df["icd_text"].fillna("").astype(str).str.strip().replace("", np.nan)
    work = pd.DataFrame({"request_key": df["request_key"], "complaint": text, "icd_text": icd})
    firsts = work.groupby("request_key", sort=False).first()
    grouped = df.groupby("request_key", sort=False)
    requests = pd.DataFrame({
        "payer": grouped["payer"].first(), "department": grouped["department"].first(),
        "service_date": grouped["service_date"].min(), "grade_class": grouped["grade_class"].first(),
        "age": grouped["age"].first(), "items": grouped.size(), "total": grouped["request_amount"].sum().round(2),
    })
    requests["complaint"] = firsts["complaint"].reindex(requests.index).fillna("")
    requests["diagnoses"] = firsts["icd_text"].reindex(requests.index).map(_diagnoses)
    requests["emergency"] = requests["department"].str.contains(EMERGENCY_DEPARTMENTS)
    requests["has_pa_category"] = df["pa_category"].notna().groupby(df["request_key"], sort=False).any().reindex(requests.index)
    return requests


def _diagnoses(text: object) -> list[str]:
    if not isinstance(text, str):
        return []
    out: list[str] = []
    for part in re.split(r"[;,|]", text):
        code = part.strip().upper()
        if code and code not in out:
            out.append(code)
    return out[:5]


def _real_stats(df: pd.DataFrame, requests: pd.DataFrame) -> dict:
    cut = df["outcome"].ne("approved_full")
    by_payer = df.groupby("payer")
    return {
        "lines": int(len(df)), "requests": int(len(requests)),
        "payer_line_share": (df["payer"].value_counts(normalize=True).round(4)).to_dict(),
        "payer_request_share": (requests["payer"].value_counts(normalize=True).round(4)).to_dict(),
        "free_text_share": float(df.loc[cut, "reason_group"].eq("free_text_only").mean()),
        "category_line_share": (df["service_category"].value_counts(normalize=True).round(4)).to_dict(),
        "items_per_request": {"median": float(requests["items"].median()), "p90": float(requests["items"].quantile(0.9))},
        "request_total": {"median": float(requests["total"].median()), "p90": float(requests["total"].quantile(0.9))},
        "unit_price_by_category": {c: {"median": float(g.median()), "p90": float(g.quantile(0.9))}
                                   for c, g in df.groupby("service_category")["unit_price"]},
        "cut_rate": float(cut.mean()), "mn_rate": float(df["is_mn"].mean()),
        "mn_rate_by_payer": by_payer["is_mn"].mean().round(4).to_dict(),
        "cut_rate_by_payer": cut.groupby(df["payer"]).mean().round(4).to_dict(),
        "emergency_request_share": float(requests["emergency"].mean()),
        "reason_code_share": (df.loc[cut, "chi_code"].value_counts(normalize=True).head(20).round(4)).to_dict(),
    }
