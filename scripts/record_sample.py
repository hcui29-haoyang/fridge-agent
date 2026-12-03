"""Record the sample receipt for the website's "Try a sample receipt" button (paid: one
full agent run with your Parley key, about 20k tokens).

    .venv/bin/python scripts/record_sample.py path/to/receipt.jpg

Use a receipt with no personal data (no card numbers, names or loyalty IDs), and never one
of the held-out eval receipts. Only the agent's result is saved, to
data/sample_result.json; the photo itself is not copied into the repo. Your key is never
printed.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agent import llm, run  # noqa: E402
from web import sample  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Record the website's sample receipt.")
    parser.add_argument("photo", type=Path)
    args = parser.parse_args()
    today = date.today()
    print(f"Model: {llm.model_name()}   Photo: {args.photo.name}")
    result = run.run_agent(args.photo.read_bytes(), today=today)
    path = sample.save(result, today)
    food = [row for row in result.rows if "usda_match" in row]
    print(f"Saved {path.relative_to(ROOT)}: {len(result.rows)} lines, {len(food)} food, "
          f"{result.steps} model steps, {sum(result.usage.values())} tokens, "
          f"{result.seconds:.0f} s, stopped: {result.stopped}")
    for row in result.rows:
        print(f"  {row['raw'][:28]:28} -> {row.get('usda_match') or row.get('note', '')}"
              f"  {row.get('place') or ''} {row.get('use_by') or ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
