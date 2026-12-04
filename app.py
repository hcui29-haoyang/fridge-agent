"""Fridge Agent website (tasks C1-C6). Run it locally with:

    .venv\\Scripts\\python.exe -m streamlit run app.py

Three tabs: plan a receipt (upload, review the foods, approve reminders), my pantry
(saved pantries, when Supabase is set up) and ask about your food (chat). The Approve
button is the only way a calendar file gets made.
"""

from __future__ import annotations

import logging
import re
from uuid import uuid4
from html import escape
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import streamlit as st

from agent import chat as chat_agent
from agent import llm, reader, tools
from agent.run import run_agent
from food import calendar_file, expiry, foodkeeper
from storage import pantry as pantry_store
from web import budget, fridge_view, kitchen, plan, sample
from web.receipt_rows import editable_row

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
    """Text from a receipt or USDA, escaped so it shows as plain text."""
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|>~<])", r"\\\1", str(text or ""))


def safe_text(text) -> str:
    """Model output without links or images, so injected text cannot add any."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", str(text or ""))
    # Markdown also turns "www." addresses, mailto: and e-mail addresses into links, and
    # protocols in any letter case, so strip those too.
    text = re.sub(r"(?i)\b(?:https?|ftp)://\S+|\bwww\.\S+|\bmailto:\S+", "[link removed]", text)
    return re.sub(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", "[link removed]", text)


def day(value: date) -> str:
    return plan.day_text(value, today())


# --------------------------------------------------------------------------- plan a receipt

def allow_model_call(kind: str, now: date) -> bool:
    if not budget.allows(now):
        st.error(BUDGET_GONE)
        return False
    limit = {"receipts": 5, "questions": 20}[kind]
    key = f"model_calls_{kind}_{now.isoformat()}"
    used = st.session_state.get(key, 0)
    if used >= limit:
        st.info(f"This session has reached today's limit of {limit} {kind}.")
        return False
    st.session_state[key] = used + 1
    return True


def read_receipt(photo) -> None:
    if photo.size > MAX_UPLOAD_MB * 1024 * 1024:
        st.error("That photo is over 10 MB. Please upload a smaller one.")
        return
    now = today()
    if not allow_model_call("receipts", now):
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
    st.session_state.scan_id = str(uuid4())
    st.session_state.bought = bought
    st.session_state.sample_from = sample_from
    rows = plan.rows_from_result(result)
    if sample_from:
        rows = [dict(row, place=None) for row in rows]
    st.session_state.rows = plan.recompute_all(rows, bought, now)
    for key in ("ics", "edit_version", "test_ics", "check_day", "raw_log"):
        st.session_state.pop(key, None)


EARLIER_MAX = 5


def remember_receipt() -> None:
    """Keep the plan on screen in this browser session's "Earlier receipts" list, so
    scanning another receipt does not throw it away. The sample is not kept: its button
    brings it back. Closing or refreshing the page still clears the list; Save to my
    pantry is the lasting copy."""
    result = st.session_state.get("result")
    if result is None or st.session_state.get("sample_from"):
        return
    earlier = [entry for entry in st.session_state.get("earlier", [])
               if entry["result"] is not result]
    earlier.insert(0, {"result": result, "bought": st.session_state.get("bought"),
                       "rows": st.session_state.get("rows", []), "scan_id": st.session_state.get("scan_id"),
                       "ics": st.session_state.get("ics")})
    st.session_state.earlier = earlier[:EARLIER_MAX]


def reopen_receipt(index: int) -> None:
    entry = st.session_state.earlier.pop(index)
    for key in ("edit_version", "test_ics", "check_day", "raw_log", "sample_from", "ics"):
        st.session_state.pop(key, None)
    st.session_state.scan_id = entry.get("scan_id") or str(uuid4())
    st.session_state.result = entry["result"]
    st.session_state.bought = entry["bought"]
    st.session_state.rows = entry["rows"]
    if entry.get("ics"):
        st.session_state.ics = entry["ics"]
    st.rerun()


def show_earlier() -> None:
    earlier = st.session_state.get("earlier") or []
    if not earlier:
        return
    st.subheader("Earlier receipts")
    for index, entry in enumerate(earlier):
        store = md(entry["result"].store) if entry["result"].store else "Receipt"
        foods = sum(row.get("usda_id") is not None for row in entry["rows"])
        label = f"{store} · bought {day(entry['bought'])} · {foods} foods"
        if st.button(label, key=f"earlier-{index}", icon=":material/history:"):
            reopen_receipt(index)


def start_over() -> None:
    """Clear the photo, the plan, the reminders and the chat (the pantry link stays).
    The plan itself moves to "Earlier receipts" first."""
    remember_receipt()
    for key in ("result", "bought", "rows", "ics", "edit_version", "test_ics", "check_day", "chat",
                "raw_log", "sample_from", "scan_id"):
        st.session_state.pop(key, None)
    st.session_state.uploads = st.session_state.get("uploads", 0) + 1   # a fresh uploader
    st.rerun()


USE_BY_HELP = ("The date after “Use by”, “Best by”, “Sell by” or “Exp” on the package. "
               "Not the date it was made or packed.")


def saved_message(row: dict) -> str:
    """One line confirming a save, with the date it gives, so the user sees it worked."""
    when = plan.as_date(row.get("use_by"))
    if when is None:
        return f"Saved {md(row['item'])}. It has no use-by date yet, so no reminder."
    reminder = "" if row.get("remind") else " It is not in your reminders."
    return f"Saved {md(row['item'])}: use by {day(when)}, {row.get('place') or 'no storage place'}.{reminder}"


def show_item_editor(result, now: date) -> None:
    lines = {line["line"]: line for line in result.rows if line.get("is_food")}
    if not lines:
        return
    rows = st.session_state.rows
    planned = {row["line"] for row in rows}
    ordered = sorted(lines, key=lambda n: n in planned)
    number = st.selectbox("Receipt line", ordered, key="review_line",
                          format_func=lambda n: f"{n + 1}. {lines[n]['raw']}")
    index = next((i for i, row in enumerate(rows) if row["line"] == number), None)
    row = rows[index] if index is not None else editable_row(lines[number])
    products = {p["id"]: p["label"] for p in foodkeeper.load_products()}
    choices = [None, *sorted(products, key=products.get)]
    suffix = f"{number}-{st.session_state.get('edit_version', 0)}"
    with st.form(f"edit-food-{suffix}"):
        chosen = st.selectbox("USDA food match", choices, index=choices.index(row["usda_id"]),
                              format_func=lambda i: f"{products[i]} (#{i})" if i else "No match",
                              help="Type a food name to search, then choose the form you bought.")
        name = st.text_input("Name in your plan", value=row["item"], max_chars=60)
        qty = st.number_input("Quantity purchased", min_value=0.01, max_value=99999.0,
                              value=float(row.get("qty", 1)), step=0.25,
                              help="Count individual items or packages. Half a package is 0.5.")
        places = [None, *expiry.PLACES]
        current_place = (row["place"] or "unassigned").title()
        place = st.selectbox("Store in", places, index=0, help="Choose a place to override the food’s default.",
                             format_func=lambda v: v.title() if v else f"Automatic (currently {current_place})")
        opened = st.checkbox("Opened", value=bool(row["opened"]))
        printed = st.date_input("Use-by date on the package", value=plan.as_date(row["package_date"]),
                                help=USE_BY_HELP)
        remind = st.checkbox("Include in reminders", value=bool(row["remind"] or not row["use_by"]))
        submitted = st.form_submit_button("Save item")
    saved = st.session_state.pop("item_saved", None)     # set by the save below, before its rerun
    if not submitted:
        if saved:
            st.success(saved, icon=":material/check_circle:")
        return
    name = name.strip() or row["item"]
    if chosen != row["usda_id"] and name == row["item"] and chosen is not None:
        name = products[chosen]
    if place is None and chosen == row["usda_id"]:
        place = row["place"]
    updated = dict(row, item=name, matched_name=tools.clean_name(name), usda_id=chosen,
                   review=None if chosen is not None else row.get("review"),
                   place=place, opened=opened, package_date=printed, qty=qty)
    updated = plan.recompute(updated, st.session_state.bought, now)
    updated["remind"] = bool(remind and updated["use_by"])
    if index is None:
        if updated["usda_id"] is None:
            st.info("Choose a USDA food entry to add this line.")
            return
        rows.append(updated)
        rows.sort(key=lambda item: item["line"])
    elif updated == row:
        st.info("No changes to save.")
        return
    else:
        rows[index] = updated
    st.session_state.pop("ics", None)
    st.session_state.edit_version = st.session_state.get("edit_version", 0) + 1
    st.session_state.item_saved = saved_message(updated)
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
    """Show upcoming reminders and items to review."""
    check = plan.morning_check(items, on)
    soon, past = st.columns(2)
    with soon:
        st.markdown(f"**Use within {calendar_file.SOON_DAYS} days** ({len(check['soon'])})")
        st.markdown("\n".join(f"- {md(entry['name'])}: use {left_text(entry['days_left'])} "
                              f"({day(entry['use_by'])}) · {entry['source']}" for entry in check["soon"])
                    or "Nothing is due soon.")
    with past:
        st.markdown(f"**Past the planned date · review** ({len(check['past'])})")
        st.markdown("\n".join(f"- {md(entry['name'])}: planned date was "
                              f"{left_text(entry['days_left'])} ({day(entry['use_by'])}) · {entry['source']}"
                              for entry in check["past"])
                    or "Nothing has passed its date.")


def show_priorities(now: date) -> None:
    rows = st.session_state.rows
    dated = sorted((row for row in rows if plan.as_date(row["use_by"])),
                   key=lambda row: (row["use_by"], row["item"]))
    past = [row for row in dated if plan.as_date(row["use_by"]) < now]
    upcoming = dated[len(past):]
    soon = [row for row in upcoming
            if (plan.as_date(row["use_by"]) - now).days <= calendar_file.SOON_DAYS]

    def food_list(items, tone):
        entries = []
        for row in items:
            when = plan.as_date(row["use_by"])
            left = (when - now).days
            timing = {0: "Today", 1: "Tomorrow"}.get(left, day(when))
            name = escape(row["item"])
            source = plan.date_source(row)          # say it only when it is not the usual USDA guide
            place = escape((row["place"] or "Storage unspecified").capitalize()
                           + ("" if source == "USDA storage guide" else f" · {source}"))
            entries.append(f'<li><div><strong>{name}</strong><small>{place}</small></div>'
                           f'<span>{timing}</span></li>')
        st.html(f'<ul class="grocery-list {tone}">{"".join(entries)}</ul>')

    if past:
        st.subheader("Past the planned date")
        food_list(past, "past")
    st.subheader("Your groceries")
    labels = {"priority": "Eat first", "fridge": "Fridge view"}
    view = st.pills("Browse foods", list(labels), default="priority", required=True,
                    format_func=labels.get, key="food_view", label_visibility="collapsed")
    if view == "fridge":
        show_fridge(now)
    elif upcoming:
        first_day = upcoming[0]["use_by"]
        food_list(soon or [row for row in upcoming if row["use_by"] == first_day],
                  "soon" if soon else "later")
    else:
        st.caption("No upcoming dates in this receipt.")

    saved = st.session_state.pop("package_saved", None)  # set by "Save date" below, before its rerun
    if saved:
        st.toast(saved, icon=":material/check_circle:")
    missing = [row for row in rows if not row["package_date"] and row["note"].endswith(plan.NO_DATE)]
    if missing:
        st.subheader("Check the package")
        for row in missing:
            number = row["line"]
            with st.popover(f"Add use-by date · {md(row['item'])}", icon=":material/event:"):
                with st.form(f"package-form-{number}"):
                    when = st.date_input("Use-by date on the package", value=None, key=f"package-{number}",
                                         help=USE_BY_HELP)
                    if st.form_submit_button("Save date"):
                        if when is None:
                            st.warning("Choose the use-by date from the package.")
                        else:
                            updated = plan.recompute(dict(row, package_date=when), st.session_state.bought, now)
                            rows[rows.index(row)] = updated
                            st.session_state.pop("ics", None)
                            st.session_state.edit_version = st.session_state.get("edit_version", 0) + 1
                            st.session_state.package_saved = saved_message(updated)
                            st.rerun()


def show_morning_check(now: date) -> None:
    on = st.date_input("Morning of", help="What Fridge Agent will tell you that morning. The "
                       "calendar reminders say the same thing.", value=now, min_value=now,
                       max_value=now + timedelta(days=MAX_PREVIEW_DAYS), key="check_day")
    show_check(st.session_state.rows, on)


def show_summary(now: date) -> None:
    counts = plan.summary(st.session_state.rows, now)
    foods, soon, past, no_date = st.columns(4)
    foods.metric("Foods planned", counts["foods"], border=True)
    soon.metric("Use soon", counts["soon"], border=True,
                help=f"Planned date within {calendar_file.SOON_DAYS} days.")
    past.metric("Past date", counts["past"], border=True)
    no_date.metric("No date yet", counts["no_date"], border=True,
                   help="Foods dated by the package (add its use-by date), "
                        "foods that keep indefinitely, and foods not in USDA data.")


def show_fridge(now: date) -> None:
    """Every planned food as a tile on its shelf (a picture of the plan)."""
    soon_only = st.toggle("Show only what to eat soon", key="fridge_soon_only",
                          help="Foods that are red, orange or past their date. Hover over a tile "
                               "for its USDA entry.")
    st.html(fridge_view.fridge_html(st.session_state.rows, now, soon_only))


def show_agent_steps(result) -> None:
    steps = plan.agent_steps(result)
    tokens = sum(result.usage.get(key, 0) for key in ("input_tokens", "output_tokens"))
    with st.expander(f"What the agent did: {len(steps)} steps, {result.seconds:.0f} seconds, "
                     f"{tokens:,} tokens", expanded=True):
        st.caption("The AI picks the tools; dates come from USDA data, computed in code."
                   + (" Steps are from the recorded run." if st.session_state.get("sample_from")
                      else ""))
        if not result.stopped and result.summary:
            st.markdown(f"**Original scan summary** · {safe_text(result.summary)}")
        for number, step in enumerate(steps, 1):
            took = f" · {step['seconds']:.1f} s" if step.get("seconds") else ""
            st.markdown(f"**{number}. {md(step['title'])}** · *{md(step['by'])}*{took}")
            st.markdown("\n".join(f"- {md(line)}" for line in step["lines"]) or "- (no output)")
        if st.toggle("Show the raw tool calls", key="raw_log"):
            st.json(result.log, expanded=False)


def show_reminders(now: date) -> None:
    st.subheader("Review reminders")
    proposals = plan.reminders(st.session_state.rows, now)
    if not proposals:
        st.caption("Select a food with an upcoming date to include it in your reminders.")
    else:
        first = proposals[0]
        st.write(f"Next · {day(first['date'])}, 9:00 am · {md(first['title'])}")
        if len(proposals) > 1:
            with st.expander(f"See all reminder dates ({len(proposals)})"):
                for item in proposals:
                    st.write(f"{day(item['date'])} · {md(item['title'])}")
        if st.session_state.get("ics"):
            st.download_button("Download calendar file", data=st.session_state.ics,
                               file_name="fridge-agent-reminders.ics", mime="text/calendar",
                               key="download", type="primary")
            if st.button("Cancel approval", key="cancel"):
                st.session_state.pop("ics", None)
                st.rerun()
        elif st.button("Approve reminders", type="primary", key="approve",
                       help="Makes a calendar file with advance alerts and a follow-up the "
                            "day after. Import it to receive reminders."):
            st.session_state.ics = calendar_file.build_calendar(proposals)
            st.rerun()
    with st.expander("Test a reminder on your phone"):
        if st.button("Make a test reminder for 3 minutes from now", key="make_test"):
            st.session_state.test_ics = calendar_file.build_test_calendar()
        if st.session_state.get("test_ics"):
            st.download_button("Download test reminder", data=st.session_state.test_ics,
                               file_name="fridge-agent-test.ics", mime="text/calendar",
                               key="download_test")


def current_pantry_id() -> str | None:
    return st.query_params.get("pantry") or st.session_state.get("pantry_id")


def pantry_for_add(store) -> str:
    pantry_id = current_pantry_id() or store.create()
    # Publish the link before adding stock, so a retry uses the same pantry.
    st.session_state.pantry_id = pantry_id
    st.query_params["pantry"] = pantry_id
    return pantry_id


def show_save() -> None:
    st.subheader("Save your pantry")
    if not pantry_store.configured():
        st.caption("Saved pantries are not set up on this server yet. The plan and the "
                   "calendar file work without them.")
        return
    rows = [row for row in st.session_state.rows if row.get("usda_id") is not None]
    if st.button("Save to my pantry", key="save", disabled=not rows,
                 help="Adds confirmed items. Saving again adds only new receipt lines."):
        try:
            store = pantry_store.Pantry()
            pantry_id = pantry_for_add(store)
            if "scan_id" not in st.session_state:
                st.session_state.scan_id = str(uuid4())
            count = store.add(pantry_id, rows, st.session_state.bought, st.session_state.scan_id)
        except pantry_store.PantryError as error:
            st.error(str(error))
            return
        message = f"Added {count} new item{'s' if count != 1 else ''}." if count else "Already in your pantry."
        st.success(message + " Bookmark this private link to return to your pantry.")


def show_confirmations(now: date) -> None:
    rows = st.session_state.rows
    pending = [row for row in rows if row.get("review")]
    if not pending:
        return
    st.subheader("A quick check before we set a date")
    st.caption("You can leave these for later. The rest of your plan is ready.")
    products = {p["id"]: p["label"] for p in foodkeeper.load_products()}
    all_choices = sorted(products, key=products.get)
    for row in pending:
        line = row["line"]
        berry = row["review"] == "berries"
        label = f"{row['item']} · Which berries did you buy?" if berry else f"{row['item']} · What did you buy?"
        # Fresh berry species have different USDA ranges. Include the frozen entry
        # and allow any other entry via the regular item editor.
        choices = [481, 254, 482, 253, 252, 259, 315] if berry else all_choices
        labels = products
        if berry:
            labels = {i: f"Fresh · {products[i]}" for i in choices}
            labels[315] = "Frozen mixed fruit / berries"
        with st.form(f"confirm-{line}"):
            chosen = st.selectbox(label, choices, index=None, placeholder="Choose when ready",
                                  format_func=labels.get, key=f"confirm-choice-{line}")
            if st.form_submit_button("Confirm food"):
                if chosen is None:
                    st.info("Choose a food, or leave this item for later.")
                    continue
                name = "frozen berries" if berry and chosen == 315 else products[chosen]
                updated = dict(row, review=None, item=name, matched_name=tools.clean_name(name),
                               usda_id=chosen, place=None)
                rows[rows.index(row)] = plan.recompute(updated, st.session_state.bought, now)
                st.session_state.pop("ics", None)
                st.session_state.edit_version = st.session_state.get("edit_version", 0) + 1
                st.rerun()


def show_plan(result) -> None:
    now = today()
    if st.session_state.get("sample_from"):
        if st.button("Back to upload", icon=":material/arrow_back:", key="exit_sample"):
            start_over()
        st.info("Recorded sample receipt · dates start today.")
    elif result.printed_date and result.printed_date != st.session_state.bought:
        st.warning(f"This receipt was printed {day(result.printed_date)}, but dates count from "
                   f"{day(st.session_state.bought)}. If you bought it on the printed date, "
                   "change the purchase date under Edit items.")
    planned = {row["line"] for row in st.session_state.rows}
    problems = [md(problem) for problem in result.problems
                if "could not be read clearly; check them in the table" not in problem]
    if problems:
        st.warning("\n".join(f"- {problem}" for problem in problems))
    unread = sum(line.get("is_food", False) and line["line"] not in planned for line in result.rows)
    if unread:
        st.caption(f"Food lines to identify: {unread} · fix them under Edit items below.")
    if result.stopped or not st.session_state.rows:
        st.warning(safe_text(result.summary))
    show_confirmations(now)
    if st.session_state.rows:
        show_priorities(now)
        if not current_pantry_id():
            show_dinner(st.session_state.rows, now)
    show_reminders(now)
    if pantry_store.configured():
        show_save()
    st.divider()
    receipt, edit, morning, steps = st.tabs(["Receipt", "Edit items", "Morning check",
                                              "Agent steps"])
    with edit:
        bought = st.date_input("Purchase date", value=st.session_state.bought, max_value=now)
        if bought != st.session_state.bought:
            st.session_state.bought = bought
            st.session_state.rows = plan.recompute_all(st.session_state.rows, bought, now)
            st.session_state.pop("ics", None)
            st.rerun()
        show_item_editor(result, now)
    with morning:
        if st.session_state.rows:
            show_morning_check(now)
    with receipt:
        facts = [md(result.store)] if result.store else []
        if result.printed_date:
            facts.append(f"printed {day(result.printed_date)}, {result.printed_date.year}")
        if facts:
            st.caption(" · ".join(facts))
        show_summary(now)
        for line in result.rows:
            if line["line"] in planned:
                continue
            st.caption(f"{md(line['raw'])} · {md(line['note'])}")
    with steps:
        show_agent_steps(result)
    if st.button("Scan another receipt", key="start_over", icon=":material/restart_alt:",
                 help="This plan stays under Earlier receipts until you close or refresh "
                      "the page. Save to my pantry keeps the foods for good."):
        start_over()


# --------------------------------------------------------------------------- my pantry

def show_manual_add(store) -> None:
    with st.expander("Add groceries without a receipt"):
        token = st.session_state.setdefault("manual_stock_id", str(uuid4()))
        with st.form(f"manual-stock-{token}"):
            name = st.text_input("Food name", max_chars=60)
            qty = st.number_input("Quantity on hand", min_value=0.01, max_value=99999.0,
                                  value=1.0, step=0.25)
            place = st.selectbox("Storage location", list(expiry.PLACES))
            if not st.form_submit_button("Add to inventory"):
                return
        if not name.strip():
            st.info("Enter a food name.")
            return
        # The age of an existing grocery is unknown, so a manual entry has no estimated date.
        pantry_id = pantry_for_add(store)
        store.add(pantry_id, [{"name": name.strip(), "qty": qty, "place": place}], None, token)
        st.session_state.inventory_notice = ("success", f"Added {qty:g} · {name.strip()}. Bookmark this pantry link.")
        st.session_state.pop("manual_stock_id")
        st.rerun()


def log_usage(store, pantry_id, item, reason, amount_key=None):
    # Streamlit runs callbacks before reloading the pantry. Use the displayed balance
    # even when another tab updated this item after the form was rendered.
    available = item["quantity"]
    amount = st.session_state[amount_key] if amount_key else min(float(available), 1.0)
    try:
        store.record_usage(pantry_id, item["id"], available, amount, reason)
        message = f"Logged {amount:g} {'used' if reason == 'used' else 'thrown out'} · {item['name']}."
        st.session_state.inventory_notice = ("success", message)
    except pantry_store.PantryError as error:
        st.session_state.inventory_notice = ("error", str(error))


def pantry_when(item: dict, now: date) -> str:
    """The date at the right of a pantry row, colored like the receipt list."""
    when = plan.as_date(item.get("use_by"))
    if when is None:
        return ":gray[No date]"
    left = (when - now).days
    if left < 0:
        return f":red[Past date · {day(when)}]"
    text = {0: "Today", 1: "Tomorrow"}.get(left, day(when))
    return f":orange[**{text}**]" if left <= calendar_file.SOON_DAYS else text


def show_pantry_item(store, pantry_id: str, item: dict, now: date) -> None:
    """One row per food: name and amount, the date, and a ⋯ menu with the details and
    the actions (log use or waste, opened, freeze)."""
    key = item["id"]
    available = float(item["quantity"])
    with st.container(horizontal=True, vertical_alignment="center", gap="medium"):
        st.markdown(f"**{md(item['name'])}** · {available:g} left", width="stretch")
        st.markdown(pantry_when(item, now), width="content")
        menu = st.popover("", icon=":material/more_horiz:", type="tertiary",
                          help="Details and actions")
    with menu:
        bought = plan.as_date(item.get("bought"))
        facts = [(item.get("place") or "no place").capitalize()]
        if bought:
            facts.append(f"bought {day(bought)}")
        if item.get("use_by"):
            facts.append(plan.date_source(item))
        st.caption(" · ".join(facts))
        amount_key = f"amount-{key}-{available}"
        with st.form(f"usage-{key}-{available}"):
            st.number_input("Amount", min_value=0.01, max_value=available,
                            value=min(1.0, available), step=0.25, key=amount_key,
                            help="In purchase units: 0.5 is half a package.")
            with st.container(horizontal=True):
                st.form_submit_button("Log used", on_click=log_usage,
                                      args=(store, pantry_id, item, "used", amount_key))
                st.form_submit_button("Log thrown out", on_click=log_usage,
                                      args=(store, pantry_id, item, "thrown", amount_key))
        try:
            with st.container(horizontal=True):
                if st.button("Opened", key=f"opened-{key}", disabled=bool(item.get("opened")),
                             help="Opening can shorten the date."):
                    store.update(pantry_id, key, plan.pantry_change(item, now, opened=True))
                    st.rerun()
                if st.button("Freeze", key=f"freeze-{key}",
                             disabled=item.get("place") == "freezer"):
                    store.update(pantry_id, key, plan.pantry_change(item, now, place="freezer"))
                    st.rerun()
        except pantry_store.PantryError as error:
            st.error(str(error))


def show_dinner(items, now, store=None, pantry_id=None) -> None:
    dinner = plan.dinner_items(items, now)
    st.subheader("What should I eat tonight?")
    if not dinner:
        st.caption("No dated items ready to suggest.")
        return
    first = dinner[0]
    name = first.get("name") or first["item"]
    st.write(md(plan.dinner_idea(dinner)))
    with st.container(horizontal=True):
        if store is not None:
            portion = min(float(first["quantity"]), 1.0)
            st.button(f"Log {portion:g} used · {md(name)}",
                      key=f"dinner-used-{first['id']}-{first['quantity']}",
                      on_click=log_usage, args=(store, pantry_id, first, "used"))
        asked = st.button("Get a meal idea", key="pantry-idea" if store else "receipt-idea")
    if asked:
        question = f"Suggest a dish using {name} first and other listed ingredients if suitable."
        suggestion = ask_food(question, dinner, [], now)
        if suggestion:
            st.markdown(safe_text(suggestion))


def show_pantry() -> list | None:
    if not pantry_store.configured():
        st.info("Saved pantries are not set up on this server yet.")
        return
    now = today()
    notice = st.session_state.pop("inventory_notice", None)
    if notice:
        level, message = notice
        (st.success if level == "success" else st.error)(md(message))
    try:
        store = pantry_store.Pantry()
        pantry_id = current_pantry_id()
        items = store.items(pantry_id) if pantry_id else None
    except pantry_store.PantryError as error:
        st.error(str(error))
        return
    if items is None:
        st.info("Add groceries below or save a receipt to start your pantry. Bookmark its private link.")
        show_manual_add(store)
        return
    if any("quantity" not in item for item in items):
        st.error("Pantry quantities need a database update. Run docs/supabase.sql in Supabase.")
        return
    if not items:
        st.info("No groceries on hand.")
        show_manual_add(store)
        return []
    show_dinner(items, now, store, pantry_id)
    show_pantry_list(store, pantry_id, items, now)
    show_manual_add(store)
    return items


def show_pantry_list(store, pantry_id: str, items: list, now: date) -> None:
    st.subheader("Your pantry")
    dates = [plan.as_date(item.get("use_by")) for item in items]
    soon = sum(when is not None and 0 <= (when - now).days <= calendar_file.SOON_DAYS
               for when in dates)
    past = sum(when is not None and when < now for when in dates)
    counts = [f"{soon} to eat within {calendar_file.SOON_DAYS} days"] + (
        [f"{past} past date"] if past else [])
    st.caption(" · ".join(counts))
    places = {"all": "All"} | {place: place.capitalize() for place in expiry.PLACES
                               if any(item.get("place") == place for item in items)}
    shown = st.pills("Where", list(places), default="all", required=True,
                     format_func=places.get, key="pantry_place", label_visibility="collapsed")
    chosen = [item for item in items if shown == "all" or item.get("place") == shown]
    chosen.sort(key=lambda item: (item.get("use_by") is None, item.get("use_by") or ""))
    with st.container(border=True):
        for item in chosen:
            show_pantry_item(store, pantry_id, item, now)


# --------------------------------------------------------------------------- ask

def ask_food(question, rows, history, now):
    if not allow_model_call("questions", now):
        return None
    with st.spinner("Checking your food…"):
        try:
            result = chat_agent.answer(question, plan.chat_rows(rows, now), history, today=now)
            budget.record(now, result.usage)
            return result.text
        except ValueError as error:
            return str(error)
        except Exception:
            log.exception("chat failed")
            return "The AI service did not answer. Please try again in a minute."


def show_chat(saved_items) -> None:
    rows = st.session_state.get("rows", [])
    pantry_id = current_pantry_id()
    use_pantry = saved_items is not None
    if use_pantry and rows:
        use_pantry = st.radio("Ask about", ["My pantry", "This receipt"], horizontal=True) == "My pantry"
    if use_pantry:
        rows = saved_items
        st.caption("Answers use the active groceries in your saved pantry.")
    elif pantry_id and saved_items is None:
        st.caption("Your saved pantry could not be loaded. Only this session’s receipt is available.")
    else:
        st.caption("Ask about this receipt or look up a food’s USDA storage guidance.")
    scope = ("pantry", pantry_id) if use_pantry else ("receipt", st.session_state.get("scan_id"))
    if st.session_state.get("chat_scope") != scope:
        st.session_state.chat = []
        st.session_state.chat_scope = scope
    history = st.session_state.setdefault("chat", [])
    for turn in history:
        with st.chat_message(turn["role"]):
            st.markdown(safe_text(turn["content"]) if turn["role"] == "assistant"
                        else md(turn["content"]))
    question = st.chat_input("Ask about your food", max_chars=chat_agent.MAX_QUESTION)
    if not question:
        return
    now = today()
    reply = ask_food(question, rows, history, now)
    if reply is None:
        return
    history += [{"role": "user", "content": question}, {"role": "assistant", "content": reply}]
    st.rerun()


# --------------------------------------------------------------------------- page

def show_upload() -> None:
    st.header("What should you eat first?")
    st.write("Snap a receipt: where to keep each food, when to eat it, and reminders.")
    upload, example = st.columns([1, 1.15], gap="medium")
    with upload:
        st.subheader("Scan your receipt")
        mode = st.radio("Receipt source", ["Upload photo", "Use camera"], horizontal=True,
                        label_visibility="collapsed", key="receipt_source")
        version = st.session_state.get("uploads", 0)
        if mode == "Use camera":
            photo = st.camera_input("Take a receipt photo", key=f"camera-{version}")
        else:
            photo = st.file_uploader("Receipt photo", type=["jpg", "jpeg", "png", "webp"],
                                     key=f"photo-{version}", label_visibility="collapsed")
        if photo is not None and mode == "Upload photo":
            try:
                preview = reader.prepare_image(photo.getvalue())
            except ValueError as error:
                st.error(str(error))
                photo = None
            else:
                st.image(preview, width=150, caption="Selected receipt")
        if st.button("Read my receipt", type="primary", disabled=photo is None, key="read",
                     help="Photos are sent to MIT Parley for reading. Fridge Agent does not "
                          "save them."):
            read_receipt(photo)
            if st.session_state.get("result") is not None:
                st.rerun()
    with example:
        loaded = sample.load()
        if loaded:
            recorded, recorded_on = loaded
            st.subheader("Try a sample receipt")
            kitchen.sample_scene(recorded, today())
            if st.button("Open sample plan", icon=":material/receipt_long:", key="sample"):
                now = today()
                show_result(recorded, now, now, sample_from=recorded_on)
                st.rerun()
    show_earlier()
    if (photo is not None or st.session_state.get("chat")) and st.button(
            "Start over", key="start_over"):
        start_over()


st.set_page_config(page_title="Fridge Agent", page_icon=":material/kitchen:", layout="centered",
                   initial_sidebar_state="collapsed")
st.html("""
<style>
.grocery-list {list-style:none; padding:0; margin:0}
.grocery-list li {display:flex; align-items:center; justify-content:space-between; gap:1rem; margin:0}
.grocery-list strong {font-weight:600; overflow-wrap:anywhere}
.grocery-list strong::first-letter {text-transform:uppercase}
.grocery-list {background:#fffdf8; color:#20382b; border:1px solid #dddcd1;
    border-radius:.75rem; padding:0 1rem; margin-bottom:.5rem}
