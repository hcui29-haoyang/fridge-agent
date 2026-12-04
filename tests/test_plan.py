"""The results table and reminders (C3, C4), recomputed in code. Offline and free."""

from datetime import date
from types import SimpleNamespace

import pandas as pd

from agent import run, tools
from web import plan

TODAY = date(2026, 12, 3)


def planned(*names):
    lines = [{"raw": name.upper(), "name_guess": name, "brand": None, "qty": 1, "price": 1.0,
              "is_food": name != "paper towels", "readable": True} for name in names]
    ctx = tools.Context(bought=TODAY, today=TODAY, lines=lines)
    tools.lookup_storage(ctx, {"items": [{"line": n} for n in range(len(lines))]})
    result = SimpleNamespace(rows=run.build_rows(ctx))
    return result, plan.recompute_all(plan.rows_from_result(result), TODAY, TODAY)


def edit(rows, number, **changes):
    records = [dict(row) for row in plan.table(rows)]
    records[number].update(changes)
    return plan.apply_edits(rows, records, TODAY, TODAY)


def test_only_food_lines_become_rows():
    result, rows = planned("boneless chicken breast", "paper towels", "whole milk")
    assert [row["item"] for row in rows] == ["boneless chicken breast", "whole milk"]
    assert plan.skipped_lines(result) == [{"raw": "PAPER TOWELS", "note": "not food"}]


def test_moving_chicken_to_the_freezer_moves_its_date_months_out():
    _, rows = planned("boneless chicken breast")
    assert rows[0]["use_by"] == "2026-12-04"
    assert edit(rows, 0, place="freezer")[0]["use_by"] == "2027-09-03"


def test_package_date_foods_ask_for_the_printed_date():
    _, rows = planned("whole milk")
    assert rows[0]["use_by"] is None and not rows[0]["remind"]
    assert rows[0]["note"].endswith("No reminder: no date entered.")
    dated = edit(rows, 0, package_date=date(2026, 12, 12))[0]
    assert dated["use_by"] == "2026-12-12" and dated["remind"] and dated["note"] == ""


def test_opening_carton_juice_uses_the_after_opening_time():
    _, rows = planned("orange juice")
    opened = edit(rows, 0, opened=True)[0]
    assert opened["use_by"] == "2026-12-10"                          # 7-10 days once opened
    assert edit(rows, 0, opened=True, package_date=date(2026, 12, 8))[0]["use_by"] == "2026-12-08"


def test_fixing_a_name_finds_the_new_usda_entry():
    _, rows = planned("whole milk")
    fixed = edit(rows, 0, item="cheddar cheese")[0]
    assert fixed["usda_match"] == "Cheese, hard such as cheddar, swiss, block parmesan"
    assert fixed["place"] == "fridge" and fixed["use_by"]


def test_changing_the_purchase_date_shifts_every_date():
    _, rows = planned("boneless chicken breast")
    assert plan.recompute_all(rows, date(2026, 12, 1), TODAY)[0]["use_by"] == "2026-12-02"


def test_blank_cells_from_the_table_are_handled():
    _, rows = planned("boneless chicken breast")
    records = plan.table(rows)
    records[0].update(package_date=pd.NaT, opened=float("nan"), item=float("nan"))
    assert plan.apply_edits(rows, records, TODAY, TODAY) == rows


def test_reminders_follow_the_remind_ticks():
    _, rows = planned("boneless chicken breast", "ground beef", "whole milk")
    assert [r["names"] for r in plan.reminders(rows, TODAY)] == [["boneless chicken breast",
                                                                  "ground beef"]]
    assert plan.reminders(edit(rows, 0, remind=False), TODAY)[0]["names"] == ["ground beef"]
    assert plan.table(rows)[0]["use_by"] == "Fri Dec 4"


def test_pantry_items_can_be_opened_or_frozen_later():
    item = {"usda_id": 117, "place": "fridge", "bought": "2026-12-03", "opened": False}
    assert plan.pantry_change(item, TODAY, place="freezer")["use_by"] == "2027-09-03"
    opened = plan.pantry_change({**item, "usda_id": 455}, date(2026, 12, 5), opened=True)
    assert opened == {"place": "fridge", "opened": True, "opened_on": "2026-12-05",
                      "use_by": "2026-12-12"}


def test_morning_check_splits_use_soon_and_past_date():
    from datetime import date as _date
    on = _date(2026, 12, 10)
    items = [{"item": "chicken", "use_by": "2026-12-08"},     # past: throw out
             {"name": "spinach", "use_by": _date(2026, 12, 10)},  # today
             {"item": "milk", "use_by": "2026-12-13"},         # 3 days: still soon
             {"item": "cheese", "use_by": "2026-12-20"},       # later: not listed
             {"item": "salt", "use_by": None}]                  # no date: not listed
    check = plan.morning_check(items, on)
    assert [(e["name"], e["days_left"]) for e in check["soon"]] == [("spinach", 0), ("milk", 3)]
    assert [(e["name"], e["days_left"]) for e in check["past"]] == [("chicken", -2)]


