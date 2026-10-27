import base64

import pytest

from rcm.admin import mfa
from rcm.db.models import UserAccount

SECRET = "h" * 32


def test_codes_match_the_rfc_6238_test_vectors():
    secret = base64.b32encode(b"12345678901234567890").decode().rstrip("=")
    vectors = {59: "94287082", 1111111109: "07081804", 1111111111: "14050471", 1234567890: "89005924",
               2000000000: "69279037", 20000000000: "65353130"}
    for seconds, want in vectors.items():
        assert mfa.code_at(secret, seconds // mfa.STEP, digits=8) == want


def test_a_code_is_accepted_one_step_either_side_and_never_twice():
    secret, now = mfa.new_secret(), 1_800_000_015.0
    step = int(now // mfa.STEP)
    assert mfa.matching_step(secret, mfa.code_at(secret, step), now, None) == step
    assert mfa.matching_step(secret, mfa.code_at(secret, step - 1), now, None) == step - 1  # the phone's clock is late
    assert mfa.matching_step(secret, mfa.code_at(secret, step + 1), now, None) == step + 1
    assert mfa.matching_step(secret, mfa.code_at(secret, step - 2), now, None) is None  # too old
    assert mfa.matching_step(secret, mfa.code_at(secret, step), now, step) is None  # used already
    assert mfa.matching_step(secret, mfa.code_at(secret, step - 1), now, step) is None  # older than the last used
    assert mfa.matching_step(secret, f" {mfa.code_at(secret, step)[:3]} {mfa.code_at(secret, step)[3:]} ", now, None) == step
    for junk in ("", "12345", "abcdef", "1234567"):
        assert mfa.matching_step(secret, junk, now, None) is None


def test_the_secret_is_sealed_and_needs_the_same_server_secret():
    secret = mfa.new_secret()
    assert len(base64.b32decode(secret + "=" * (-len(secret) % 8))) == 20  # 160 bits
    sealed = mfa.seal(secret, SECRET)
    assert secret not in sealed and mfa.unseal(sealed, SECRET) == secret
    with pytest.raises(mfa.MfaError):
        mfa.unseal(sealed, "another server secret entirely")


def test_recovery_codes_work_once_and_new_ones_void_the_old():
    row = UserAccount(id=7, username="sara", tenant_id="h1", role="admin")
    codes = mfa.new_recovery_codes(row, SECRET)
    assert len(codes) == 10 and len(set(codes)) == 10 and all(len(c) == 11 and c[5] == "-" for c in codes)
    assert not any(c in str(row.mfa_recovery) for c in codes)  # only HMACs are kept
    assert mfa.use_recovery_code(row, codes[0].upper().replace("-", " "), SECRET)  # typed loosely still works
    assert not mfa.use_recovery_code(row, codes[0], SECRET) and mfa.recovery_left(row) == 9
    again = mfa.new_recovery_codes(row, SECRET)
    assert not mfa.use_recovery_code(row, codes[1], SECRET) and mfa.use_recovery_code(row, again[1], SECRET)
    other = UserAccount(id=8, username="ali", tenant_id="h1", role="admin")
    other.mfa_recovery = list(row.mfa_recovery)
    assert not mfa.use_recovery_code(other, again[2], SECRET)  # bound to its own account


def test_who_must_use_it():
    admin = UserAccount(id=1, username="a", tenant_id="h1", role="admin")
    nurse = UserAccount(id=2, username="n", tenant_id="h1", role="operator")
    assert mfa.required(admin, None, True) and not mfa.required(nurse, None, True)
    everyone = {"security": {"mfa": "all"}}
    assert mfa.required(nurse, everyone, True) and mfa.policy_of(everyone) == "all"
    assert not mfa.required(admin, everyone, False)  # the server switch (development and tests only)
    assert mfa.policy_of({"security": {"mfa": "nonsense"}}) == "admins"
