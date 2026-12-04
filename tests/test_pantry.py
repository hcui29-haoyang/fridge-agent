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
    db = store((201, [{"id": 1}]), (201, []), (200, [{"id": 1, "name": "whole milk"}]))
    rows = [{"line": 2, "item": "Whole Milk!!", "qty": 2.5, "usda_id": 27, "usda_match": "Milk",
             "place": "fridge", "use_by": "2026-12-10", "opened": True,
             "opened_on": "2026-12-05", "package_date": date(2026, 12, 10)}]
    scan = "0b455f98-7b21-4e8c-98f8-5cf4b78b0d04"
    saved = db.add(PANTRY_ID, rows, date(2026, 12, 3), scan)
    assert db.add(PANTRY_ID, rows, date(2026, 12, 3), scan) == 0
    assert db.http.calls[0] == db.http.calls[1]
    assert db.http.calls[0]["params"]["on_conflict"] == "pantry_id,scan_id,receipt_line"
    assert "resolution=ignore-duplicates" in db.http.calls[0]["headers"]["Prefer"]
    record = db.http.calls[0]["json"][0]
    assert saved == 1 and record["name"] == "whole milk" and record["bought"] == "2026-12-03"
    assert record["pantry_id"] == PANTRY_ID and record["quantity"] == "2.5"
    assert record["opened_on"] == "2026-12-05" and record["package_date"] == "2026-12-10"
    assert record["scan_id"] == scan and record["receipt_line"] == 2
    assert db.items(PANTRY_ID) == [{"id": 1, "name": "whole milk"}]
    assert db.http.calls[2]["params"]["pantry_id"] == f"eq.{PANTRY_ID}"


def test_bad_links_and_fields_are_refused():
    db = store()
    for bad in ("short", "x" * 31, PANTRY_ID + "&select=*", None):
        with pytest.raises(pantry.PantryError):
            db.items(bad)
    with pytest.raises(pantry.PantryError):
        db.update(PANTRY_ID, 1, {"status": "deleted"})
    db.update(PANTRY_ID, 1, {"status": "used", "pantry_id": "someone-else", "name": "x"})
    assert db.http.calls[-1]["json"] == {"status": "used", "quantity": 0}


def test_database_errors_become_plain_messages():
    db = store((500, {"message": "internal table details"}))
    with pytest.raises(pantry.PantryError, match="HTTP 500") as error:
        db.items(PANTRY_ID)
    assert "internal" not in str(error.value)


def test_without_settings_pantries_are_off():
    assert not pantry.configured()
    with pytest.raises(pantry.PantryError):
        pantry.Pantry()


@pytest.mark.parametrize("available,amount,reason,remaining,status", [
    (2.5, 0.75, "used", "1.75", "active"),
    (0.3, 0.2, "thrown", "0.1", "active"),
    (0.25, 0.25, "used", "0.00", "used"),
    (1, 1, "thrown", "0", "thrown"),
])
def test_deduction_checks_the_displayed_balance(available, amount, reason, remaining, status):
    db = store((200, [{"id": 9}]), (200, []))
    db.record_usage(PANTRY_ID, 9, available, amount, reason)
    call = db.http.calls[0]
    assert call["params"] == {"id": "eq.9", "pantry_id": f"eq.{PANTRY_ID}", "status": "eq.active",
                              "quantity": f"eq.{available}", "select": "id"}
    assert call["json"] == {"quantity": remaining, "status": status}
    with pytest.raises(pantry.PantryError, match="balance changed"):
        db.record_usage(PANTRY_ID, 9, available, amount, reason)


@pytest.mark.parametrize("amount", [0, -1, 2, 0.005, True, float("inf"), float("nan")])
def test_invalid_deductions_do_not_write(amount):
    db = store()
    with pytest.raises(pantry.PantryError):
        db.record_usage(PANTRY_ID, 1, 1, amount, "used")
    assert db.http.calls == []
