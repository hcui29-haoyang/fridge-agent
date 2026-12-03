"""Shared test setup: no test reads the real secrets file, reaches Parley or Supabase,
or touches the real daily-budget file."""

import pytest

from agent import llm
from web import budget

SETTINGS = ("PARLEY_API_KEY", "PARLEY_MODEL", "PARLEY_BASE_URL", "PARLEY_REASONING_EFFORT",
            "PARLEY_READER_MODEL", "PARLEY_PRICE_INPUT", "PARLEY_PRICE_OUTPUT",
            "SUPABASE_URL", "SUPABASE_KEY", "DAILY_BUDGET_USD", "DAILY_TOKEN_BUDGET",
            "APP_TIMEZONE")


@pytest.fixture(autouse=True)
def no_real_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "SECRETS_FILE", tmp_path / "secrets.toml")
    monkeypatch.setattr(llm, "_streamlit_secret", lambda name: "")
    monkeypatch.setattr(llm, "_client", None)
    monkeypatch.setattr(budget, "FILE", tmp_path / "usage.json")
    for name in SETTINGS:
        monkeypatch.delenv(name, raising=False)
