from datetime import UTC, datetime, timedelta

import pytest

from rcm.admin.branches import _person
from rcm.config.settings import secret_value
from rcm.db.models import ApiKey
from rcm.platform.errors import ApiError
from rcm.platform.identity import authenticate, key_hash


def test_key_identity_is_scoped_expiring_and_revocation_is_live(sessions, platform_settings):
    secret = secret_value(platform_settings.hash_secret)
    key = "tq_live_synthetic-only-api-key"
    with sessions.begin() as db:
        row = ApiKey(tenant_id="hospital", name="HIS", prefix="same-prefix", key_hash=key_hash(key, secret),
            role="operator", services=["claims"], expires_at=datetime.now(UTC) + timedelta(days=1), created_by="test")
        db.add(row)
        db.flush()
        key_id = row.id
    assert authenticate(sessions, secret, key, "/v1/claims/check").key_id == key_id
    with pytest.raises(ApiError) as scope:
        authenticate(sessions, secret, key, "/v1/score")
    assert scope.value.status_code == 403
    with sessions.begin() as db:
        db.get(ApiKey, key_id).expires_at = datetime.now(UTC) - timedelta(seconds=1)
    with pytest.raises(ApiError) as expired:
        authenticate(sessions, secret, key, "/v1/claims/check")
    assert expired.value.status_code == 401
    with sessions.begin() as db:
        db.get(ApiKey, key_id).expires_at = datetime.now(UTC) + timedelta(days=1)
        db.get(ApiKey, key_id).revoked_at = datetime.now(UTC)
    with pytest.raises(ApiError) as revoked:
        authenticate(sessions, secret, key, "/v1/claims/check")
    assert revoked.value.status_code == 401


def test_similar_prefixes_do_not_mix_branch_access(sessions, platform_settings):
    # Prefixes are for recognition; only the unique authenticated record determines access.
    secret = secret_value(platform_settings.hash_secret)
    with sessions.begin() as db:
        db.add_all([ApiKey(tenant_id="hospital", name=str(site), prefix="same-prefix", key_hash=key_hash(f"tq_live_{site}", secret),
            site_id=site, role="operator", services=["claims"], created_by="test") for site in (11, 22)])
    first = authenticate(sessions, secret, "tq_live_11", "/v1/claims/check")
    second = authenticate(sessions, secret, "tq_live_22", "/v1/claims/check")
    with sessions() as db:
        assert _person(db, first) == {11}
        assert _person(db, second) == {22}