def test_status_colors_by_how_soon():
    from datetime import date as _date
    on = _date(2026, 12, 10)
    assert plan.status_for(None, on) == "⚪ no date"
    assert plan.status_for("2026-12-09", on) == "⚫ past date"
    assert plan.status_for("2026-12-10", on) == "🔴 today"
    assert plan.status_for("2026-12-11", on) == "🔴 tomorrow"
    assert plan.status_for("2026-12-13", on) == "🟠 3 days"
    assert plan.status_for("2026-12-14", on) == "🟢 4 days"


def test_opening_a_saved_milk_preserves_printed_date_including_old_rows():
    _, rows = planned("whole milk")
    milk = {"name": "milk", "usda_id": rows[0]["usda_id"], "place": "fridge",
            "bought": "2026-12-01", "opened": False, "use_by": "2026-12-05"}
    for item in (milk, dict(milk, scan_id="new", package_date="2026-12-05")):
        changed = plan.pantry_change(item, date(2026, 12, 4), opened=True)
        assert changed["opened_on"] == "2026-12-04"
        assert changed["use_by"] == changed["package_date"] == "2026-12-05"
        assert plan.date_source({**item, **changed}) == "Package use-by date"


def test_recalculating_an_open_receipt_keeps_the_original_opening_day():
    _, rows = planned("orange juice")
    opened = edit(rows, 0, opened=True)[0]
    later = plan.recompute(opened, TODAY, date(2026, 12, 6))
    assert opened["opened_on"] == later["opened_on"] == TODAY.isoformat()
    assert opened["use_by"] == later["use_by"]


def test_dinner_uses_only_current_identified_items_and_suggests_a_specific_pair():
    item = {"name": "zucchini", "usda_id": 547, "use_by": TODAY.isoformat()}
    items = [dict(item, status="used"), dict(item, review="form"),
             dict(item, use_by=None), dict(item, use_by="2026-12-01"), item,
             dict(item, name="potatoes", usda_id=297, use_by="2026-12-20")]
    dinner = plan.dinner_items(items, TODAY)
    assert [row["name"] for row in dinner] == ["zucchini", "potatoes"]
    assert plan.dinner_idea(dinner) == "Make a vegetable soup with zucchini and potatoes."


def test_summary_counts_the_cards():
    from datetime import date as _date
    rows = [{"item": "chicken", "use_by": "2026-12-08"}, {"item": "spinach", "use_by": "2026-12-11"},
            {"item": "cheese", "use_by": "2026-12-30"}, {"item": "milk", "use_by": None}]
    assert plan.summary(rows, _date(2026, 12, 10)) == {"foods": 4, "soon": 1, "past": 1,
                                                       "no_date": 1}


def test_an_earlier_printed_date_replaces_the_usda_date_for_bananas():
    # KLCJ finding: the date typed from the banana label was ignored.
    _, rows = planned("bananas")
    usda = rows[0]["use_by"]
    printed = date(2026, 12, 4)
    assert usda > printed.isoformat()
    dated = edit(rows, 0, package_date=printed)[0]
    assert dated["use_by"] == "2026-12-04"
    assert dated["note"].endswith(plan.PRINTED_EARLIER)
    assert plan.date_source(dated) == "Package use-by date"
    assert edit(rows, 0, package_date=date(2027, 1, 1))[0]["use_by"] == usda


def test_far_dates_show_the_year_so_they_never_look_like_this_week():
    assert plan.day_text(date(2026, 12, 5), TODAY) == "Sat Dec 5"
    assert plan.day_text(date(2027, 1, 4), TODAY) == "Mon Jan 4"
    assert plan.day_text(date(2027, 12, 4), TODAY) == "Sat Dec 4, 2027"
    assert plan.day_text(date(2025, 11, 9), TODAY) == "Sun Nov 9, 2025"
    assert plan.day_text(date(2029, 12, 4), TODAY, weekday=False) == "Dec 4, 2029"


def test_one_day_is_singular():
    assert plan.days_text(1) == "1 day" and plan.days_text(3) == "3 days"


def test_a_date_from_usdas_tip_is_labelled_and_explained():
    _, rows = planned("tomatoes")
    tomatoes = rows[0]
    assert tomatoes["place"] == "pantry" and tomatoes["use_by"] == "2026-12-10"  # TODAY + 7 days
    assert plan.date_source(tomatoes) == "USDA storage tip"
    assert tomatoes["note"].startswith("From USDA's tip:")
