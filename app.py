"""Fridge Agent website (tasks C1-C6). Run it locally with:

    .venv\\Scripts\\python.exe -m streamlit run app.py

Three tabs: plan a receipt (upload, check the table, approve reminders), my pantry
(saved pantries, when Supabase is set up) and ask about your food (chat). The Approve
button is the only way a calendar file gets made.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from agent import chat as chat_agent
from agent import llm
from agent.run import run_agent
from food import calendar_file, expiry, recalls
from storage import pantry as pantry_store
from web import budget, fridge_view, plan, sample

MAX_UPLOAD_MB = 10
MAX_PREVIEW_DAYS = 60
BUDGET_GONE = "The demo budget is used up for today. Please try again tomorrow."
log = logging.getLogger("fridge-agent")


def today() -> date:
    """Today where the user is; the server itself runs on UTC."""
    try:
        zone = ZoneInfo(llm.get_setting("APP_TIMEZONE") or "America/New_York")
    except Exception:
        zone = ZoneInfo("America/New_York")
    return datetime.now(zone).date()


def md(text) -> str:
    """Text from a receipt, USDA or openFDA, escaped so it shows as plain text."""
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|>~<])", r"\\\1", str(text or ""))


def safe_text(text) -> str:
    """Model output without links or images, so injected text cannot add any."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", str(text or ""))
    # Markdown also turns "www." addresses, mailto: and e-mail addresses into links, and
    # protocols in any letter case, so strip those too.
    text = re.sub(r"(?i)\b(?:https?|ftp)://\S+|\bwww\.\S+|\bmailto:\S+", "[link removed]", text)
    return re.sub(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", "[link removed]", text)


def day(value: date) -> str:
    return f"{value:%a %b} {value.day}"


# --------------------------------------------------------------------------- plan a receipt

def read_receipt(photo) -> None:
    if photo.size > MAX_UPLOAD_MB * 1024 * 1024:
        st.error("That photo is over 10 MB. Please upload a smaller one.")
        return
    now = today()
    if not budget.allows(now):
        st.error(BUDGET_GONE)
        return
    with st.spinner("Reading your receipt and checking USDA data. This takes about a minute..."):
        try:
            result = run_agent(photo.getvalue(), today=now)
        except ValueError as error:                  # not a usable photo
            st.error(str(error))
            return
        except Exception:                            # AI service or network trouble
            log.exception("run_agent failed")
            st.error("The AI service did not answer. Please try again in a minute.")
            return
    budget.record(now, result.usage)
    show_result(result, result.bought, now, sample_from=None)


def show_result(result, bought: date, now: date, sample_from: date | None) -> None:
    """Put a run on the page: a fresh plan, no approved reminders yet. For the recorded
    sample, storage places are recomputed with today's rules too (the code picked them,
    never the AI), so a fix to the rules shows up without recording again."""
    st.session_state.result = result
    st.session_state.bought = bought
    st.session_state.sample_from = sample_from
    rows = plan.rows_from_result(result)
    if sample_from:
        rows = [dict(row, place=None) for row in rows]
    st.session_state.rows = plan.recompute_all(rows, bought, now)
    for key in ("ics", "editor", "test_ics", "check_day", "raw_log"):
        st.session_state.pop(key, None)


def try_sample() -> None:
    """The recorded sample run, with dates recomputed from today. No AI call, no cost."""
    loaded = sample.load()
    if loaded is None:
        st.error("The sample receipt is not available right now.")
        return
    result, recorded_on = loaded
    now = today()
    show_result(result, now, now, sample_from=recorded_on)


def start_over() -> None:
    """Clear the photo, the plan, the reminders and the chat (the pantry link stays)."""
    for key in ("result", "bought", "rows", "ics", "editor", "test_ics", "check_day", "chat",
                "raw_log", "sample_from"):
        st.session_state.pop(key, None)
    st.session_state.uploads = st.session_state.get("uploads", 0) + 1   # a fresh uploader
    st.rerun()


def show_table(now: date) -> None:
    st.markdown("Fix anything that looks wrong: rename an item, change where it is stored, "
                "tick **Opened**, or type the date printed on milk or soda. Dates update at once.")
    frame = pd.DataFrame(plan.table(st.session_state.rows, now), columns=list(plan.COLUMNS))
    edited = st.data_editor(
        frame, key="editor", hide_index=True, num_rows="fixed",
        disabled=("usda_match", "use_by", "status", "note", "recall"),
        column_config={
            "remind": st.column_config.CheckboxColumn("Remind", help="Include in the reminders."),
            "item": st.column_config.TextColumn("Item", max_chars=50,
                                                help="Fix a misread name; the USDA match updates."),
            "usda_match": st.column_config.TextColumn("USDA entry"),
            "place": st.column_config.SelectboxColumn(
                "Store in", options=list(expiry.PLACES),
                format_func=lambda place: plan.PLACE_LABELS.get(place, place)),
            "opened": st.column_config.CheckboxColumn("Opened"),
            "package_date": st.column_config.DateColumn(
                "Printed date", help="For foods dated by the package (milk, soda)."),
            "use_by": st.column_config.TextColumn("Use by"),
            "status": st.column_config.TextColumn(
                "How soon", help="Red: today or tomorrow. Orange: within 3 days. "
                "Green: later. Black: past its date."),
            "note": st.column_config.TextColumn("Notes", width="large"),
            "recall": st.column_config.CheckboxColumn("Possible recall"),
        })
    rows = plan.apply_edits(st.session_state.rows, edited.to_dict("records"),
                            st.session_state.bought, now)
    if rows != st.session_state.rows:
        st.session_state.rows = rows
        st.session_state.pop("ics", None)            # an approved file must match the plan
        st.rerun()


def left_text(days: int) -> str:
    if days == 0:
        return "today"
    if days == 1:
        return "by tomorrow"
    if days > 1:
        return f"within {days} days"
    return "1 day ago" if days == -1 else f"{-days} days ago"


def show_check(items: list, on: date) -> None:
    """The morning check: use within 3 days, and past date (throw out)."""
    check = plan.morning_check(items, on)
    soon, past = st.columns(2)
    with soon:
        st.markdown(f"**Use within {calendar_file.SOON_DAYS} days** ({len(check['soon'])})")
        st.markdown("\n".join(f"- {md(entry['name'])}: use {left_text(entry['days_left'])} "
                              f"({day(entry['use_by'])})" for entry in check["soon"])
                    or "Nothing is due soon.")
    with past:
        st.markdown(f"**Past date: throw out** ({len(check['past'])})")
        st.markdown("\n".join(f"- {md(entry['name'])}: use-by date was "
                              f"{left_text(entry['days_left'])} ({day(entry['use_by'])})"
                              for entry in check["past"])
                    or "Nothing has passed its date.")


def show_morning_check(now: date) -> None:
    st.subheader("Your morning check")
    st.caption("What Fridge Agent will tell you each morning. Pick a later day to preview it; "
               "the calendar reminders below say the same thing on each day.")
    on = st.date_input("Morning of", value=now, min_value=now,
                       max_value=now + timedelta(days=MAX_PREVIEW_DAYS), key="check_day")
    show_check(st.session_state.rows, on)


def show_summary(now: date) -> None:
    counts = plan.summary(st.session_state.rows, now)
    foods, soon, past, no_date = st.columns(4)
    foods.metric("Foods planned", counts["foods"], border=True)
    soon.metric("Use soon", counts["soon"], border=True,
                help=f"Use-by date within {calendar_file.SOON_DAYS} days.")
    past.metric("Past date", counts["past"], border=True)
    no_date.metric("No date yet", counts["no_date"], border=True,
                   help="Foods dated by the package (type the printed date in the table), "
                        "foods that keep indefinitely, and foods not in USDA data.")


def show_fridge(now: date) -> None:
    """Every planned food as a tile on its shelf (a picture of the table below it)."""
    st.markdown("#### Your fridge, at a glance")
    soon_only = st.toggle("Show only what to eat soon", key="fridge_soon_only",
                          help="Foods that are red, orange or past their date.")
    st.html(fridge_view.fridge_html(st.session_state.rows, now, soon_only))
    st.caption("Hover over a tile for its USDA entry. Fix a name or a storage place in the "
               "table below and the tiles move.")


def show_agent_steps(result) -> None:
    steps = plan.agent_steps(result)
    tokens = sum(result.usage.get(key, 0) for key in ("input_tokens", "output_tokens"))
    with st.expander(f"What the agent did: {len(steps)} steps, {result.seconds:.0f} seconds, "
                     f"{tokens:,} tokens"):
        st.caption("The AI reads the receipt and decides which tools to call. The tools look "
                   "up USDA FoodKeeper data, compute dates in code and check openFDA. No "
                   "storage time comes from the AI's memory.")
        if st.session_state.get("sample_from"):
            st.caption("These steps are from the recorded run. The table below recomputes "
                       "dates from today and places with the current rules.")
        for number, step in enumerate(steps, 1):
            took = f" · {step['seconds']:.1f} s" if step.get("seconds") else ""
            st.markdown(f"**{number}. {md(step['title'])}** · *{md(step['by'])}*{took}")
            st.markdown("\n".join(f"- {md(line)}" for line in step["lines"]) or "- (no output)")
        if st.toggle("Show the raw tool calls", key="raw_log"):
            st.json(result.log, expanded=False)


def show_recalls(result) -> None:
    found = [(line, recall) for line in result.rows for recall in line.get("recalls", [])]
    if not found:
        st.caption("No ongoing FDA recall matched these foods. " + recalls.COVERAGE)
        return
    with st.expander(f"Possible recalls ({len(found)}): compare the brand and lot on your "
                     "package", expanded=True):
        for line, recall in found:
            st.markdown(f"**{md(line.get('name'))}**: {md(recall['product'])}. "
                        f"{md(recall['reason'])} ({md(recall['firm'])}, reported "
                        f"{recall['reported']}, {recall['class']}, {recall['recall_number']})")
        st.caption(recalls.COVERAGE)


def show_reminders(now: date) -> None:
    st.subheader("3. Approve your reminders")
    proposals = plan.reminders(st.session_state.rows, now)
    if not proposals:
        st.caption("No reminders yet: no item has a use-by date.")
    else:
        st.markdown("\n".join(f"- {day(item['date'])}, 9:00 am: {md(item['title'])}"
                              for item in proposals))
        st.caption(f"Each reminder also alerts you {calendar_file.SOON_DAYS} days before and "
                   "the day before, and the next morning a \"Past date, throw out\" reminder "
                   "lists the same foods. Nothing is sent anywhere: you get a calendar file to "
                   "open on your phone.")
        approve, cancel = st.columns(2)
        if approve.button("Approve reminders", type="primary", key="approve"):
            st.session_state.ics = calendar_file.build_calendar(proposals)
        if cancel.button("Cancel", key="cancel"):
            st.session_state.pop("ics", None)
        if st.session_state.get("ics"):
            st.download_button("Download calendar file", data=st.session_state.ics,
                               file_name="fridge-agent-reminders.ics", mime="text/calendar",
                               key="download")
    with st.expander("Test a reminder on your phone"):
        if st.button("Make a test reminder for 3 minutes from now", key="make_test"):
            st.session_state.test_ics = calendar_file.build_test_calendar()
        if st.session_state.get("test_ics"):
            st.download_button("Download test reminder", data=st.session_state.test_ics,
                               file_name="fridge-agent-test.ics", mime="text/calendar",
                               key="download_test")


def show_save() -> None:
    st.subheader("4. Keep it (optional)")
    if not pantry_store.configured():
        st.caption("Saved pantries are not set up on this server yet. The plan and the "
                   "calendar file work without them.")
        return
    if st.button("Save to my pantry", key="save"):
        try:
            store = pantry_store.Pantry()
            pantry_id = st.session_state.get("pantry_id") or store.create()
            count = store.add(pantry_id, [row for row in st.session_state.rows
                                          if row.get("usda_id") is not None],
                              st.session_state.bought)
        except pantry_store.PantryError as error:
            st.error(str(error))
            return
        st.session_state.pantry_id = pantry_id
        st.query_params["pantry"] = pantry_id
        st.success(f"Saved {count} items. This page's link is now your private pantry: "
                   "bookmark it and keep it to yourself.")


def show_plan(result) -> None:
    now = today()
    st.subheader("2. Check your plan")
    recorded = st.session_state.get("sample_from")
    if recorded:
        st.info(f"This is the sample receipt, a grocery receipt from the web that the agent "
                f"read on {day(recorded)}. It is replayed with no AI call, and every date is "
                "recomputed as if you bought the food today.", icon=":material/receipt_long:")
    details = [result.store, f"printed {result.printed_date:%b %d, %Y}" if result.printed_date
               else None]
    if any(details):
        st.caption(" | ".join(md(part) for part in details if part))
    bought = st.date_input("Purchase date", value=st.session_state.bought, max_value=now,
                           help="Suggested from the receipt. Change it and every date updates.")
    if bought != st.session_state.bought:
        st.session_state.bought = bought
        st.session_state.rows = plan.recompute_all(st.session_state.rows, bought, now)
        st.session_state.pop("ics", None)
    for problem in result.problems:
        st.warning(problem)
    (st.warning if result.stopped else st.info)(safe_text(result.summary))
    show_agent_steps(result)
    if st.session_state.rows:
        show_summary(now)
        show_fridge(now)
        show_table(now)
        show_morning_check(now)
    skipped = plan.skipped_lines(result)
    if skipped:
        with st.expander(f"Not in the plan ({len(skipped)}): non-food and unreadable lines"):
            for line in skipped:
                st.markdown(f"- {md(line['raw'])}: {md(line['note'])}")
    show_recalls(result)
    show_reminders(now)
    show_save()


# --------------------------------------------------------------------------- my pantry

def show_pantry_item(store, pantry_id: str, item: dict, now: date) -> None:
    when = plan.as_date(item.get("use_by"))
    if when is None:
        status = "no date"
    else:
        left = (when - now).days
        status = f"use by {day(when)} " + ("(today)" if left == 0 else f"({left} days)"
                                           if left > 0 else "(past its date)")
    text, used, thrown, opened, frozen = st.columns([5, 1, 1, 1, 1])
    text.markdown(f"**{md(item.get('name'))}**, {item.get('place') or 'no place'}: {status}")
    key = item["id"]
    try:
        if used.button("Used", key=f"used-{key}"):
            store.update(pantry_id, key, {"status": "used"})
            st.rerun()
        if thrown.button("Threw out", key=f"thrown-{key}"):
            store.update(pantry_id, key, {"status": "thrown"})
            st.rerun()
        if opened.button("Opened", key=f"opened-{key}", disabled=bool(item.get("opened"))):
            store.update(pantry_id, key, plan.pantry_change(item, now, opened=True))
            st.rerun()
        if frozen.button("Freeze", key=f"freeze-{key}", disabled=item.get("place") == "freezer"):
            store.update(pantry_id, key, plan.pantry_change(item, now, place="freezer"))
            st.rerun()
    except pantry_store.PantryError as error:
        st.error(str(error))


def show_pantry() -> None:
    if not pantry_store.configured():
        st.info("Saved pantries are not set up on this server yet.")
        return
    pantry_id = st.query_params.get("pantry") or st.session_state.get("pantry_id")
    if not pantry_id:
        st.info("Plan a receipt and choose **Save to my pantry**. You will get a private link "
                "to come back to.")
        return
    try:
        store = pantry_store.Pantry()
        items = store.items(pantry_id)
    except pantry_store.PantryError as error:
        st.error(str(error))
        return
    if not items:
        st.info("This pantry is empty, or the link is not right.")
        return
    now = today()
    st.subheader("This morning")
    show_check(items, now)
    st.subheader("Everything in your pantry")
    st.markdown("Soonest first. Mark what you used or threw out; opening or freezing an item "
                "updates its date.")
    for item in items:
        show_pantry_item(store, pantry_id, item, now)


# --------------------------------------------------------------------------- ask

def show_chat() -> None:
    st.caption('Ask things like "what should I cook tonight?" or "how long does cooked rice '
               'keep?" Answers use USDA data and your current plan.')
    history = st.session_state.setdefault("chat", [])
    for turn in history:
        with st.chat_message(turn["role"]):
            st.markdown(safe_text(turn["content"]) if turn["role"] == "assistant"
                        else md(turn["content"]))
    question = st.chat_input("Ask about your food", max_chars=chat_agent.MAX_QUESTION)
    if not question:
        return
    now = today()
    if not budget.allows(now):
        st.error(BUDGET_GONE)
        return
    with st.spinner("Checking USDA data..."):
        try:
            result = chat_agent.answer(question, st.session_state.get("rows", []), history,
                                       today=now)
            reply = result.text
            budget.record(now, result.usage)
        except ValueError as error:
            reply = str(error)
        except Exception:
            log.exception("chat failed")
            reply = "The AI service did not answer. Please try again in a minute."
    history += [{"role": "user", "content": question}, {"role": "assistant", "content": reply}]
    st.rerun()


# --------------------------------------------------------------------------- page

st.set_page_config(page_title="Fridge Agent", page_icon=":material/kitchen:", layout="wide")
with st.sidebar:
    st.markdown("### Why you can trust it")
    st.markdown("- :material/verified: Storage times come only from USDA FoodKeeper data, "
                "never from AI memory.\n"
                "- :material/front_hand: Nothing happens without your approval.\n"
                "- :material/lock: Photos are not saved.")
    st.progress(budget.share_used(today()), text="Today's demo budget used")
    st.caption("Data: USDA FoodKeeper (version 128) and openFDA recalls. Built for MIT HODLHack.")

st.title("Fridge Agent")
st.markdown("#### One receipt photo: where to keep each food, when to eat it, and a reminder "
            "before it goes bad.")
STEPS = [(":material/photo_camera:", "Snap your receipt",
          "The AI reads it, abbreviations and all."),
         (":material/kitchen:", "Check the plan",
          "Fridge, pantry or freezer, with use-by dates from USDA data."),
         (":material/notifications_active:", "Approve reminders",
          "3 days before, the day before, and \"throw it out\" after.")]
for column, (icon, title, text) in zip(st.columns(3), STEPS):
    with column.container(border=True):
        st.markdown(f"{icon} **{title}**")
        st.caption(text)
plan_tab, pantry_tab, ask_tab = st.tabs(["Plan a receipt", "My pantry", "Ask about your food"])
with plan_tab:
    st.subheader("1. Upload a receipt")
    st.caption("Your photo is sent to MIT's Parley AI service to be read and is not saved by "
               "this app. Long numbers such as card numbers are masked in the results.")
    photo = st.file_uploader("Receipt photo", type=["jpg", "jpeg", "png", "webp"],
                             help="JPG, PNG or WebP, up to 10 MB.",
                             key=f"photo-{st.session_state.get('uploads', 0)}")
    with st.container(horizontal=True):
        clicked_read = st.button("Read my receipt", type="primary", disabled=photo is None,
                                 key="read")
        clicked_sample = sample.available() and st.button(
            "Try a sample receipt", key="sample", icon=":material/receipt_long:",
            help="No receipt handy? See a full plan from a real receipt the agent already read.")
        clicked_restart = st.button(
            "Start over", key="start_over", icon=":material/restart_alt:",
            disabled=photo is None and st.session_state.get("result") is None
            and not st.session_state.get("chat"))
    if clicked_read:
        read_receipt(photo)
    if clicked_sample:
        try_sample()
    if clicked_restart:
        start_over()
    if st.session_state.get("result") is not None:
        show_plan(st.session_state.result)
with pantry_tab:
    show_pantry()
with ask_tab:
    show_chat()
