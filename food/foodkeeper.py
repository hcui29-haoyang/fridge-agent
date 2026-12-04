"""Load USDA FoodKeeper data (task B1). Plain Python: no AI, no network.

data/foodkeeper.json is the FSIS FoodKeeper export: {"sheets": [{"name", "data": rows}]},
where each row is a list of one-key dicts. load_products() turns each Product row into:

    {"id": 113, "name": "Chicken", "subtitle": "whole", "label": "Chicken, whole",
     "keywords": ["chicken", "whole"], "category": "Poultry", "subcategory": "Fresh",
     "pantry": Range | None, "fridge": ..., "freezer": ...,     # unopened
     "pantry_opened": ..., "fridge_opened": ..., "fridge_thawed": ...,
     "tips": {"pantry": "...", "fridge": "...", "freezer": "..."}}

A Range keeps USDA's units, e.g. {"min": 1, "max": 2, "unit": "days"}, or is one of
USDA's words: {"indefinite": True}, {"package_date": True}, {"when_ripe": True},
{"not_recommended": True}. food/expiry.py does the date math.

USDA labels some times "from date of purchase" (DOP_ columns) and leaves others
unlabelled; both say how long the food keeps once stored. If a food has both for the
same place, the shorter one is kept, and "not recommended" beats any time.

Where USDA's columns give no time for a place but its tip for that place states one
("Until Ripe, then 7 days."), that time is used, with the sentence kept under "tip" so
the plan can quote it: {"when_ripe": True, "min": 7, "max": 7, "unit": "days",
"tip": "Until Ripe, then 7 days."}. No number in USDA's text means no time.
"""

from __future__ import annotations

import json
import re
from datetime import date
from functools import lru_cache
from pathlib import Path

from food.expiry import add_time, has_time

DATA_FILE = Path(__file__).resolve().parents[1] / "data" / "foodkeeper.json"

UNITS = {"hour": "hours", "hours": "hours", "day": "days", "days": "days",
         "week": "weeks", "weeks": "weeks", "month": "months", "months": "months",
         "year": "years", "years": "years"}
WORDS = {"indefinitely": "indefinite", "package use-by date": "package_date",
         "when ripe": "when_ripe", "not recommended": "not_recommended"}

# our key: (USDA column prefixes merged into it, the place whose tips get its notes)
COLUMNS = {
    "pantry": (("Pantry", "DOP_Pantry"), "pantry"),
    "fridge": (("Refrigerate", "DOP_Refrigerate"), "fridge"),
    "freezer": (("Freeze", "DOP_Freeze"), "freezer"),
    "pantry_opened": (("Pantry_After_Opening",), "pantry"),
    "fridge_opened": (("Refrigerate_After_Opening",), "fridge"),
    "fridge_thawed": (("Refrigerate_After_Thawing",), "fridge"),
}
TIPS = {"pantry": ("Pantry_tips", "DOP_Pantry_tips"),
        "fridge": ("Refrigerate_tips", "DOP_Refrigerate_tips"),
        "freezer": ("Freeze_Tips", "DOP_Freeze_Tips")}

TIP_TIME = re.compile(r"(\d+(?:\.\d+)?)(?:\s*(?:-|–|to)\s*(\d+(?:\.\d+)?))?\s*"
                      r"(hours?|days?|weeks?|months?|years?)\b", re.IGNORECASE)
# A tip sentence about another state of the food starts its clock somewhere else, so its
# time is not this place's: once opened, prepared or thawed, from the package date, or
# for best quality ("Sugar never spoils, but for best quality use within 2 years of opening").
TIP_SKIP = ("open", "prepar", "thaw", "reconstitut", "package", "quality")


def _records(sheet: dict) -> list[dict]:
    """A sheet's rows as plain dicts (each USDA row is a list of one-key dicts)."""
    records = []
    for row in sheet.get("data") or []:
        record = {}
        for cell in row:
            record.update(cell)
        records.append(record)
    return records


