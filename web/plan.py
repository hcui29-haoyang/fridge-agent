"""The results table and the reminders (tasks C3 and C4), recomputed in code with no AI.

Changing a storage place, ticking "opened", entering the printed package date, fixing
an item's name or changing the purchase date updates every date from USDA data at once.
"""

from __future__ import annotations

import math
from datetime import date, datetime

from agent import tools
from food import calendar_file, expiry, foodkeeper, matcher
from web.receipt_rows import editable_row

PRINTED_EARLIER = " The package's use-by date is earlier, so it is used."
EDITABLE = ("remind", "item", "place", "opened", "package_date")
COLUMNS = ("remind", "item", "status", "use_by", "place", "opened", "package_date",
           "usda_match", "note")
PLACE_LABELS = {"fridge": "❄️ fridge", "pantry": "🏠 pantry", "freezer": "🧊 freezer"}
NO_DATE = " No reminder: no date entered."
MAX_STEP_LINES = 25


def as_date(value) -> date | None:
    """A table cell as a date: None for blanks, NaN or NaT (which never equal themselves)."""
    if value is None or value != value or value == "":
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None          # pandas NaT and other non-dates


def rows_from_result(result) -> list[dict]:
    """Editable rows for the lines the agent looked up (food lines)."""
    return [editable_row(line) for line in result.rows if "usda_match" in line]


def skipped_lines(result) -> list[dict]:
    return [{"raw": line["raw"], "note": line.get("note", "")} for line in result.rows
            if "usda_match" not in line]


def recompute(row: dict, bought: date, today: date) -> dict:
    """One row with its USDA match (if the name changed) and its dates updated."""
    row = dict(row)
    row["opened_on"] = (as_date(row.get("opened_on")) or today).isoformat() if row.get("opened") else None
    if row.get("review"):
        row.update(usda_match=None, usda_id=None, place=None, use_by=None, days_left=None,
                   remind=False, tips="", note="Confirm this receipt item before assigning a date.")
        return row
    name = tools.clean_name(row.get("item"))
    if name and name != row.get("matched_name"):       # the user fixed a misread name
        product = matcher.match(name)["product"]
        row.update(item=name, matched_name=name, usda_id=product["id"] if product else None,
                   place=None)
    product = foodkeeper.get_product(row["usda_id"]) if row.get("usda_id") is not None else None
    before = row.get("use_by")
    if product is None:
        row.update(usda_match=tools.NOT_IN_USDA, place=None, use_by=None, days_left=None,
                   note=tools.NOT_IN_USDA, remind=False, tips="")
        return row
    place = row.get("place") if row.get("place") in expiry.PLACES else None
    if place is None:
        frozen = "frozen" in name.split() and expiry.has_time(product.get("freezer"))
        place = "freezer" if frozen else expiry.default_place(product)
    opened = bool(row.get("opened"))
    when = (expiry.use_by(product, bought, place, opened=opened,
                          opened_on=as_date(row["opened_on"]),
                          package_date=as_date(row.get("package_date"))) if place else None)
    note = tools.note_for(product, place, when) if place else "USDA gives no storage place."
    if when is None and place and expiry.goes_by_package(product, place):
        note += NO_DATE
    printed = as_date(row.get("package_date"))
    if when and printed and when == printed and place != "freezer" and not expiry.goes_by_package(product, place):
        note += PRINTED_EARLIER
    row.update(usda_match=product["label"], place=place, use_by=when.isoformat() if when else None,
               days_left=expiry.days_left(when, today) if when else None, note=note,
               tips=(product["tips"].get(place, "") if place else "")[:200])
    if when is None:
        row["remind"] = False
    elif before is None:
        row["remind"] = True               # a date just appeared (e.g. printed date entered)
    else:
        row["remind"] = bool(row.get("remind", True))
    return row


def recompute_all(rows: list, bought: date, today: date) -> list[dict]:
    return [recompute(row, bought, today) for row in rows]


def apply_edits(rows: list, records: list, bought: date, today: date) -> list[dict]:
    """Merge the table's edited cells into the rows and recompute them."""
    merged = []
    for row, record in zip(rows, records):
        changed = dict(row)
        for key in EDITABLE:
            if key in record:
                value = record[key]
                if key in ("remind", "opened"):
                    value = bool(value) if value == value else False      # NaN -> False
                elif key == "item":
                    value = value if isinstance(value, str) and value.strip() else row.get("item")
                elif key == "package_date":
                    value = as_date(value)
                elif key == "place":
                    value = value if value in expiry.PLACES else row.get("place")
                changed[key] = value
        merged.append(recompute(changed, bought, today) if changed != row else row)
    return merged


