"""Tool dispatch, policy lookup and store clock."""

from datetime import datetime

import pytest

from emporio import clock
from emporio.policies import TOPICS, get_policy, load_sections
from emporio.tools import ToolBox


@pytest.fixture
def box(tmp_path):
    return ToolBox(runtime_dir=tmp_path)


def test_every_schema_has_a_handler(box):
    names = {s["function"]["name"] for s in box.schemas}
    assert names == set(box._handlers)


def test_bad_arguments_return_error_not_exception(box):
    assert "error" in box.call("get_product_details", "{not json")
    assert "error" in box.call("get_product_details", {"wrong": 1})
    assert "error" in box.call("nope", {})


def test_order_lookup_locks_after_repeated_failures(box):
    """@spec:AC-07 cap on verification guesses per conversation."""
    for _ in range(3):
        assert box.call("lookup_orders", {"contact": "(67) 90000-0000", "order_id": 1})["found"] is False
    locked = box.call("lookup_orders", {"contact": "(67) 90000-0000", "order_id": 1})
    assert locked.get("locked") is True


def test_handoff_writes_protocol(box, tmp_path):
    """@spec:AC-09 complaints/returns are registered for the human team."""
    r = box.call("handoff_to_human", {"reason": "reclamacao", "summary": "Violão chegou trincado"})
    assert r["protocol"].startswith("EM-")
    assert "trincado" in (tmp_path / "handoffs.jsonl").read_text(encoding="utf-8")


def test_policy_sections_are_all_extracted():
    sections = load_sections()
    assert sorted(sections) == list(range(1, 11))
    for topic, nums in TOPICS.items():
        assert get_policy(topic)["text"].startswith(f"## {nums[0]}.")


@pytest.mark.parametrize(
    "topic,needle",
    [("trocas_devolucoes", "7 (sete) dias"), ("pagamento", "PIX"), ("horario", "09:00"),
     ("sobre_a_loja", "Rua 14 de Maio"), ("garantia", "90")],
)
def test_policy_topics_contain_expected_rules(topic, needle):
    """@spec:AC-03 policy answers come from the manual text."""
    assert needle in get_policy(topic)["text"]


@pytest.mark.parametrize(
    "when,is_open",
    [("2026-12-02T10:00", True),   # Wednesday
     ("2026-12-02T18:00", False),  # closes at 18:00
     ("2026-12-05T12:59", True),   # Saturday until 13:00
     ("2026-12-05T13:30", False),
     ("2026-12-06T10:00", False),  # Sunday
     ("2026-12-25T10:00", False)], # Christmas
)
def test_store_hours(when, is_open):
    """@spec:AC-10 open/closed computed from policy section 2."""
    status = clock.store_status(datetime.fromisoformat(when).replace(tzinfo=clock.TZ))
    assert status["open_now"] is is_open
    if not is_open:
        assert "next_opening" in status


def test_next_opening_after_saturday_close_is_monday():
    s = clock.store_status(datetime(2026, 12, 5, 14, 0, tzinfo=clock.TZ))
    assert "segunda-feira (07/12) às 09:00" in s["next_opening"]
