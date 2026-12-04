"""Calendar file contents (B5). Offline and free: the file is read back with icalendar."""

from datetime import date, datetime, timedelta, timezone

from icalendar import Calendar

from food import calendar_file as cf

TODAY = date(2026, 12, 2)
NOW = datetime(2026, 12, 2, 22, 0, tzinfo=timezone.utc)
ITEMS = [
    {"name": "spinach", "use_by": date(2026, 12, 5)},
    {"name": "chicken", "use_by": date(2026, 12, 3)},
    {"name": "spinach", "use_by": date(2026, 12, 5)},      # same item twice on a receipt
    {"name": "milk", "use_by": "2026-12-09"},                # ISO text, as a database returns it
    {"name": "salt", "use_by": None},                        # no USDA date: no reminder
    {"name": "old bread", "use_by": date(2026, 12, 1)},      # already past: no reminder
]


def events(ics: bytes):
    return Calendar.from_ical(ics).walk("VEVENT")


def test_proposals_group_by_date_soonest_first():
    reminders = cf.propose_reminders(ITEMS, TODAY)
    assert [r["date"] for r in reminders] == [date(2026, 12, 3), date(2026, 12, 5),
                                              date(2026, 12, 9)]
    assert reminders[0]["title"] == "Use soon: chicken"
    assert reminders[1]["names"] == ["spinach"]


def test_long_lists_are_shortened_in_the_title():
    items = [{"name": f"item{i}", "use_by": TODAY} for i in range(6)]
    assert (cf.propose_reminders(items, TODAY)[0]["title"]
            == "Use soon: item0, item1, item2, item3 +2 more")


def use_events(ics: bytes):
    return [event for event in events(ics) if str(event["summary"]).startswith("Use soon")]


def review_events(ics: bytes):
    return [event for event in events(ics) if str(event["summary"]).startswith("Review groceries")]


def triggers(event):
    return sorted(alarm.decoded("trigger") for alarm in event.walk("VALARM"))


def test_one_9am_event_per_date_and_a_review_the_next_morning():
    ics = cf.build_calendar(cf.propose_reminders(ITEMS, TODAY), now=NOW)
    found = use_events(ics)
    assert len(found) == 3
    first = found[0]
    assert str(first["summary"]) == "Use soon: chicken"
    assert first.decoded("dtstart") == datetime(2026, 12, 3, 9, 0)     # floating 9:00
    assert len({str(event["uid"]) for event in events(ics)}) == 6
    out = review_events(ics)
    assert [event.decoded("dtstart") for event in out] == [
        datetime(2026, 12, 4, 9, 0), datetime(2026, 12, 6, 9, 0), datetime(2026, 12, 10, 9, 0)]
    assert str(out[0]["summary"]) == "Review groceries: chicken"
    assert triggers(out[0]) == [timedelta(0)]


def test_package_and_freezer_sources_survive_same_day_grouping():
    items = [{"name": "milk", "use_by": TODAY, "source": "Printed package date"},
             {"name": "berries", "use_by": TODAY, "source": "USDA freezer quality guide"}]
    for event in events(cf.build_calendar(cf.propose_reminders(items, TODAY), now=NOW)):
        assert "milk — Printed package date" in str(event["description"])
        assert "berries — USDA freezer quality guide" in str(event["description"])
        assert "throw out" not in str(event).lower()


def test_alerts_three_days_before_only_when_that_is_still_ahead():
    ics = cf.build_calendar(cf.propose_reminders(ITEMS, TODAY), now=NOW)
    chicken, spinach, milk = use_events(ics)
    assert triggers(chicken) == [timedelta(days=-1), timedelta(0)]       # due tomorrow
    assert triggers(spinach) == [timedelta(days=-1), timedelta(0)]       # 3 days out is today
    assert triggers(milk) == [timedelta(days=-3), timedelta(days=-1), timedelta(0)]
    cal = Calendar.from_ical(ics)
    assert str(cal["version"]) == "2.0" and "Fridge Agent" in str(cal["prodid"])


def test_receipt_text_cannot_add_calendar_lines():
    items = [{"name": "milk\r\nEND:VEVENT\r\nBEGIN:VEVENT\r\nSUMMARY:hacked", "use_by": TODAY}]
    found = events(cf.build_calendar(cf.propose_reminders(items, TODAY), now=NOW))
    assert len(found) == 2                       # the use-soon and review events only
    assert all("\n" not in str(event["summary"]) for event in found)


def test_an_edited_title_is_kept_but_cleaned():
    ics = cf.build_calendar([{"date": TODAY, "names": ["chicken"],
                              "title": "Cook the chicken\n tonight"}], now=NOW)
    assert str(events(ics)[0]["summary"]) == "Cook the chicken tonight"


def test_phone_test_event_is_three_minutes_out_in_utc():
    found = events(cf.build_test_calendar(now=NOW))
    assert found[0].decoded("dtstart") == NOW + timedelta(minutes=3)
