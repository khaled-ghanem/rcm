import pandas as pd
import pytest

from rcm.data.claims_parser import payer_type
from rcm.data.name_mapping import (
    apply_name_mapping,
    codes_by_service,
    match_name,
    normalize_key,
    normalized_lookup,
    search_known,
    unresolved_names,
)
from rcm.models.reference import ReferenceProfile


@pytest.fixture()
def profile():
    return ReferenceProfile(
        known={
            "payer": ["BUPA ARABIA", "TAWUNIYA", "MEDGULF"],
            "department": ["INTERNAL MEDICINE", "PAEDIATRICS", "قسم الباطنة"],
            "service": ["CBC WITH AUTOMATED DIFFERENTIAL", "CREATININE ( SERUM )", "RANDOM BLOOD SUGAR(RBS)"],
        },
        service_category={"CREATININE ( SERUM )": "INVESTIGATIONS"},
    )


def frame(**cols):
    base = {"payer": "BUPA ARABIA", "department": "INTERNAL MEDICINE", "service_key": "CREATININE ( SERUM )",
            "payer_type": "insurer", "request_qty": 1.0, "request_amount": 60.0}
    n = max(len(v) for v in cols.values()) if cols else 1
    data = {k: cols.get(k, [v] * n) for k, v in base.items()}
    return pd.DataFrame(data)


@pytest.mark.parametrize("raw,expected", [
    ("  bupa   arabia ", "BUPA ARABIA"), ("Bupa-Arabia.", "BUPA ARABIA"), ("CREATININE (SERUM)", "CREATININE SERUM"),
    ("أمراض الباطنة", "امراض الباطنه"), ("إسعاف", "اسعاف"), ("مُحَمَّد", "محمد"), ("", ""), (None, ""), (float("nan"), ""),
])
def test_normalize_key(raw, expected):
    assert normalize_key(raw) == expected


def test_normalized_lookup_drops_ambiguous_forms():
    lookup = normalized_lookup(["A-B", "A B", "C D"])
    assert "A B" not in lookup and lookup["C D"] == "C D"


def test_alias_beats_normalized_and_stale_alias_is_ignored():
    known = {"X ONE", "X TWO"}
    lookup = normalized_lookup(known)
    assert match_name("x-one", lookup, {}, known).how == "normalized"
    assert match_name("x-one", lookup, {"X ONE": "X TWO"}, known).target == "X TWO"
    assert match_name("x-one", lookup, {"X ONE": "REMOVED"}, known).target == "X ONE"  # alias target gone: fall back
    assert match_name("???", lookup, {}, known) is None


def test_formatting_only_difference_is_matched_and_reported(profile):
    out = apply_name_mapping(frame(service_key=["creatinine (serum)", "CREATININE ( SERUM )"]), profile)
    assert out["service_key"].tolist() == ["CREATININE ( SERUM )"] * 2
    assert out["mapped_from_service"].tolist() == ["creatinine (serum)", ""]


def test_similar_names_are_never_applied(profile):
    out = apply_name_mapping(frame(service_key=["CBC WITH AUTOMATED DIFFERENTIAL TEST"]), profile)
    assert out["service_key"].iloc[0] == "CBC WITH AUTOMATED DIFFERENTIAL TEST" and out["mapped_from_service"].iloc[0] == ""


def test_saved_alias_is_applied_per_field(profile):
    aliases = {"service": {normalize_key("Complete blood count"): "CBC WITH AUTOMATED DIFFERENTIAL"}}
    out = apply_name_mapping(frame(service_key=["Complete blood count"], department=["Complete blood count"]), profile, aliases)
    assert out["service_key"].iloc[0] == "CBC WITH AUTOMATED DIFFERENTIAL"
    assert out["department"].iloc[0] == "Complete blood count"  # the service alias must not leak into another field


def test_payer_type_is_recomputed_when_the_payer_changes(profile):
    out = apply_name_mapping(frame(payer=["bupa arabia"], payer_type=["unknown"]), profile)
    assert out["payer"].iloc[0] == "BUPA ARABIA" and out["payer_type"].iloc[0] == payer_type("BUPA ARABIA")


def test_arabic_variants_match(profile):
    out = apply_name_mapping(frame(department=["قسم الباطنه"]), profile)
    assert out["department"].iloc[0] == "قسم الباطنة"


def test_blank_and_missing_names_are_left_alone(profile):
    out = apply_name_mapping(frame(department=["", None, "  "]), profile)
    assert out["department"].fillna("<missing>").tolist() == ["", "<missing>", "  "]
    assert (out["mapped_from_department"] == "").all()


def test_no_profile_or_empty_frame_is_a_no_op(profile):
    assert apply_name_mapping(frame(), None)["service_key"].iloc[0] == "CREATININE ( SERUM )"
    assert len(apply_name_mapping(frame().iloc[0:0], profile)) == 0


def test_input_frame_is_not_modified(profile):
    original = frame(service_key=["creatinine (serum)"])
    apply_name_mapping(original, profile)
    assert original["service_key"].iloc[0] == "creatinine (serum)" and "mapped_from_service" not in original


def test_unresolved_names_are_counted_with_suggestions(profile):
    clean = frame(service_key=["Complete blood count"] * 3 + ["CBC WITH AUTOMATED DIFFERENTIA", "creatinine (serum)"])
    result = unresolved_names(clean, profile)
    assert [r["name"] for r in result] == ["Complete blood count", "CBC WITH AUTOMATED DIFFERENTIA"]
    assert result[0]["lines"] == 3 and result[0]["field"] == "service"
    assert result[1]["suggestions"] == ["CBC WITH AUTOMATED DIFFERENTIAL"]


def test_unresolved_names_respect_saved_aliases(profile):
    aliases = {"service": {normalize_key("Complete blood count"): "CBC WITH AUTOMATED DIFFERENTIAL"}}
    assert unresolved_names(frame(service_key=["Complete blood count"]), profile, aliases) == []


def test_search_known_ranks_prefix_first_and_ignores_formatting(profile):
    assert [o["value"] for o in search_known(profile, "payer", "bupa-")] == ["BUPA ARABIA"]
    assert [o["value"] for o in search_known(profile, "payer", "")] == ["BUPA ARABIA", "MEDGULF", "TAWUNIYA"]
    assert [o["value"] for o in search_known(profile, "service", "blood")] == ["RANDOM BLOOD SUGAR(RBS)"]


def test_search_known_matches_service_codes_and_returns_category(profile):
    codes = codes_by_service({"FMLAB-2023": "CREATININE ( SERUM )", "FMLAB-2024": "CREATININE ( SERUM )"})
    found = search_known(profile, "service", "fmlab 2023", service_codes=codes)
    assert found == [{"value": "CREATININE ( SERUM )", "codes": ["FMLAB-2023", "FMLAB-2024"], "category": "INVESTIGATIONS"}]


def test_search_known_limit_and_bad_field(profile):
    assert len(search_known(profile, "payer", limit=1)) == 1
    assert len(search_known(profile, "payer", limit=-5)) == 1
    with pytest.raises(ValueError):
        search_known(profile, "grade")


def test_profile_roundtrip_keeps_service_category_and_old_profiles_load(profile):
    assert ReferenceProfile.loads(profile.dumps()).service_category == profile.service_category
    old = profile.to_dict()
    del old["service_category"]
    assert ReferenceProfile.from_dict(old).service_category == {}
