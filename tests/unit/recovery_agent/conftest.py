"""A small world (the same synthetic frame as tests/unit/world) written to a temporary database for the agent."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from rcm.recovery_agent.evaluation.harness import EVAL_TENANT, environment
from rcm.world.base import BasePopulation
from rcm.world.synthetic import WorldConfig, generate_world

_spec = importlib.util.spec_from_file_location("world_fixtures", Path(__file__).parents[1] / "world" / "conftest.py")
_fixtures = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fixtures)


@pytest.fixture(scope="session")
def agent_world():
    base = BasePopulation.from_frame(_fixtures.make_clean_frame(), source={"path": "synthetic test frame"})
    return generate_world(base, WorldConfig(seed=11, claims=600, rates=dict(_fixtures.BOOSTED)))


@pytest.fixture(scope="session")
def agent_sessions(agent_world, tmp_path_factory):
    return environment(agent_world, tmp_path_factory.mktemp("agent-db"))


@pytest.fixture(scope="session")
def tenant():
    return EVAL_TENANT


@pytest.fixture(scope="session")
def world_fixtures():
    """The synthetic frame helpers of tests/unit/world (make_clean_frame, BOOSTED)."""
    return _fixtures
