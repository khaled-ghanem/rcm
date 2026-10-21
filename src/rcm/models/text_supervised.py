"""Supervised text model: from the diagnosis text, the complaint and the service name to "will this line be cut?".

The unsupervised TF-IDF + SVD block (features/blocks/text.py) gained almost nothing because the SVD never sees the
target. This model learns directly which words (and word pairs) go with a cut, and with a medical-necessity cut in
particular, and hands the result to the main model as one feature each.

Leakage is the danger: if the main model is trained on text scores of lines the text model was fitted on, the scores look
far better than they will on new data and the main model over-trusts them. So every score for the fit rows is
OUT-OF-FOLD: a line is scored by a text model that never saw its fold. Folds are blocks of time and keep every request
whole, so a request is never split between the data a score was learned from and the line it is given to.
Calibration and valid rows are scored by a text model fitted on all fit rows.

Documents repeat massively (a few thousand distinct diagnosis/service texts cover millions of lines), so everything is
done on the distinct documents with counts as weights.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.sparse import csr_matrix, hstack
from scipy.special import expit
from sklearn.feature_extraction.text import HashingVectorizer
from sklearn.preprocessing import normalize

from rcm.data.dataset import Partitions
from rcm.features.blocks.common import request_groups
from rcm.logging import get_logger

log = get_logger("text_supervised")

TARGET_CUT = "cut"
TARGET_MN = "mn"
TARGETS = (TARGET_CUT, TARGET_MN)
COLUMNS = {TARGET_CUT: "text_p_cut", TARGET_MN: "text_p_mn"}
N_FOLDS = 5
MIN_DOCS = 200  # lines with usable text in fit
MAX_VECTOR_DOCS = 200_000
# Both limits are OFF by default because each one drops information. Turn them on only if memory forces it.
MAX_UNIQUE_DOCS: int | None = None  # keep only this many most frequent distinct documents; rarer ones get no score
MAX_DOC_CHARS: int | None = None  # cut each document to this many characters
CHUNK = 50_000
MAX_ITER = 150  # L-BFGS iterations
C = 1.0  # inverse regularisation strength


def documents(df: pd.DataFrame) -> pd.Series:
    """Diagnosis text + complaint + service name, lower-cased. "" where the clinical fields are not reliable."""
    def column(name: str) -> pd.Series:
        return df[name].fillna("").astype(str).str.strip().str.lower() if name in df else pd.Series("", index=df.index)

    text = column("icd_text") + " | " + column("chief_complains")
    reliable = ~df["clinical_defect"].fillna(False).astype(bool) if "clinical_defect" in df else pd.Series(True, index=df.index)
    has_clinical = text.str.strip(" |").ne("") & reliable
    return (text + " | " + column("service_name")).where(has_clinical, "")


def targets(df: pd.DataFrame) -> dict[str, np.ndarray]:
    """cut: the line was cut. mn: it was cut and the reason code is in the medical-necessity family."""
    cut = df["y_cut"].to_numpy(dtype=float)
    family = df["chi_family"] if "chi_family" in df else pd.Series(None, index=df.index, dtype=object)
    return {TARGET_CUT: cut, TARGET_MN: cut * family.eq("MN").to_numpy(dtype=float)}


def time_folds(df: pd.DataFrame, n_folds: int = N_FOLDS) -> np.ndarray:
    """Fold id per row: blocks of time (by each request's first service time), every request in one fold."""
    groups = request_groups(df)
    first = df.groupby(groups)["event_dt"].transform("min")
    rank = first.rank(method="min", na_option="bottom")  # requests share a rank, so they share a fold
    return np.minimum((rank.to_numpy() / (len(df) + 1) * n_folds).astype(int), n_folds - 1)


class ChunkedMatrix:
    """A sparse matrix kept as a list of row blocks, never joined into one.

    Joining blocks (vstack) and slicing rows or columns each copy the whole matrix; at millions of distinct documents
    those copies are what ran the experiment out of memory. The model needs only X w and X^T r, and both work block by
    block on the original arrays (the transpose of a CSR block is a CSC view, not a copy).
    """

    def __init__(self, chunks: list[csr_matrix], n_columns: int) -> None:
        self.chunks = chunks
        self.shape = (sum(c.shape[0] for c in chunks), n_columns)

    @property
    def nnz(self) -> int:
        return int(sum(c.nnz for c in self.chunks))

    def compress_columns(self) -> None:
        """Renumber the columns to only those that occur, in place (no copy): the hashed space is mostly empty columns,
        and the optimiser's cost grows with the number of columns."""
        used = np.unique(np.concatenate([np.unique(c.indices) for c in self.chunks])) if self.chunks else np.zeros(0, dtype=np.int64)
        remap = np.zeros(self.shape[1], dtype=np.int32)
        remap[used] = np.arange(len(used), dtype=np.int32)
        for c in self.chunks:
            c.indices = remap[c.indices].astype(c.indices.dtype, copy=False)
            c._shape = (c.shape[0], len(used))
        self.shape = (self.shape[0], len(used))

    def matvec(self, w: np.ndarray) -> np.ndarray:
        w32 = w.astype(np.float32, copy=False)
        if not self.chunks:
            return np.zeros(0)
        return np.concatenate([np.asarray(c @ w32, dtype=np.float64) for c in self.chunks])

    def rmatvec(self, r: np.ndarray) -> np.ndarray:
        out = np.zeros(self.shape[1], dtype=np.float64)
        start = 0
        for c in self.chunks:
            stop = start + c.shape[0]
            out += np.asarray(c.T @ r[start:stop].astype(np.float32), dtype=np.float64)
            start = stop
        return out


@dataclass
class HashedTfidf:
    """TF-IDF over hashed word and character n-grams, computed in chunks.

    A vocabulary-based vectoriser keeps every distinct n-gram of the documents in a Python dictionary before it prunes
    it, which is what exhausts memory on millions of free-text complaints. Hashing needs no vocabulary: memory stays
    bounded by one chunk, and no n-gram is dropped (a rare n-gram just keeps a rare weight). Arabic and English spellings
    both work because the character n-grams do not depend on a word list.
    """

    N_FEATURES = 2**20

    def __init__(self) -> None:
        common = {"n_features": self.N_FEATURES, "alternate_sign": False, "norm": None, "dtype": np.float32}
        self.word = HashingVectorizer(analyzer="word", ngram_range=(1, 2), **common)
        self.char = HashingVectorizer(analyzer="char_wb", ngram_range=(3, 4), **common)
        self.idf: np.ndarray | None = None

    def _counts(self, docs: pd.Series | pd.Index) -> csr_matrix:
        return hstack([self.word.transform(docs), self.char.transform(docs)]).tocsr()

    def fit(self, docs: pd.Series) -> HashedTfidf:
        document_frequency = np.zeros(2 * self.N_FEATURES, dtype=np.float64)
        for start in range(0, len(docs), CHUNK):
            counts = self._counts(docs.iloc[start:start + CHUNK])
            document_frequency += np.bincount(counts.indices, minlength=2 * self.N_FEATURES)
        self.idf = (np.log((1.0 + len(docs)) / (1.0 + document_frequency)) + 1.0).astype(np.float32)  # sklearn's smooth idf
        return self

    def transform(self, docs: pd.Index | pd.Series) -> ChunkedMatrix:
        assert self.idf is not None, "fit first"
        chunks = []
        for start in range(0, len(docs), CHUNK):
            counts = self._counts(docs[start:start + CHUNK])
            counts.data = (1.0 + np.log(counts.data)).astype(np.float32)  # sublinear tf
            chunks.append(normalize(counts.multiply(self.idf).tocsr(), copy=False))
        return ChunkedMatrix(chunks, 2 * self.N_FEATURES)


@dataclass
class DocTable:
    """Distinct documents with the matrix that represents them (documents of every partition, vocabulary from fit)."""

    uniques: np.ndarray
    matrix: ChunkedMatrix
    codes: dict[str, np.ndarray]  # partition name -> index into `uniques` per row, -1 for "no document"


def _cut(docs: pd.Series) -> pd.Series:
    return docs if MAX_DOC_CHARS is None else docs.str.slice(0, MAX_DOC_CHARS)


def _row_groups(frame: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """(group id per row, index of the first row of each group) for rows with the same text fields.

    Works on a hash of the fields, so no per-row document string is ever built: only one per distinct combination.
    """
    columns = [c for c in ("icd_text", "chief_complains", "service_name", "clinical_defect") if c in frame]
    hashed = pd.util.hash_pandas_object(frame[columns], index=False).to_numpy()
    group = pd.factorize(hashed)[0]
    first = np.unique(group, return_index=True)[1]
    return group, first


def build_doc_table(frames: dict[str, pd.DataFrame], fit_name: str = "fit") -> DocTable | None:
    local: dict[str, tuple[np.ndarray, pd.Series]] = {}
    for name, frame in frames.items():
        group, first = _row_groups(frame)
        local[name] = (group, _cut(documents(frame.iloc[first])).reset_index(drop=True))
    fit_group, fit_docs = local[fit_name]
    if int((fit_docs.ne("").to_numpy()[fit_group]).sum()) < MIN_DOCS:
        return None
    distinct = pd.concat([docs[docs.ne("")] for _, docs in local.values()]).unique()
    uniques = pd.Index(distinct)
    codes: dict[str, np.ndarray] = {}
    for name, (group, docs) in local.items():
        group_code = np.where(docs.ne("").to_numpy(), uniques.get_indexer(docs.where(docs.ne(""))), -1)
        codes[name] = group_code[group]
    if MAX_UNIQUE_DOCS is not None and len(uniques) > MAX_UNIQUE_DOCS:  # keep the most frequent documents; the rest get no score (NaN)
        counts = np.bincount(np.concatenate([c[c >= 0] for c in codes.values()]), minlength=len(uniques))
        keep = np.sort(np.argsort(-counts, kind="stable")[:MAX_UNIQUE_DOCS])
        remap = np.full(len(uniques), -1)
        remap[keep] = np.arange(len(keep))
        codes = {name: np.where(c >= 0, remap[np.maximum(c, 0)], -1) for name, c in codes.items()}
        uniques = uniques[keep]
    vocabulary_docs = pd.Series(fit_docs[fit_docs.ne("")].unique())
    if len(vocabulary_docs) > MAX_VECTOR_DOCS:
        vocabulary_docs = vocabulary_docs.sample(MAX_VECTOR_DOCS, random_state=0)
    vectorizer = HashedTfidf().fit(vocabulary_docs)
    matrix = vectorizer.transform(uniques)
    matrix.compress_columns()  # the n-grams that occur only in calib/valid are in the matrix too: all kept, none dropped
    return DocTable(uniques.to_numpy(dtype=object), matrix, codes)


@dataclass
class LinearLogit:
    """A fitted logistic model: probability = sigmoid(x . coef + intercept)."""

    coef: np.ndarray
    intercept: float


def _fit_weighted(table: DocTable, codes: np.ndarray, y: np.ndarray, max_iter: int = MAX_ITER) -> LinearLogit | None:
    """L2-regularised logistic regression on the distinct documents, exact, with no copy of the matrix.

    Each distinct document carries its count of lines and of positive lines, so the loss equals the loss over every line:
        sum_d [ n_d * log(1 + e^z_d) - pos_d * z_d ] + |w|^2 / (2 C),   z_d = x_d . w + b
    Documents the rows in `codes` do not use have weight zero. L-BFGS needs only X w and X^T r (ChunkedMatrix).
    """
    keep = codes >= 0
    if not keep.any() or len(np.unique(y[keep])) < 2:
        return None
    n = len(table.uniques)
    positive = np.bincount(codes[keep], weights=y[keep], minlength=n)
    lines = np.bincount(codes[keep], minlength=n).astype(float)
    n_features = table.matrix.shape[1]
    matrix = table.matrix
    count = [0]

    def objective(theta: np.ndarray) -> tuple[float, np.ndarray]:
        w, b = theta[:-1], theta[-1]
        z = matrix.matvec(w) + b
        loss = float(np.sum(lines * np.logaddexp(0.0, z) - positive * z) + 0.5 * float(w @ w) / C)
        residual = lines * expit(z) - positive
        grad_w = matrix.rmatvec(residual) + w / C
        count[0] += 1
        return loss, np.append(grad_w, residual.sum())

    start = np.zeros(n_features + 1)
    start[-1] = np.log(positive.sum() / max(lines.sum() - positive.sum(), 1.0))  # begin at the base rate
    result = minimize(objective, start, jac=True, method="L-BFGS-B", options={"maxiter": max_iter, "maxcor": 5})
    log.info("fit: %d evaluations, loss %.1f, peak memory %.1f GB", count[0], result.fun, peak_gb())
    return LinearLogit(result.x[:-1].astype(np.float32), float(result.x[-1]))


def _score(model: LinearLogit | None, table: DocTable, codes: np.ndarray) -> np.ndarray:
    """Probability per row, NaN for a row without a document (or when no model could be fitted)."""
    out = np.full(len(codes), np.nan)
    if model is None:
        return out
    present = codes >= 0
    if not present.any():
        return out
    probabilities = expit(table.matrix.matvec(model.coef) + model.intercept)
    out[present] = probabilities[codes[present]]
    return out


def peak_gb() -> float:
    """Peak resident memory of this process so far, in GB (Linux reports KB)."""
    import resource

    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6


def text_scores(partitions: Partitions, n_folds: int = N_FOLDS) -> pd.DataFrame:
    """The two text scores for every fit, calib and valid row (index as in the partitions).

    fit rows: out-of-fold. calib and valid rows: from a model fitted on all of fit. Empty when there is too little text.
    """
    frames = {"fit": partitions.fit, "calib": partitions.calib, "valid": partitions.valid}
    index = pd.concat([f.index.to_series() for f in frames.values()]).index
    out = pd.DataFrame(np.nan, index=index, columns=list(COLUMNS.values()))
    table = build_doc_table(frames)
    if table is None:
        return out
    log.info("documents: %d distinct, matrix %d nonzeros, peak memory %.1f GB", len(table.uniques), table.matrix.nnz, peak_gb())
    fit_targets = targets(partitions.fit)
    folds = time_folds(partitions.fit, n_folds)
    for target, column in COLUMNS.items():
        y = fit_targets[target]
        fit_scores = np.full(len(partitions.fit), np.nan)
        for fold in range(n_folds):
            held = folds == fold
            model = _fit_weighted(table, np.where(held, -1, table.codes["fit"]), y)
            fit_scores[held] = _score(model, table, table.codes["fit"])[held]
        out.loc[partitions.fit.index, column] = fit_scores
        full = _fit_weighted(table, table.codes["fit"], y)
        for name in ("calib", "valid"):
            out.loc[frames[name].index, column] = _score(full, table, table.codes[name])
        log.info("text model '%s' scored, peak memory %.1f GB", target, peak_gb())
    return out