def status_for(use_by, today: date) -> str:
    """How soon, with a color: red today or tomorrow, orange within 3 days, green later."""
    when = as_date(use_by)
    if when is None:
        return "⚪ no date"
    left = (when - today).days
    if left < 0:
        return "⚫ past date"
    if left == 0:
        return "🔴 today"
    if left == 1:
        return "🔴 tomorrow"
    if left <= calendar_file.SOON_DAYS:
        return f"🟠 {left} days"
    return f"🟢 {left} days"


FAR_DAYS = 180   # dates further away than this also show the year


def day_text(when: date, today: date | None = None, weekday: bool = True) -> str:
    """ "Sat Dec 5", or "Sat Dec 4, 2027" when the date is more than about six months
    away, so a pantry date years out never looks like this week."""
    today = today or date.today()
    text = f"{when:%a %b} {when.day}" if weekday else f"{when:%b} {when.day}"
    return text + (f", {when.year}" if abs((when - today).days) > FAR_DAYS else "")


def days_text(days: int) -> str:
    return "1 day" if days == 1 else f"{days} days"


def table(rows: list, today: date | None = None) -> list[dict]:
    """The visible columns, in order, for st.data_editor; dates shown as "Sat Dec 5"."""
    shown = []
    for row in rows:
        cells = {key: row.get(key) for key in COLUMNS}
        when = as_date(row.get("use_by"))
        cells["use_by"] = day_text(when, today) if when else ""
        cells["status"] = status_for(when, today) if today else ""
        shown.append(cells)
    return shown


def summary(rows: list, today: date) -> dict:
    """The numbers for the cards above the table."""
    check = morning_check(rows, today)
    return {"foods": len(rows), "soon": len(check["soon"]), "past": len(check["past"]),
            "no_date": sum(1 for row in rows if as_date(row.get("use_by")) is None)}


TOOL_TITLES = {
    "lookup_storage": "Looked up foods in USDA FoodKeeper",
    "compute_use_by": "Switched to a better USDA match",
    "storage_times": "Looked up USDA storage times",
}


def _item_line(item: dict, raw: dict) -> str:
    name = item.get("name") or raw.get(item.get("line"), "")
    if item.get("error"):
        return f"{name or 'line ' + str(item.get('line'))}: skipped ({item['error']})"
    if item.get("usda_match") is None:
        return f"{name}: {item.get('note') or tools.NOT_IN_USDA}"
    when = as_date(item.get("use_by"))
    place = PLACE_LABELS.get(item.get("place"), item.get("place") or "no place")
    dated = f"use by {day_text(when)}" if when else (item.get("note") or "no date")
    return f"{name} → {item['usda_match']} · {place} · {dated}"


def agent_steps(result) -> list[dict]:
    """What the agent did, step by step, for the "What the agent did" panel:
    {"title", "by", "lines", "seconds"}. Built from the tool log; no AI involved."""
    raw = {line["line"]: line.get("raw", "") for line in result.rows}
    food = sum(1 for line in result.rows if line.get("is_food"))
    unread = sum(1 for line in result.rows
                 if line.get("is_food") and line.get("note") == "could not read this line")
    steps = [{"title": "Read the receipt photo", "by": "AI reader (no tools)",
              "lines": [f"{len(result.rows)} lines: {food} food, "
                        f"{len(result.rows) - food} not food"
                        + (f", {unread} unreadable" if unread else "")]
                       + ([f"Store: {result.store}"] if result.store else []),
              "seconds": None}]
    for entry in result.log:
        output = entry.get("output") or {}
        title = TOOL_TITLES.get(entry.get("tool"), entry.get("tool", "tool"))
        if isinstance(output, dict) and output.get("error"):
            lines = [f"Error: {output['error']}"]
        else:
            items = output.get("items") or []
            lines = [_item_line(item, raw) for item in items[:MAX_STEP_LINES]]
            if len(items) > MAX_STEP_LINES:
                lines.append(f"+{len(items) - MAX_STEP_LINES} more")
        steps.append({"title": title,
                      "by": "the app (lines the AI skipped)" if entry.get("by") == "app"
                      else "AI agent → tool",
                      "lines": lines, "seconds": entry.get("seconds")})
    return steps



def reminders(rows: list, today: date) -> list[dict]:
    return calendar_file.propose_reminders(
        [{"name": row["item"], "use_by": row["use_by"], "source": date_source(row)} for row in rows
         if row.get("remind") and row.get("use_by")], today)


