"""The Streamlit page (C1, C4) in Streamlit's test harness, with fakes. Offline and free."""

import io
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image
from streamlit.testing.v1 import AppTest

from agent import chat as chat_agent
from agent import run
from agent.loop import LoopResult
from tests.fakes import FakeOpenFDA, ScriptedChat, reply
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
    return run.run_agent(out.getvalue(), today=TODAY, chat=fake, http_get=FakeOpenFDA())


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
