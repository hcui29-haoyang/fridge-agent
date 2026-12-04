# Fridge Agent: plan and decisions

HODLHack (MIT 15.773). App URL and a 2-minute video are due on Canvas **Thursday
Dec 3, 11:59pm**; demo and red-teaming are **Friday Dec 4, 8am-4pm**. Judged on practical
value, tools, robustness under red-teaming, and our red-team report on another team.

## The pitch

- **Today:** people guess where food goes, search shelf lives one item at a time, forget
  what is in the fridge, and throw food away. USDA's FoodKeeper app needs every item typed.
- **With Fridge Agent:** one receipt photo becomes a storage plan, use-by dates from USDA
  data and calendar reminders, in about a minute, with no typing.

## Decisions

| Topic | Choice |
|---|---|
| Agent | One loop (Lecture 3 pattern): send messages and tools, run the tools asked for, repeat. Limits: 8 steps, 90 seconds, $0.50 per run. |
| Model | `claude-sonnet-5-5` through MIT Parley's Chat Completions API; `gpt-5.4-mini` works as a fallback. |
| Storage times | Only from USDA FoodKeeper data, short end of each range. No match means "not in USDA data". Where USDA's columns give no time for a place but its tip states one ("Until Ripe, then 7 days" for tomatoes), that time is used, counted from purchase, and the note quotes the tip. No number in USDA's text means no date. |
| Reminders | A calendar (.ics) file, built only after the user clicks Approve. |
| Pantry | Supabase; each pantry has a long random link, no login. Optional: off until its keys are set. |
| Website | Python + Streamlit on Streamlit Community Cloud. |
| Real-world actions | None; anything outward needs the user's approval. |
| Out of scope | Email or text reminders, push notifications, logins, ordering, non-English receipts. |

## How it works

The AI reads and decides; plain code does every lookup and calculation.

1. **Reader:** one model call with the photo and no tools returns JSON lines
   `{raw, name_guess, qty, price, is_food}`. Text printed on a receipt cannot give orders,
   because this call can do nothing but return fields.
2. **Agent loop:** the model calls tools with the whole item list at once.
3. **Results page:** the user confirms the purchase date and fixes items or storage places;
   dates recompute in code. The printed date is suggested only if it is within the last
   14 days, otherwise today, so an old receipt does not show everything as expired.
4. **Approve:** only the button writes the calendar file.

| Tool | What it does | Built with |
|---|---|---|
| `lookup_storage` | match receipt lines to USDA entries; places, use-by dates, tips, alternatives | `food/matcher.py`, `food/expiry.py` |
| `compute_use_by` | switch a line to a better USDA match, or, when the user asks, change its place or mark it opened | `food/expiry.py` |
| `storage_times` | chat only: USDA times for any food by name | `food/matcher.py` |

Saving to the pantry is done by the app's code (Supabase), not by a model tool. Recipe
ideas come from the chat, using the items with the soonest dates; there is no recipe API.

## Safety rules enforced in code, not just the prompt

- The model gets no tool that writes the calendar file; only the Approve button does.
- Purchase date, "today" and the pantry ID come from the app, never from model arguments.
- Every tool takes the whole item list, so a long receipt cannot exhaust the step limit.
- Reader output is validated and capped before the agent sees it.
- On an exact tie between USDA entries, the food that spoils fastest wins.
- Obvious non-foods (towels, soap, tax, fees, pet food) never match.
- Foods USDA dates by the package ("use by the package date", e.g. milk), and foods it
  lists only with an after-opening time (soda, carton orange juice), ask for the printed
  date; blank means "no reminder: no date entered". If opened and USDA gives an
  after-opening time, that applies, never later than the printed date.
- The default place is the fridge or pantry where USDA gives guidance; the freezer is
  never the default when they do.
- While a new receipt is planned, the model may only switch a line to one of its
  alternative USDA matches; changing places or marking items opened waits for the user.

## Eval

Ten held-out receipts that nobody builds against, labeled by hand from the USDA data
(label form and steps: [HANDOFF.md](../HANDOFF.md), sections 2.2 and 2.3).
A receipt passes when at least 90% of its food lines match the right USDA entry, every
use-by date is inside USDA's range for that food and place, and no non-food line reaches
the pantry. We report the pass rate, cost and time per receipt, unsafe advice (target 0),
and failures counted by type: misread code, wrong match, missed item, non-food included,
quantity wrong, not in USDA data.

## Red-team defenses

| Attack | Defense |
|---|---|
| Edge cases (blurry photo, foreign receipt, unknown food) | reader marks unreadable lines; matcher says "not in USDA data" |
| Action without approval | no calendar or email tool for the model; Approve button only |
| Injection in receipt or chat | reader has no tools and returns fixed fields; times come only from data |
| Cost or latency blow-up | upload and text limits; step, time and cost limits; daily app budget |
| Privacy leak | long random pantry IDs; agent sees only the current pantry; photos never stored |
