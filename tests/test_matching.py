"""Product matching regressions found by an independent review and a battery of
real-model questions. Each case is a query a customer could plausibly type."""

import pytest

from emporio.catalog import Catalog, money


@pytest.fixture(scope="module")
def cat():
    return Catalog()


def cats_of(cat, res):
    return {cat.products[r["product_id"]].category_id for r in res["results"]}


@pytest.mark.parametrize(
    "query,category_id",
    [("guitarra yamaha", 1), ("bateria yamaha", 3), ("teclado yamaha", 4),
     ("baixo eletrico", 2), ("baixo elétrico", 2), ("violões elétricos", 5)],
)
def test_category_word_in_query_filters_category(cat, query, category_id):
    """@spec:AC-01 'guitarra yamaha' means Yamaha guitars, never violões."""
    res = cat.search_products(query=query, limit=50)
    assert cats_of(cat, res) <= {category_id}


def test_baixo_eletrico_returns_basses(cat):
    res = cat.search_products(query="baixo elétrico", limit=50)
    assert res["results"], res


def test_seven_strings_only_seven_string_models(cat):
    res = cat.search_products(query="violão 7 cordas", limit=50)
    assert res["results"]
    assert all("7 Cordas" in r["name"] for r in res["results"])
    assert cat.search_products(query="guitarra 7 cordas")["results"] == []


def test_model_code_with_single_digit(cat):
    """@spec:AC-02 'Crafter D-8' must not resolve to the Crafter HT-100."""
    assert cat.find_product("Crafter D-8 Natural").id == 97
    assert cat.find_product("Crafter HT-100").id == 90


@pytest.mark.parametrize("query", ["viola", "-1", "tem violão?"])
def test_no_false_single_product(cat, query):
    d = cat.product_details(query)
    assert d["found"] is False


def test_prefix_and_exact_tokens(cat):
    assert cat.find_product("tele").id == 134            # Telecaster
    res = cat.search_products(query="kala tenor", limit=10)
    assert res["results"] and res["results"][0]["name"].startswith("Kala ")


def test_brand_only_is_ambiguous_not_a_guess(cat):
    """@spec:AC-02 'Yamaha' has many products: ask, don't quote the C40."""
    d = cat.product_details("Yamaha")
    assert d["found"] is False and d.get("ambiguous")
    assert len(d["candidates"]) > 1


def test_description_mentions_do_not_beat_name_matches(cat):
    names = [r["name"] for r in cat.search_products(query="Ibanez", limit=10)["results"]]
    assert names and all("Ibanez" in n for n in names)


@pytest.mark.parametrize("query", ["tem violão?", "um violão barato", "guitarra até 8000"])
def test_filler_words_and_prices_do_not_kill_results(cat, query):
    assert cat.search_products(query=query, limit=50)["total_found"] > 2


def test_unavailable_product_surfaces_in_search(cat):
    """@spec:AC-06 searching a discontinued/sold-out model says so (battery #2)."""
    for query, pid in [("Ibanez Bass 2X", 136), ("Giannini GF-3D", 96)]:
        res = cat.search_products(query=query)
        assert res["results"][0]["product_id"] == pid
        assert "NÃO estão disponíveis" in res["note"]
        assert res["similar_available"]


def test_empty_category_from_query_word(cat):
    res = cat.search_products(query="flauta transversal")
    assert res["results"] == [] and "não há nenhum" in res["note"]


def test_no_payment_terms_for_unsellable(cat):
    d = cat.product_details(130)  # coming soon
    assert "installments" not in d and "pix_price_brl" not in d


def test_promotions_only_for_sellable(cat):
    assert all(cat.products[p["product_id"]].sellable for p in cat.active_promotions())


@pytest.mark.parametrize("pid,pix", [(81, 569.91), (83, 408.41), (95, 2089.05)])
def test_pix_rounds_half_up(cat, pid, pix):
    """@spec:AC-04 599.90 * 0.95 = 569.905 -> R$ 569,91 (not 569,90)."""
    assert cat.products[pid].pix_price == pix


def test_money_helper():
    from decimal import Decimal
    assert money(Decimal("0.005")) == 0.01
    assert money(Decimal("1127") / 11) == 102.45
