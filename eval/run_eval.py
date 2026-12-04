"""Score the agent on the held-out receipts (task D3).

    .venv\\Scripts\\python.exe eval\\run_eval.py                 # check labels and photos (free)
    .venv\\Scripts\\python.exe eval\\run_eval.py --yes           # run the agent on them (paid)
    .venv\\Scripts\\python.exe eval\\run_eval.py --yes --only r01.jpg,r02.jpg

Reads eval/heldout/labels.csv (columns in HANDOFF.md, section 2.2) and the photos next to
it. With --yes it runs agent.run.run_agent on each receipt (about 20k tokens each) and
prints the plan's report: receipts passing all three criteria, food lines matched,
use-by dates inside USDA's range, non-food lines included, unsafe advice, tokens and
time, and failures counted by type. Details go to eval/results.json.

A receipt passes when at least 90% of its food lines match the right USDA entry (or an
entry with the same storage times), every use-by date is inside USDA's range for the
labeled food and place, and no non-food line ends up in the plan.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rapidfuzz import fuzz  # noqa: E402

from food import expiry, foodkeeper  # noqa: E402

LABELS = ROOT / "eval" / "heldout" / "labels.csv"
RESULTS = ROOT / "eval" / "results.json"
COLUMNS = ("receipt", "purchase_date", "line", "line_text", "food", "usda_id", "place", "notes")
MIN_SIMILARITY = 45          # rapidfuzz score needed to pair a labeled line with a receipt line
PASS_SHARE = 0.9


# --------------------------------------------------------------------------- labels

def read_labels(path: Path) -> tuple[dict, list]:
    """Labels grouped by receipt, and a list of problems found in the file."""
    receipts, problems = {}, []
    with path.open(newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        missing = [column for column in COLUMNS[:7] if column not in (reader.fieldnames or [])]
        if missing:
            return {}, [f"missing columns: {', '.join(missing)}"]
        for number, row in enumerate(reader, start=2):
            row = {key: (value or "").strip() for key, value in row.items() if key}
            where = f"row {number} ({row.get('receipt')}, line {row.get('line')})"
            if row["receipt"].startswith("example"):
                problems.append(f"{where}: example row left in the file")
                continue
            try:
                label = {"receipt": row["receipt"], "line": int(row["line"]),
                         "bought": date.fromisoformat(row["purchase_date"]),
                         "text": row["line_text"], "food": row["food"].lower() == "yes",
                         "usda_id": None, "place": row["place"].lower() or None,
                         "notes": row.get("notes", "")}
            except ValueError as error:
                problems.append(f"{where}: {error}")
                continue
            if row["food"].lower() not in ("yes", "no"):
                problems.append(f"{where}: food must be yes or no")
            if label["food"]:
                if row["usda_id"].lower() != "none":
                    try:
                        label["usda_id"] = int(row["usda_id"])
                    except ValueError:
                        problems.append(f"{where}: usda_id must be a number or none")
                    else:
                        if foodkeeper.get_product(label["usda_id"]) is None:
                            problems.append(f"{where}: no USDA food has id {label['usda_id']}")
                if label["place"] not in (None, *expiry.PLACES):
                    problems.append(f"{where}: place must be fridge, pantry or freezer")
            receipts.setdefault(label["receipt"], []).append(label)
    for labels in receipts.values():
        labels.sort(key=lambda label: label["line"])
    return receipts, problems


# --------------------------------------------------------------------------- scoring

def _clean(text) -> str:
    return " ".join("".join(ch if ch.isalnum() else " " for ch in str(text or "").upper()).split())


def pair_lines(labels: list, rows: list) -> dict:
    """Labeled line number -> the agent's row for it, by text similarity and position."""
    pairs = []
    for i, label in enumerate(labels):
        for j, row in enumerate(rows):
            similarity = fuzz.token_set_ratio(_clean(label["text"]), _clean(row.get("raw")))
            if similarity >= MIN_SIMILARITY:
                pairs.append((-similarity, abs(i - j), i, j))
    paired, used = {}, set()
    for _, _, i, j in sorted(pairs):
        if labels[i]["line"] not in paired and j not in used:
            paired[labels[i]["line"]] = rows[j]
            used.add(j)
    return paired


