import pytest
from sqlalchemy import select

from rcm.db.models import RuleEventRecord
from rcm.db.session import create_schema, make_engine, make_session_factory
from rcm.rules.store import LifecycleError, NotFound, RuleStore

SEEDS = [
    {"id": "AD-ON", "pack": "national", "source": "General check", "title": "on", "family": "AD", "action": "soft",
     "message": "m", "when": {"all": [{"field": "dup_service_in_request", "op": "is_true"}]}},
    {"id": "SE-OFF", "pack": "custom", "title": "off", "family": "SE", "action": "soft", "message": "m", "enabled": False,
     "when": {"all": [{"field": "has_icd", "op": "is_false"}]}},
]


def custom(rule_id="AD-NEW", action="soft", **extra):
    return {"id": rule_id, "title": "new", "family": "AD", "action": action, "message": "m",
            "when": {"all": [{"field": "chk_missing_field", "op": "is_true"}]}, **extra}


@pytest.fixture()
def store():
    engine = make_engine("sqlite://")
    create_schema(engine)
    return RuleStore(make_session_factory(engine), SEEDS)


def test_first_seed_follows_the_file_and_rules_are_per_tenant(store):
    with store.sessions() as db:
        rows = {r["key"]: r for r in store.list_rules(db, "t1")}
    assert rows["AD-ON"]["status"] == "active" and rows["SE-OFF"]["status"] == "paused"
    assert rows["AD-ON"]["pack"] == "national" and rows["AD-ON"]["source"] == "General check"
    assert [r.id for r in store.active_ruleset("t1").rules] == ["AD-ON"]
    with store.sessions() as db:
        store.create_rule(db, "t2", "u", custom())
        assert "AD-NEW" not in {r["key"] for r in store.list_rules(db, "t1")}


def test_a_rule_added_to_the_file_later_arrives_as_a_draft(store):
    store.active_ruleset("t1")
    later = RuleStore(store.sessions, [*SEEDS, custom("AD-LATER")])
    with later.sessions() as db:
        assert {r["key"]: r["status"] for r in later.list_rules(db, "t1")}["AD-LATER"] == "draft"
        assert {r["key"]: r["status"] for r in later.list_rules(db, "fresh")}["AD-LATER"] == "active"


def test_full_lifecycle_and_the_active_ruleset_follows_it(store):
    with store.sessions() as db:
        store.create_rule(db, "t", "u", custom())
        assert "AD-NEW" not in store.active_ruleset("t").by_id()
        with pytest.raises(LifecycleError):
            store.transition(db, "t", "admin", "AD-NEW", 1, "approve")  # not measured yet
        store.start_measurement(db, "t", "u", "AD-NEW", 1)
        with pytest.raises(LifecycleError):
            store.start_measurement(db, "t", "u", "AD-NEW", 1)  # already running
        store.finish_measurement(db, "t", "AD-NEW", 1, "u", stats={"precision": 0.6, "support": 500})
        store.transition(db, "t", "admin", "AD-NEW", 1, "approve")
        store.transition(db, "t", "admin", "AD-NEW", 1, "activate", note="go")
    ruleset = store.active_ruleset("t")
    assert "AD-NEW" in ruleset.by_id() and ruleset.version.startswith("db-")
    with store.sessions() as db:
        store.transition(db, "t", "admin", "AD-NEW", 1, "pause")
        assert "AD-NEW" not in store.active_ruleset("t").by_id()
        store.transition(db, "t", "admin", "AD-NEW", 1, "activate")
        detail = store.get_rule(db, "t", "AD-NEW")
    assert detail["status"] == "active" and detail["versions"][0]["approved_by"] == "admin"
    assert [e["action"] for e in detail["events"]][:3] == ["activate", "pause", "activate"]
    assert detail["events"][-1]["action"] == "created"


