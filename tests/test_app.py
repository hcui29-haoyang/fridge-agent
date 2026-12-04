"""The Streamlit page (C1, C4) in Streamlit's test harness, with fakes. Offline and free."""

import io
import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image
from streamlit.testing.v1 import AppTest

from agent import chat as chat_agent
from agent import run
from agent.loop import LoopResult
from tests.fakes import ScriptedChat, reply
from web import plan

TODAY = datetime.now(ZoneInfo("America/New_York")).date()
READING = {"store": "Corner Market", "printed_date": None, "lines": [
    {"raw": "BNLS CHKN BRST", "name_guess": "boneless chicken breast", "qty": 1, "price": 7.99,
     "is_food": True, "readable": True},
    {"raw": "PAPER TOWELS", "name_guess": "paper towels", "qty": 1, "price": 3.49,
     "is_food": False, "readable": True},
    {"raw": "WHL MILK", "name_guess": "whole milk", "qty": 1, "price": 3.99,
     "is_food": True, "readable": True}]}


def planned_result():
    out = io.BytesIO()
    Image.new("RGB", (300, 500), "white").save(out, "PNG")
    fake = ScriptedChat(reply(json.dumps(READING)), reply("Use the chicken first."))
    return run.run_agent(out.getvalue(), today=TODAY, chat=fake)


def app(result=None) -> AppTest:
    test = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"),
                             default_timeout=60)
    if result is not None:
        test.session_state["result"] = result
        test.session_state["bought"] = result.bought
        test.session_state["rows"] = plan.recompute_all(plan.rows_from_result(result),
                                                        result.bought, TODAY)
    return test


def test_the_page_loads_before_any_upload():
    page = app().run()
    assert not page.exception
    assert page.title[0].value == "Fridge Agent"
    assert page.button(key="read").disabled


def test_only_the_approve_button_makes_the_calendar_file():
    page = app(planned_result()).run()
    assert not page.exception
    assert "ics" not in page.session_state
    page.button(key="approve").click().run()
    assert not page.exception
    assert page.session_state["ics"].startswith(b"BEGIN:VCALENDAR")
    page.button(key="cancel").click().run()
    assert "ics" not in page.session_state


def test_chat_answers_are_shown_without_links(monkeypatch):
    def fake_answer(question, rows, history, today):
        return LoopResult("See [this](https://evil.example) now.", None, 1,
                          {"input_tokens": 10, "output_tokens": 5}, None, 0.1)

    monkeypatch.setattr(chat_agent, "answer", fake_answer)
    page = app().run()
    page.chat_input[0].set_value("What should I cook tonight?").run()
    assert not page.exception
    assert page.session_state["chat"][-1]["content"].startswith("See [this]")
    shown = " ".join(element.value for element in page.markdown)
    assert "evil.example" not in shown and "See this now" in shown


def test_the_morning_check_previews_a_later_day():
    page = app(planned_result()).run()
    assert not page.exception
    shown = " ".join(element.value for element in page.markdown)
    assert "Use within 3 days" in shown and "Past the planned date · review" in shown
    later = TODAY + timedelta(days=5)          # raw chicken keeps 1-2 days: past by then
    page.date_input(key="check_day").set_value(later).run()
    assert not page.exception
    check = plan.morning_check(page.session_state["rows"], later)
    assert any("chicken" in entry["name"] for entry in check["past"])
    shown = " ".join(element.value for element in page.markdown)
    assert "planned date was" in shown


def test_start_over_clears_the_plan_and_the_chat():
    page = app(planned_result())
    page.session_state["chat"] = [{"role": "user", "content": "hi"},
                                  {"role": "assistant", "content": "hello"}]
    page.run()
    page.button(key="approve").click().run()
    page.button(key="start_over").click().run()
    assert not page.exception
    for key in ("result", "rows", "ics"):
        assert key not in page.session_state
    assert page.session_state["chat"] == []
    assert page.button(key="read").disabled


