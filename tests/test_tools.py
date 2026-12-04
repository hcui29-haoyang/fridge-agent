"""The agent's tools (A3). Offline and free."""

import json
from datetime import date

from agent import tools

DEC_2 = date(2026, 12, 2)


def line(name, is_food=True, readable=True, brand=None):
    return {"raw": name.upper(), "name_guess": name if readable else "", "brand": brand,
            "qty": 1, "price": 1.0, "is_food": is_food, "readable": readable}


LINES = [line("boneless chicken breast"), line("paper towels", is_food=False),
         line("frozen peas"), line("whole milk"), line("smudged", readable=False),
         line("zorblax"), line("baby spinach", brand="Brand X"), line("orange juice")]


def context():
    return tools.Context(bought=DEC_2, today=DEC_2, lines=[dict(each) for each in LINES])


def call(ctx, name, args):
    return json.loads(tools.run_tool(ctx, name, json.dumps(args)))


def test_lookup_storage_plans_every_food_line_from_usda_data():
    ctx = context()
    out = call(ctx, "lookup_storage", {"items": [{"line": n} for n in range(len(LINES))]})
    by_line = {item["line"]: item for item in out["items"]}
    chicken = by_line[0]
    assert chicken["usda_match"] == "Chicken parts, breast halves, boneless"
    assert (chicken["place"], chicken["use_by"], chicken["days_left"]) == ("fridge", "2026-12-03", 1)
    assert by_line[1]["error"] == "not a food line"
    assert by_line[2]["place"] == "freezer" and by_line[2]["use_by"]       # frozen peas
    assert by_line[3]["use_by"] is None and "package" in by_line[3]["note"]  # milk
    assert by_line[4]["note"] == "this line could not be read"
    assert by_line[5]["note"] == tools.NOT_IN_USDA
    juice = by_line[7]                                               # carton orange juice
    assert juice["place"] == "fridge" and juice["use_by"] is None
    assert juice["note"] == "Check the date on the package. Once opened: 7-10 days."
    assert out["purchase_date"] == "2026-12-02"
    assert set(ctx.items) == {0, 2, 3, 5, 6, 7}


def test_an_unreadable_line_is_never_guessed():
    ctx = context()
    out = call(ctx, "lookup_storage", {"items": [{"line": 4, "name": "chicken"}]})
    assert out["items"][0]["note"] == "this line could not be read" and 4 not in ctx.items


def test_moving_an_item_or_choosing_an_alternative_recomputes_in_code():
    ctx = context()
    call(ctx, "lookup_storage", {"items": [{"line": 0}]})
    frozen = call(ctx, "compute_use_by", {"items": [{"line": 0, "place": "freezer"}]})["items"][0]
    assert frozen["use_by"] == "2027-09-02"
    alternative = ctx.items[0]["alternatives"][0]["usda_id"]
    switched = call(ctx, "compute_use_by", {"items": [{"line": 0, "usda_id": alternative}]})
    switched = switched["items"][0]
    assert switched["usda_id"] == alternative and switched["confidence"] is None
    assert any(alt["usda_id"] == 117 for alt in switched["alternatives"])    # can switch back


def test_the_model_cannot_invent_matches_places_or_lines():
    ctx = context()
    call(ctx, "lookup_storage", {"items": [{"line": 0}]})
    bad = call(ctx, "compute_use_by", {"items": [{"line": 0, "usda_id": 240},
                                                 {"line": 0, "place": "garage"},
                                                 {"line": 99}, {"line": 2}]})["items"]
    assert "alternatives" in bad[0]["error"]
    assert "place must be" in bad[1]["error"]
    assert "line must be" in bad[2]["error"]
    assert "lookup_storage first" in bad[3]["error"]


def test_while_planning_a_receipt_only_the_match_can_change():
    ctx = context()
    ctx.receipt_flow = True
    call(ctx, "lookup_storage", {"items": [{"line": 0}]})
    refused = call(ctx, "compute_use_by", {"items": [{"line": 0, "opened": True},
                                                     {"line": 0, "place": "freezer"}]})["items"]
    assert all("only usda_id can change" in item["error"] for item in refused)
    alternative = ctx.items[0]["alternatives"][0]["usda_id"]
    switched = call(ctx, "compute_use_by", {"items": [{"line": 0, "usda_id": alternative}]})
    assert switched["items"][0]["usda_id"] == alternative


def test_bad_calls_come_back_as_errors_and_are_logged():
    ctx = context()
    assert "unknown tool" in call(ctx, "create_reminders", {})["error"]
    assert (json.loads(tools.run_tool(ctx, "lookup_storage", "{not json"))["error"]
            == "arguments are not valid JSON")
    assert "non-empty list" in call(ctx, "lookup_storage", {"items": []})["error"]
    assert [entry["tool"] for entry in ctx.log] == ["create_reminders", "lookup_storage",
                                                    "lookup_storage"]


def test_no_tool_writes_reminders_or_contacts_anyone():
    receipt = {tool["name"] for tool in tools.TOOLS}
    chat = {tool["name"] for tool in tools.CHAT_TOOLS}
    assert receipt == {"lookup_storage", "compute_use_by"}
    assert chat == {"storage_times"} and set(tools.HANDLERS) == receipt | chat


def test_storage_times_answers_from_usda_data_only():
    out = call(context(), "storage_times", {"names": ["cooked rice", "zorblax", "123"]})["items"]
    assert out[0]["usda_match"] == "Cooked rice" and out[0]["usda_times"]["fridge"]
    assert out[1]["note"] == tools.NOT_IN_USDA
    assert out[2]["error"] == "not a food name"


def test_long_lists_and_names_are_capped():
    ctx = context()
    out = call(ctx, "lookup_storage", {"items": [{"line": 0, "name": "x" * 500}] * 100})
    assert len(out["items"]) == tools.MAX_ITEMS
    assert len(out["items"][0]["name"]) <= tools.MAX_NAME


def test_notes_quote_usdas_tip_and_mention_a_fridge_time_only_if_there_is_one():
    from food import expiry, foodkeeper
    tomatoes = next(p for p in foodkeeper.load_products() if p["label"] == "Tomatoes")
    assert (tools.note_for(tomatoes, "pantry", expiry.use_by(tomatoes, DEC_2))
            == "From USDA's tip: “Until Ripe, then 7 days.” Counted from the purchase date.")
    ripe_fruit = {"pantry": {"when_ripe": True}, "fridge": {"min": 3, "max": 3, "unit": "days"}}
    assert "fridge time applies" in tools.note_for(ripe_fruit, "pantry", None)
    ripe_only = {"pantry": {"when_ripe": True}, "fridge": None}
    assert (tools.note_for(ripe_only, "pantry", None)
            == "Keep it here until ripe; USDA gives no time after that.")
