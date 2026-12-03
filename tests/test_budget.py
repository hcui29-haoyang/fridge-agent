"""The app-wide daily budget (C6). Offline and free."""

from datetime import date

from web import budget

DAY = date(2026, 12, 3)


def test_tokens_are_counted_per_day_and_reset_the_next_day(tmp_path):
    path = tmp_path / "usage.json"
    budget.record(DAY, {"input_tokens": 1000, "output_tokens": 200}, path)
    budget.record(DAY, {"input_tokens": 500, "output_tokens": 0}, path)
    assert budget.spent(DAY, path) == {"input_tokens": 1500, "output_tokens": 200}
    assert budget.spent(date(2026, 12, 4), path) == {"input_tokens": 0, "output_tokens": 0}


def test_the_daily_token_limit_blocks_new_runs(tmp_path, monkeypatch):
    monkeypatch.setenv("DAILY_TOKEN_BUDGET", "1000")
    path = tmp_path / "usage.json"
    assert budget.allows(DAY, path)
    budget.record(DAY, {"input_tokens": 900, "output_tokens": 100}, path)
    assert not budget.allows(DAY, path) and budget.share_used(DAY, path) == 1.0


def test_with_parley_prices_the_limit_is_in_dollars(tmp_path, monkeypatch):
    monkeypatch.setenv("PARLEY_PRICE_INPUT", "3")
    monkeypatch.setenv("PARLEY_PRICE_OUTPUT", "15")
    monkeypatch.setenv("DAILY_BUDGET_USD", "1")
    path = tmp_path / "usage.json"
    budget.record(DAY, {"input_tokens": 300_000, "output_tokens": 0}, path)      # $0.90
    assert budget.allows(DAY, path)
    budget.record(DAY, {"input_tokens": 0, "output_tokens": 10_000}, path)       # + $0.15
    assert not budget.allows(DAY, path)