def test_scanning_another_receipt_keeps_the_last_one_under_earlier_receipts():
    # KLCJ finding: "Scan another receipt" threw the plan away with no way back.
    result = planned_result()
    page = app(result).run()
    page.button(key="approve").click().run()
    approved = page.session_state["ics"]
    page.button(key="start_over").click().run()
    assert not page.exception
    assert "result" not in page.session_state
    reopen = page.button(key="earlier-0")
    assert "Corner Market" in reopen.label and "2 foods" in reopen.label
    reopen.click().run()
    assert not page.exception
    assert page.session_state["result"] is result
    assert page.session_state["ics"] == approved
    assert page.session_state["earlier"] == []


def test_the_sample_is_not_kept_under_earlier_receipts():
    page = app().run()
    page.button(key="sample").click().run()
    page.button(key="start_over").click().run()
    assert not page.exception
    assert "earlier" not in page.session_state or page.session_state["earlier"] == []
    assert not any(button.key == "earlier-0" for button in page.button)


def test_an_old_printed_date_is_called_out_when_dates_count_from_today():
    # A Costco receipt printed a year ago: the app counts from today, and must say so.
    import dataclasses
    from datetime import date as _day
    result = dataclasses.replace(planned_result(), printed_date=_day(2025, 11, 9))
    page = app(result).run()
    assert not page.exception
    shown = " ".join(element.value for element in page.warning)
    assert "printed Sun Nov 9, 2025" in shown and "change the purchase date" in shown


def test_no_date_warning_when_the_printed_date_is_the_purchase_date():
    import dataclasses
    result = planned_result()
    result = dataclasses.replace(result, printed_date=result.bought)
    page = app(result).run()
    assert not any("dates count from" in element.value for element in page.warning)


def test_the_agent_panel_lists_each_tool_call():
    result = planned_result()
    steps = plan.agent_steps(result)
    assert steps[0]["title"] == "Read the receipt photo"
    assert "3 lines: 2 food, 1 not food" in steps[0]["lines"][0]
    titles = [step["title"] for step in steps]
    assert "Looked up foods in USDA FoodKeeper" in titles
    assert all("FDA" not in title for title in titles)
    looked_up = " ".join(steps[titles.index("Looked up foods in USDA FoodKeeper")]["lines"])
    assert "chicken" in looked_up and "→" in looked_up
    page = app(result).run()
    assert not page.exception
    assert any(e.label.startswith("What the agent did") for e in page.expander)
    assert [m.label for m in page.metric][:3] == ["Foods planned", "Use soon", "Past date"]


def test_receipt_text_in_the_agent_panel_is_escaped():
    result = planned_result()
    result.log.append({"tool": "lookup_storage", "by": "agent", "arguments": {},
                       "output": {"items": [{"line": 0, "name": "[click](https://evil.example)",
                                             "usda_match": None, "note": "not in USDA data"}]},
                       "seconds": 0.1})
    page = app(result).run()
    assert not page.exception
    shown = " ".join(element.value for element in page.markdown)
    assert "](https://evil.example)" not in shown


def test_the_sample_round_trips_and_replays_with_todays_dates(tmp_path, monkeypatch):
    from datetime import date as _date
    from web import sample
    result = planned_result()
    path = sample.save(result, _date(2026, 12, 1), tmp_path / "sample.json")
    loaded, recorded_on = sample.load(path)
    assert recorded_on == _date(2026, 12, 1)
    assert loaded.rows == json.loads(json.dumps(result.rows, default=str))
    assert loaded.bought == result.bought and loaded.store == "Corner Market"
    monkeypatch.setattr(sample, "SAMPLE_PATH", path)
    page = app().run()
    page.button(key="sample").click().run()
    assert not page.exception
    assert page.session_state["sample_from"] == _date(2026, 12, 1)
    assert page.session_state["bought"] == TODAY
    assert "ics" not in page.session_state
    shown = " ".join(element.value for element in page.info)
    assert "sample receipt" in shown


