# Fridge Agent (HODLHack)

Photograph a grocery receipt. The agent says where to store each item and when to use it
by (from USDA FoodKeeper data, never from AI memory) and gives you a
calendar file of reminders once you approve them.

- **Try it live:** https://fridge-agent-hodl.streamlit.app/
- **Start here:** [HANDOFF.md](HANDOFF.md): where things stand and every next step
- Plan and decisions: [docs/PLAN.md](docs/PLAN.md)

## Receipt review updates

- Scan or upload a receipt, or try the interactive sample without an API key.
- See which foods to use first, or browse by fridge, pantry, or freezer.
- Confirm ambiguous food forms before they enter a dated plan. Each date shows its source.
- Get a dinner idea from the receipt or return to a saved pantry, use an item, and see the next suggestion.
- In **My pantry**, add a receipt or enter groceries by hand. Each batch shows how many purchase
  units remain. Open **Log use or waste** and enter the amount. Using half a carton deducts
  0.5, and using the last of a batch removes it from the active list.
- Review your reminders, then download and import the calendar file.

Run the offline checks with `python -m pytest`. Phone camera capture and calendar alerts need device testing.

To start a branch from this version:

```sh
git fetch origin
git switch -c my-receipt-change origin/main
```

## Set up

You need Python 3.12 ([python.org](https://www.python.org/downloads/); on Windows tick
"Add python.exe to PATH") and Git ([git-scm.com](https://git-scm.com/downloads)). Clone the
repo, make a virtual environment, install, and create your secrets file. Problems?
See [HANDOFF.md](HANDOFF.md), section 3.3.

Windows (PowerShell). Clone into a short folder such as `C:\code`: Streamlit's package has
deeply nested files that can pass Windows' 260-character path limit inside long folders.

    git clone https://github.com/hcui29-haoyang/fridge-agent.git
    cd fridge-agent
    py -3.12 -m venv .venv
    .venv\Scripts\python.exe -m pip install -r requirements-dev.txt
    copy .streamlit\secrets.toml.example .streamlit\secrets.toml

Mac (Terminal):

    git clone https://github.com/hcui29-haoyang/fridge-agent.git
    cd fridge-agent
    python3.12 -m venv .venv
    .venv/bin/python -m pip install -r requirements-dev.txt
    cp .streamlit/secrets.toml.example .streamlit/secrets.toml

Open `.streamlit/secrets.toml` and fill in your own Parley key (parley.mit.edu, then
Parley API) and `PARLEY_MODEL = "claude-sonnet-5-5"`. The file is git-ignored: never
commit it, and never paste a key into a chat or a document.

## Check that it works

Use the `.venv` Python (`.venv\Scripts\python.exe` on Windows, `.venv/bin/python` on Mac):

    python -m pytest                    # offline and free: no key needed
    python scripts/check_parley.py      # uses your key: lists models for free, then a
                                        # few tiny paid calls (text, tool call, image)

## Run the website on your computer

    python -m streamlit run app.py          # then open http://localhost:8501

## Deploy on Streamlit Community Cloud

1. Push this folder to GitHub (it is the repository root).
2. At share.streamlit.io, sign in with GitHub, choose **Create app**, pick the repository,
   branch `main` and file `app.py`. Under **Advanced settings** choose Python 3.12 and
   paste the secrets: `PARLEY_API_KEY`, `PARLEY_MODEL = "claude-sonnet-5-5"`,
   `PARLEY_BASE_URL = "https://parley.api.mit.edu/v1"`. Optional: `APP_TIMEZONE`
   (default `America/New_York`), `DAILY_TOKEN_BUDGET` (default 1500000), and
   `PARLEY_PRICE_INPUT` / `PARLEY_PRICE_OUTPUT` (dollars per million tokens) to cap
   spending in dollars instead.
3. Open the app's URL on a phone in a private window to confirm anyone can use it.
4. Optional saved pantries: create a free Supabase project, run `docs/supabase.sql` in its
   SQL Editor, and add `SUPABASE_URL` and the service_role key as `SUPABASE_KEY` to the
   secrets. Without them the app still makes plans and calendar files.
   **Existing pantries:** run the updated `docs/supabase.sql` once before deploying this
   version. It adds a remaining quantity, fields for scan identity and package dates,
   and a unique index for retry-safe saves. Existing active items start at one unit each. Closed items start at zero.
   Receipt edits made after a save affect the receipt plan. Saving again adds only new lines.

## Rules for everyone (and every coding agent)

- Storage times come only from `data/foodkeeper.json` (USDA FoodKeeper, public domain),
  using the short end of each range. Never from a model's memory.
- Keys live only in `.streamlit/secrets.toml` locally and in Streamlit Cloud's secrets.
- Receipt photos stay out of this public repo; `.gitignore` blocks `eval/dev/`, `eval/edge/`
  and every image under `eval/`. Share receipts with the team another way.
- Nothing outward happens without the user's Approve click; the model gets no tool that
  writes the calendar file.
- Before every push: `git grep -n "sk-"` on what you are committing must find no key.

## Layout

    app.py                  the website: plan a receipt, my pantry, ask about your food
    web/plan.py             the results table and reminders, recomputed in code
    web/budget.py           the app-wide daily spending limit
    storage/pantry.py       saved pantries in Supabase (optional)
    agent/chat.py           the "ask about your food" chat
    agent/run.py            run_agent(photo, today=...): photo -> storage plan
    agent/reader.py         receipt photo -> checked lines (one model call, no tools)
    agent/loop.py           the agent loop with step, time and cost limits
    agent/tools.py          the tools the model can call, and the code that runs them
    agent/prompts.py        the agent's and the reader's instructions
    agent/llm.py            the one place that talks to Parley (Chat Completions)
    food/foodkeeper.py      loads the USDA data (661 foods)
    food/matcher.py         receipt name -> USDA entry, or "not in USDA data"
    food/expiry.py          use-by date math ("today" is always an argument)
    food/calendar_file.py   proposes reminders; writes the .ics only after Approve
    scripts/check_parley.py live check of your Parley key and model (paid, tiny)
    scripts/try_receipt.py  run the agent on one receipt photo (paid)
    scripts/export_products.py  rebuilds data/foodkeeper_products.csv (free)
    tests/                  offline tests (pytest)
    data/foodkeeper.json    USDA FoodKeeper data, version 128
    data/foodkeeper_products.csv  every USDA food with its ID and times, for labeling
    eval/labels_template.csv      the label form for the held-out receipts
    eval/run_eval.py        scores the agent on the held-out receipts (free check; paid with --yes)
    docs/supabase.sql       tables for saved pantries (optional)
    docs/templates/         eval report and red-team report templates
    HANDOFF.md              status and every next step for the team (start here)
    CLAUDE.md               rules for coding agents working in this repo