.grocery-list li {padding:.7rem 0}
.grocery-list li+li {border-top:1px solid #e4e4d9}
.grocery-list strong,.grocery-list small {display:block}
.grocery-list small {color:#526357}
.grocery-list span {white-space:nowrap; font-weight:600; color:#305a40}
.grocery-list.soon span {color:#835310}
.grocery-list.past span {color:#94392e}
</style>
""")
st.html(kitchen.ASSETS / "kitchen.css")
st.title("Fridge Agent")
pantry_enabled = pantry_store.configured() or bool(st.query_params.get("pantry"))
labels = ["Receipt", "My pantry", "Ask about your food"] if pantry_enabled else [
    "Receipt", "Ask about your food"]
landing_tab = st.session_state.setdefault("landing_tab", "My pantry" if current_pantry_id() else "Receipt")
tabs = st.tabs(labels, default=landing_tab if landing_tab in labels else "Receipt")
with tabs[0]:
    result = st.session_state.get("result")
    if result is None:
        show_upload()
    else:
        show_plan(result)
saved_items = None
if pantry_enabled:
    with tabs[1]:
        saved_items = show_pantry()
with tabs[-1]:
    show_chat(saved_items)
with st.sidebar:
    st.markdown("### About Fridge Agent")
    st.write("Storage guidance from USDA FoodKeeper. Reminders only after you approve.")
    st.progress(budget.share_used(today()), text="Today's demo budget used")