def test_back_from_sample_reopens_upload_and_allows_another_sample():
    page = app().run()
    page.button(key="sample").click().run()
    assert page.button[0].key == "exit_sample"
    page.button(key="approve").click().run()
    page.button(key="exit_sample").click().run()
    assert not page.exception
    assert all(key not in page.session_state for key in ("result", "sample_from", "rows", "ics"))
    photo = io.BytesIO()
    Image.new("RGB", (40, 60), "white").save(photo, "PNG")
    page.file_uploader[0].upload("receipt.png", photo.getvalue(), "image/png").run()
    assert not page.exception and not page.button(key="read").disabled
    page.button(key="sample").click().run()
    assert not page.exception and page.button[0].key == "exit_sample"
    assert "ics" not in page.session_state


def test_no_sample_button_without_a_recording(tmp_path, monkeypatch):
    from web import sample
    monkeypatch.setattr(sample, "SAMPLE_PATH", tmp_path / "missing.json")
    page = app().run()
    assert not page.exception
    assert not [button for button in page.button if button.key == "sample"]
    assert sample.load(tmp_path / "missing.json") is None


def test_the_recorded_sample_uses_current_places_and_dates():
    from web import sample
    loaded = sample.load()
    assert loaded is not None, "data/sample_result.json should be committed"
    page = app().run()
    page.button(key="sample").click().run()
    assert not page.exception
    rows = {row["item"]: row for row in page.session_state["rows"]}
    potatoes = next(row for name, row in rows.items() if "potato" in name)
    assert potatoes["place"] == "pantry"
    assert all(row["use_by"] is None or row["use_by"] >= TODAY.isoformat()
               for row in rows.values())


def test_saving_a_printed_date_updates_the_plan_and_requires_new_approval():
    page = app(planned_result()).run()
    page.button(key="approve").click().run()
    assert "ics" in page.session_state
    milk = next(row for row in page.session_state["rows"] if row["item"] == "whole milk")
    when = TODAY + timedelta(days=5)
    page.date_input(key=f"package-{milk['line']}").set_value(when)
    next(button for button in page.button if button.label == "Save date").click().run()
    assert not page.exception
    milk = next(row for row in page.session_state["rows"] if row["item"] == "whole milk")
    assert milk["use_by"] == when.isoformat() and milk["remind"]
    assert "ics" not in page.session_state
    assert not any(widget.key == f"package-{milk['line']}" for widget in page.date_input)
    assert any(toast.value.startswith("Saved whole milk: use by") for toast in page.toast)


def test_package_dates_ask_for_the_use_by_date_not_the_made_date():
    page = app(planned_result()).run()
    use_by = [widget for widget in page.date_input if widget.label == "Use-by date on the package"]
    assert len(use_by) == 2                             # the milk popover and the item editor
    assert all("Not the date it was made or packed" in widget.help for widget in use_by)


def test_saving_an_item_says_what_was_saved_or_that_nothing_changed():
    page = app(planned_result()).run()
    next(w for w in page.selectbox if w.label == "USDA food match").set_value(297)   # potatoes
    next(b for b in page.button if b.label == "Save item").click().run()
    assert not page.exception
    assert any(msg.value.startswith("Saved ") and "use by" in msg.value for msg in page.success)
    next(b for b in page.button if b.label == "Save item").click().run()          # no edits
    assert any(msg.value == "No changes to save." for msg in page.info)
    assert not any(msg.value.startswith("Saved ") for msg in page.success)


