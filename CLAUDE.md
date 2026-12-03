# Notes for Claude Code and other coding agents

Read [HANDOFF.md](HANDOFF.md) first, especially section 3 (how to change the app) and
section 7 (notes for a coding agent). Setup is in [README.md](README.md); design
decisions are in [docs/PLAN.md](docs/PLAN.md).

The rules that matter most:

- The model reads and decides; code computes. Storage times and dates come only from
  `data/foodkeeper.json`, through `food/expiry.py` and `food/matcher.py`, never from a
  model.
- No tool may write reminders or contact anyone. Only the app's Approve button builds
  the calendar file.
- Never commit keys (`.streamlit/secrets.toml` is git-ignored) or receipt photos.
- Run `python -m pytest` (offline and free) before every commit. Every push to `main`
  redeploys the live app at https://fridge-agent-hodl.streamlit.app/.
- `scripts/check_parley.py`, `scripts/try_receipt.py` and `eval/run_eval.py --yes` make
  paid calls: ask the team first.
