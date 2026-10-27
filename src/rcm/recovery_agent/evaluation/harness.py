"""Run a recovery agent over the cases of a world, round by round, against the simulated payer.

The agent gets a database holding the visible world (a temporary SQLite file: `kb.write_world` + the shared regulations)
and reads it only through its tools; the payer and the metrics read the world's truth. A case ends when the agent's
package sends nothing, or after `max_rounds`. The hospital answers each payer decision `turnaround_days` later (a person
reviews every package before it goes).
"""

from __future__ import annotations

import copy
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Protocol

from sqlalchemy.orm import Session, sessionmaker

from rcm.db.session import create_schema, make_engine, make_session_factory
from rcm.recovery_agent.evaluation.payer import PayerConfig, SimulatedPayer
from rcm.recovery_agent.evaluation.staff import StaffSimulator
from rcm.recovery_agent.types import Exchange, Package, PayerResponse
from rcm.world import kb
from rcm.world.synthetic import World

EVAL_TENANT = "sandbox-eval"


class RecoveryAgent(Protocol):
    name: str

    def prepare(self, case_id: str, claim_ref: str, round_: int, history: list[Exchange]) -> Package: ...


AgentFactory = Callable[[sessionmaker[Session], str], RecoveryAgent]


@dataclass(frozen=True)
class EvalConfig:
    split: str | None = "test"  # None runs every case
    max_rounds: int = 3
    turnaround_days: int = 3
    limit: int | None = None
    payer: PayerConfig = field(default_factory=PayerConfig)
    staff: bool = True  # people complete the agent's tasks between rounds (portal lookups, uploads, addenda)
    staff_completion: float = 0.8  # ... but not all of them


@dataclass
class CaseRun:
    case: dict
    packages: list[Package]  # every package the agent produced, the last one may send nothing
    exchanges: list[Exchange]
    seconds: float = 0.0


@dataclass
class EvalRun:
    agent: str
    config: EvalConfig
    runs: list[CaseRun]
    payer: SimulatedPayer
    seconds: float
    staff: dict = field(default_factory=dict)  # tasks done by kind, and how many brought something


def environment(world: World, folder: Path, tenant: str = EVAL_TENANT) -> sessionmaker[Session]:
    """A database with the visible part of the world for `tenant` and the shared regulations."""
    engine = make_engine(f"sqlite:///{folder / 'eval.db'}")
    create_schema(engine)
    sessions = make_session_factory(engine)
    kb.seed_official(sessions)
    kb.write_world(sessions, world, tenant)
    return sessions


def select_cases(world: World, config: EvalConfig) -> list[dict]:
    cases = [c for c in world.cases if config.split is None or c["split"] == config.split]
    return cases[: config.limit] if config.limit else cases


def run_evaluation(world: World, make_agent: AgentFactory, config: EvalConfig | None = None,
                   sessions: sessionmaker[Session] | None = None) -> EvalRun:
    config = config or EvalConfig()
    started = time.perf_counter()
    world = copy.deepcopy(world)  # the staff change the world (uploads, addenda); every run starts from the same one
    with tempfile.TemporaryDirectory(prefix="rcm-eval-") as tmp:
        own = sessions is None
        db = environment(world, Path(tmp)) if sessions is None else sessions
        agent = make_agent(db, EVAL_TENANT)
        payer = SimulatedPayer(world, world.cases, config.payer)
        staff = (StaffSimulator(world, db, EVAL_TENANT, payer.truth, config.staff_completion)
                 if config.staff and own else None)
        runs = [_run_case(case, agent, payer, staff, config) for case in select_cases(world, config)]
        if own:
            db.kw["bind"].dispose()
    return EvalRun(agent.name, config, runs, payer, time.perf_counter() - started, dict(staff.done) if staff else {})


def _run_case(case: dict, agent: RecoveryAgent, payer: SimulatedPayer, staff: StaffSimulator | None,
              config: EvalConfig) -> CaseRun:
    started = time.perf_counter()
    payer_decided = clock = date.fromisoformat(case["decided_on"])  # deadlines run from the payer's last decision
    packages: list[Package] = []
    exchanges: list[Exchange] = []
    for round_ in range(1, config.max_rounds + 1):
        package = agent.prepare(case["case_id"], case["claim_ref"], round_, list(exchanges))
        packages.append(package)
        worked = staff.complete(package) if staff is not None else False
        if package.sending():
            sent_on = clock + timedelta(days=config.turnaround_days)
            response = payer.respond(package, sent_on, payer_decided)
            exchanges.append(Exchange(package, response, sent_on))
            payer_decided = clock = response.decided_on
        elif worked:  # nothing sent, but a task brought something: look again once it is done
            clock += timedelta(days=config.turnaround_days)
            exchanges.append(Exchange(package, PayerResponse(case["case_id"], round_, clock, []), clock))
        else:
            break
    return CaseRun(case, packages, exchanges, time.perf_counter() - started)
