"""App-wide daily spending limit (task C6), shared by everyone using this server.

Model tokens are counted per day in a small file. With Parley prices set the limit is in
dollars (DAILY_BUDGET_USD, default $3); otherwise in tokens (DAILY_TOKEN_BUDGET, default
1.5 million, about 70 receipts). The file sits in the server's temp folder, so a restart
resets it, which is fine for a demo.
"""

from __future__ import annotations

import json
import tempfile
import threading
from datetime import date
from pathlib import Path

from agent import llm, loop

FILE = Path(tempfile.gettempdir()) / "fridge-agent-usage.json"
_lock = threading.Lock()


def _limits() -> tuple[float, int]:
    try:
        dollars = float(llm.get_setting("DAILY_BUDGET_USD") or 3)
        tokens = int(float(llm.get_setting("DAILY_TOKEN_BUDGET") or 1_500_000))
    except ValueError:
        dollars, tokens = 3.0, 1_500_000
    return dollars, tokens


def spent(today: date, path: Path | None = None) -> dict:
    try:
        data = json.loads((path or FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if data.get("date") != today.isoformat():
        return {"input_tokens": 0, "output_tokens": 0}
    return {"input_tokens": int(data.get("input_tokens", 0)),
            "output_tokens": int(data.get("output_tokens", 0))}


def allows(today: date, path: Path | None = None) -> bool:
    used, price = spent(today, path), loop.prices()
    dollars, tokens = _limits()
    if price is not None:
        return loop.cost_of(used, price) < dollars
    return used["input_tokens"] + used["output_tokens"] < tokens


def share_used(today: date, path: Path | None = None) -> float:
    """How much of today's budget is gone, from 0 to 1, for the sidebar."""
    used, price = spent(today, path), loop.prices()
    dollars, tokens = _limits()
    if price is not None:
        return min(1.0, loop.cost_of(used, price) / dollars)
    return min(1.0, (used["input_tokens"] + used["output_tokens"]) / tokens)


def record(today: date, usage: dict, path: Path | None = None) -> None:
    with _lock:
        used = spent(today, path)
        for key in used:
            used[key] += int(usage.get(key, 0) or 0)
        (path or FILE).write_text(json.dumps({"date": today.isoformat(), **used}),
                                  encoding="utf-8")
