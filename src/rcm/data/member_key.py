"""Member key and repeat features: from the lines of one upload, and with a tenant's stored history.

The export has no member id. When the upload carries a patient id column it is hashed and used; otherwise
a pseudo key is built from CompanyName + Grade + Age + department. A line whose key parts are missing gets
no key and therefore no repeat signal. With a `secret` (the deployment secret and the tenant) the key is an
HMAC, which is what the history store keeps (`rcm.db.member_history`): only (key, service, date, request hash),
never the id. Without one it is a plain digest that lives in memory only.

Rules that keep the features honest:
* a line looks only at lines of EARLIER requests (never the same request, never later);
* a stored request of the same date counts as earlier than the one being scored (history holds dates only);
* the key's collision rate is reported, because a key shared by many different people is noise.
"""

from __future__ import annotations

import hashlib

import numpy as np
import pandas as pd

from rcm.platform.hashing import hash_identifier

KEY_COLUMNS = ("company_name", "grade_key", "age", "department")
REPEAT_WINDOW_DAYS = 14
FEATURE_NAMES = ("pm_prior_requests_14d", "pm_prior_lines_14d", "pm_days_since_last", "pm_key_known")


def pseudo_member_key(frame: pd.DataFrame, columns: tuple[str, ...] = KEY_COLUMNS) -> pd.Series:
    """Stable hash of the key columns. A row missing any column gets NaN: it cannot be matched."""
    missing = [c for c in columns if c not in frame.columns]
    if missing:
        raise KeyError(f"pseudo_member_key: missing columns {missing}")
    parts = frame[list(columns)]
    complete = parts.notna().all(axis=1)
    text = parts.astype(object).where(parts.notna(), "").astype(str)  # missing parts are masked below
    joined = text.agg("|".join, axis=1)
    hashed = joined.map(lambda text: hashlib.sha256(text.encode()).hexdigest()[:16])
    return hashed.where(complete)


_MINUTES_SCALE = 10**9  # larger than any minutes-since-epoch value, so key_code * scale + minutes sorts by key then time
_DAY_MINUTES = 1440


