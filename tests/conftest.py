import os
import sys
from pathlib import Path

# No test loads the 4.4 GB local model or reaches AWS by accident: a test that needs either sets it up itself.
os.environ["RCM_LLM_PROVIDER"] = "none"
os.environ["RCM_S3_BUCKET"] = ""
# Under pytest-xdist every worker would start one OpenMP thread per core (LightGBM, numpy); 16 workers times 16
# threads stall the machine. One thread per worker keeps the parallel run fast.
if os.environ.get("PYTEST_XDIST_WORKER"):
    for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ.setdefault(name, "1")

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT / "src", ROOT / "tests"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import pytest  # noqa: E402


@pytest.fixture(scope="session")
def synthetic_csv(tmp_path_factory):
    from synth import write_synthetic_csv

    path = tmp_path_factory.mktemp("synth") / "claims.csv"
    write_synthetic_csv(str(path), n_requests=4000, seed=1)
    return path


@pytest.fixture(scope="session")
def clean_synth(synthetic_csv):
    from rcm.data.claims_parser import load_claims

    clean, _ = load_claims(str(synthetic_csv))
    return clean


@pytest.fixture(scope="session")
def partitions(clean_synth):
    from rcm.data.dataset import make_partitions

    return make_partitions(clean_synth)


@pytest.fixture(scope="session")
def registry_with_models(partitions, clean_synth, tmp_path_factory):
    from rcm.features.spec import DEFAULT_GROUPS, NO_CLINICAL_GROUPS
    from rcm.models.build import build_model
    from rcm.models.registry import Registry
    from rcm.models.thresholds import CostConfig

    registry = Registry(tmp_path_factory.mktemp("registry"))
    defects = sorted(clean_synth.loc[clean_synth["clinical_defect"], "event_month"].unique())
    common = dict(
        partitions=partitions, registry=registry, cost=CostConfig(), service_code_map={"X": "Y"},
        defect_months=defects, params={"max_rounds": 60, "min_data_in_leaf": 30}, seeds=(1, 2),
    )
    build_model("full", groups=DEFAULT_GROUPS, **common)
    build_model("no_clinical", groups=NO_CLINICAL_GROUPS, **common)
    return registry


@pytest.fixture(scope="session")
def predictor(registry_with_models):
    from rcm.models.predict import Predictor

    return Predictor(registry_with_models.load("full"), registry_with_models.load("no_clinical"))


API_DIR = ROOT / "tests" / "api"


def pytest_collection_modifyitems(config, items):
    # Every test under tests/api gets the "api" marker from its path, so the files need no decorator.
    for item in items:
        if API_DIR in item.path.parents:
            item.add_marker(pytest.mark.api)
