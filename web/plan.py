"""The results table and the reminders (tasks C3 and C4), recomputed in code with no AI.

Changing a storage place, ticking "opened", entering the printed package date, fixing
an item's name or changing the purchase date updates every date from USDA data at once.
"""

from __future__ import annotations

import math
from datetime import date, datetime

from agent import tools
from food import calendar_file, expiry, foodkeeper, matcher

EDITABLE = ("remind", "item", "place", "opened", "package_date")
COLUMNS = ("remind", "item", "usda_match", "place", "opened", "package_date", "use_by",
           "days_left", "note", "recall")
NO_DATE = " No reminder: no date entered."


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
    rows = []
    for line in result.rows:
        if "usda_match" not in line:
            continue                                   # non-food or unreadable line
        name = line.get("name", "")
        rows.append({"line": line["line"], "item": name, "matched_name": name,
                     "usda_id": line.get("usda_id"), "usda_match": line.get("usda_match"),
                     "place": line.get("place"), "opened": False, "package_date": None,
                     "use_by": line.get("use_by"), "days_left": line.get("days_left"),
                     "note": line.get("note", ""), "recall": bool(line.get("recalls")),
                     "remind": line.get("use_by") is not None, "tips": line.get("tips", "")})
    return rows


def skipped_lines(result) -> list[dict]:
    return [{"raw": line["raw"], "note": line.get("note", "")} for line in result.rows
            if "usda_match" not in line]


def recompute(row: dict, bought: date, today: date) -> dict:
    """One row with its USDA match (if the name changed) and its dates updated."""
    row = dict(row)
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
                          opened_on=today if opened else None,
                          package_date=as_date(row.get("package_date"))) if place else None)
    note = tools.note_for(product, place, when) if place else "USDA gives no storage place."
    if when is None and place and expiry.goes_by_package(product, place):
        note += NO_DATE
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


def table(rows: list) -> list[dict]:
    """The visible columns, in order, for st.data_editor; dates shown as "Sat Dec 5"."""
    shown = []
    for row in rows:
        cells = {key: row.get(key) for key in COLUMNS}
        when = as_date(row.get("use_by"))
        cells["use_by"] = f"{when:%a %b} {when.day}" if when else ""
        shown.append(cells)
    return shown


def reminders(rows: list, today: date) -> list[dict]:
    return calendar_file.propose_reminders(
        [{"name": row["item"], "use_by": row["use_by"]} for row in rows
         if row.get("remind") and row.get("use_by")], today)


def pantry_change(item: dict, today: date, *, opened: bool = False,
                  place: str | None = None) -> dict:
    """The fields to save when a pantry item is opened today or moved, dates from USDA."""
    product = (foodkeeper.get_product(item["usda_id"])
               if item.get("usda_id") is not None else None)
    place = place or item.get("place")
    is_open = opened or bool(item.get("opened"))
    opened_on = today if opened else as_date(item.get("opened_on"))
    bought = as_date(item.get("bought")) or today
    when = (expiry.use_by(product, bought, place, opened=is_open, opened_on=opened_on)
            if product and place else None)
    return {"place": place, "opened": is_open,
            "opened_on": opened_on.isoformat() if opened_on else None,
            "use_by": when.isoformat() if when else None}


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
            past.append({"name": name, "use_by": when, "days_left": left})
        elif left <= calendar_file.SOON_DAYS:
            soon.append({"name": name, "use_by": when, "days_left": left})
    def key(entry):
        return entry["use_by"], entry["name"]
    return {"soon": sorted(soon, key=key), "past": sorted(past, key=key)}
