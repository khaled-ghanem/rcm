import pytest

from rcm.subscriptions.pricing import PriceBook, PricingError, quote

BOOK = PriceBook.from_dict({"prices": {"recovery": 3000, "claims": 2000, "insights": 1000}})


def test_one_service_one_branch_is_the_from_price():
    q = quote(BOOK, {"recovery": 1})
    assert q["net_monthly"] == 3000 and q["list_monthly"] == 3000 and q["saving_monthly"] == 0


def test_branches_are_graduated_like_tax_brackets():
    # 1st full, 2nd-5th -10%, 6th -15%: 3000 + 4 x 2700 + 2550
    q = quote(BOOK, {"recovery": 6})
    assert q["lines"][0]["list_monthly"] == 18000 and q["net_monthly"] == 3000 + 4 * 2700 + 2550


def test_the_bundle_and_a_year_ahead_take_their_part():
    q = quote(BOOK, {"recovery": 1, "claims": 1}, billing="monthly")
    assert q["bundle_pct"] == 10 and q["net_monthly"] == pytest.approx(5000 * 0.9)
    yearly = quote(BOOK, {"recovery": 1, "claims": 1, "insights": 1}, billing="annual")
    assert yearly["bundle_pct"] == 15 and yearly["annual_pct"] == 15
    assert yearly["net_monthly"] == 2168 + 1445 + 723  # each line x 0.85 x 0.85, rounded half up on its own
    assert yearly["due_per_period"] == yearly["net_monthly"] * 12


def test_amounts_are_whole_and_add_up():
    # 3500 x 2 branches with the bundle and a year ahead: 5087.25 -> 5087; 2500 -> 1912.5 -> 1913 (half up)
    book = PriceBook.from_dict({"prices": {"recovery": 3500, "claims": 2500}})
    q = quote(book, {"recovery": 2, "claims": 1}, billing="annual")
    assert [line["net_monthly"] for line in q["lines"]] == [5087, 1913]
    assert q["net_monthly"] == 7000 and q["due_per_period"] == 84000
    assert all(isinstance(v, int) for v in (q["net_monthly"], q["list_monthly"], q["saving_monthly"]))


def test_the_book_is_checked():
    with pytest.raises(PricingError, match="no price for documentation"):
        quote(BOOK, {"documentation": 1})
    with pytest.raises(PricingError):
        quote(BOOK, {})
    for bad in ({"annual": 120}, {"bundle": [[1, 5]]}, {"branches": [[2, 5], [2, 10]]}, {"prices": {"claims": -1}}):
        with pytest.raises(PricingError):
            PriceBook.from_dict(bad)
    custom = PriceBook.from_dict({"prices": {"claims": 1000}, "branches": [[3, 50]], "bundle": [], "annual": 0})
    assert quote(custom, {"claims": 3})["net_monthly"] == 1000 + 1000 + 500


def test_the_two_offers_are_selections_with_their_own_extra_percentage():
    from rcm.subscriptions.pricing import offer_of, offer_selection

    assert offer_selection("recover", 2) == {"recovery": 2, "insights": 2}
    assert offer_selection("prevent") == {"prior_auth": 1, "claims": 1, "documentation": 1}
    assert offer_of(["insights", "recovery"]) == "recover" and offer_of(["recovery"]) is None
    plain = quote(BOOK, {"recovery": 1, "insights": 1})
    assert plain["offer"] == "recover" and plain["offer_pct"] == 0 and plain["net_monthly"] == 3600  # the bundle only
    book = PriceBook.from_dict({"prices": {"recovery": 3000, "insights": 1000, "claims": 2000}, "offers": {"recover": 10}})
    offered = quote(book, offer_selection("recover"))
    assert offered["offer_pct"] == 10 and offered["net_monthly"] == round(3000 * 0.9 * 0.9) + round(1000 * 0.9 * 0.9)
    near = quote(book, {"recovery": 1, "insights": 1, "claims": 1})  # more than the offer: the bundle, not the offer
    assert near["offer"] is None and near["offer_pct"] == 0
    assert book.as_dict()["offers"] == {"recover": 10.0, "prevent": 0.0}
    with pytest.raises(PricingError):
        offer_selection("everything")
    with pytest.raises(PricingError):
        PriceBook.from_dict({"offers": {"prevent": 150}})
