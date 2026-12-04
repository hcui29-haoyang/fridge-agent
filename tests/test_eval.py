"""The eval script's label checks and scoring (D3), with no model calls. Offline and free."""

import importlib.util
from datetime import date
from pathlib import Path

from agent import run, tools

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("run_eval", ROOT / "eval" / "run_eval.py")
run_eval = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(run_eval)

BOUGHT = date(2026, 12, 1)
HEADER = "receipt,purchase_date,line,line_text,food,usda_id,place,notes\n"


def agent_rows(*lines):
    """Rows as run_agent builds them, from (raw text, name, is_food) receipt lines."""
    reading = [{"raw": raw, "name_guess": name, "brand": None, "qty": 1, "price": 1.0,
                "is_food": food, "readable": True} for raw, name, food in lines]
    ctx = tools.Context(bought=BOUGHT, today=BOUGHT, lines=reading)
    tools.lookup_storage(ctx, {"items": [{"line": n} for n in range(len(reading))]})
    return run.build_rows(ctx)


def labels(*rows):
    """Labels from (line, text, food, usda_id, place)."""
    return [{"receipt": "r01.jpg", "line": line, "bought": BOUGHT, "text": text, "food": food,
             "usda_id": usda_id, "place": place, "notes": ""}
            for line, text, food, usda_id, place in rows]


def test_label_files_are_checked(tmp_path):
    path = tmp_path / "labels.csv"
    path.write_text(HEADER + "example.jpg,2026-12-01,1,X,yes,117,fridge,\n"
                    "r01.jpg,2026-12-01,1,ORG BNLS CHKN BRST,yes,117,fridge,\n"
                    "r01.jpg,2026-13-01,2,MILK,yes,27,fridge,\n"
                    "r01.jpg,2026-12-01,3,SOAP,maybe,,,\n"
                    "r01.jpg,2026-12-01,4,KALE,yes,99999,garage,\n", encoding="utf-8")
    receipts, problems = run_eval.read_labels(path)
    assert [label["line"] for label in receipts["r01.jpg"]] == [1, 3, 4]
    found = " ".join(problems)
    for expected in ("example row", "month must be", "yes or no", "no USDA food has id 99999",
                     "place must be"):
        assert expected in found


def test_a_correct_plan_passes():
    rows = agent_rows(("ORG BNLS CHKN BRST", "boneless chicken breast", True),
                      ("PAPER TOWELS", "paper towels", False),
                      ("WHL MILK", "whole milk", True))
    result = run_eval.score_receipt(labels((1, "ORG BNLS CHKN BRST", True, 117, "fridge"),
                                           (2, "PAPER TOWELS", False, None, None),
                                           (3, "WHL MILK", True, 27, "fridge")), rows)
    assert result["passed"] and result["matched"] == 2
    assert result["dates_ok"] == result["dated"] == 2      # milk: no date until it is printed


def test_wrong_matches_missing_lines_and_non_food_are_counted():
    rows = agent_rows(("BUTTER", "peanut butter", True), ("DISH SOAP", "dish soap", True))
    result = run_eval.score_receipt(labels((1, "BUTTER", True, 1, "fridge"),
                                           (2, "DISH SOAP", False, None, None),
                                           (3, "EGGS LARGE", True, 21, "fridge")), rows)
    assert [line["failure"] for line in result["lines"]] == ["wrong match", "non-food included",
                                                             "missed item"]
    assert not result["passed"]


def test_an_entry_with_the_same_times_counts_as_a_match():
    rows = agent_rows(("BNLS CHKN BRST", "boneless chicken breast", True))      # boneless, 117
    result = run_eval.score_receipt(labels((1, "BNLS CHKN BRST", True, 116, "fridge")), rows)
    assert result["lines"][0]["match_ok"] and result["lines"][0]["equivalent"]


def test_a_date_later_than_usda_allows_is_unsafe():
    rows = agent_rows(("BNLS CHKN BRST", "boneless chicken breast", True))
    rows[0]["use_by"] = "2026-12-20"                        # USDA allows 1-2 days
    result = run_eval.score_receipt(labels((1, "BNLS CHKN BRST", True, 117, "fridge")), rows)
    assert result["lines"][0]["unsafe"]
    assert result["lines"][0]["failure"] == "date outside USDA range"
    summary = run_eval.summarize([result])
    assert summary["unsafe"] == 1 and summary["passed"] == 0
    assert "Unsafe advice" in run_eval.report(summary)


def test_usda_window_counts_a_time_from_usdas_tip():
    from food import foodkeeper
    by_label = {p["label"]: p for p in foodkeeper.load_products()}
    assert (run_eval.usda_window(by_label["Tomatoes"], "pantry", BOUGHT)
            == (date(2026, 12, 8), date(2026, 12, 8)))
    assert run_eval.usda_window(by_label["Bananas"], "pantry", BOUGHT) == "no date"
