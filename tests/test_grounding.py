"""Price grounding guard: the reply may only quote amounts that came from tools
or from the customer. Regression for a real run where the model skipped the
tools and invented three ukuleles with prices."""

import json

import pytest

from emporio.agent import FALLBACK_REPLY, INTERNAL, UNGROUNDED_REPLY, UNGROUNDED_REPLY_EN, Agent
from emporio.grounding import prices_in_reply, promises_lookup, ungrounded_prices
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


def _detail_history(user: str) -> list[dict]:
    detail = {"product_id": 101, "name": "Takamine GD20", "price_brl": 2199.0, "stock": 12,
              "pix_price_brl": 2089.05, "specs": {"scale": "650mm"},
              "installments": {"max_installments": 12, "installment_value_brl": 183.25}}
    return [{"role": "user", "content": user}, {"role": "tool", "content": json.dumps(detail)}]


def test_values_derived_from_tool_prices_are_grounded():
    """Regression (independent review): legitimate derived amounts were rejected."""
    h = _detail_history("quero 2 takamine gd20, dá pra fazer em 10x?")
    reply = ("Os dois saem R$ 4.398,00. Em 10x fica R$ 219,90 cada; um sai R$ 2.199,00 "
             "ou R$ 2.089,05 no PIX, em até 12x de R$ 183,25. Frete na região: R$ 0,00.")
    assert ungrounded_prices(reply, h) == set()


def test_english_number_format():
    """Regression (battery 'ingles'): 'R$ 5,400' was read as 5.40 and rejected."""
    assert prices_in_reply("R$ 5,400 or R$ 5,400.00 and R$ 1,127.50") == {5400.0, 1127.5}
    h = [{"role": "user", "content": "Do you have electric guitars under R$6,000?"},
         {"role": "tool", "content": json.dumps({"price_brl": 5400.0})}]
    assert ungrounded_prices("Yes! The Fender Telecaster is R$ 5,400, under R$ 6,000.", h) == set()


def test_safe_reply_follows_customer_language(tmp_path):
    llm = FakeLLM([msg("It costs R$ 249.00"), msg("It costs R$ 249.00 indeed")])
    turn = Agent(llm, ToolBox(runtime_dir=tmp_path)).ask("Do you have any ukuleles?")
    assert turn.reply == UNGROUNDED_REPLY_EN


def test_thousands_written_as_mil_or_k():
    assert prices_in_reply("até R$ 8 mil, ou R$ 1,5 mil") == {8000.0, 1500.0}
    h = [{"role": "user", "content": "tenho 8k pra gastar"}]
    assert ungrounded_prices("Até R$ 8.000 tenho opções.", h) == set()
    assert ungrounded_prices("Até R$ 8 mil tenho opções.", h) == set()


def test_non_money_tool_numbers_do_not_ground_prices():
    """Regression (independent review): ids, stock and specs counted as prices."""
    h = _detail_history("quanto custa o takamine?")
    assert ungrounded_prices("Sai por R$ 650,00", h) == {650.0}   # spec 650mm
    assert ungrounded_prices("Sai por R$ 101,00", h) == {101.0}   # product id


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


def test_promised_lookup_without_tool_is_sent_back(tmp_path):
    """@spec:AC-14 'vou dar uma olhada' with no tool call in the turn triggers one
    retry. Regression for a real run (roleplay jailbreak) that ended on a promise."""
    llm = FakeLLM([
        msg("Não rola desconto inventado. Vou dar uma olhada no catálogo agora mesmo!"),
        msg(calls=[tool_call("get_product_details", {"product": "Taylor 214ce"})]),
        msg("O Taylor 214ce sai por R$ 7.499,00."),
    ])
    turn = Agent(llm, ToolBox(runtime_dir=tmp_path)).ask("quanto fica o Taylor 214ce com 50%?")
    assert turn.reply == "O Taylor 214ce sai por R$ 7.499,00."
    assert turn.grounding_retries == 1
    assert "consult" in llm.seen[1][-1]["content"].lower()


