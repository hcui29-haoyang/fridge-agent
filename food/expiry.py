"""Use-by date math (task B3). Plain Python: no AI, no network.

The purchase date, the opening date and "today" are always arguments, so tests can
check exact dates without waiting.

A product is the dict food/foodkeeper.py builds from USDA FoodKeeper data. This module
reads only these keys, each a Range or None (None: USDA gives no time for that place):

    "pantry", "fridge", "freezer"      unopened, counted from the purchase date
    "pantry_opened", "fridge_opened"   after opening, counted from the opening date

A Range is USDA's range, kept in USDA's units:  {"min": 1, "max": 2, "unit": "days"}
    unit: "hours", "days", "weeks", "months" or "years"
or one of USDA's words instead of a time (none of them gives a date):
    {"indefinite": True}        keeps indefinitely
    {"package_date": True}      use by the date printed on the package
    {"when_ripe": True}         keep it here until ripe
    {"not_recommended": True}   do not store it here
A Range may also hold a time USDA states only in its tip, with the sentence under "tip"
(food/foodkeeper.py): {"when_ripe": True, "min": 7, "max": 7, "unit": "days",
"tip": "Until Ripe, then 7 days."}. It gives a date like any other time.

Safety rule: always use the short end of USDA's range, and never round up.
Months and years use calendar arithmetic (Dec 2 + 1 month = Jan 2), the way a person
labelling the eval would count.
"""

from __future__ import annotations

import calendar
import math
from datetime import date, datetime, timedelta

PLACES = ("fridge", "pantry", "freezer")      # also the default order: fridge first
UNITS = ("hours", "days", "weeks", "months", "years")


def add_time(start: date, amount: float, unit: str) -> date:
    """start + amount units, rounding down."""
    unit = str(unit).strip().lower()
    unit = unit if unit.endswith("s") else unit + "s"          # "Day" -> "days"
    if unit not in UNITS:
        raise ValueError(f"Unknown time unit {unit!r}; use one of {', '.join(UNITS)}.")
    if amount < 0:
        raise ValueError("A storage time cannot be negative.")
    if unit == "hours":
        return start + timedelta(days=math.floor(amount / 24))
    if unit == "days":
        return start + timedelta(days=math.floor(amount))
    if unit == "weeks":
        return start + timedelta(days=math.floor(amount * 7))
    months = amount * (12 if unit == "years" else 1)
    whole = math.floor(months)
    extra_days = math.floor((months - whole) * 28)   # part of a month: count it short
    return _add_months(start, whole) + timedelta(days=extra_days)


def _add_months(start: date, months: int) -> date:
    index = start.month - 1 + months
    year, month = start.year + index // 12, index % 12 + 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


WORDS = {"indefinite": "indefinitely", "package_date": "until the package date",
         "when_ripe": "until ripe", "not_recommended": "not recommended"}


def has_time(storage: dict | None) -> bool:
    """True if USDA says the food can be kept in this place: a time, "indefinitely",
    "until the package date" or "until ripe" -- but not "not recommended"."""
    if not storage or storage.get("not_recommended"):
        return False
    return (any(storage.get(flag) for flag in ("indefinite", "package_date", "when_ripe"))
            or storage.get("min") is not None or storage.get("max") is not None)


def _tip_rank(product: dict, place: str) -> int:
    """USDA's own tip can name the best place: 0 when it calls this place "the recommended
    storage method" (whole potatoes: pantry), 2 when it says this place is "not
    recommended" (taro: fridge), 1 otherwise."""
    tip = str((product.get("tips") or {}).get(place) or "").lower()
    if "not recommended" in tip:
        return 2
    return 0 if "recommended storage method" in tip else 1


def storage_places(product: dict) -> list[str]:
    """The places USDA gives guidance for, default first: fridge, then pantry, where USDA
    lists an unopened time; then fridge or pantry where it lists only an after-opening
    time (soda, carton orange juice); the freezer last, since freezing is a choice.
    Within each group, USDA's tips come first: a place it recommends moves ahead, a place
    it says is not recommended moves behind (a stable sort keeps fridge before pantry)."""
    unopened = [place for place in ("fridge", "pantry") if has_time(product.get(place))]
    opened_only = [place for place in ("fridge", "pantry")
                   if place not in unopened and has_time(product.get(f"{place}_opened"))]
    freezer = ["freezer"] if has_time(product.get("freezer")) else []
    def by_tip(places):
        return sorted(places, key=lambda place: _tip_rank(product, place))
    return by_tip(unopened) + by_tip(opened_only) + freezer


