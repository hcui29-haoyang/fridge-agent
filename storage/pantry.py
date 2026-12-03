"""Saved pantries in Supabase (task C2), through its REST API: no extra library.

A pantry is a long random ID (32 characters from Python's secrets module) that the user
keeps as a private link; there are no logins. The key in SUPABASE_KEY never leaves the
server, because Streamlit runs this code on the server, not in the browser. Use the
project's service_role key with Row Level Security on and no policies
(docs/supabase.sql), so nothing but this server can read the tables.
"""

from __future__ import annotations

import re
import secrets
from datetime import date

from agent import llm, tools

ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{32,64}$")
STATUSES = ("active", "used", "thrown")
UPDATABLE = ("place", "use_by", "opened", "opened_on", "status")


class PantryError(Exception):
    """Shown to the user as is: never contains keys or database details."""


def configured() -> bool:
    try:
        return bool(llm.get_setting("SUPABASE_URL") and llm.get_setting("SUPABASE_KEY"))
    except RuntimeError:
        return False


def check_id(pantry_id) -> str:
    if not isinstance(pantry_id, str) or not ID_PATTERN.match(pantry_id):
        raise PantryError("That pantry link is not valid.")
    return pantry_id


class Pantry:
    def __init__(self, url: str | None = None, key: str | None = None, http=None):
        self.url = (url or llm.get_setting("SUPABASE_URL") or "").rstrip("/")
        key = key or llm.get_setting("SUPABASE_KEY")
        if not self.url or not key:
            raise PantryError("Saved pantries are not set up on this server.")
        self.headers = {"apikey": key, "Authorization": f"Bearer {key}",
                        "Content-Type": "application/json", "Prefer": "return=representation"}
        if http is None:
            import httpx
            http = httpx
        self.http = http

    def _call(self, method: str, table: str, params=None, body=None):
        try:
            response = self.http.request(method, f"{self.url}/rest/v1/{table}", params=params,
                                         json=body, headers=self.headers, timeout=10)
        except Exception as error:
            raise PantryError(f"Could not reach the pantry database ({type(error).__name__}).") from None
        if response.status_code >= 400:
            raise PantryError(f"The pantry database refused the request (HTTP {response.status_code}).")
        return response.json() if response.content else []

    def create(self) -> str:
        pantry_id = secrets.token_urlsafe(24)          # 32 URL-safe characters
        self._call("POST", "pantries", body={"id": pantry_id})
        return pantry_id

    def add(self, pantry_id: str, rows: list, bought: date) -> int:
        check_id(pantry_id)
        records = [{"pantry_id": pantry_id,
                    "name": (tools.clean_name(row.get("item")) or "item")[:60],
                    "usda_id": row.get("usda_id"), "usda_match": str(row.get("usda_match") or "")[:200],
                    "place": row.get("place"), "bought": bought.isoformat(),
                    "use_by": row.get("use_by"), "opened": bool(row.get("opened")),
                    "opened_on": bought.isoformat() if row.get("opened") else None}
                   for row in rows]
        if records:
            self._call("POST", "items", body=records)
        return len(records)

    def items(self, pantry_id: str) -> list[dict]:
        check_id(pantry_id)
        return self._call("GET", "items", params={
            "pantry_id": f"eq.{pantry_id}", "status": "eq.active", "select": "*",
            "order": "use_by.asc.nullslast"})

    def update(self, pantry_id: str, item_id: int, fields: dict) -> None:
        check_id(pantry_id)
        changes = {key: value for key, value in fields.items() if key in UPDATABLE}
        if changes.get("status", "active") not in STATUSES:
            raise PantryError("Unknown item status.")
        self._call("PATCH", "items", params={"id": f"eq.{int(item_id)}",
                                             "pantry_id": f"eq.{pantry_id}"}, body=changes)
