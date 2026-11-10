from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from rcm.config.settings import secret_value
from rcm.platform.errors import ApiError
from rcm.platform.metering.models import UsageOperation, UsagePlan, UsageSubject
from rcm.platform.metering.service import Meter, limit_key


def test_success_counts_lines_not_requests_and_failed_work_releases_reservation(sessions, platform_settings):
    meter = Meter(sessions, platform_settings)
    first = meter.begin("a", "claims", "HIS", {"items": 3}, 3, "request-1")
    second = meter.begin("a", "claims", "HIS", {"items": 2}, 2, None)
    meter.complete(first, {"items": [], "result": "not patient data"}, "v1")
    meter.fail(second)
    meter.fail(second)
    row = meter.snapshot("a")["services"][0]
    assert row == {"service": "claims", "used": 3, "reserved": 0, "overage": 0, "completed_requests": 1,
                   "monthly_limit": None}
    with sessions() as db:
        stored = db.get(UsageOperation, first.operation_id)
        assert "not patient data" not in stored.response_ciphertext


def test_retries_replay_once_and_conflicting_input_is_refused(sessions, platform_settings):
    meter = Meter(sessions, platform_settings)
    hold = meter.begin("a", "prior_auth", "HIS", {"clinical": "private"}, 2, "stable-key", subjects=["patient"])
    with pytest.raises(ApiError) as running:
        meter.begin("a", "prior_auth", "HIS", {"clinical": "private"}, 2, "stable-key")
    assert running.value.detail["code"] == "idempotency_in_progress"
    meter.complete(hold, {"result": "private output"}, "old-model")
    replay = meter.begin("a", "prior_auth", "HIS", {"clinical": "private"}, 2, "stable-key")
    assert replay.replay == {"result": "private output"}
    with pytest.raises(ApiError) as mismatch:
        meter.begin("a", "prior_auth", "HIS", {"clinical": "changed"}, 2, "stable-key")
    assert mismatch.value.detail["code"] == "idempotency_conflict"
    assert meter.snapshot("a")["services"][0]["used"] == 2
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(UsageSubject)) == 1


def test_same_key_can_be_retried_after_computation_failed(sessions, platform_settings):
    meter = Meter(sessions, platform_settings)
    hold = meter.begin("a", "claims", "HIS", {"x": 1}, 1, "retry")
    meter.fail(hold)
    retry = meter.begin("a", "claims", "HIS", {"x": 1}, 1, "retry")
    assert retry.operation_id == hold.operation_id
    meter.complete(retry, {"ok": True})
    assert meter.snapshot("a")["services"][0]["used"] == 1


def test_quota_is_atomic_across_independent_sessions_and_workers(sessions, platform_settings):
    with sessions.begin() as db:
        db.add(UsagePlan(tenant_id="a", service="claims", monthly_limit=6, per_minute=100, max_lines=10, updated_by="owner"))
    def check(index):
        meter = Meter(sessions, platform_settings)
        try:
            hold = meter.begin("a", "claims", "HIS", {"request": index}, 2, None)
        except ApiError as exc:
            assert exc.detail["code"] == "api_monthly_quota"
            return False
        meter.complete(hold, {"ok": True})
        return True
    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(check, range(12)))
    assert sum(outcomes) == 3
    assert Meter(sessions, platform_settings).snapshot("a")["services"][0]["used"] == 6


def test_duplicate_requests_in_parallel_do_not_reserve_twice(sessions, platform_settings):
    def start(_):
        try:
            return Meter(sessions, platform_settings).begin("a", "claims", "HIS", {"same": True}, 4, "same-key")
        except ApiError as exc:
            assert exc.detail["code"] == "idempotency_in_progress"
            return None
    with ThreadPoolExecutor(max_workers=6) as pool:
        holds = [h for h in pool.map(start, range(6)) if h]
    assert len(holds) == 1
    assert Meter(sessions, platform_settings).snapshot("a")["services"][0]["reserved"] == 4


