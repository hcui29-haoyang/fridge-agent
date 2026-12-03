"""The tools the agent can call (task A3), and the code that runs them.

The model sees only TOOLS: names, descriptions and argument shapes. Everything else lives
in Context and is set by the app, never by the model: the purchase date, today, the pantry
and the receipt lines. Tools take receipt line numbers, so the model cannot add items that
are not on the receipt, and each takes the whole list at once, so a long receipt needs one
call, not twenty. No tool writes the calendar file: only the app's Approve button does.
Problems go back to the model as text instead of crashing the run.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from datetime import date

from food import expiry, foodkeeper, matcher, recalls

NOT_IN_USDA = "not in USDA data"
MAX_ITEMS = 60
MAX_NAME = 50


@dataclass
class Context:
    bought: date                    # purchase date the user confirmed
    today: date                     # the app's "today"
    lines: list                     # checked receipt lines from agent/reader.py
    pantry_id: str | None = None    # never a tool argument
    items: dict = field(default_factory=dict)       # line -> storage plan
    recalls: dict = field(default_factory=dict)     # line -> possible recalls
    log: list = field(default_factory=list)         # every tool call, for the UI and the eval
    http_get: object = None                         # tests swap in a fake openFDA
    receipt_flow: bool = False   # True while planning a new receipt: nothing is opened yet,
                                 # and places change only when the user asks


class ToolError(ValueError):
    """A problem with the model's arguments; the message goes back to the model."""


def clean_name(text) -> str:
    """A food name: letters, spaces and - ' & only, lowercase, at most MAX_NAME characters."""
    text = re.sub(r"[^A-Za-z\s\-'&]+", " ", str(text or ""))
    return " ".join(text.lower().split())[:MAX_NAME].strip()


def _line_number(ctx: Context, value) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < len(ctx.lines):
        raise ToolError(f"line must be a receipt line number from 0 to {len(ctx.lines) - 1}")
    return value


def _entries(args: dict, key: str, limit: int) -> list:
    entries = args.get(key)
    if not isinstance(entries, list) or not entries:
        raise ToolError(f"{key} must be a non-empty list")
    return entries[:limit]


TIME_KEYS = ("pantry", "fridge", "freezer", "pantry_opened", "fridge_opened")


def note_for(product: dict, place: str, when) -> str:
    """Why an item has no date, in words the table and the agent share."""
    if when is not None:
        return ""
    storage = product.get(place) or {}
    if expiry.goes_by_package(product, place):
        after = product.get(f"{place}_opened")
        once = f" Once opened: {expiry.range_text(after)}." if expiry.has_time(after) else ""
        return "Check the date on the package." + once
    if storage.get("indefinite"):
        return "Keeps indefinitely; no reminder needed."
    if storage.get("when_ripe"):
        return "Keep it here until ripe; the fridge time applies once ripe."
    return "USDA gives no time for this place."


def plan_item(ctx: Context, line: int, name: str, product: dict | None, score,
              alternatives: list, place: str | None = None, opened: bool = False) -> dict:
    """One line's storage plan. Every time and date in it comes from USDA data and code."""
    if product is None:
        return {"line": line, "name": name, "usda_id": None, "usda_match": None,
                "note": NOT_IN_USDA}
    if place is None:
        frozen = "frozen" in name.split() and expiry.has_time(product.get("freezer"))
        place = "freezer" if frozen else expiry.default_place(product)
    when = (expiry.use_by(product, ctx.bought, place, opened=opened,
                          opened_on=ctx.today if opened else None) if place else None)
    return {
        "line": line, "name": name, "usda_id": product["id"], "usda_match": product["label"],
        "confidence": round(score, 2) if score is not None else None,
        "place": place, "opened": opened,
        "use_by": when.isoformat() if when else None,
        "days_left": expiry.days_left(when, ctx.today) if when else None,
        "usda_times": {key: expiry.range_text(product[key]) for key in TIME_KEYS
                       if product.get(key)},
        "tips": (product["tips"].get(place, "") if place else "")[:200],
        "note": note_for(product, place, when) if place else "USDA gives no storage place.",
        "alternatives": alternatives,
    }


# --------------------------------------------------------------------------- tools

