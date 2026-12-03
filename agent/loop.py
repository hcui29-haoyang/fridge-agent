"""The agent loop (task A4): the Lecture 3 pattern with hard limits.

Send the messages and the tool list to the model, run every tool it asks for, add the
results, and repeat until it answers without asking for a tool. The loop stops early,
with a clear message, after max_steps model calls, max_seconds, or max_cost dollars.
Dollars need Parley's prices (PARLEY_PRICE_INPUT and PARLEY_PRICE_OUTPUT settings, in
dollars per million tokens); without them a token budget applies instead.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from agent import llm
from agent.tools import TOOLS, run_tool

MAX_STEPS, MAX_SECONDS, MAX_COST, MAX_TOKENS = 8, 90, 0.50, 200_000
LIMIT_MESSAGE = ("The agent hit its {what} limit before finishing, so it stopped. "
                 "The table shows what it found so far.")


@dataclass
class LoopResult:
    text: str                        # the model's answer, or the limit message
    stopped: str | None              # None when the model finished; else the limit hit
    steps: int                       # model calls made
    usage: dict
    cost_usd: float | None           # None when Parley's prices are not set
    seconds: float
    messages: list = field(default_factory=list)


def prices() -> tuple[float, float] | None:
    """Parley's dollars per million input and output tokens, if both are set."""
    try:
        return (float(llm.get_setting("PARLEY_PRICE_INPUT") or ""),
                float(llm.get_setting("PARLEY_PRICE_OUTPUT") or ""))
    except ValueError:
        return None


def cost_of(usage: dict, price: tuple[float, float] | None) -> float | None:
    if price is None:
        return None
    return (usage.get("input_tokens", 0) * price[0]
            + usage.get("output_tokens", 0) * price[1]) / 1_000_000


def run_loop(messages, ctx, *, tools=TOOLS, model=None, max_steps=MAX_STEPS,
             max_seconds=MAX_SECONDS, max_cost=MAX_COST, max_tokens=MAX_TOKENS,
             chat=llm.chat, clock=time.monotonic) -> LoopResult:
    messages = list(messages)
    started = clock()
    usage = {"input_tokens": 0, "output_tokens": 0}
    price = prices()

    def finish(text: str, stopped: str | None, steps: int) -> LoopResult:
        return LoopResult(text, stopped, steps, dict(usage), cost_of(usage, price),
                          round(clock() - started, 2), messages)

    def over_budget() -> str | None:
        cost = cost_of(usage, price)
        if cost is not None:
            return "cost" if cost >= max_cost else None
        return "token" if sum(usage.values()) >= max_tokens else None

    for step in range(1, max_steps + 1):
        if clock() - started >= max_seconds:
            return finish(LIMIT_MESSAGE.format(what="time"), "time", step - 1)
        reply = chat(messages, tools=tools, model=model)
        for key in usage:
            usage[key] += reply.usage.get(key, 0) or 0
        messages += reply.items
        if not reply.tool_calls:
            if reply.cut_off:
                return finish((reply.text + "\n\n(The answer was cut short.)").strip(),
                              "cut_off", step)
            return finish(reply.text, None, step)
        for call in reply.tool_calls:
            messages.append(llm.tool_result(call, run_tool(ctx, call.name, call.arguments)))
        limit = over_budget()
        if limit:
            return finish(LIMIT_MESSAGE.format(what=limit), limit, step)
    return finish(LIMIT_MESSAGE.format(what="step"), "steps", max_steps)