def test_editing_a_measured_rule_opens_a_new_version_and_the_old_one_keeps_serving(store):
    with store.sessions() as db:
        store.save_draft(db, "t", "u", "AD-ON", {**SEEDS[0], "title": "changed"})
        detail = store.get_rule(db, "t", "AD-ON")
        assert [v["status"] for v in detail["versions"]] == ["active", "draft"] and detail["serving_version"] == 1
        assert store.active_ruleset("t").by_id()["AD-ON"].title == "on"
        store.save_draft(db, "t", "u", "AD-ON", {**SEEDS[0], "title": "changed again"})  # edits the open draft in place
        assert len(store.get_rule(db, "t", "AD-ON")["versions"]) == 2
        store.finish_measurement(db, "t", "AD-ON", 2, "u", stats={"precision": 0.5, "support": 300})
        store.save_draft(db, "t", "u", "AD-ON", {**SEEDS[0], "title": "third"})  # measured: frozen, so a new version
        statuses = [v["status"] for v in store.get_rule(db, "t", "AD-ON")["versions"]]
        assert statuses == ["active", "retired", "draft"]
        store.finish_measurement(db, "t", "AD-ON", 3, "u", stats={"precision": 0.5, "support": 300})
        store.transition(db, "t", "a", "AD-ON", 3, "approve")
        store.transition(db, "t", "a", "AD-ON", 3, "activate")
        statuses = [v["status"] for v in store.get_rule(db, "t", "AD-ON")["versions"]]
    assert statuses == ["retired", "retired", "active"]
    assert store.active_ruleset("t").by_id()["AD-ON"].title == "third"


def test_hard_rules_need_the_measured_bar(store):
    with store.sessions() as db:
        store.create_rule(db, "t", "u", custom("AD-HARD", action="hard"))
        store.finish_measurement(db, "t", "AD-HARD", 1, "u", stats={"precision": 0.97, "support": 5000})
        with pytest.raises(LifecycleError):
            store.transition(db, "t", "a", "AD-HARD", 1, "approve")
        store.finish_measurement(db, "t", "AD-HARD", 1, "u", stats={"precision": 0.99, "support": 250})
        store.transition(db, "t", "a", "AD-HARD", 1, "approve")
        store.transition(db, "t", "a", "AD-HARD", 1, "activate")
    assert store.active_ruleset("t").by_id()["AD-HARD"].action == "hard"


def test_validation_rules_may_be_approved_without_a_measurement(store):
    with store.sessions() as db:
        store.create_rule(db, "t", "u", custom("AD-VALID", validation=True), pack="national", source="SBS V3")
        store.transition(db, "t", "a", "AD-VALID", 1, "approve")
        assert store.get_rule(db, "t", "AD-VALID")["status"] == "approved"


def test_invalid_requests_are_refused(store):
    with store.sessions() as db:
        with pytest.raises(LifecycleError):
            store.create_rule(db, "t", "u", custom("AD-ON"))  # the seeded rule's id
        with pytest.raises(LifecycleError):
            store.transition(db, "t", "a", "AD-ON", 1, "retire")  # active: pause first
        with pytest.raises(LifecycleError):
            store.transition(db, "t", "a", "AD-ON", 1, "explode")
        with pytest.raises(NotFound):
            store.get_rule(db, "t", "AD-MISSING")
        with pytest.raises(NotFound):
            store.transition(db, "t", "a", "AD-ON", 9, "pause")
        store.finish_measurement(db, "t", "AD-ON", 1, "u", error="column missing")
        version = store.get_rule(db, "t", "AD-ON")["versions"][0]
    assert version["measure_state"] == "failed" and version["status"] == "active"


def test_every_change_moves_the_revision(store):
    store.active_ruleset("t")
    with store.sessions() as db:
        first = store.revision(db, "t")
        store.create_rule(db, "t", "u", custom())
        assert store.revision(db, "t") > first
        assert db.scalar(select(RuleEventRecord.action).where(RuleEventRecord.rule_key == "AD-NEW")) == "created"
