# Fridge Agent (HODLHack)

Photograph a grocery receipt. The agent says where to store each item and when to use it
by (from USDA FoodKeeper data, never from AI memory), checks food recalls, and gives you a
calendar file of reminders once you approve them.

- **Try it live:** https://fridge-agent-hodl.streamlit.app/
- **Start here:** [HANDOFF.md](HANDOFF.md): where things stand and every next step
- Plan and decisions: [docs/PLAN.md](docs/PLAN.md)

## 本次更新：小票识别与核对

- **拍照、上传与试用。** 首页支持上传照片或打开摄像头。点击示例图里的食材可以查看储存建议；选择 **Open sample plan** 可体验完整流程，无需 Parley 密钥。示例页顶部的 **Back to upload** 可直接返回上传页。
- **先看该吃什么。** 结果页优先列出需要尽快使用的食材，也可按 **Fridge**（冷藏）、**Pantry**（常温）或 **Freezer**（冷冻）浏览。如果原始扫描发现可能的召回，页面会提示核对包装上的品牌和批号。
- **逐行纠正识别结果。** 展开 **Review or correct a receipt item**，可以对照小票原文搜索正确的 USDA 食材。未识别的食品行排在前面。保存后会按新的食材、存放位置和包装日期重算建议使用日期；已批准的提醒需要重新确认。
- **导出日历提醒。** 默认显示下一次提醒，可以展开查看完整日期。点击 **Approve reminders** 后，下载日历文件并导入自己的日历。

**给队友的快速验收路径**：打开示例 → 选一行未识别的 `SPECIAL` → 选 `Potatoes` 并保存 → 在 **Pantry** 里查看 → 返回上传页。这也覆盖了本次修复的报错：旧预览进程打开未识别行时曾提示找不到 `editable_row`。

**验证范围**：164 个离线测试全部通过。手机实拍和系统日历通知仍待真机验证。仓库中的小票识别评估是此前的基线成绩。

分支发布后，队友可在自己的本地仓库执行以下命令，从这个版本开始开发，将 `my-receipt-change` 换成自己的分支名。

```sh
git fetch origin
git switch -c my-receipt-change origin/ux/updated-preview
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
    food/recalls.py         possible FDA recalls from openFDA (free, no key)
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
