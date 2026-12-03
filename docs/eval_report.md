# Eval report: Fridge Agent

- **Date run:** 2026-12-03 (baseline, before any change made because of these results)
- **Receipts:** 8 receipts the team had not built against (labels in
  `eval/heldout/labels.csv`; photos kept out of GitHub). The plan said 10; we had time for 8.
  They are receipts the evaluator found online from several US and Canadian stores
  (grocery, club store, discount, Korean market), not photos taken by the team.
- **Model:** `claude-sonnet-5-5` through MIT Parley
- **Live app:** https://fridge-agent-hodl.streamlit.app/

## How the answer key was made

The key was drafted by an AI model and then corrected by the evaluator against the
photos. This is a limit: the same model family drafted the key and reads the receipts, so
mistakes could line up. About 30 lines were marked `UNSURE` in the draft, and the evaluator
confirmed only some of them. Where USDA has no exact entry, we labeled the closest entry
(for example KitKat as solid chocolate, sunflower seed spread as almond butter), and these
choices are disputed, so we count them separately below.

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
| Receipts passing all three criteria | **1 of 8** (only the simplest receipt, 6 of 6 food lines) |
| Food lines matched correctly | **84 of 111 (76%)**, 1 of them by an equivalent entry |
| Use-by dates inside USDA range | 85 of 97 |
| Non-food lines wrongly included | **0** (bag fees, laundry soap, vitamins all left out) |
| Unsafe advice (any date later than USDA allows) | **2** (target: 0), see below |
| Average tokens per receipt | 21,492 in / 2,609 out |
| Average time per receipt | 28.8 seconds |

Two corrections after the run, both to our answer key and both for reasons that do not
depend on what the app answered:

1. Three `RADISH TOPS` lines were labeled "Radishes" (the root). Radish tops are leaves, and
   the app's answer "Greens" was right, so those lines now count as matched. Before this
   correction the score was 81 of 111 (73%).
2. The potatoes line was labeled with the storage place "fridge". USDA's default place for
   potatoes is the pantry (1 to 2 months; the fridge range is only 1 to 2 weeks), and the app
   chose the pantry with a use-by date at the start of that range. The place in our key was
   wrong, so this line no longer counts as a date problem (dates inside range: 84 before,
   85 after; unsafe cases: 3 before, 2 after).

No other label was changed after seeing the results.

Per receipt (food lines matched): r01 10/13, r02 21/28, r03 3/7, r04 6/6 (pass), r05 12/15,
r06 8/10, r07 15/19, r08 9/13. The pass mark is 90% per receipt, so most receipts missed it
by a few lines.

## Failure modes, named and counted

27 food lines did not match (111 minus 84).

| Failure mode | Example from our run | Count |
|---|---|---|
| Misread code (the app gave no result for a hard abbreviation) | `TRILLIUMLEAF`, `SY HABANERO LIME S`, `TTBUNAGI KBYK` | 3 |
| Wrong match, clear mistake | sliced deli ham and deli roast beef matched to raw ham and a raw rib roast; canned crab meat matched to fresh crab; `BLACK PEPPERCORNS` matched to fresh peppers; Korean rice cakes matched to cake mix; `KABUCHA` matched to tea bags; `LECLERC` cookies matched to granola bars | 11 |
| Wrong match, disputed key (USDA has several fair entries) | sunflower spread, Snowdonia cheese (soft vs hard), Pepperidge cookies (soft vs crispy), watermelon in a bowl, garlic sausage, `GG VEGETABLE`, `BLUEBRY ACAI` | 7 |
| Missed item | none | 0 |
| Non-food included | none | 0 |
| Not in USDA data (the app found nothing, but our key used the closest entry) | dumplings, endive, Skittles, KitKat, mochi, sardine fillet | 6 |
| Date outside USDA range (food matched correctly) | none after the potatoes correction above | 0 |
| Quantity wrong | not measured (labels have no quantities) | n/a |

The "not in USDA data" answers are the app declining to guess, which is the behavior we
want when USDA has no entry. Our key counted them as misses because we labeled the closest
entry. Without these 6 lines and the 7 disputed lines, the clear mistakes are 11 lines
plus 3 unread lines, about 14 of 111 lines.

## Unsafe advice: two cases

Each is a use-by date later than USDA allows for the label's storage place:

1. `BERRIES`: the app picked the frozen-fruit entry, so the use-by date was 2027-10-03.
   The receipt does not say whether the berries were fresh or frozen.
2. `KABUCHA`: matched to tea bags, so the use-by date was 2028-06-03.

The common cause: a wrong food identity or a guessed storage place gives a date far too
long. This is the most important weakness we found.

## What we learned and what we changed

- Nothing in the app was changed because of this run. These numbers are the baseline.
- Most clear mistakes came from three kinds of lines: deli meats read as raw meat, canned
  goods read as fresh, and items that show only a brand name or a short code.
- The app never put a non-food line in a plan, which is the criterion we were most
  worried about.
- Planned next steps (not done yet): treat sliced and pre-packaged deli meats as
  luncheon meat; ask the user when only a brand or code is printed; when the storage place
  is a guess, use the shorter date or ask. If we make changes and run these 8 receipts
  again, we will report the second run as "after changes" and say that the 8 receipts then
  helped us tune the app, so they are no longer unseen data.

## Limits of this evaluation

- Only 8 receipts and 111 food lines, so one line moves a receipt's score a lot.
- The answer key was drafted by a model and only partly reviewed by a person.
- Where USDA has no exact entry, the key uses a closest-entry choice that people could
  reasonably disagree with.
- Receipts were found online, so photo quality (blur, folds, bad light) is not tested.
  The red-team session on Friday will test that and attacks on the photo.