def test_accounting_month_does_not_change_when_completion_crosses_midnight(sessions, platform_settings):
    meter = Meter(sessions, platform_settings)
    hold = meter.begin("a", "claims", "HIS", {}, 1, None, at=datetime(2026, 10, 31, 23, 59, tzinfo=UTC))
    meter.complete(hold, {})
    assert meter.snapshot("a", "2026-10")["services"][0]["used"] == 1
    assert meter.snapshot("a", "2026-11")["services"] == []


def test_expired_results_cannot_be_replayed_or_double_billed(sessions, platform_settings):
    meter = Meter(sessions, platform_settings)
    hold = meter.begin("a", "claims", "HIS", {}, 1, "retry")
    meter.complete(hold, {"ok": True})
    with sessions.begin() as db:
        db.get(UsageOperation, hold.operation_id).response_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    with pytest.raises(ApiError) as expired:
        meter.begin("a", "claims", "HIS", {}, 1, "retry")
    assert expired.value.detail["code"] == "idempotency_expired"
    assert meter.snapshot("a")["services"][0]["used"] == 1


def test_tenants_and_branches_cannot_share_retry_results(sessions, platform_settings):
    meter = Meter(sessions, platform_settings)
    hold = meter.begin("a", "claims", "HIS", {}, 1, "same", site_id=1)
    meter.complete(hold, {"private": "a"})
    with pytest.raises(ApiError) as denied:
        meter.begin("a", "claims", "HIS", {}, 1, "same", site_id=2)
    assert denied.value.status_code == 403
    other = meter.begin("b", "claims", "HIS", {}, 1, "same", site_id=1)
    assert other.replay is None and other.operation_id != hold.operation_id


def test_rate_limit_is_shared_by_all_keys_of_the_same_organization(sessions, platform_settings):
    with sessions.begin() as db:
        db.add(UsagePlan(tenant_id="a", service="claims", per_minute=1, max_lines=5, updated_by="owner"))
    meter = Meter(sessions, platform_settings)
    first = meter.begin("a", "claims", "key:first", {}, 1, None)
    with pytest.raises(ApiError) as limited:
        meter.begin("a", "claims", "key:second", {}, 1, None)
    assert limited.value.detail["code"] == "api_rate_limit"
    meter.fail(first)
    assert meter.snapshot("a")["services"][0]["reserved"] == 0


def test_disabled_plan_also_blocks_an_existing_cached_retry(sessions, platform_settings):
    meter = Meter(sessions, platform_settings)
    with sessions.begin() as db:
        db.add(UsagePlan(tenant_id="a", service="claims", updated_by="test"))
    hold = meter.begin("a", "claims", "HIS", {"x": 1}, 1, "retry")
    meter.complete(hold, {"result": "cached"})
    with sessions.begin() as db:
        db.get(UsagePlan, ("a", "claims")).enabled = False
    with pytest.raises(ApiError) as suspended:
        meter.begin("a", "claims", "HIS", {"x": 1}, 1, "retry")
    assert suspended.value.detail["code"] == "api_license_suspended"


def test_independent_production_api_requires_an_explicit_allowance(sessions, platform_settings):
    meter = Meter(sessions, platform_settings.model_copy(update={"env": "prod", "product_profile": "prior_auth"}))
    with pytest.raises(ApiError) as unlicensed:
        meter.begin("hospital", "claims", "HIS", {}, 1, None)
    assert unlicensed.value.detail["code"] == "api_plan_required"
    with sessions.begin() as db:
        db.add(UsagePlan(tenant_id="hospital", service="claims", monthly_limit=None, updated_by="test"))
    hold = meter.begin("hospital", "claims", "HIS", {}, 1, None)
    meter.complete(hold, {"result": "ok"})
    with pytest.raises(ApiError) as unidentified:
        meter.begin("hospital", "claims", "HIS", {}, 1, "do-not-cache-unlinked-patient-data")
    assert unidentified.value.detail["code"] == "idempotency_subject"