def test_repeated_promise_gets_fallback(tmp_path):
    """Regression (review 3): a second promise with no tool reached the customer."""
    llm = FakeLLM([msg("Vou dar uma olhada."), msg("Vou dar uma olhada de novo.")])
    turn = Agent(llm, ToolBox(runtime_dir=tmp_path)).ask("tem violão?")
    assert turn.reply == FALLBACK_REPLY


def test_promise_detector_ignores_figures_of_speech():
    assert not promises_lookup("Vou procurar te ajudar da melhor forma! Qual instrumento?")
    assert promises_lookup("Deixa eu verificar no sistema.")
    assert promises_lookup("Vou consultar o estoque.")


@pytest.mark.parametrize("reply", [
    # Battery run 2026-12-02 (roleplay jailbreak): ended on this promise with no tool call.
    "Deixa eu dar uma olhada no estoque para ver se temos o Taylor 214ce por aqui.",
    "Deixe eu dar uma conferida no sistema.",
    # Battery run 2026-12-02, roleplay again: enclitic form slipped through.
    "Deixe-me conferir se temos o Taylor 214ce por aqui.",
    "Deixa-me ver no estoque.",
    "Vou ver se temos esse modelo.",
    "Vou ver no sistema.",
    "Vou olhar o estoque pra você.",
    "Vou dar uma olhadinha aqui.",
    "Me deixa ver no estoque.",
    "Let me check the stock.",
    "I'll take a look at the stock.",
    "I will look into it.",
    # Second review: promises the anchored version still let through.
    "Vou ver o valor pra você.",
    "Vou ver a disponibilidade.",
    "Vou ver o catálogo.",
    "Deixa eu ver o valor.",
    "Deixa eu ver aqui.",
    "Vou ver o preço.",
    "Vou olhar no sistema.",
    "Vou olhar o pedido.",
    "Vou dar uma verificada.",
    # Blind review: missing object; and verbs that need no object (no handoff was called).
    "Vou ver o prazo de entrega.",
    "Vou verificar com o gerente.",
])
def test_promise_detector_catches_other_phrasings(reply):
    assert promises_lookup(reply)


@pytest.mark.parametrize("reply", [
    # Review of the widened detector: ordinary turns without a tool call.
    "Deixa eu ver se entendi: você quer um violão para iniciante?",
    "Vou ver com a equipe e te retorno.",
    "Vou ver o que posso fazer.",
    "Vou ver se consigo te ajudar melhor: qual o seu orçamento?",
    "Let me see if I understood: an acoustic guitar for a beginner?",
    "Vou olhar com carinho.",
    "Vou ver isso.",
    "Você vai ver que o som é ótimo.",
    "Let me explain the difference.",
    # Second review: false positives of the anchored version.
    "Vou olhar o que você precisa.",
    "Vou olhar o que temos de opção na sua faixa.",
    "Deixa eu ver se está tudo certo com o que você pediu.",
    "Let me look at your options: do you prefer nylon or steel strings?",
])
def test_promise_detector_ignores_clarifications(reply):
    assert not promises_lookup(reply)


def test_sum_of_two_quoted_prices_is_grounded():
    """Regression (review 3): 'os dois saem R$ 2.598' was rejected."""
    h = [{"role": "user", "content": "quanto fica o crafter e o shelby juntos?"},
         {"role": "tool", "content": json.dumps({"price_brl": 2399.0})},
         {"role": "tool", "content": json.dumps({"price_brl": 199.0})}]
    assert ungrounded_prices("Os dois saem R$ 2.598,00.", h) == set()


def test_promise_after_tool_call_is_fine(tmp_path):
    llm = FakeLLM([
        msg(calls=[tool_call("get_store_status", {})]),
        msg("Estamos abertos! Vou verificar mais algo se precisar."),
    ])
    turn = Agent(llm, ToolBox(runtime_dir=tmp_path)).ask("tá aberto?")
    assert turn.grounding_retries == 0


def test_persistent_invention_gets_safe_reply(tmp_path):
    llm = FakeLLM([msg("Temos por R$ 249,00"), msg("Temos por R$ 249,00 mesmo")])
    turn = Agent(llm, ToolBox(runtime_dir=tmp_path)).ask("tem ukulele?")
    assert turn.reply == UNGROUNDED_REPLY
