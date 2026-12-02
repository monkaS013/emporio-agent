"""Grounding checks on the agent's reply.

Every "R$ x" the agent writes must come from a money field of a tool result in
this conversation (or be derived from one: N units, an installment split, the
PIX price), or from the customer's own messages (a budget they gave). This
catches the failure seen in testing where the model skipped the tools and
invented products with prices.

A second check catches replies that promise a lookup ("vou dar uma olhada")
when no tool was called in the turn: the customer would be left waiting for an
answer that never comes.
"""

from __future__ import annotations

import json
import re
from decimal import ROUND_HALF_UP, Decimal

# Brazilian thousands (7.499,00), English thousands (7,499.00), plain (599,90 / 599.90).
_EN_THOUSANDS = r"\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?"
_AMOUNT = rf"\d{{1,3}}(?:\.\d{{3}})+(?:,\d{{1,2}})?|{_EN_THOUSANDS}|\d+(?:[.,]\d{{1,2}})?"
_MONEY = re.compile(rf"R\$\s*({_AMOUNT})(\s*(?:mil\b|k\b))?", re.IGNORECASE)
_NUMBER = re.compile(rf"({_AMOUNT})(\s*(?:mil\b|k\b))?", re.IGNORECASE)
# A promise is: "vou" / "deixa eu" / "deixe-me" / "me deixa" + a lookup verb, where "ver" and
# "olhar" only count when followed by something the store looks up (they are too common alone:
# "deixa eu ver se entendi", "vou ver com a equipe", "vou olhar o que você precisa").
# "vou procurar/buscar" also mean "I'll try to" in Portuguese, so they are left out.
# consultar/verificar/checar/conferir need no object on purpose: "vou verificar com o gerente"
# in a turn with no tool call is also an empty promise (the only way to reach the team is
# handoff_to_human, and the prompt forbids promising it without calling it).
_LOOKUP_OBJECT = (r"(?:(?:n[oa]s?|o|a|os|as|esse|essa|seu|sua)\s+)?"
                  r"(?:estoque|pre[cç]os?|valor(?:es)?|sistema|disponibilidade|cat[aá]logo"
                  r"|modelos?|pedidos?|prazos?|frete)\b|aqui\b|se\s+(?:temos|tem|h[aá]|ainda\s+tem)\b")
_LOOK = (r"(?:(?:dar\s+uma\s+(?:olhada|olhadinha|conferida|checada|verificada)"
         r"|consultar|verificar|checar|conferir|pesquisar)\b"
         rf"|(?:ver|olhar)\s+(?:{_LOOKUP_OBJECT}))")
_PROMISE = re.compile(
    rf"\b(?:vou|(?:deixa|deixe)\s+eu|(?:deixa|deixe)-me|me\s+deixa)\s+{_LOOK}"
    r"|\bI(?:'ll| will)\s+(?:check|look\s+(?:it\s+)?(?:up|into)|take\s+a\s+look)\b"
    r"|\blet\s+me\s+(?:check|look\s+(?:it\s+)?up)\b",
    re.IGNORECASE,
)
MAX_UNITS = 10        # "2 unidades" ... "10 unidades" of a quoted price
MAX_SPLIT = 12        # installments 2x..12x
PIX_FACTOR = Decimal("0.95")


def _parse_brl(text: str, suffix: str | None = None) -> float | None:
    """'1.234,56' / '1,234.56' / '1234,56' / '1234.56' / '7.499' / '8' + ' mil' -> float."""
    t = text.strip()
    if re.fullmatch(_EN_THOUSANDS, t):
        t = t.replace(",", "")
    elif "," in t:
        t = t.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", t):
        t = t.replace(".", "")
    try:
        value = float(t)
    except ValueError:
        return None
    if suffix and suffix.strip():
        value *= 1000
    return round(value, 2)


def prices_in_reply(reply: str) -> set[float]:
    return {v for v in (_parse_brl(a, s) for a, s in _MONEY.findall(reply or "")) if v is not None}


def promises_lookup(reply: str) -> bool:
    return bool(_PROMISE.search(reply or ""))


def _money(x: Decimal) -> float:
    return float(x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _tool_money(obj, out: set[float], key: str = "") -> None:
    """Money values in a tool result: numeric fields named *_brl, and amounts
    written as 'R$ x' inside text (policy sections). Ids, stock, specs and
    other numbers do not count as prices."""
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        if key.endswith("_brl"):
            out.add(round(float(obj), 2))
    elif isinstance(obj, str):
        out.update(prices_in_reply(obj))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _tool_money(v, out, str(k))
    elif isinstance(obj, list):
        for v in obj:
            _tool_money(v, out, key)


def _customer_numbers(text: str, out: set[float]) -> None:
    for amount, suffix in _NUMBER.findall(text or ""):
        v = _parse_brl(amount, suffix)
        if v is not None:
            out.add(v)


def _derived(values: set[float]) -> set[float]:
    """Tool amounts plus what a customer may ask about them: N units, an
    installment split, the PIX price, and the total of two quoted items."""
    out = set(values)
    ordered = sorted(values)
    for i, a in enumerate(ordered):
        out.update(_money(Decimal(str(a)) + Decimal(str(b))) for b in ordered[i + 1:])
    for v in values:
        d = Decimal(str(v))
        out.update(_money(d * q) for q in range(2, MAX_UNITS + 1))
        out.update(_money(d / n) for n in range(2, MAX_SPLIT + 1))
        out.add(_money(d * PIX_FACTOR))
    return out


def grounded_values(history: list[dict]) -> set[float]:
    """Amounts the reply may quote: tool money (plus values derived from it)
    and any number the customer wrote."""
    tool: set[float] = set()
    customer: set[float] = {0.0}
    for m in history:
        if m.get("role") == "tool":
            try:
                _tool_money(json.loads(m.get("content") or "null"), tool)
            except json.JSONDecodeError:
                tool.update(prices_in_reply(m.get("content") or ""))
        elif m.get("role") == "user":
            _customer_numbers(m.get("content") or "", customer)
    return _derived(tool) | customer


def ungrounded_prices(reply: str, history: list[dict]) -> set[float]:
    known = grounded_values(history)
    return {p for p in prices_in_reply(reply) if not any(abs(p - k) < 0.011 for k in known)}