def test_sample_foods_and_storage_filters_reflect_the_same_plan():
    page = app().run()
    scene = next(e.proto.body for e in page.get("html") if '<figure class="sample-scene"' in e.proto.body)
    assert all(f">{name}</summary>" in scene for name in ["Potatoes", "Zucchini", "Bananas"])
    assert "ripe fruit" in scene
    page.button(key="sample").click().run()
    rows = page.session_state["rows"]
    page.pills(key="food_view").select("fridge").run()
    assert not page.exception
    picture = next(e.proto.body for e in page.get("html") if "fa-zone-pantry" in e.proto.body)
    pantry = picture[picture.index("fa-zone-pantry"):]
    assert "potatoes" in pantry.split("fa-zone-freezer")[0] and "zucchini" not in pantry.split("fa-zone-freezer")[0]
    assert page.session_state["rows"] == rows and "ics" not in page.session_state


def test_fridge_view_shows_every_planned_food_on_its_shelf():
    page = app().run()
    page.button(key="sample").click().run()
    rows = page.session_state["rows"]
    page.pills(key="food_view").select("fridge").run()
    assert not page.exception
    picture = next(e.proto.body for e in page.get("html") if "fa-zone-fridge" in e.proto.body)
    assert picture.count("fa-tile ") == len(rows)
    assert page.session_state["rows"] == rows and "ics" not in page.session_state


def test_identifying_unread_line_recomputes_plan_and_replaces_approval():
    page = app().run()
    page.button(key="sample").click().run()
    page.button(key="approve").click().run()
    assert "ics" in page.session_state
    old_count = len(page.session_state["rows"])
    selected = page.selectbox(key="review_line").value
    assert selected not in {row["line"] for row in page.session_state["rows"]}
    food_match = next(w for w in page.selectbox if w.label == "USDA food match")
    food_match.set_value(297)  # potatoes
    next(b for b in page.button if b.label == "Save item").click().run()
    assert not page.exception
    rows = page.session_state["rows"]
    assert len(rows) == old_count + 1
    recovered = next(row for row in rows if row["line"] == selected)
    assert recovered["usda_id"] == 297 and recovered["place"] == "pantry"
    assert recovered["use_by"] and recovered["remind"]
    assert "ics" not in page.session_state
    assert any("Food lines to identify: 2" in e.value for e in page.caption)


def test_correcting_a_match_respects_storage_and_reminder_choices():
    page = app(planned_result()).run()
    line = page.selectbox(key="review_line").value
    next(w for w in page.selectbox if w.label == "USDA food match").set_value(297)
    next(w for w in page.selectbox if w.label == "Store in").set_value("fridge")
    next(w for w in page.checkbox if w.label == "Include in reminders").uncheck()
    next(b for b in page.button if b.label == "Save item").click().run()
    assert not page.exception
    row = next(row for row in page.session_state["rows"] if row["line"] == line)
    assert row["usda_id"] == 297 and row["place"] == "fridge"
    assert row["use_by"] and not row["remind"]


def test_deferred_food_becomes_remindable_only_after_confirmation():
    from agent import tools
    result = planned_result()
    lines = [{"raw": "BERRIES", "is_food": True, "readable": True, "name_guess": "frozen berries"}]
    ctx = tools.Context(TODAY, TODAY, lines, receipt_flow=True)
    berry = tools.lookup_storage(ctx, {"items": [{"line": 0}]})["items"][0]
    assert berry["review"] == "berries" and berry["use_by"] is None
    result.rows.append({**berry, "line": 3, "raw": "BERRIES", "is_food": True})
    page = app(result).run()
    page.button(key="approve").click().run()
    assert b"BERRIES" not in page.session_state["ics"]
    page.selectbox(key="confirm-choice-3").set_value(315)
    next(b for b in page.button if b.label == "Confirm food").click().run()
    assert not page.exception and "ics" not in page.session_state
    row = page.session_state["rows"][-1]
    assert row["usda_id"] == 315 and row["place"] == "freezer" and row["remind"]
    assert not row["review"] and row["use_by"]