def repeat_features(frame: pd.DataFrame, key: pd.Series, window_days: int = REPEAT_WINDOW_DAYS) -> pd.DataFrame:
    """History features per line, using only requests of the same key that STARTED strictly earlier.

    pm_prior_requests_14d  distinct earlier requests with this key in the window
    pm_prior_lines_14d     lines of those requests
    pm_days_since_last     days since the latest earlier request (NaN when none)
    pm_key_known           1 when the key could be built

    A request's own lines never count for each other: the first-seen time of the request is used.
    Vectorized with one global sort, so it stays fast on millions of lines.
    """
    out = pd.DataFrame(
        {"pm_prior_requests_14d": 0.0, "pm_prior_lines_14d": 0.0, "pm_days_since_last": np.nan,
         "pm_key_known": key.notna().astype("float64")},
        index=frame.index,
    )
    work = pd.DataFrame({"key": key, "t": frame["event_dt"], "req": frame["request_key"]}).dropna(subset=["key", "t", "req"])
    if work.empty:
        return out
    requests = work.groupby(["key", "req"], sort=False).agg(start=("t", "min"), lines=("t", "size")).reset_index()
    requests["code"] = pd.factorize(requests["key"])[0].astype("int64")
    requests["minutes"] = ((requests["start"] - pd.Timestamp("1970-01-01")) // pd.Timedelta(minutes=1)).astype("int64")
    requests = requests.sort_values(["code", "minutes"], kind="stable").reset_index(drop=True)
    composite = requests["code"].to_numpy() * _MINUTES_SCALE + requests["minutes"].to_numpy()
    window = window_days * _DAY_MINUTES
    below_own = np.searchsorted(composite, composite, side="left")
    lower = requests["code"].to_numpy() * _MINUTES_SCALE + np.maximum(requests["minutes"].to_numpy() - window, 0)
    below_window = np.searchsorted(composite, lower, side="left")
    key_start = np.searchsorted(composite, requests["code"].to_numpy() * _MINUTES_SCALE, side="left")
    cumulative_lines = np.concatenate([[0], np.cumsum(requests["lines"].to_numpy())])
    has_previous = below_own - 1 >= key_start
    previous_minutes = requests["minutes"].to_numpy()[np.maximum(below_own - 1, 0)]
    requests["pm_prior_requests_14d"] = (below_own - below_window).astype(float)
    requests["pm_prior_lines_14d"] = (cumulative_lines[below_own] - cumulative_lines[below_window]).astype(float)
    requests["pm_days_since_last"] = np.where(
        has_previous, (requests["minutes"].to_numpy() - previous_minutes) / _DAY_MINUTES, np.nan
    )
    per_line = work[["key", "req"]].merge(
        requests[["key", "req", *FEATURE_NAMES[:3]]], on=["key", "req"], how="left"
    ).set_index(work.index)
    out.loc[per_line.index, list(FEATURE_NAMES[:3])] = per_line[list(FEATURE_NAMES[:3])]
    return out


# ---- from an upload to per-line repeat features -------------------------------------------------------
PATIENT_ID_COLUMNS = ("PatientID", "PatientId", "Patient_ID", "MRN", "FileNo", "FileNumber")
REPEAT_COLUMNS = (
    "rep_key_known", "rep_visits_prior_14d", "rep_same_service_prior_14d", "rep_same_service_days_since",
    "rep_same_service_same_day",
)


def patient_ids(raw: pd.DataFrame | None) -> pd.Series | None:
    """The first patient-id column the upload has, blanks as NaN; None when there is none."""
    if raw is None:
        return None
    for column in PATIENT_ID_COLUMNS:
        if column in raw.columns:
            values = raw[column].astype("string").str.strip()
            return values.where(values.notna() & values.ne(""))
    return None


def _digest(values: pd.Series, prefix: str, secret: str | None = None) -> pd.Series:
    if secret:
        digest = {v: prefix + hash_identifier(v, secret)[:32] for v in values.dropna().astype(str).unique()}
    else:
        digest = {v: prefix + hashlib.sha256(v.encode()).hexdigest()[:16] for v in values.dropna().astype(str).unique()}
    return values.dropna().astype(str).map(digest).reindex(values.index)


def build_member_key(clean: pd.DataFrame, raw: pd.DataFrame | None = None, secret: str | None = None) -> pd.DataFrame:
    """Columns member_key (hash, NaN when unknown) and member_key_source ('patient_id' | 'pseudo' | 'none').

    A patient id from the upload wins; a line without one falls back to the pseudo key. The two spaces are
    prefixed so a pseudo key can never equal a hashed id. `secret` makes the hash an HMAC (for storage).
    """
    has_parts = all(c in clean.columns for c in KEY_COLUMNS)
    pseudo = _digest(pseudo_member_key(clean), "k:", secret) if has_parts else pd.Series(np.nan, index=clean.index, dtype=object)
    ids = patient_ids(raw)
    patient = (_digest(ids.reindex(clean.index), "p:", secret) if ids is not None
               else pd.Series(np.nan, index=clean.index, dtype=object))
    key = patient.where(patient.notna(), pseudo)
    source = pd.Series("none", index=clean.index, dtype=object)
    source[pseudo.notna()] = "pseudo"
    source[patient.notna()] = "patient_id"
    return pd.DataFrame({"member_key": key, "member_key_source": source}, index=clean.index)


def _join(*parts: pd.Series) -> pd.Series:
    """'|'-joined text of the parts; NaN when any part is missing. A comprehension, so it never depends on the string backend."""
    frame = pd.concat(list(parts), axis=1)
    complete = frame.notna().all(axis=1)
    joined = ["|".join(map(str, row)) if ok else None for row, ok in zip(frame.itertuples(index=False, name=None), complete, strict=True)]
    return pd.Series(joined, index=frame.index, dtype=object)


def repeat_columns(frame: pd.DataFrame, member: pd.Series, window_days: int = REPEAT_WINDOW_DAYS) -> pd.DataFrame:
    """REPEAT_COLUMNS for every line of `frame` (event_dt, request_key, service_key), with `member` as the key.

    rep_visits_prior_14d         earlier requests of the same member in the window (any service)
    rep_same_service_prior_14d   earlier requests of the same member and service in the window
    rep_same_service_days_since  days since the latest earlier request of that member and service (NaN: none)
    rep_same_service_same_day    earlier requests of the same member and service on the same calendar date
    rep_key_known                True when a key could be built for the line
    """
    service = frame["service_key"].astype(str)
    per_service = _join(member, service)
    per_day = _join(per_service, frame["event_dt"].dt.strftime("%Y-%m-%d"))
    any_service = repeat_features(frame, member, window_days)
    same_service = repeat_features(frame, per_service, window_days)
    same_day = repeat_features(frame, per_day, 1)
    return pd.DataFrame({
        "rep_key_known": member.notna(),
        "rep_visits_prior_14d": any_service["pm_prior_requests_14d"],
        "rep_same_service_prior_14d": same_service["pm_prior_requests_14d"],
        "rep_same_service_days_since": same_service["pm_days_since_last"],
        "rep_same_service_same_day": same_day["pm_prior_requests_14d"],
    }, index=frame.index)


def add_repeat_features(clean: pd.DataFrame, raw: pd.DataFrame | None = None, window_days: int = REPEAT_WINDOW_DAYS) -> pd.DataFrame:
    """Copy of `clean` plus REPEAT_COLUMNS (see `repeat_columns`) and member_key_source, from the lines of this one frame."""
    out = clean.copy()
    if len(clean) == 0:  # nothing to compare; keep the output schema stable
        out["member_key_source"] = pd.Series(dtype=object)
        out["rep_key_known"] = pd.Series(dtype=bool)
        for column in REPEAT_COLUMNS:
            if column != "rep_key_known":
                out[column] = pd.Series(dtype=float)
        return out
    keys = build_member_key(clean, raw)
    member = keys["member_key"]
    out["member_key_source"] = keys["member_key_source"]
    if clean["request_key"].nunique(dropna=True) <= 1:  # one request (a real-time call): nothing earlier to count
        out["rep_key_known"] = member.notna()
        out["rep_visits_prior_14d"] = 0.0
        out["rep_same_service_prior_14d"] = 0.0
        out["rep_same_service_days_since"] = np.nan
        out["rep_same_service_same_day"] = 0.0
        return out
    for column, values in repeat_columns(clean, member, window_days).items():
        out[column] = values
    return out


HISTORY_COLUMNS = ("member_key", "service_key", "event_date", "request_hash")


def merge_history(clean: pd.DataFrame, member: pd.Series, history: pd.DataFrame,
                  window_days: int = REPEAT_WINDOW_DAYS) -> pd.DataFrame:
    """Copy of `clean` whose REPEAT_COLUMNS also count the stored `history` (HISTORY_COLUMNS) of the same members.

    `member` is the lines' key in the history's space (the HMAC). History rows have a date only: they sit at midnight,
    and a line scored at midnight is moved one minute later here, so a stored request of the same date counts as
    earlier. The caller leaves out stored rows of the requests being scored (else a file scored twice counts itself).
    """
    if history.empty or member.notna().sum() == 0:
        return clean
    current = pd.DataFrame({
        "event_dt": clean["event_dt"].where(clean["event_dt"].ne(clean["event_dt"].dt.normalize()),
                                            clean["event_dt"] + pd.Timedelta(minutes=1)),
        "request_key": clean["request_key"].astype(object), "service_key": clean["service_key"].astype(object),
    }).reset_index(drop=True)
    past = pd.DataFrame({
        "event_dt": pd.to_datetime(history["event_date"]), "request_key": "h:" + history["request_hash"].astype(str),
        "service_key": history["service_key"].astype(object),
    }).reset_index(drop=True)
    frame = pd.concat([past, current], ignore_index=True)
    keys = pd.concat([history["member_key"].astype(object), member.astype(object)], ignore_index=True)
    columns = repeat_columns(frame, keys, window_days).iloc[len(past):]
    out = clean.copy()
    for column in REPEAT_COLUMNS:
        out[column] = columns[column].to_numpy()
    return out