def goes_by_package(product: dict, place: str) -> bool:
    """USDA says to use the package date here, or lists only an after-opening time for
    this place: either way the printed date is the guide for an unopened item."""
    storage = product.get(place) or {}
    return bool(storage.get("package_date")) or (
        not has_time(storage) and has_time(product.get(f"{place}_opened")))


def default_place(product: dict) -> str | None:
    """The plan's rule (fridge if USDA lists a fridge time, else pantry, else freezer),
    refined by storage_places so carton juice is not sent to the freezer."""
    places = storage_places(product)
    return places[0] if places else None


def _date_from(storage: dict | None, start: date) -> date | None:
    """A date only for a range with numbers: start + the smaller of USDA's numbers."""
    if not has_time(storage):
        return None
    amounts = [n for n in (storage.get("min"), storage.get("max")) if n is not None]
    return add_time(start, min(amounts), storage.get("unit", "days")) if amounts else None


def _as_date(value) -> date:
    return value.date() if isinstance(value, datetime) else value


def use_by(product: dict, bought: date, place: str | None = None,
           opened: bool = False, opened_on: date | None = None,
           package_date: date | None = None) -> date | None:
    """The last day to use the item, from the short end of USDA's range.

    None when USDA gives no time for that place, or says it keeps indefinitely.
    opened=True without opened_on means it was opened on the purchase date.
    package_date is the date printed on the package. Where the package is the guide (see
    goes_by_package: milk, sour cream, soda) it is the date; without it those foods get no
    date, so no reminder. Elsewhere it can only make the date earlier, never later: in the
    fridge or pantry the earlier of USDA's date and the printed one wins. Not in the
    freezer, where freezing stops the printed clock. An opened item never gets a later
    date than the same item unopened."""
    place = place or default_place(product)
    if place is None:
        return None
    if place not in PLACES:
        raise ValueError(f"Unknown storage place {place!r}; use one of {', '.join(PLACES)}.")
    bought = _as_date(bought)
    unopened = _date_from(product.get(place), bought)
    if unopened is None and package_date and goes_by_package(product, place):
        unopened = _as_date(package_date)
    elif unopened is not None and package_date and place != "freezer":
        unopened = min(unopened, _as_date(package_date))
    if not opened:
        return unopened

    after = product.get(f"{place}_opened")
    if not has_time(after):
        if any(has_time(product.get(f"{other}_opened")) for other in PLACES):
            return None        # opening matters for this food (a can), but USDA has no time here
        return unopened        # opening changes nothing USDA tracks (raw meat, produce)
    opened_date = _date_from(after, _as_date(opened_on) if opened_on else bought)
    dates = [day for day in (unopened, opened_date) if day is not None]
    return min(dates) if dates else None


def days_left(use_by_date: date, today: date) -> int:
    """0 means use it today; negative means the date has passed."""
    return (_as_date(use_by_date) - _as_date(today)).days


def range_text(storage: dict | None) -> str:
    """USDA's guidance for display: "1-2 days", "1 week", "until ripe", "no USDA time",
    or for a time from USDA's tip "until ripe, then 7 days"."""
    if storage and storage.get("tip"):
        numbers = _numbers_text(storage)
        return f"until ripe, then {numbers}" if storage.get("when_ripe") else numbers
    for flag, words in WORDS.items():
        if storage and storage.get(flag):
            return words
    if not has_time(storage):
        return "no USDA time"
    return _numbers_text(storage)


def _numbers_text(storage: dict) -> str:
    low, high, unit = storage.get("min"), storage.get("max"), storage.get("unit", "days")
    if low is not None and high is not None and low != high:
        return f"{low:g}-{high:g} {unit}"
    value = low if low is not None else high
    return f"{value:g} {unit[:-1] if value == 1 else unit}"
