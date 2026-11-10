"""File-based model registry: models/registry/<name>/<version>/ plus aliases (latest, production)."""

from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import joblib

from rcm.features.pipeline import FeaturePipeline
from rcm.models.calibrate import Calibrators
from rcm.models.reference import ReferenceProfile
from rcm.models.thresholds import CostConfig
from rcm.models.train import TrainedModel

REQUIRED_METADATA_KEYS = (
    "model_name", "version", "feature_names", "groups", "params", "seeds", "train_rows", "created_at",
    "normalizer_version", "defect_months", "p_cut_histogram", "best_rounds", "pipeline_signature",
)
ALIASES_FILE = "aliases.json"
REFERENCE_FILE = "reference_profile.json"


class RegistryError(RuntimeError):
    pass


@dataclass
class LoadedModel:
    name: str
    version: str
    model: TrainedModel
    calibrators: Calibrators
    thresholds: dict[str, Any]
    cost: CostConfig
    metrics: dict[str, Any]
    metadata: dict[str, Any]
    service_code_map: dict[str, str]
    reference: ReferenceProfile | None = None  # absent in versions saved before the profile existed


def _git_sha() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=5)
        return out.stdout.strip() if out.returncode == 0 and out.stdout.strip() else "nogit"
    except (OSError, subprocess.SubprocessError):
        return "nogit"


def file_hash(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]


def new_version(now: datetime | None = None) -> str:
    return f"{(now or datetime.now(UTC)).strftime('%Y%m%d-%H%M%S')}-{_git_sha()}"


class Registry:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def _model_dir(self, name: str) -> Path:
        return self.root / name

    def list_models(self) -> dict[str, list[str]]:
        if not self.root.exists():
            return {}
        return {
            d.name: sorted(v.name for v in d.iterdir() if v.is_dir()) for d in sorted(self.root.iterdir()) if d.is_dir()
        }

    def create_version_dir(self, name: str, version: str | None = None) -> tuple[str, Path]:
        """Create models/registry/<name>/<version>/ for artefacts of any model kind (used by the reason model)."""
        version = version or new_version()
        target = self._model_dir(name) / version
        if target.exists():
            raise RegistryError(f"{name}/{version} already exists")
        target.mkdir(parents=True)
        return version, target

    def version_dir(self, name: str, version_or_alias: str = "latest") -> Path:
        return self._model_dir(name) / self.resolve(name, version_or_alias)

    def _read_aliases(self, name: str) -> dict[str, str]:
        path = self._model_dir(name) / ALIASES_FILE
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def aliases(self, name: str) -> dict[str, str]:
        """A model's aliases (alias -> version); empty when it has none."""
        return dict(self._read_aliases(name))

    def remove_alias(self, name: str, alias: str) -> bool:
        """Drop an alias (a hospital back on the general model); True when it existed."""
        aliases = self._read_aliases(name)
        if alias not in aliases:
            return False
        del aliases[alias]
        (self._model_dir(name) / ALIASES_FILE).write_text(json.dumps(aliases, indent=2), encoding="utf-8")
        return True

    def set_alias(self, name: str, version: str, alias: str) -> None:
        if not (self._model_dir(name) / version).is_dir():
            raise RegistryError(f"Unknown version {name}/{version}")
        aliases = self._read_aliases(name)
        aliases[alias] = version
        (self._model_dir(name) / ALIASES_FILE).write_text(json.dumps(aliases, indent=2), encoding="utf-8")

    def resolve(self, name: str, version_or_alias: str = "latest") -> str:
        aliases = self._read_aliases(name)
        if version_or_alias in aliases:
            return aliases[version_or_alias]
        versions = self.list_models().get(name, [])
        if version_or_alias == "latest":
            if not versions:
                raise RegistryError(f"No versions registered for {name!r}")
            return versions[-1]
        if version_or_alias in versions:
            return version_or_alias
        raise RegistryError(f"Unknown model reference {name}/{version_or_alias}")

    def save(
        self,
        model: TrainedModel,
        calibrators: Calibrators,
        thresholds: dict[str, Any],
        cost: CostConfig,
        metrics: dict[str, Any],
        service_code_map: dict[str, str],
        extra_metadata: dict[str, Any],
        version: str | None = None,
        reference: ReferenceProfile | None = None,
    ) -> str:
        version, target = self.create_version_dir(model.name, version)
        joblib.dump(model.boosters, target / "boosters.joblib")
        joblib.dump(calibrators, target / "calibrators.joblib")
        model.pipeline.save(target / "feature_pipeline")
        (target / "service_code_map.json").write_text(json.dumps(service_code_map, indent=2, sort_keys=True), "utf-8")
        if reference is not None:
            (target / REFERENCE_FILE).write_text(reference.dumps(), "utf-8")
        (target / "thresholds.json").write_text(json.dumps(thresholds, indent=2), "utf-8")
        (target / "costs.json").write_text(json.dumps(cost.to_dict(), indent=2), "utf-8")
        (target / "metrics.json").write_text(json.dumps(metrics, indent=2, default=float), "utf-8")
        metadata = {
            "model_name": model.name, "version": version, "feature_names": model.feature_names,
            "groups": list(model.pipeline.groups), "params": model.params, "seeds": list(model.seeds),
            "train_rows": model.train_rows, "created_at": datetime.now(UTC).isoformat(),
            "best_rounds": model.best_rounds, "pipeline_signature": model.pipeline.signature,
            **extra_metadata,
        }
        missing = [k for k in REQUIRED_METADATA_KEYS if k not in metadata]
        if missing:
            raise RegistryError(f"Metadata is missing keys: {missing}")
        (target / "metadata.json").write_text(json.dumps(metadata, indent=2, default=str), "utf-8")
        self.set_alias(model.name, version, "latest")
        return version

    def names(self, name: str = "full", version_or_alias: str = "latest") -> tuple[dict[str, str], ReferenceProfile | None]:
        """A version's service-code map and reference names, read without loading the model itself (Insights cleans
        the payers' answer files with them, exactly as the suite does)."""
        folder = self._model_dir(name) / self.resolve(name, version_or_alias)
        service_map = json.loads((folder / "service_code_map.json").read_text("utf-8"))
        reference = folder / REFERENCE_FILE
        return service_map, ReferenceProfile.loads(reference.read_text("utf-8")) if reference.exists() else None

    def load(self, name: str, version_or_alias: str = "latest") -> LoadedModel:
        version = self.resolve(name, version_or_alias)
        folder = self._model_dir(name) / version
        metadata = json.loads((folder / "metadata.json").read_text("utf-8"))
        pipeline = FeaturePipeline.load(folder / "feature_pipeline")
        if pipeline.columns != metadata["feature_names"]:
            raise RegistryError(f"{name}/{version}: feature list differs from the current spec")
        model = TrainedModel(
            name=name, pipeline=pipeline, boosters=joblib.load(folder / "boosters.joblib"),
            params=metadata["params"], seeds=tuple(metadata["seeds"]), train_rows=metadata["train_rows"],
        )
        return LoadedModel(
            name=name, version=version, model=model, calibrators=joblib.load(folder / "calibrators.joblib"),
            thresholds=json.loads((folder / "thresholds.json").read_text("utf-8")),
            cost=CostConfig(**json.loads((folder / "costs.json").read_text("utf-8"))),
            metrics=json.loads((folder / "metrics.json").read_text("utf-8")), metadata=metadata,
            service_code_map=json.loads((folder / "service_code_map.json").read_text("utf-8")),
            reference=ReferenceProfile.loads((folder / REFERENCE_FILE).read_text("utf-8")) if (folder / REFERENCE_FILE).exists() else None,
        )