def _number(value):
    """A Min/Max cell as a number; None for blanks and the few cells that hold text."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value) if float(value).is_integer() else float(value)


def _range(record: dict, prefix: str, notes: list, problems: list) -> dict | None:
    """One USDA column group (prefix_Min, _Max, _Metric) as a Range, or None."""
    for cell in (record.get(f"{prefix}_Min"), record.get(f"{prefix}_Max")):
        if isinstance(cell, str) and cell.strip():
            notes.append(cell.strip())          # e.g. "Or until best-by date."
    metric = " ".join(str(record.get(f"{prefix}_Metric") or "").split())
    if not metric:
        return None
    if metric.lower() in WORDS:
        return {WORDS[metric.lower()]: True}
    unit = UNITS.get(metric.lower())
    if unit is None:
        problems.append(f"product {record.get('ID')}: unknown {prefix}_Metric {metric!r}")
        return None
    low, high = _number(record.get(f"{prefix}_Min")), _number(record.get(f"{prefix}_Max"))
    if low is None and high is None:
        return None
    return {"min": low, "max": high, "unit": unit}


def _runs_out(storage: dict) -> date | None:
    numbers = [n for n in (storage.get("min"), storage.get("max")) if n is not None]
    return add_time(date(2001, 1, 1), min(numbers), storage["unit"]) if numbers else None


def _safer(first: dict | None, second: dict | None) -> dict | None:
    """Of two Ranges for the same place, the more cautious one."""
    if first is None or second is None:
        return first or second
    for storage in (first, second):
        if storage.get("not_recommended"):
            return storage
    first_end, second_end = _runs_out(first), _runs_out(second)
    if first_end is None or second_end is None:
        return first if second_end is None else second      # a real time beats a word
    return first if first_end <= second_end else second


def _time_from_tip(tip) -> dict | None:
    """The first time a USDA tip states for its own place, as a Range with the sentence
    it came from, or None when no sentence states one."""
    for sentence in re.split(r"(?<=[.!?])\s+", str(tip or "")):
        if any(word in sentence.lower() for word in TIP_SKIP):
            continue
        found = TIP_TIME.search(sentence)
        if found:
            low = _number(float(found.group(1)))
            high = _number(float(found.group(2))) if found.group(2) else low
            return {"min": low, "max": high, "unit": UNITS[found.group(3).lower()],
                    "tip": sentence.strip()}
    return None


def _add_tip_time(product: dict, place: str) -> None:
    """Use the tip's time where USDA's columns give none for this place: "until ripe"
    (tomatoes) or nothing at all (butter on the counter). USDA's other words stand:
    "indefinitely", "use the package date" and "not recommended"; so does a place with only
    an after-opening time, where the package date is the guide (carton orange juice)."""
    storage = product[place]
    if storage and (storage.get("min") is not None or storage.get("max") is not None):
        return
    if storage and not storage.get("when_ripe"):
        return
    if storage is None and has_time(product.get(f"{place}_opened")):
        return
    found = _time_from_tip(product["tips"].get(place))
    if found:
        product[place] = {**(storage or {}), **found}


def _keywords(text) -> list[str]:
    words = []
    for word in str(text or "").split(","):
        word = " ".join(word.lower().split())
        if word and word not in words:
            words.append(word)
    return words


@lru_cache(maxsize=4)
def _load(path: str) -> tuple[tuple, tuple]:
    with open(path, encoding="utf-8") as file:
        sheets = {sheet.get("name"): _records(sheet) for sheet in json.load(file)["sheets"]}
    categories = {_number(row.get("ID")): row for row in sheets.get("Category", [])}
    products, problems = [], []
    for record in sheets["Product"]:
        name = " ".join(str(record.get("Name") or "").split())
        subtitle = " ".join(str(record.get("Name_subtitle") or "").split())
        category = categories.get(_number(record.get("Category_ID")), {})
        notes = {"pantry": [], "fridge": [], "freezer": []}
        product = {"id": _number(record.get("ID")), "name": name, "subtitle": subtitle,
                   "label": f"{name}, {subtitle}" if subtitle else name,
                   "keywords": _keywords(record.get("Keywords")),
                   "category": category.get("Category_Name") or "",
                   "subcategory": category.get("Subcategory_Name") or ""}
        for key, (prefixes, tip_place) in COLUMNS.items():
            storage = None
            for prefix in prefixes:
                storage = _safer(storage, _range(record, prefix, notes[tip_place], problems))
            product[key] = storage
        product["tips"] = {
            place: " ".join([str(record.get(column) or "").strip() for column in columns
                             if str(record.get(column) or "").strip()] + notes[place])
            for place, columns in TIPS.items()}
        for place in TIPS:
            _add_tip_time(product, place)
        products.append(product)
    return tuple(products), tuple(problems)


def load_products(path: Path | str = DATA_FILE) -> tuple[dict, ...]:
    """Every USDA product, normalized. Cached: treat the dicts as read-only."""
    return _load(str(path))[0]


def load_problems(path: Path | str = DATA_FILE) -> tuple[str, ...]:
    """Cells the loader could not read (unknown USDA words). Empty for the shipped file."""
    return _load(str(path))[1]


def get_product(product_id: int, path: Path | str = DATA_FILE) -> dict | None:
    return next((p for p in load_products(path) if p["id"] == product_id), None)
