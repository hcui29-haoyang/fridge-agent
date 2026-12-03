"""The agent loop and its limits (A4), with a scripted fake model. Offline and free."""

import json
from datetime import date

from agent import loop, tools
from tests.fakes import ScriptedChat, reply

LINES = [{"raw": "BNLS CHKN BRST", "name_guess": "boneless chicken breast", "brand": None,
          "qty": 1, "price": 7.99, "is_food": True, "readable": True}]
LOOKUP = ("c1", "lookup_storage", json.dumps({"items": [{"line": 0}]}))
START = [{"role": "system", "content": "test"}, {"role": "user", "content": "lines"}]


def context():
    return tools.Context(bought=date(2026, 12, 2), today=date(2026, 12, 2),
                         lines=[dict(each) for each in LINES])


def test_the_loop_runs_tools_until_the_model_answers():
    chat = ScriptedChat(reply(calls=[LOOKUP]), reply("Use the chicken by Dec 3."))
    ctx = context()
    result = loop.run_loop(START, ctx, chat=chat)
    assert (result.stopped, result.steps, result.text) == (None, 2, "Use the chicken by Dec 3.")
    assert result.usage == {"input_tokens": 200, "output_tokens": 40}
    tool_message = result.messages[3]
    assert tool_message["role"] == "tool" and tool_message["tool_call_id"] == "c1"
    assert json.loads(tool_message["content"])["items"][0]["use_by"] == "2026-12-03"
    assert chat.requests[1]["messages"][-1] == tool_message       # the model saw the result
    assert [entry["tool"] for entry in ctx.log] == ["lookup_storage"]


def test_an_endless_loop_stops_at_the_step_limit():
    result = loop.run_loop(START, context(), chat=ScriptedChat(reply(calls=[LOOKUP])))
    assert result.stopped == "steps" and result.steps == loop.MAX_STEPS
    assert "hit its step limit" in result.text


def test_a_slow_run_stops_at_the_time_limit():
    ticks = iter(range(0, 1000, 40))                          # each clock read is 40 s later
    result = loop.run_loop(START, context(), chat=ScriptedChat(reply(calls=[LOOKUP])),
                           clock=lambda: next(ticks))
    assert result.stopped == "time" and "time limit" in result.text


def test_the_cost_limit_uses_parley_prices(monkeypatch):
    monkeypatch.setenv("PARLEY_PRICE_INPUT", "3")
    monkeypatch.setenv("PARLEY_PRICE_OUTPUT", "15")
    expensive = reply(calls=[LOOKUP], usage=(100_000, 5_000))   # $0.375 per step
    result = loop.run_loop(START, context(), chat=ScriptedChat(expensive))
    assert result.stopped == "cost" and result.steps == 2 and result.cost_usd >= loop.MAX_COST


def test_without_prices_a_token_budget_applies():
    result = loop.run_loop(START, context(),
                           chat=ScriptedChat(reply(calls=[LOOKUP], usage=(150_000, 1_000))))
    assert result.stopped == "token" and result.cost_usd is None


def test_a_cut_off_answer_is_flagged():
    result = loop.run_loop(START, context(), chat=ScriptedChat(reply("Use the chic", cut_off=True)))
    assert result.stopped == "cut_off" and "cut short" in result.text