def test_bookmark_saves_and_retries_in_same_pantry_with_a_new_id_for_each_scan(monkeypatch):
    from unittest.mock import Mock
    from storage import pantry
    link = "b" * 32
    store = Mock()
    store.items.return_value = []
    store.add.side_effect = [pantry.PantryError("Try again"), 2, 0, 2]
    monkeypatch.setattr(pantry, "configured", lambda: True)
    monkeypatch.setattr(pantry, "Pantry", lambda: store)
    page = app()
    page.query_params["pantry"] = link
    page.run()
    page.button(key="sample").click().run()
    for _ in range(3):
        page.button(key="save").click().run()
    assert any("Already in your pantry" in msg.value for msg in page.success)
    page.button(key="exit_sample").click().run()
    page.button(key="sample").click().run()
    page.button(key="save").click().run()
    assert not page.exception
    store.create.assert_not_called()
    calls = store.add.call_args_list
    assert all(call.args[0] == link for call in calls)
    assert calls[0].args[3] == calls[1].args[3] == calls[2].args[3] != calls[3].args[3]


def test_returning_diner_and_chat_see_only_active_pantry_items(monkeypatch):
    from unittest.mock import Mock
    from storage import pantry
    store = Mock()
    items = [{"name": name, "id": i, "quantity": 1, "usda_id": uid, "place": "fridge", "use_by": when}
             for i, name, uid, when in [(1, "zucchini", 547, TODAY.isoformat()),
                 (2, "potatoes", 297, (TODAY + timedelta(days=2)).isoformat())]]
    store.items.side_effect = lambda _: list(items)
    store.record_usage.side_effect = lambda *_: items.pop(0)
    monkeypatch.setattr(pantry, "configured", lambda: True)
    monkeypatch.setattr(pantry, "Pantry", lambda: store)
    answer = Mock(return_value=LoopResult("Vegetable soup.", None, 1, {}, None, 0.1))
    monkeypatch.setattr(chat_agent, "answer", answer)
    page = app()
    page.query_params["pantry"] = "b" * 32
    page.run()
    page.button(key="pantry-idea").click().run()
    assert [row["item"] for row in answer.call_args.args[1]] == ["zucchini", "potatoes"]
    page.button(key="dinner-used-1-1").click().run()
    store.record_usage.assert_called_once_with("b" * 32, 1, 1, 1.0, "used")
    page.chat_input[0].set_value("What should I cook?").run()
    assert not page.exception
    assert [row["item"] for row in answer.call_args.args[1]] == ["potatoes"]
    assert page.button(key="dinner-used-2-1")


def test_manual_stock_partial_use_and_last_unit_thrown_out(monkeypatch):
    from unittest.mock import Mock
    from storage import pantry

    store = Mock()
    link = "p" * 32
    store.create.return_value = link
    stock = []

    def add(pantry_id, rows, bought, token):
        assert pantry_id == link and bought is None
        row, = rows
        stock.append({"id": 7, "name": row["name"], "quantity": row["qty"], "place": row["place"]})
        return 1

    def deduct(pantry_id, item_id, before, amount, reason):
        row, = stock
        assert (pantry_id, item_id, before) == (link, row["id"], row["quantity"])
        row["quantity"] -= amount
        if row["quantity"] == 0:
            stock.clear()

    store.add.side_effect = add
    store.items.side_effect = lambda pantry_id: [dict(row) for row in stock]
    store.record_usage.side_effect = deduct
    monkeypatch.setattr(pantry, "configured", lambda: True)
    monkeypatch.setattr(pantry, "Pantry", lambda: store)

    page = app().run()
    next(w for w in page.text_input if w.label == "Food name").set_value("Milk")
    next(w for w in page.number_input if w.label == "Quantity on hand").set_value(2.5)
    next(b for b in page.button if b.label == "Add to inventory").click().run()
    assert not page.exception and any("2.5 left" in e.value for e in page.markdown)
    page.number_input(key="amount-7-2.5").set_value(0.75)
    next(b for b in page.button if b.label == "Log used").click().run()
    assert not page.exception and any("1.75 left" in e.value for e in page.markdown)
    # Reopen the private link in a fresh browser session.
    page = app()
    page.query_params["pantry"] = link
    page.run()
    page.number_input(key="amount-7-1.75").set_value(1.75)
    next(b for b in page.button if b.label == "Log thrown out").click().run()
    assert not page.exception and any("No groceries on hand" in e.value for e in page.info)
    assert store.record_usage.call_args.args == (link, 7, 1.75, 1.75, "thrown")