def package_date_for(item: dict) -> date | None:
    printed = as_date(item.get("package_date"))
    if printed or item.get("scan_id") or item.get("opened"):
        return printed
    # Old saved rows stored only the resulting date. For an unopened package-dated
    # item, that date could only have come from the package.
    if "name" in item and item.get("place") and item.get("usda_id") is not None:
        product = foodkeeper.get_product(item["usda_id"])
        if product and expiry.goes_by_package(product, item["place"]):
            return as_date(item.get("use_by"))
    return None


def date_source(item: dict) -> str:
    printed = package_date_for(item)
    if item.get("place") != "freezer" and printed and printed == as_date(item.get("use_by")):
        return "Package use-by date"
    if "name" in item and not item.get("scan_id") and not printed and item.get("opened"):
        return "Saved planning date"
    if item.get("place") == "freezer":
        return "USDA freezer quality guide"
    product = foodkeeper.get_product(item["usda_id"]) if item.get("usda_id") is not None else None
    if product and (product.get(item.get("place")) or {}).get("tip"):
        return "USDA storage tip"            # a time USDA states only in its tip (tomatoes)
    return "USDA storage guide"


def pantry_change(item: dict, today: date, *, opened: bool = False,
                  place: str | None = None) -> dict:
    """The fields to save when a pantry item is opened today or moved, dates from USDA."""
    product = (foodkeeper.get_product(item["usda_id"])
               if item.get("usda_id") is not None else None)
    place = place or item.get("place")
    is_open = opened or bool(item.get("opened"))
    opened_on = today if opened else as_date(item.get("opened_on"))
    bought = as_date(item.get("bought")) or today
    printed = package_date_for(item)
    when = (expiry.use_by(product, bought, place, opened=is_open, opened_on=opened_on,
                          package_date=printed)
            if product and place else None)
    changes = {"place": place, "opened": is_open,
               "opened_on": opened_on.isoformat() if opened_on else None,
               "use_by": when.isoformat() if when else None}
    if printed:
        changes["package_date"] = printed.isoformat()
    return changes


def morning_check(items: list, on: date) -> dict:
    """What a morning check on day `on` says: foods to use within SOON_DAYS days and foods
    past their date, soonest first. items: dicts with "item" or "name" and "use_by"."""
    soon, past = [], []
    for row in items:
        when = as_date(row.get("use_by"))
        if when is None:
            continue
        name = row.get("item") or row.get("name") or "item"
        left = (when - on).days
        if left < 0:
            past.append({"name": name, "use_by": when, "days_left": left, "source": date_source(row)})
        elif left <= calendar_file.SOON_DAYS:
            soon.append({"name": name, "use_by": when, "days_left": left, "source": date_source(row)})
    def key(entry):
        return entry["use_by"], entry["name"]
    return {"soon": sorted(soon, key=key), "past": sorted(past, key=key)}


def chat_rows(items: list, on: date) -> list[dict]:
    rows = []
    for item in items:
        when = as_date(item.get("use_by"))
        rows.append({**item, "item": item.get("item") or item.get("name"),
                     "days_left": (when - on).days if when else None,
                     "date_source": date_source(item) if when else None,
                     "pending_confirmation": bool(item.get("review"))})
    return rows


def dinner_items(items: list, on: date) -> list[dict]:
    """Active, identified groceries with a current date, soonest first."""
    return sorted((item for item in items
                   if item.get("status", "active") == "active" and item.get("usda_id") is not None
                   and not item.get("review")
                   and (as_date(item.get("use_by")) or date.min) >= on),
                  key=lambda item: (as_date(item["use_by"]), item.get("name") or item.get("item")))


def dinner_idea(items: list) -> str:
    first = items[0]
    name = first.get("name") or first["item"]
    product = foodkeeper.get_product(first["usda_id"]) or {}
    if product.get("subcategory") == "Fresh Vegetables":
        for other in items[1:]:
            other_name = other.get("name") or other["item"]
            companion = foodkeeper.get_product(other["usda_id"]) or {}
            if other_name != name and companion.get("subcategory") == "Fresh Vegetables":
                return f"Make a vegetable soup with {name} and {other_name}."
        return f"Make a vegetable side with {name} for tonight’s meal."
    if product.get("subcategory") == "Fresh Fruits":
        return f"Serve {name} as a fruit side or dessert tonight."
    if product.get("category") in {"Meat", "Poultry", "Seafood"}:
        return f"Use {name} as the main ingredient in a rice bowl if you have rice."
    return f"Use {name} first tonight."