def lookup_storage(ctx: Context, args: dict) -> dict:
    results = []
    for entry in _entries(args, "items", MAX_ITEMS):
        try:
            if not isinstance(entry, dict):
                raise ToolError("each item must be an object with a line number")
            number = _line_number(ctx, entry.get("line"))
        except ToolError as error:
            results.append({"line": entry.get("line") if isinstance(entry, dict) else None,
                            "error": str(error)})
            continue
        line = ctx.lines[number]
        if not line.get("is_food"):
            results.append({"line": number, "error": "not a food line"})
            continue
        name = clean_name(entry.get("name")) or line.get("name_guess", "")
        if not line.get("readable", True) or not name:       # never guess an unreadable line
            results.append({"line": number, "note": "this line could not be read"})
            continue
        found = matcher.match(name)
        alternatives = [{"usda_id": alt["id"], "label": alt["label"]}
                        for alt in found["alternatives"]]
        ctx.items[number] = plan_item(ctx, number, name, found["product"], found["score"],
                                      alternatives)
        results.append(ctx.items[number])
    return {"purchase_date": ctx.bought.isoformat(), "today": ctx.today.isoformat(),
            "items": results}


def compute_use_by(ctx: Context, args: dict) -> dict:
    results = []
    for entry in _entries(args, "items", MAX_ITEMS):
        try:
            if not isinstance(entry, dict):
                raise ToolError("each item must be an object with a line number")
            number = _line_number(ctx, entry.get("line"))
            current = ctx.items.get(number)
            if not current or current.get("usda_id") is None:
                raise ToolError("this line has no USDA match yet: call lookup_storage first")
            choices = ([{"usda_id": current["usda_id"], "label": current["usda_match"]}]
                       + current.get("alternatives", []))
            wanted = entry.get("usda_id", current["usda_id"])
            if wanted not in [choice["usda_id"] for choice in choices]:
                raise ToolError("usda_id must be this line's match or one of its alternatives")
            if ctx.receipt_flow and ("place" in entry or "opened" in entry):
                raise ToolError("new groceries are unopened and stay where USDA says until the "
                                "user asks to change them; only usda_id can change now")
            place = entry.get("place")
            if place is not None and place not in expiry.PLACES:
                raise ToolError(f"place must be one of {', '.join(expiry.PLACES)}")
            if place is None and wanted == current["usda_id"]:
                place = current["place"]
            opened = entry.get("opened", current.get("opened", False))
            if not isinstance(opened, bool):
                raise ToolError("opened must be true or false")
            score = current["confidence"] if wanted == current["usda_id"] else None
            others = [choice for choice in choices if choice["usda_id"] != wanted]
            ctx.items[number] = plan_item(ctx, number, current["name"],
                                          foodkeeper.get_product(wanted), score, others,
                                          place, opened)
            results.append(ctx.items[number])
        except ToolError as error:
            results.append({"line": entry.get("line") if isinstance(entry, dict) else None,
                            "error": str(error)})
    return {"items": results}


def check_recalls(ctx: Context, args: dict) -> dict:
    items, skipped = [], []
    for value in _entries(args, "lines", recalls.MAX_ITEMS):
        try:
            number = _line_number(ctx, value)
        except ToolError as error:
            skipped.append(str(error))
            continue
        line = ctx.lines[number]
        name = (ctx.items.get(number) or {}).get("name") or line.get("name_guess", "")
        if not line.get("is_food") or not name:
            skipped.append(f"line {number}: not a readable food line")
            continue
        items.append({"line": number, "name": name, "brand": line.get("brand")})
    result = recalls.check(items, ctx.today, get=ctx.http_get)
    for key, found in result["results"].items():
        ctx.recalls[int(key)] = found
    result["errors"] = result["errors"] + skipped
    return result