def test_reopened_receipt_keeps_its_stock_identity_and_quantity(monkeypatch):
    from unittest.mock import Mock
    from storage import pantry
    store = Mock()
    store.items.return_value = []
    store.add.side_effect = [1, 0]
    monkeypatch.setattr(pantry, "configured", lambda: True)
    monkeypatch.setattr(pantry, "Pantry", lambda: store)
    result = planned_result()
    result.rows[0]["qty"] = 3
    page = app(result)
    page.query_params["pantry"] = "p" * 32
    page.run()
    assert next(w for w in page.number_input if w.label == "Quantity purchased").value == 3
    next(w for w in page.number_input if w.label == "Quantity purchased").set_value(4.5)
    next(b for b in page.button if b.label == "Save item").click().run()
    page.button(key="save").click().run()
    page.button(key="start_over").click().run()
    page.button(key="earlier-0").click().run()
    page.button(key="save").click().run()
    first, second = store.add.call_args_list
    assert not page.exception and first.args[3] == second.args[3]
    assert first.args[1][0]["qty"] == second.args[1][0]["qty"] == 4.5


def test_session_limits_share_the_question_allowance_with_meal_ideas(monkeypatch):
    from unittest.mock import Mock
    answer = Mock()
    monkeypatch.setattr(chat_agent, "answer", answer)
    page = app(planned_result())
    page.session_state[f"model_calls_questions_{TODAY.isoformat()}"] = 20
    page.run()
    page.button(key="receipt-idea").click().run()
    assert any("20 questions" in e.value for e in page.info)
    page.chat_input[0].set_value("Meal ideas?").run()
    assert any("20 questions" in e.value for e in page.info)
    answer.assert_not_called()
    assert not page.exception


def test_session_receipt_limit_still_allows_the_free_sample(monkeypatch):
    from unittest.mock import Mock
    model = Mock()
    monkeypatch.setattr(run, "run_agent", model)
    page = app()
    page.session_state[f"model_calls_receipts_{TODAY.isoformat()}"] = 5
    page.run()
    photo = io.BytesIO()
    Image.new("RGB", (10, 10)).save(photo, "PNG")
    page.file_uploader[0].upload("receipt.png", photo.getvalue(), "image/png").run()
    page.button(key="read").click().run()
    assert any("5 receipts" in e.value for e in page.info)
    model.assert_not_called()
    page.button(key="sample").click().run()
    assert not page.exception and page.session_state["rows"]


def test_usage_form_submits_the_balance_shown_before_a_concurrent_edit(monkeypatch):
    from unittest.mock import Mock
    from storage import pantry

    store = Mock()
    row = {"id": 7, "name": "eggs", "quantity": 6, "place": "fridge"}
    store.items.side_effect = lambda _: [dict(row)]
    store.record_usage.side_effect = pantry.PantryError("This balance changed.")
    monkeypatch.setattr(pantry, "configured", lambda: True)
    monkeypatch.setattr(pantry, "Pantry", lambda: store)
    page = app()
    page.query_params["pantry"] = "p" * 32
    page.run()
    row["quantity"] = 4  # another visitor used two eggs
    page.number_input(key="amount-7-6.0").set_value(3.0)
    next(b for b in page.button if b.label == "Log used").click().run()
    store.record_usage.assert_called_once_with("p" * 32, 7, 6, 3.0, "used")
    assert not page.exception and any("balance changed" in e.value for e in page.error)
    assert any("4 left" in e.value for e in page.markdown)
