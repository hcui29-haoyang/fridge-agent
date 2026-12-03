"""Saved pantries (C2) against a fake Supabase. Offline and free."""

from datetime import date
from types import SimpleNamespace

import pytest

from storage import pantry

PANTRY_ID = "a" * 32


class FakeSupabase:
    def __init__(self, responses=()):
        self.responses, self.calls = list(responses), []

    def request(self, method, url, params=None, json=None, headers=None, timeout=None):
        self.calls.append({"method": method, "url": url, "params": params, "json": json,
                           "headers": headers})
        status, body = self.responses.pop(0) if self.responses else (200, [])
        return SimpleNamespace(status_code=status, content=b"{}" if body is not None else b"",
                               json=lambda: body)


def store(*responses):
    return pantry.Pantry(url="https://example.supabase.co", key="server-key",
                         http=FakeSupabase(responses))


def test_a_new_pantry_gets_a_long_random_id():
    db = store((201, [{"id": "x"}]))
    pantry_id = db.create()
    assert len(pantry_id) >= 32 and pantry.ID_PATTERN.match(pantry_id)
    call = db.http.calls[0]
    assert (call["method"], call["json"]) == ("POST", {"id": pantry_id})
    assert call["url"] == "https://example.supabase.co/rest/v1/pantries"
    assert call["headers"]["apikey"] == "server-key"


def test_items_are_saved_and_listed_for_one_pantry_only():
    db = store((201, []), (200, [{"id": 1, "name": "whole milk"}]))
    saved = db.add(PANTRY_ID, [{"item": "Whole Milk!!", "usda_id": 27, "usda_match": "Milk",
                                "place": "fridge", "use_by": None, "opened": False}],
                   date(2026, 12, 3))
    record = db.http.calls[0]["json"][0]
    assert saved == 1 and record["name"] == "whole milk" and record["bought"] == "2026-12-03"
    assert record["pantry_id"] == PANTRY_ID
    assert db.items(PANTRY_ID) == [{"id": 1, "name": "whole milk"}]
    assert db.http.calls[1]["params"]["pantry_id"] == f"eq.{PANTRY_ID}"


def test_bad_links_and_fields_are_refused():
    db = store()
    for bad in ("short", "x" * 31, PANTRY_ID + "&select=*", None):
        with pytest.raises(pantry.PantryError):
            db.items(bad)
    with pytest.raises(pantry.PantryError):
        db.update(PANTRY_ID, 1, {"status": "deleted"})
    db.update(PANTRY_ID, 1, {"status": "used", "pantry_id": "someone-else", "name": "x"})
    assert db.http.calls[-1]["json"] == {"status": "used"}


def test_database_errors_become_plain_messages():
    db = store((500, {"message": "internal table details"}))
    with pytest.raises(pantry.PantryError, match="HTTP 500") as error:
        db.items(PANTRY_ID)
    assert "internal" not in str(error.value)


def test_without_settings_pantries_are_off():
    assert not pantry.configured()
    with pytest.raises(pantry.PantryError):
        pantry.Pantry()
