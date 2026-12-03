"""Interactive views of foods in the receipt plan. All dates are computed by web.plan."""
import base64
from functools import lru_cache
from html import escape
from pathlib import Path

import streamlit as st

from web import plan

ASSETS = Path(__file__).parent / "assets"
# Horizontal positions of the three foods in the local sample illustration.
PHOTO_FOODS = (("zucchini", 18), ("bananas", 50), ("potatoes", 82))


@lru_cache(maxsize=1)
def sample_image():
    return base64.b64encode((ASSETS / "sample-groceries.jpg").read_bytes()).decode("ascii")


def use_by_text(row, now):
    when = plan.as_date(row["use_by"])
    if when is None:
        return "No use-by date"
    stamp = f"{when:%b} {when.day}"
    if when < now:
        return f"Past date · {stamp}"
    if when == now:
        return "Use today"
    return f"Use by {stamp}"


def sample_scene(recorded, now):
    rows = plan.rows_from_result(recorded)
    foods = {row["item"]: row for row in rows}
    pins = []
    for name, position in PHOTO_FOODS:
        if name not in foods:
            continue
        row = plan.recompute(dict(foods[name], place=None), now, now)
        place = escape((row["place"] or "Storage unspecified").capitalize())
        tip = escape(row["tips"] or row["note"])
        pins.append(f'<details name="sample-food"><summary style="left:{position}%">'
                    f'{escape(name.title())}</summary><div class="pin-detail"><b>{place}</b>'
                    f' · {use_by_text(row, now)}<small>{tip}</small></div></details>')
    if not pins:
        return
    st.html(f'<figure class="sample-scene"><img src="data:image/jpeg;base64,{sample_image()}" '
            'width="1050" height="525" alt="Zucchini, ripe bananas and potatoes on a kitchen counter">'
            f'{"".join(pins)}</figure>')
    st.caption("Tap a food to see its plan for a purchase today.")


def show_shelf(rows, shelf, now):
    items = sorted((row for row in rows if (row["place"] or "unassigned") == shelf),
                   key=lambda row: (row["use_by"] is None, row["use_by"] or "", row["item"]))
    if not items:
        st.caption(f"No items assigned to the {shelf} on this receipt.")
        return
    cards = []
    for row in items:
        item = escape(row["item"])
        match = escape(row["usda_match"] or "No USDA match")
        tip = escape(row["tips"] or row["note"])
        cards.append(f'<details><summary><strong>{item}</strong>'
                     f'<span>{use_by_text(row, now)}</span></summary>'
                     f'<div><b>USDA entry</b> · {match}<small>{tip}</small></div></details>')
    st.html(f'<div class="storage-shelf shelf-{shelf}">{"".join(cards)}</div>')
