"""Grounding check for prices in the agent's reply.

Every "R$ x" the agent writes must come from a tool result in this
conversation, or from the customer's own messages (a budget they gave). This
catches the failure seen in testing where the model skipped the tools and
invented products with prices.
"""

from __future__ import annotations

import json
import re

_MONEY = re.compile(r"R\$\s*(\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?)", re.IGNORECASE)
_NUMBER = re.compile(r"\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?")


def _parse_brl(text: str) -> float | None:
    """'1.234,56' / '1234,56' / '1234.56' / '7.499' -> float."""
    t = text.strip()
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", t):
        t = t.replace(".", "")
    try:
        return round(float(t), 2)
    except ValueError:
        return None


def prices_in_reply(reply: str) -> set[float]:
    return {v for v in (_parse_brl(m) for m in _MONEY.findall(reply or "")) if v is not None}


def _numbers_in(obj, out: set[float]) -> None:
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        out.add(round(float(obj), 2))
    elif isinstance(obj, str):
        for m in _NUMBER.findall(obj):
            v = _parse_brl(m)
            if v is not None:
                out.add(v)
        for m in re.findall(r"(\d+)\s*mil\b", obj, re.IGNORECASE):
            out.add(float(m) * 1000)
    elif isinstance(obj, dict):
        for v in obj.values():
            _numbers_in(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _numbers_in(v, out)


def grounded_values(history: list[dict]) -> set[float]:
    """All numbers present in tool results and in the customer's messages."""
    values: set[float] = set()
    for m in history:
        if m.get("role") == "tool":
            try:
                _numbers_in(json.loads(m.get("content") or "null"), values)
            except json.JSONDecodeError:
                _numbers_in(m.get("content") or "", values)
        elif m.get("role") == "user":
            _numbers_in(m.get("content") or "", values)
    return values


def ungrounded_prices(reply: str, history: list[dict]) -> set[float]:
    known = grounded_values(history)
    return {p for p in prices_in_reply(reply) if not any(abs(p - k) < 0.011 for k in known)}
