"""Predictor: routes each line to the full or the no-clinical model and returns calibrated probabilities."""

from __future__ import annotations

import numpy as np
import pandas as pd

from rcm.features.chunking import DEFAULT_CHUNK_ROWS, iter_request_chunks
from rcm.models.calibrate import PROBABILITY_COLUMNS
from rcm.models.registry import LoadedModel

OUTPUT_COLUMNS = [*PROBABILITY_COLUMNS, "model_used", "clinical_quality"]
MODEL_FULL = "full"
MODEL_NO_CLINICAL = "no_clinical"
QUALITY_OK = "ok"
QUALITY_MISSING = "missing_fields"
QUALITY_DEFECT = "defect_month"


def route_lines(df: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """Return (use_full_model, clinical_quality) per line."""
    defect = df["clinical_defect"].fillna(False).astype(bool)
    has_clinical = df["has_icd"].fillna(False).astype(bool) | df["has_text"].fillna(False).astype(bool)
    use_full = has_clinical & ~defect
    quality = pd.Series(QUALITY_OK, index=df.index)
    quality[~has_clinical] = QUALITY_MISSING
    quality[defect] = QUALITY_DEFECT
    return use_full, quality


class Predictor:
    def __init__(self, full: LoadedModel, no_clinical: LoadedModel, chunk_rows: int = DEFAULT_CHUNK_ROWS) -> None:
        self.full = full
        self.no_clinical = no_clinical
        self.chunk_rows = chunk_rows

    @staticmethod
    def _score(loaded: LoadedModel, df: pd.DataFrame) -> pd.DataFrame:
        features = loaded.model.pipeline.transform(df)
        raw = loaded.model.predict_raw(features)
        return loaded.calibrators.apply(raw["cut"], raw["reject"], index=df.index)

    def _predict_chunk(self, df: pd.DataFrame) -> pd.DataFrame:
        use_full, quality = route_lines(df)
        out = pd.DataFrame(index=df.index, columns=OUTPUT_COLUMNS)
        for mask, loaded, label in ((use_full, self.full, MODEL_FULL), (~use_full, self.no_clinical, MODEL_NO_CLINICAL)):
            if mask.any():
                out.loc[mask, PROBABILITY_COLUMNS] = self._score(loaded, df.loc[mask]).to_numpy()
                out.loc[mask, "model_used"] = label
        out["clinical_quality"] = quality
        out[PROBABILITY_COLUMNS] = out[PROBABILITY_COLUMNS].astype(float)
        return out

    def predict_frame(self, df: pd.DataFrame) -> pd.DataFrame:
        if len(df) == 0:
            return pd.DataFrame(columns=OUTPUT_COLUMNS, index=df.index)
        parts = [self._predict_chunk(c) for c in iter_request_chunks(df, self.chunk_rows)]
        return pd.concat(parts).reindex(df.index)

    @property
    def p_cut_min(self) -> dict[str, float]:
        return {
            MODEL_FULL: float(self.full.thresholds["p_cut_min"]),
            MODEL_NO_CLINICAL: float(self.no_clinical.thresholds["p_cut_min"]),
        }

    def line_p_cut_min(self, df: pd.DataFrame, predictions: pd.DataFrame) -> pd.Series:
        """The alert threshold that applies to each line: its payer's own if it has one, else its model's."""
        from rcm.models.thresholds import per_line_p_cut_min

        out = pd.Series(np.nan, index=df.index, dtype=float)
        for label, loaded in ((MODEL_FULL, self.full), (MODEL_NO_CLINICAL, self.no_clinical)):
            mask = (predictions["model_used"] == label).to_numpy()
            if mask.any():
                payers = df.loc[mask, "payer"] if "payer" in df else None
                out[mask] = per_line_p_cut_min(
                    payers, float(loaded.thresholds["p_cut_min"]), loaded.thresholds.get("payer_p_cut_min")
                )
        return out

    def alert_flags(self, df: pd.DataFrame, predictions: pd.DataFrame) -> pd.Series:
        from rcm.models.thresholds import should_alert

        flags = pd.Series(False, index=df.index)
        line_min = self.line_p_cut_min(df, predictions)
        for label, loaded in ((MODEL_FULL, self.full), (MODEL_NO_CLINICAL, self.no_clinical)):
            mask = (predictions["model_used"] == label).to_numpy()
            if mask.any():
                flags[mask] = should_alert(
                    predictions.loc[mask, "p_cut"].to_numpy(), df.loc[mask, "request_amount"].to_numpy(),
                    line_min[mask].to_numpy(), loaded.cost,
                )
        return flags
