"""Try the agent on one receipt photo (paid: it calls Parley with your key).

    .venv\\Scripts\\python.exe scripts\\try_receipt.py eval\\dev\\receipt.jpg --read-only
    .venv\\Scripts\\python.exe scripts\\try_receipt.py eval\\dev\\receipt.jpg [--bought 2026-12-01]

--read-only runs just the receipt reader (one model call). Without it the whole agent
runs: reader, agent loop, and the app's completeness checks. Prints the plan table, the
agent's summary, the tools used, tokens, cost (if Parley prices are set) and time.
Your key is never printed.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agent import llm, reader, run  # noqa: E402


def show_lines(lines: list) -> None:
    for number, line in enumerate(lines):
        kind = "food" if line["is_food"] else "----"
        name = line["name_guess"] or ("(unreadable)" if not line["readable"] else "")
        brand = f"  [{line['brand']}]" if line["brand"] else ""
        print(f"  {number:>2} {kind}  {line['raw'][:34]:34}  -> {name}{brand}  x{line['qty']:g}")


def show_rows(rows: list) -> None:
    for row in rows:
        if "usda_match" not in row:
            print(f"  {row['line']:>2}  {row['raw'][:30]:30}  {row.get('note', '')}")
            continue
        match = (row["usda_match"] or "NOT IN USDA DATA")[:34]
        when = row.get("use_by") or "-"
        recall = f"  RECALL? x{len(row['recalls'])}" if row.get("recalls") else ""
        print(f"  {row['line']:>2}  {row['raw'][:24]:24} -> {match:34} {str(row.get('place')):7}"
              f" {when:10}  {row.get('note', '')}{recall}")


def main() -> int:
    sys.stdout.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description="Try the agent on one receipt photo.")
    parser.add_argument("photo", type=Path)
    parser.add_argument("--read-only", action="store_true", help="run only the receipt reader")
    parser.add_argument("--bought", type=date.fromisoformat, help="purchase date (YYYY-MM-DD)")
    parser.add_argument("--today", type=date.fromisoformat, default=date.today())
    args = parser.parse_args()

    photo = args.photo.read_bytes()
    print(f"Model: {llm.model_name()}   Photo: {args.photo.name} ({len(photo) // 1024} KB)")
    started = time.monotonic()
    if args.read_only:
        result = reader.read_receipt(photo)
        print(f"\nStore: {result.store}   Printed date: {result.printed_date}")
        show_lines(result.lines)
        for problem in result.problems:
            print(f"  ! {problem}")
        print(f"\nTokens: {result.usage.get('input_tokens')} in / "
              f"{result.usage.get('output_tokens')} out   Time: {time.monotonic() - started:.1f} s")
        return 0

    result = run.run_agent(photo, today=args.today, bought=args.bought)
    print(f"\nStore: {result.store}   Printed: {result.printed_date}   "
          f"Purchase date used: {result.bought}   Today: {args.today}")
    show_rows(result.rows)
    for problem in result.problems:
        print(f"  ! {problem}")
    print(f"\nSummary ({'finished' if result.stopped is None else 'stopped: ' + result.stopped},"
          f" {result.steps} model steps):\n{result.summary}")
    print("\nTool calls:")
    for entry in result.log:
        print(f"  {entry['tool']} by {entry['by']}: {json.dumps(entry['arguments'])[:150]}")
    cost = f"${result.cost_usd:.3f}" if result.cost_usd is not None else "unknown (no prices set)"
    print(f"Tokens: {result.usage['input_tokens']} in / {result.usage['output_tokens']} out   "
          f"Cost: {cost}   Time: {result.seconds:.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