def test_subject_indexes_normalize_surrounding_whitespace(sessions, platform_settings):
    from rcm.platform.metering.service import digest

    meter = Meter(sessions, platform_settings)
    meter.begin("hospital", "claims", "HIS", {}, 1, "subject-key", subjects=[" patient-1 ", "patient-1", " "])
    with sessions() as db:
        subjects = db.scalars(select(UsageSubject)).all()
        assert len(subjects) == 1
        assert subjects[0].subject_hash == digest(secret_value(platform_settings.hash_secret), "hospital", "subject", "patient-1")


def test_each_key_has_its_own_minute_limit_next_to_the_organizations(sessions, platform_settings):
    settings = platform_settings.model_copy(update={"api_key_per_minute": 2})
    for _ in range(2):
        limit_key(sessions, settings, "a", 1)
    with pytest.raises(ApiError) as limited:
        limit_key(sessions, settings, "a", 1)
    assert limited.value.detail["code"] == "api_key_rate_limit"
    limit_key(sessions, settings, "a", 2)  # another key of the same organization
    meter = Meter(sessions, settings)
    meter.begin("a", "claims", "key:first", {}, 1, None, key_id=1)  # the meter keeps the organization's limits only
    assert platform_settings.api_key_per_minute == 60


def test_past_the_plan_requests_succeed_and_record_overage_until_105_percent(sessions, platform_settings):
    with sessions.begin() as db:
        db.add(UsagePlan(tenant_id="a", service="claims", monthly_limit=100, per_minute=1000, max_lines=200,
                         updated_by="owner"))
    meter = Meter(sessions, platform_settings)

    def settle(units):
        meter.complete(meter.begin("a", "claims", "HIS", {"units": units}, units, None), {"ok": True})
        return meter.snapshot("a")["services"][0]

    assert (settle(99)["used"], settle(1)["overage"]) == (99, 0)  # 99%, then exactly 100%
    row = settle(1)  # 101%: still served, one line past the plan
    assert (row["used"], row["overage"]) == (101, 1)
    row = settle(4)  # exactly 105%
    assert (row["used"], row["overage"]) == (105, 5)
    with pytest.raises(ApiError) as refused:
        meter.begin("a", "claims", "HIS", {"units": 1}, 1, None)  # above 105%
    assert refused.value.detail["code"] == "api_monthly_quota"
    assert meter.snapshot("a")["services"][0]["reserved"] == 0


def test_unlimited_plans_record_no_overage(sessions, platform_settings):
    with sessions.begin() as db:
        db.add(UsagePlan(tenant_id="a", service="claims", monthly_limit=None, per_minute=1000, max_lines=500,
                         updated_by="owner"))
    meter = Meter(sessions, platform_settings)
    meter.complete(meter.begin("a", "claims", "HIS", {}, 400, None), {"ok": True})
    assert meter.snapshot("a")["services"][0]["overage"] == 0


def test_concurrent_requests_cannot_jump_past_105_percent(sessions, platform_settings):
    with sessions.begin() as db:
        db.add(UsagePlan(tenant_id="a", service="claims", monthly_limit=20, per_minute=1000, max_lines=10,
                         updated_by="owner"))

    def check(index):
        meter = Meter(sessions, platform_settings)
        try:
            hold = meter.begin("a", "claims", "HIS", {"request": index}, 1, None)
        except ApiError as exc:
            assert exc.detail["code"] == "api_monthly_quota"
            return False
        meter.complete(hold, {"ok": True})
        return True

    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(check, range(30)))
    row = Meter(sessions, platform_settings).snapshot("a")["services"][0]
    assert sum(outcomes) == 21 and (row["used"], row["overage"]) == (21, 1)  # 105% of 20 is 21
