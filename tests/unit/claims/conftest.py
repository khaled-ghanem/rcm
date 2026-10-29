"""A small synthetic world in a temporary database (the frame of tests/unit/world), and an empty real tenant beside it."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from rcm.db.session import create_schema, make_engine, make_session_factory
from rcm.recovery_agent.evaluation.harness import EVAL_TENANT, environment
from rcm.recovery_agent.tools import Toolbox
from rcm.world import kb
from rcm.world.base import BasePopulation
from rcm.world.synthetic import WorldConfig, generate_world

_spec = importlib.util.spec_from_file_location("world_fixtures", Path(__file__).parents[1] / "world" / "conftest.py")
_fixtures = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fixtures)


@pytest.fixture(scope="session")
def claims_world():
    base = BasePopulation.from_frame(_fixtures.make_clean_frame(1500), source={"path": "synthetic test frame"})
    return generate_world(base, WorldConfig(seed=13, claims=500, rates=dict(_fixtures.BOOSTED)))


@pytest.fixture(scope="session")
def claims_sessions(claims_world, tmp_path_factory):
    return environment(claims_world, tmp_path_factory.mktemp("claims-db"))


@pytest.fixture()
def tools(claims_sessions):
    return Toolbox(claims_sessions, EVAL_TENANT)


@pytest.fixture(scope="session")
def issues(claims_world):
    """(claim_ref, item_seq) -> (mechanism, the case's knowledge flags) for every issue of the answer key."""
    return {(c["claim_ref"], i["item_seq"]): (i["mechanism"], c["knowledge"]) for c in claims_world.cases for i in c["issues"]}


@pytest.fixture()
def real_sessions(tmp_path):
    """An empty database with the shared regulations, for a real (uploading) tenant."""
    engine = make_engine(f"sqlite:///{tmp_path / 'real.db'}")
    create_schema(engine)
    sessions = make_session_factory(engine)
    kb.seed_official(sessions)
    return sessions
