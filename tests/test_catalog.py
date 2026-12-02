"""Data layer tests. Expected values are derived by hand from the CSVs/policy."""

from datetime import date

import pytest

from emporio.catalog import Catalog, installment_plan


@pytest.fixture(scope="module")
def cat():
    return Catalog()


def test_loads_all_tables(cat):
    assert len(cat.products) == 65
    assert len(cat.orders) == 20
    assert len(cat.categories) == 9


# --- prices ---------------------------------------------------------------
def test_price_lookup_by_partial_name(cat):
    """@spec:AC-02 'Quanto custa o Takamine GD20?'"""
    d = cat.product_details("Takamine GD20")
    assert d["found"] and d["product_id"] == 95
    assert d["price_brl"] == 2199
    assert d["pix_price_brl"] == pytest.approx(2089.05)  # 5% PIX
    assert "promotion" not in d  # promo 4 (12%) is inactive


def test_name_variants_match(cat):
    assert cat.find_product("takamine gd-20").id == 95
    assert cat.find_product("GD 20").id == 95


def test_unknown_product_is_not_guessed(cat):
    assert cat.product_details("Takamine XYZ999")["found"] is False
    assert cat.product_details("Stradivarius")["found"] is False


def test_active_promo_price_and_no_pix_stacking(cat):
    """@spec:AC-04 Policy 6.2: promo shown with original price; PIX does not stack."""
    d = cat.product_details(90)  # Crafter HT-100, 18% active
    assert d["promotion"]["discount_percent"] == 18
    assert d["promotion"]["promo_price_brl"] == pytest.approx(2399 * 0.82)
    assert d["pix_price_brl"] == pytest.approx(2399 * 0.82)


def test_only_active_promotions_listed(cat):
    ids = sorted(p["product_id"] for p in cat.active_promotions())
    assert ids == [90, 94, 121, 127]


@pytest.mark.parametrize(
    "price,expected",
    [(2199, 12), (1000, 10), (700, 7), (500, 6), (240, 3), (120, 2), (45, 1), (159.9, 3)],
)
def test_installments_follow_policy_3_1(price, expected):
    """@spec:AC-05 12x needs >= R$100/installment, 4-6x >= R$80, up to 3x >= R$50."""
    assert installment_plan(price)["max_installments"] == expected


# --- availability -----------------------------------------------------------
def test_catalog_query_guitars_up_to_1000(cat):
    """@spec:AC-01 'violões até R$1000' only lists sellable items within budget."""
    res = cat.search_products(category="Violões", max_price=1000, limit=50)
    ids = {r["product_id"] for r in res["results"]}
    assert ids  # non-empty
    for r in res["results"]:
        p = cat.products[r["product_id"]]
        assert p.category_id == 5 and p.current_price <= 1000 and p.sellable
    assert 96 not in ids   # active but stock 0
    assert 113 not in ids  # discontinued


def test_bare_category_word_is_a_filter(cat):
    res = cat.search_products(query="ukulele", limit=50)
    assert res["total_found"] == 14  # 15 ukuleles minus coming_soon #130


def test_out_of_stock_product_offers_alternatives(cat):
    """@spec:AC-06 policy 7.3: unavailable -> say so and suggest similar items."""
    d = cat.product_details("Giannini GF-3D")
    assert d["availability"].startswith("esgotado")
    assert d["similar_available"]
    assert all(cat.products[a["product_id"]].sellable for a in d["similar_available"])


def test_discontinued_with_stock_is_not_sellable(cat):
    p = cat.products[136]  # discontinued but stock 13 in the CSV
    assert p.stock > 0 and not p.sellable


def test_empty_category_is_explained(cat):
    res = cat.search_products(category="Cordas Orquestrais")
    assert res["results"] == [] and "não há nenhum" in res["note"]


# --- orders -----------------------------------------------------------------
def test_order_requires_matching_contact(cat):
    """@spec:AC-07 LGPD: wrong contact gets no order data."""
    res = cat.lookup_orders("(67) 90000-0000", 1, date(2026, 12, 2))
    assert res["found"] is False and res.get("verification_failed")
    assert "orders" not in res


def test_failure_message_does_not_reveal_if_order_exists(cat):
    """@spec:AC-07 no enumeration oracle: missing order == wrong contact."""
    missing = cat.lookup_orders("(67) 90000-0000", 999, date(2026, 12, 2))
    wrong = cat.lookup_orders("(67) 90000-0000", 1, date(2026, 12, 2))
    assert missing == wrong


def test_contact_without_orders_does_not_reveal_customer(cat):
    """@spec:AC-07 no enumeration oracle: a customer with no orders looks like an unknown contact."""
    no_orders = [c for c in cat.customers.values()
                 if not any(o.customer_id == c.id for o in cat.orders.values())]
    assert no_orders, "fixture needs a customer without orders"
    unknown = cat.lookup_orders("(67) 90000-0000", None, date(2026, 12, 2))
    for c in no_orders:
        for contact in (c.phone, c.email):
            res = cat.lookup_orders(contact, None, date(2026, 12, 2))
            assert res == unknown
            assert "customer_first_name" not in res


def test_partial_phone_is_rejected(cat):
    c = cat.customers[cat.orders[8].customer_id]
    last8 = "".join(ch for ch in c.phone if ch.isdigit())[-8:]
    assert cat.lookup_orders(last8, 8, date(2026, 2, 20))["found"] is False
    with_country = "+55 " + c.phone
    assert cat.lookup_orders(with_country, 8, date(2026, 2, 20))["found"] is True


def test_order_lookup_by_phone_and_email(cat):
    c = cat.customers[cat.orders[8].customer_id]
    by_phone = cat.lookup_orders(c.phone, 8, date(2026, 2, 20))
    assert by_phone["found"] and by_phone["orders"][0]["status"] == "enviado"
    assert by_phone["orders"][0]["tracking_code"] == "BRJL5544332BR"
    by_email = cat.lookup_orders(c.email.upper(), None, date(2026, 2, 20))
    assert 8 in [o["order_id"] for o in by_email["orders"]]


def test_return_window_inside_and_outside(cat):
    """@spec:AC-08 return eligibility computed from dates, not by the LLM."""
    c = cat.customers[cat.orders[7].customer_id]  # delivered, eta 2026-02-17
    inside = cat.lookup_orders(c.email, 7, date(2026, 2, 20))["orders"][0]["return_and_warranty"]
    assert inside["regret_return_7d"]["within"] is True
    outside = cat.lookup_orders(c.email, 7, date(2026, 12, 2))["orders"][0]["return_and_warranty"]
    assert outside["regret_return_7d"]["within"] is False
    assert outside["legal_warranty_90d"]["within"] is False


def test_return_not_applicable_before_delivery(cat):
    c = cat.customers[cat.orders[13].customer_id]
    r = cat.lookup_orders(c.email, 13, date(2026, 3, 20))["orders"][0]["return_and_warranty"]
    assert r["applies"] is False
