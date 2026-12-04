"""Calendar reminders as an .ics file (task B5). Plain Python: no AI, no network.

Two steps, so nothing is written before the user approves:
  1. propose_reminders(items, today) -> reminders the app shows for review (no file)
  2. build_calendar(reminders)       -> .ics bytes. Only the Approve button calls this;
     the model gets no tool that writes the file.

One event per use-by date at 9:00, titled "Use soon: chicken, spinach", with alerts
three days before, one day before and on the day. The next morning a second event,
"Review groceries: chicken, spinach", prompts a check of unused groceries.
Times are "floating" (no time zone), so 9:00 means 9:00 wherever the phone is.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, time, timedelta, timezone

from icalendar import Alarm, Calendar, Event

REMINDER_HOUR = 9
SOON_DAYS = 3               # the first alert: "use within 3 days"
NAMES_IN_TITLE = 4          # "Use soon: a, b, c, d +2 more"
MAX_NAME_CHARS = 40
MAX_TITLE_CHARS = 120


def clean_text(text, limit: int) -> str:
    """Receipt text is untrusted: drop control characters, squeeze spaces, cap length."""
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(text or ""))
    return re.sub(r"\s+", " ", text).strip()[:limit].rstrip()


def as_date(value) -> date:
    """A date, a datetime or ISO text such as "2026-12-03" -> date."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def title_for(names: list[str], prefix: str = "Use soon") -> str:
    shown = names[:NAMES_IN_TITLE]
    title = f"{prefix}: " + ", ".join(shown)
    if len(names) > len(shown):
        title += f" +{len(names) - len(shown)} more"
    return title


def propose_reminders(items, today) -> list[dict]:
    """One reminder per use-by date, soonest first: {"date", "names", "title"}.

    items: dicts with "name" and "use_by" (None when USDA gives no time).
    Items without a date, or whose date is already past, get no reminder."""
    today = as_date(today)
    by_day: dict[date, list[str]] = {}
    sources: dict[date, list[str]] = {}
    for item in items:
        if item.get("use_by") in (None, ""):
            continue
        day = as_date(item["use_by"])
        if day < today:
            continue
        name = clean_text(item.get("name"), MAX_NAME_CHARS) or "item"
        names = by_day.setdefault(day, [])
        if name not in names:
            names.append(name)
        detail = f"{name} — {clean_text(item.get('source') or 'Storage reminder', 60)}"
        details = sources.setdefault(day, [])
        if detail not in details:
            details.append(detail)
    return [{"date": day, "names": names, "title": title_for(names), "sources": sources[day]}
            for day, names in sorted(by_day.items())]


def _calendar() -> Calendar:
    cal = Calendar()
    cal.add("prodid", "-//Fridge Agent//HODLHack//EN")
    cal.add("version", "2.0")
    cal.add("calscale", "GREGORIAN")
    cal.add("method", "PUBLISH")
    cal.add("x-wr-calname", "Fridge Agent")
    return cal


def _event(summary: str, description: str, start: datetime, uid: str, stamp: datetime,
           alerts: list[tuple[timedelta, str]]) -> Event:
    event = Event()
    event.add("uid", uid)
    event.add("dtstamp", stamp)
    event.add("dtstart", start)
    event.add("dtend", start + timedelta(minutes=15))
    event.add("summary", summary)
    event.add("description", description)
    for before, text in alerts:
        alarm = Alarm()
        alarm.add("action", "DISPLAY")
        alarm.add("description", text)
        alarm.add("trigger", -before)
        event.add_component(alarm)
    return event


def build_calendar(reminders, now: datetime | None = None, hour: int = REMINDER_HOUR) -> bytes:
    """The .ics file for the reminders the user approved (from propose_reminders,
    possibly edited). Call this only from the Approve button."""
    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    cal = _calendar()
    for reminder in reminders:
        day = as_date(reminder["date"])
        names = [clean_text(name, MAX_NAME_CHARS) for name in reminder.get("names") or []]
        names = [name for name in names if name]
        title = clean_text(reminder.get("title"), MAX_TITLE_CHARS) or title_for(names or ["food"])
        listed = ", ".join(names) or title
        details = "\n".join(reminder.get("sources") or [])
        description = f"Planned for {day:%A, %B} {day.day}: {listed}.\n{details}"
        alerts = [(timedelta(0), f"Planned for today: {listed}"),
                  (timedelta(days=1), f"Planned for tomorrow: {listed}")]
        if day - timedelta(days=SOON_DAYS) > stamp.date():       # skip alerts already past
            alerts.append((timedelta(days=SOON_DAYS), f"Use within {SOON_DAYS} days: {listed}"))
        digest = hashlib.sha1(f"{day}|{title}|{'|'.join(names)}".encode("utf-8")).hexdigest()[:16]
        cal.add_component(_event(
            title, description, datetime.combine(day, time(hour)),
            f"{day:%Y%m%d}-{digest}@fridge-agent", stamp,
            alerts))
        after = day + timedelta(days=1)
        cal.add_component(_event(
            title_for(names or ["food"], "Review groceries")[:MAX_TITLE_CHARS],
            f"Check anything left from yesterday’s plan. Follow package instructions "
            f"and the storage guidance for each item.\n{details}",
            datetime.combine(after, time(hour)), f"{after:%Y%m%d}-out-{digest}@fridge-agent",
            stamp, [(timedelta(0), f"Review remaining groceries: {listed}")]))
    return cal.to_ical()


def build_test_calendar(now: datetime | None = None, minutes: int = 3) -> bytes:
    """One test event a few minutes from now, alerting at its start: import it on a phone
    to check that alerts really fire. It uses UTC, so it is right on any device."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0)
    start = now + timedelta(minutes=minutes)
    cal = _calendar()
    cal.add_component(_event("Fridge Agent test reminder",
                             "If you saw an alert for this, reminders work on this phone.",
                             start, f"test-{start:%Y%m%dT%H%M%S}@fridge-agent", now,
                             [(timedelta(0), "Fridge Agent test reminder")]))
    return cal.to_ical()
