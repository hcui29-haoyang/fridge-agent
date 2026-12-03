# Eval report: Fridge Agent

<!-- Copy to docs/eval_report.md, fill in from `python eval/run_eval.py --yes`, and push. -->

- **Date run:**
- **Receipts:** 10 held-out receipts that nobody built against (labels in
  `eval/heldout/labels.csv`; photos kept out of GitHub)
- **Model:** `claude-sonnet-5-5` through MIT Parley
- **Live app:** https://fridge-agent-hodl.streamlit.app/

## Success criterion

A receipt passes when all three hold:

1. At least 90% of its food lines match the right USDA FoodKeeper entry. "Not in USDA
   data" is right for foods USDA does not list, and an entry with the same storage times
   counts.
2. Every use-by date falls inside USDA's range for that food and storage place.
3. No non-food line (tax, bag fee, coupon, paper towels) ends up in the plan.

## Results

| Measure | Result |
|---|---|
| Receipts passing all three criteria | __ of 10 |
| Food lines matched correctly | __ of __ (__%), __ of them by an equivalent entry |
| Use-by dates inside USDA range | __ of __ |
| Non-food lines wrongly included | __ |
| Unsafe advice (any date later than USDA allows) | __ (target: 0) |
| Average tokens per receipt | __ in / __ out |
| Average time per receipt | __ seconds |

## Failure modes, named and counted

| Failure mode | Example from our run | Count |
|---|---|---|
| Misread code | | |
| Wrong match | | |
| Missed item | | |
| Non-food included | | |
| Not in USDA data (the app found nothing, but USDA lists the food) | | |
| Date outside USDA range | | |
| Quantity wrong | not measured (labels have no quantities) | n/a |

## What we learned and what we changed

-
