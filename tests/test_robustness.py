"""Robustness regressions from the independent review (no network)."""

import json
from datetime import datetime

import pytest

from emporio import clock
from emporio.agent import FALLBACK_REPLY, MAX_HISTORY, Agent
from emporio.tools import ToolBox
from test_agent import FakeLLM, msg, tool_call


@pytest.mark.parametrize("args", [{"contact": "a@b.com", "order_id": "abc"},
                                  {"contact": 123}, ["not", "a", "dict"]])
def test_bad_tool_arguments_never_raise(tmp_path, args):
    out = ToolBox(runtime_dir=tmp_path).call("lookup_orders", json.dumps(args))
    assert isinstance(out, dict)


def test_every_tool_call_gets_a_response(tmp_path):
    """Two calls in one message, the second with garbage: history stays valid."""
    llm = FakeLLM([
        msg(calls=[tool_call("list_categories", {}, "c1"),
                   tool_call("lookup_orders", {"contact": "x", "order_id": "abc"}, "c2")]),
        msg("Pode me passar o número do pedido?"),
    ])
    agent = Agent(llm, ToolBox(runtime_dir=tmp_path))
    agent.ask("meu pedido")
    called = {c["id"] for m in agent.history if m.get("tool_calls") for c in m["tool_calls"]}
    answered = {m["tool_call_id"] for m in agent.history if m["role"] == "tool"}
    assert called == answered == {"c1", "c2"}


def test_history_never_loses_the_user_message(tmp_path):
    llm = FakeLLM([msg(calls=[tool_call("list_categories", {}, f"c{i}")]) for i in range(7)] + [msg("ok")])
    agent = Agent(llm, ToolBox(runtime_dir=tmp_path))
    agent.history = [{"role": "user", "content": "x"}, {"role": "assistant", "content": "y"}] * 30
    agent.ask("pergunta nova")
    sent = llm.seen[-1]
    assert any(m["role"] == "user" and m["content"] == "pergunta nova" for m in sent)
    assert sent[1]["role"] == "user"  # after the system prompt
    assert len(sent) - 1 <= MAX_HISTORY + 16


def test_empty_model_answer_is_not_stored(tmp_path):
    agent = Agent(FakeLLM([msg("")]), ToolBox(runtime_dir=tmp_path))
    turn = agent.ask("oi")
    assert turn.reply == FALLBACK_REPLY
    assert [m["content"] for m in agent.history if m["role"] == "assistant"] == [FALLBACK_REPLY]


def test_frozen_clock_with_utc_offset_is_converted(monkeypatch):
    monkeypatch.setenv("EMPORIO_NOW", "2026-12-02T12:00:00+00:00")  # 08:00 in Campo Grande
    assert clock.now().hour == 8
    assert clock.store_status()["open_now"] is False


@pytest.mark.parametrize("day", ["2026-08-26", "2026-10-11"])
def test_local_holidays_closed(day):
    """@spec:AC-10 Campo Grande anniversary and MS state day."""
    status = clock.store_status(datetime.fromisoformat(f"{day}T10:00").replace(tzinfo=clock.TZ))
    assert status["open_now"] is False
