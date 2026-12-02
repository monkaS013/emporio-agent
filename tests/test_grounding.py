"""Price grounding guard: the reply may only quote amounts that came from tools
or from the customer. Regression for a real run where the model skipped the
tools and invented three ukuleles with prices."""

import json

from emporio.agent import INTERNAL, UNGROUNDED_REPLY, Agent
from emporio.grounding import prices_in_reply, ungrounded_prices
from emporio.tools import ToolBox
from test_agent import FakeLLM, msg, tool_call


def test_parses_brazilian_money_formats():
    text = "De R$ 2.399,00 por R$ 1.967,18, ou R$ 7.499 e R$599,90; 12x de R$ 183,25."
    assert prices_in_reply(text) == {2399.0, 1967.18, 7499.0, 599.9, 183.25}


def test_amounts_from_tools_and_customer_are_grounded():
    history = [
        {"role": "user", "content": "violão até R$1000 ou 8 mil"},
        {"role": "tool", "content": json.dumps({"price_brl": 599.9, "pix_price_brl": 569.91,
                                                 "text": "compras acima de R$ 2.000,00"})},
    ]
    reply = "Sai R$ 599,90, no PIX R$ 569,91. Até R$ 1.000, R$ 8.000; combinação acima de R$ 2.000,00."
    assert ungrounded_prices(reply, history) == set()
    assert ungrounded_prices("Ukulelê Tagima por R$ 249,00", history) == {249.0}


def test_invented_prices_are_sent_back_once_then_fixed(tmp_path):
    """@spec:AC-14 an ungrounded price triggers one retry with the tools."""
    llm = FakeLLM([
        msg("Ukulelê Soprano Tagima UK-21 por R$ 249,00!"),                       # invented
        msg(calls=[tool_call("search_products", {"category": "Ukuleles"})]),
        msg("O Shelby SU-21S sai por R$ 159,90."),                                 # grounded
    ])
    agent = Agent(llm, ToolBox(runtime_dir=tmp_path), session_id="g", sessions_dir=tmp_path)
    turn = agent.ask("Me recomenda um instrumento pra criança de 6 anos?")
    assert turn.reply == "O Shelby SU-21S sai por R$ 159,90."
    assert turn.grounding_retries == 1
    stored = json.loads((tmp_path / "g.json").read_text(encoding="utf-8"))
    assert not any(m.get(INTERNAL) for m in stored)
    assert "Tagima UK-21" not in json.dumps(stored, ensure_ascii=False)
    retry_prompt = llm.seen[1][-1]
    assert retry_prompt["role"] == "user" and "249" in retry_prompt["content"]
    assert INTERNAL not in retry_prompt  # internal flag never sent to the provider


def test_persistent_invention_gets_safe_reply(tmp_path):
    llm = FakeLLM([msg("Temos por R$ 249,00"), msg("Temos por R$ 249,00 mesmo")])
    turn = Agent(llm, ToolBox(runtime_dir=tmp_path)).ask("tem ukulele?")
    assert turn.reply == UNGROUNDED_REPLY
