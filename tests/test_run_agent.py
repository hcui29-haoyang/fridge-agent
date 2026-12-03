"""run_agent from photo to plan (A2-A5 together), with fakes. Offline and free."""

import io
import json
from datetime import date

from PIL import Image

from agent import run
from tests.fakes import SPINACH_RECALL, FakeOpenFDA, ScriptedChat, reply

TODAY = date(2026, 12, 2)
READING = {"store": "Corner Market", "printed_date": "2016-05-20", "lines": [
    {"raw": "BNLS CHKN BRST", "name_guess": "boneless chicken breast", "qty": 1, "price": 7.99,
     "is_food": True, "readable": True},
    {"raw": "PAPER TOWELS", "name_guess": "paper towels", "qty": 1, "price": 3.49,
     "is_food": False, "readable": True},
    {"raw": "BABY SPINACH", "name_guess": "baby spinach", "brand": "Brand X", "qty": 1,
     "price": 3.99, "is_food": True, "readable": True},
]}


def photo() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (300, 500), "white").save(out, "PNG")
    return out.getvalue()


def test_photo_to_plan_with_code_filling_the_gaps():
    chat = ScriptedChat(
        reply(json.dumps(READING)),                                                     # reader
        reply(calls=[("c1", "lookup_storage", json.dumps({"items": [{"line": 0}]}))]),  # one line
        reply("Use the chicken first, by Dec 3."))                                       # answer
    result = run.run_agent(photo(), today=TODAY, chat=chat,
                           http_get=FakeOpenFDA([SPINACH_RECALL]))
    assert result.bought == TODAY                     # printed in 2016, so today is suggested
    assert (result.summary, result.stopped) == ("Use the chicken first, by Dec 3.", None)
    rows = {row["line"]: row for row in result.rows}
    assert rows[0]["use_by"] == "2026-12-03"
    assert rows[1]["note"] == "not food"
    assert rows[2]["usda_match"] == "Lettuce, leaf, spinach"           # the app looked it up
    assert rows[2]["recalls"][0]["recall_number"] == SPINACH_RECALL["recall_number"]
    assert [(entry["tool"], entry["by"]) for entry in result.log] == [
        ("lookup_storage", "agent"), ("lookup_storage", "app"), ("check_recalls", "app")]
    agent_view = chat.requests[1]["messages"][1]["content"]
    assert "BNLS CHKN BRST" not in agent_view and "boneless chicken breast" in agent_view
    assert result.usage == {"input_tokens": 300, "output_tokens": 60}


def test_purchase_date_suggestion():
    assert run.suggest_purchase_date(date(2026, 11, 30), TODAY) == date(2026, 11, 30)
    assert run.suggest_purchase_date(date(2016, 5, 20), TODAY) == TODAY
    assert run.suggest_purchase_date(date(2026, 12, 25), TODAY) == TODAY     # future: misread
    assert run.suggest_purchase_date(None, TODAY) == TODAY


def test_an_unreadable_photo_gives_a_clear_message():
    result = run.run_agent(photo(), today=TODAY, chat=ScriptedChat(reply("no idea")))
    assert result.rows == [] and "could not read" in result.summary.lower()