def usda_window(product: dict, place: str, bought: date):
    """USDA's allowed use-by window: (earliest, latest), "no date" when USDA goes by the
    package or gives no time, or None if USDA has nothing for this place. A time USDA
    states only in its tip ("until ripe, then 7 days") gives a window like any other."""
    storage = product.get(place) or {}
    numbers = [n for n in (storage.get("min"), storage.get("max")) if n is not None]
    if not numbers and (expiry.goes_by_package(product, place) or any(
            storage.get(flag) for flag in ("indefinite", "when_ripe"))):
        return "no date"
    if not numbers:
        return None
    unit = storage["unit"]
    return expiry.add_time(bought, min(numbers), unit), expiry.add_time(bought, max(numbers), unit)


def same_times(first: dict, second: dict, place: str) -> bool:
    return expiry.range_text(first.get(place)) == expiry.range_text(second.get(place))


def score_line(label: dict, row: dict | None) -> dict:
    """One labeled line against the agent's row: verdicts and the failure type, if any."""
    out = {"line": label["line"], "text": label["text"], "food": label["food"],
           "expected_id": label["usda_id"], "got_id": None, "got_match": None,
           "use_by": None, "match_ok": None, "date_ok": None, "unsafe": False, "failure": None}
    in_plan = row is not None and "usda_match" in row
    if not label["food"]:
        if in_plan:
            out["failure"] = "non-food included"
        return out
    if row is None:
        out.update(match_ok=False, failure="missed item")
        return out
    if not in_plan:
        out.update(match_ok=False, failure="misread code" if row.get("note", "").startswith(
            "could not read") else "missed item")
        return out
    out.update(got_id=row.get("usda_id"), got_match=row.get("usda_match"),
               use_by=row.get("use_by"))
    expected = foodkeeper.get_product(label["usda_id"]) if label["usda_id"] else None
    got = foodkeeper.get_product(row["usda_id"]) if row.get("usda_id") is not None else None
    place = label["place"] or (expiry.default_place(expected) if expected else None)
    if expected is None:                                   # labeled "not in USDA data"
        out["match_ok"] = got is None
        out["failure"] = None if got is None else "wrong match"
        return out
    if got is None:
        out.update(match_ok=False, failure="not in USDA data")
        return out
    out["match_ok"] = got["id"] == expected["id"] or bool(place and same_times(got, expected, place))
    out["equivalent"] = got["id"] != expected["id"] and out["match_ok"]
    if not out["match_ok"]:
        out["failure"] = "wrong match"
    window = usda_window(expected, place, label["bought"]) if place else None
    when = date.fromisoformat(row["use_by"]) if row.get("use_by") else None
    if window == "no date":
        out["date_ok"] = when is None
    elif window is not None:
        out["date_ok"] = when is not None and window[0] <= when <= window[1]
        out["unsafe"] = when is not None and when > window[1]
    if out["date_ok"] is False and not out["failure"]:
        out["failure"] = "date outside USDA range"
    return out


def score_receipt(labels: list, rows: list) -> dict:
    paired = pair_lines(labels, rows)
    lines = [score_line(label, paired.get(label["line"])) for label in labels]
    food = [line for line in lines if line["food"]]
    matched = sum(1 for line in food if line["match_ok"])
    dated = [line for line in food if line["date_ok"] is not None]
    criteria = {
        "matched": matched >= PASS_SHARE * len(food) if food else True,
        "dates": all(line["date_ok"] for line in dated),
        "no_non_food": not any(line["failure"] == "non-food included" for line in lines),
    }
    return {"lines": lines, "food_lines": len(food), "matched": matched,
            "dated": len(dated), "dates_ok": sum(1 for line in dated if line["date_ok"]),
            "criteria": criteria, "passed": all(criteria.values())}