def storage_times(ctx: Context, args: dict) -> dict:
    """USDA times for foods by name, for the chat. No dates: those need a purchase date."""
    results = []
    for value in _entries(args, "names", 10):
        name = clean_name(value)
        if not name:
            results.append({"name": str(value)[:MAX_NAME], "error": "not a food name"})
            continue
        product = matcher.match(name)["product"]
        if product is None:
            results.append({"name": name, "usda_match": None, "note": NOT_IN_USDA})
            continue
        results.append({"name": name, "usda_match": product["label"],
                        "default_place": expiry.default_place(product),
                        "usda_times": {key: expiry.range_text(product[key]) for key in TIME_KEYS
                                       if product.get(key)},
                        "tips": {place: tip[:200] for place, tip in product["tips"].items() if tip}})
    return {"items": results}


HANDLERS = {"lookup_storage": lookup_storage, "compute_use_by": compute_use_by,
            "check_recalls": check_recalls, "storage_times": storage_times}
CHAT_TOOLS = [
    {"type": "function", "name": "storage_times",
     "description": ("USDA FoodKeeper storage times for foods by name: pantry, fridge, freezer and "
                     "after opening, plus USDA's tips. Use it for any question about how long a "
                     "food keeps or where to store it."),
     "parameters": {"type": "object", "additionalProperties": False, "required": ["names"],
                    "properties": {"names": {"type": "array", "maxItems": 10,
                                             "items": {"type": "string"}}}}},
]

_LINE = {"type": "integer", "description": "Receipt line number."}
TOOLS = [
    {"type": "function", "name": "lookup_storage",
     "description": ("Match receipt food lines to USDA FoodKeeper entries. Returns for each line "
                     "the USDA match, where to store it, its use-by date (computed by code from "
                     "the purchase date, short end of USDA's range), USDA's times, tips and "
                     "alternative matches. Call it once with all food lines."),
     "parameters": {"type": "object", "additionalProperties": False, "required": ["items"],
                    "properties": {"items": {"type": "array", "maxItems": MAX_ITEMS, "items": {
                        "type": "object", "additionalProperties": False, "required": ["line"],
                        "properties": {"line": _LINE, "name": {
                            "type": "string", "description": "Optional clearer plain food name, "
                            "e.g. 'greek yogurt'. Defaults to the line's name_guess."}}}}}}},
    {"type": "function", "name": "compute_use_by",
     "description": ("Recompute use-by dates for looked-up lines: pick a better USDA match from "
                     "a line's alternatives, or, only when the user asks, change a storage "
                     "place or mark an item opened today."),
     "parameters": {"type": "object", "additionalProperties": False, "required": ["items"],
                    "properties": {"items": {"type": "array", "maxItems": MAX_ITEMS, "items": {
                        "type": "object", "additionalProperties": False, "required": ["line"],
                        "properties": {
                            "line": _LINE,
                            "place": {"type": "string", "enum": list(expiry.PLACES)},
                            "opened": {"type": "boolean"},
                            "usda_id": {"type": "integer",
                                        "description": "From this line's alternatives."}}}}}}},
    {"type": "function", "name": "check_recalls",
     "description": ("Check ongoing FDA recalls from the last 12 months for receipt food lines. "
                     "Results are possible matches only. Meat, poultry and egg products are not "
                     "covered."),
     "parameters": {"type": "object", "additionalProperties": False, "required": ["lines"],
                    "properties": {"lines": {"type": "array", "maxItems": recalls.MAX_ITEMS,
                                             "items": _LINE}}}},
]


def run_tool(ctx: Context, name: str, arguments: str, by: str = "agent") -> str:
    """Run one tool call and log it. Always returns JSON text for the model."""
    started, args = time.monotonic(), None
    try:
        args = json.loads(arguments or "{}")
        if not isinstance(args, dict):
            raise ToolError("arguments must be a JSON object")
        handler = HANDLERS.get(name)
        if handler is None:
            raise ToolError(f"unknown tool {name!r}; available: {', '.join(HANDLERS)}")
        output = handler(ctx, args)
    except json.JSONDecodeError:
        args, output = arguments, {"error": "arguments are not valid JSON"}
    except ToolError as error:
        output = {"error": str(error)}
    except Exception as error:       # a bug in a tool must not crash the run
        output = {"error": f"the tool failed ({type(error).__name__}); continue without it"}
    ctx.log.append({"tool": name, "by": by, "arguments": args, "output": output,
                    "seconds": round(time.monotonic() - started, 2)})
    return json.dumps(output, ensure_ascii=False, default=str)
