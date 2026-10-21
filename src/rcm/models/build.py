"""End-to-end model build: train, calibrate, choose thresholds, evaluate, register."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from rcm.data import claims_parser
from rcm.data.dataset import Partitions
from rcm.data.schema import PART_CALIB, PART_NO_CLINICAL, PART_VALID
from rcm.features.blocks.common import request_groups
from rcm.logging import get_logger
from rcm.models.calibrate import Calibrators, cross_fit_scores
from rcm.models.metrics import evaluate_binary
from rcm.models.reference import ReferenceProfile
from rcm.models.registry import LoadedModel, Registry
from rcm.models.thresholds import CostConfig, choose_thresholds, evaluate_policy
from rcm.models.train import DEFAULT_SEEDS, TrainedModel, train_model

log = get_logger("build")

HISTOGRAM_BINS = 20


def normalizer_version() -> str:
    return hashlib.sha256(Path(claims_parser.__file__).read_bytes()).hexdigest()[:12]


def _score(model: TrainedModel, calibrators: Calibrators, frame):
    raw = model.predict_raw(model.pipeline.transform(frame))
    return calibrators.apply(raw["cut"], raw["reject"], index=frame.index)


def build_model(
    name: str,
    partitions: Partitions,
    groups: tuple[str, ...],
    registry: Registry,
    cost: CostConfig,
    service_code_map: dict[str, str],
    defect_months: list[str],
    params: dict[str, Any] | None = None,
    seeds: tuple[int, ...] = DEFAULT_SEEDS,
    version: str | None = None,
    internal_stats: dict[str, dict[str, float]] | None = None,
) -> LoadedModel:
    model, _, x_calib = train_model(name, partitions, groups, params, seeds)
    calib = partitions.calib
    raw = model.predict_raw(x_calib)
    calibrators = Calibrators().fit(raw["cut"], calib["y_cut"].to_numpy(), raw["reject"], calib["y_rej"].to_numpy())
    calib_scores = cross_fit_scores(
        raw["cut"], calib["y_cut"].to_numpy(), raw["reject"], calib["y_rej"].to_numpy(), request_groups(calib).to_numpy()
    )
    thresholds = choose_thresholds(calib["y_cut"].to_numpy(), calib_scores["p_cut"].to_numpy(), cost, payers=calib["payer"])
    for payer, value in thresholds["payer_p_cut_min"].items():
        log.info("%s: payer %s alerts only at p_cut >= %s (global %.3f)", name, payer,
                 "never (precision floor not reachable)" if value >= 1.0 else f"{value:.3f}", thresholds["p_cut_min"])

    metrics: dict[str, Any] = {}
    for part_name, frame in ((PART_VALID, partitions.valid), (PART_NO_CLINICAL, partitions.test_no_clinical)):
        if len(frame) == 0:
            metrics[part_name] = {"n": 0}
            continue
        scores = _score(model, calibrators, frame)
        metrics[part_name] = {
            "cut": evaluate_binary(frame["y_cut"], scores["p_cut"]),
            "reject": evaluate_binary(frame["y_rej"], scores["p_reject"]),
            "policy": evaluate_policy(
                frame["y_cut"].to_numpy(), scores["p_cut"].to_numpy(), frame["request_amount"].to_numpy(), cost, thresholds,
                payers=frame["payer"],
            ),
        }
    valid_scores = _score(model, calibrators, partitions.valid) if len(partitions.valid) else None
    histogram = (
        np.histogram(valid_scores["p_cut"], bins=HISTOGRAM_BINS, range=(0, 1))[0].tolist()
        if valid_scores is not None else [0] * HISTOGRAM_BINS
    )
    version = registry.save(
        model, calibrators, thresholds, cost, metrics, service_code_map,
        {"normalizer_version": normalizer_version(), "defect_months": defect_months, "p_cut_histogram": histogram},
        version=version, reference=ReferenceProfile.fit(pd.concat([partitions.fit, calib]), internal_payers=internal_stats),
    )
    return registry.load(name, version)


__all__ = ["build_model", "normalizer_version", "PART_CALIB"]