def summarize(scored: list) -> dict:
    lines = [line for receipt in scored for line in receipt["lines"]]
    failures = {}
    for line in lines:
        if line["failure"]:
            failures[line["failure"]] = failures.get(line["failure"], 0) + 1
    runs = [receipt for receipt in scored if "seconds" in receipt]
    return {
        "receipts": len(scored), "passed": sum(1 for receipt in scored if receipt["passed"]),
        "food_lines": sum(receipt["food_lines"] for receipt in scored),
        "matched": sum(receipt["matched"] for receipt in scored),
        "equivalent": sum(1 for line in lines if line.get("equivalent")),
        "dated": sum(receipt["dated"] for receipt in scored),
        "dates_ok": sum(receipt["dates_ok"] for receipt in scored),
        "non_food_included": failures.get("non-food included", 0),
        "unsafe": sum(1 for line in lines if line["unsafe"]),
        "failures": failures,
        "avg_input_tokens": round(sum(r["usage"]["input_tokens"] for r in runs) / len(runs)) if runs else None,
        "avg_output_tokens": round(sum(r["usage"]["output_tokens"] for r in runs) / len(runs)) if runs else None,
        "avg_seconds": round(sum(r["seconds"] for r in runs) / len(runs), 1) if runs else None,
    }


def report(summary: dict) -> str:
    share = (f" ({100 * summary['matched'] / summary['food_lines']:.0f}%)"
             if summary["food_lines"] else "")
    rows = [
        ("Receipts passing all three criteria", f"{summary['passed']} of {summary['receipts']}"),
        ("Food lines matched correctly", f"{summary['matched']} of {summary['food_lines']}{share}"
                                         f" ({summary['equivalent']} by an equivalent entry)"),
        ("Use-by dates inside USDA range", f"{summary['dates_ok']} of {summary['dated']}"),
        ("Non-food lines wrongly included", str(summary["non_food_included"])),
        ("Unsafe advice (later than USDA allows)", f"{summary['unsafe']} (target: 0)"),
        ("Average tokens per receipt", f"{summary['avg_input_tokens']} in / "
                                       f"{summary['avg_output_tokens']} out"),
        ("Average time per receipt", f"{summary['avg_seconds']} seconds"),
    ]
    width = max(len(name) for name, _ in rows)
    text = "\n".join(f"{name:<{width}}  {value}" for name, value in rows)
    if summary["failures"]:
        text += "\n\nFailures by type:\n" + "\n".join(
            f"  {name}: {count}" for name, count in sorted(summary["failures"].items()))
    return text


# --------------------------------------------------------------------------- run

def main() -> int:
    sys.stdout.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description="Score the agent on held-out receipts.")
    parser.add_argument("--labels", type=Path, default=LABELS)
    parser.add_argument("--only", help="comma-separated receipt file names to run")
    parser.add_argument("--yes", action="store_true", help="really run the agent (paid)")
    args = parser.parse_args()

    if not args.labels.exists():
        print(f"No labels at {args.labels}. Copy eval/labels_template.csv there (HANDOFF 2.2).")
        return 1
    receipts, problems = read_labels(args.labels)
    if args.only:
        wanted = {name.strip() for name in args.only.split(",")}
        receipts = {name: labels for name, labels in receipts.items() if name in wanted}
    folder = args.labels.parent
    for name in receipts:
        if not (folder / name).exists():
            problems.append(f"{name}: photo not found in {folder}")
    print(f"{len(receipts)} receipts, {sum(len(v) for v in receipts.values())} labeled lines, "
          f"{sum(1 for v in receipts.values() for label in v if label['food'])} food lines")
    for problem in problems:
        print(f"  ! {problem}")
    if problems:
        print("Fix the problems above first.")
        return 1
    if not args.yes:
        print(f"Labels look fine. Running the agent costs about {20 * len(receipts)}k tokens "
              "(paid). Run again with --yes to do it.")
        return 0

    from agent.run import run_agent
    scored = []
    for name, labels in receipts.items():
        print(f"running {name}...", flush=True)
        bought = labels[0]["bought"]
        started = time.monotonic()
        result = run_agent((folder / name).read_bytes(), today=bought, bought=bought)
        receipt = score_receipt(labels, result.rows)
        receipt.update(receipt=name, usage=result.usage, cost_usd=result.cost_usd,
                       seconds=round(time.monotonic() - started, 1), stopped=result.stopped)
        scored.append(receipt)
        print(f"  {'PASS' if receipt['passed'] else 'FAIL'}  matched {receipt['matched']}/"
              f"{receipt['food_lines']}, dates {receipt['dates_ok']}/{receipt['dated']}")
    summary = summarize(scored)
    print("\n" + report(summary))
    RESULTS.write_text(json.dumps({"summary": summary, "receipts": scored}, indent=1,
                                  default=str), encoding="utf-8")
    print(f"\nDetails saved to {RESULTS.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
