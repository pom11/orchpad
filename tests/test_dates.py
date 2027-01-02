from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from orchpad import dates

NOW = datetime(2026, 11, 25, 12, 0, tzinfo=timezone(timedelta(hours=1)))


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2026-12-01", "2026-12-01"),
        ("today", "2026-11-25"),
        ("tomorrow", "2026-11-26"),
        ("mon", "2026-11-30"),
        ("fri", "2026-11-27"),
        ("+3d", "2026-11-28"),
        ("+2w", "2026-12-09"),
        ("2026-12-01T17:00:00+01:00", "2026-12-01T17:00:00+01:00"),
    ],
)
def test_parse_due_relative_to_fixed_clock(value, expected):
    assert dates.parse_due(value, now_=NOW) == expected


def test_parse_weekday_time_is_timezone_safe():
    assert dates.parse_due("fri 17:00", now_=NOW) == (
        "2026-11-27T17:00:00+01:00"
    )
    # On Friday after 17:00 the next occurrence is a week later.
    late = datetime(2026, 11, 27, 18, 0, tzinfo=timezone(timedelta(hours=1)))
    assert dates.parse_due("fri 17:00", now_=late) == (
        "2026-12-04T17:00:00+01:00"
    )


def test_parse_offsets_for_due_and_reminders():
    assert dates.parse_due("+1h", now_=NOW) == "2026-11-25T13:00:00+01:00"
    assert dates.parse_remind_at("+1h", now_=NOW) == (
        "2026-11-25T13:00:00+01:00"
    )
    assert dates.parse_remind_at("tomorrow", now_=NOW) == (
        "2026-11-26T09:00:00+01:00"
    )


def test_empty_values_clear_fields():
    for value in ("", "   ", "none", "clear"):
        assert dates.parse_due(value, now_=NOW) is None
        assert dates.parse_remind_at(value, now_=NOW) is None


def test_invalid_values_raise():
    with pytest.raises(ValueError):
        dates.parse_due("someday", now_=NOW)
    with pytest.raises(ValueError):
        dates.parse_remind_at("25:99", now_=NOW)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("day", "daily"),
        ("weekly", "weekly"),
        ("week", "weekly"),
        ("weekdays", "weekdays"),
        ("month", "monthly"),
        ("yearly", "yearly"),
        ("none", None),
        ("every 2 days", "every 2 days"),
        ("every 1 week", "every 1 week"),
        ("2d", "every 2 days"),
        ("3w", "every 3 weeks"),
    ],
)
def test_repeat_normalisation(value, expected):
    assert dates.parse_repeat_token(value) == expected


def test_unknown_repeat_raises():
    with pytest.raises(ValueError):
        dates.normalize_repeat("fortnightly")
    with pytest.raises(ValueError):
        dates.parse_repeat_token("every 0 days")


def test_advance_rolls_forward_past_now():
    assert dates.advance("2026-11-20", "weekly", now_=NOW) == "2026-11-27"
    assert dates.advance("2026-11-20", "daily", now_=NOW) == "2026-11-26"
    assert dates.advance("2026-11-25", "weekdays", now_=NOW) == "2026-11-26"
    assert dates.advance("2026-11-24", "monthly", now_=NOW) == "2026-12-24"
    assert dates.advance("2026-11-24", "yearly", now_=NOW) == "2027-11-24"
    assert dates.advance("2026-11-20T08:00:00+01:00", "daily", now_=NOW) == (
        "2026-11-26T08:00:00+01:00"
    )


def test_weekday_advance_skips_the_weekend():
    friday = datetime(2026, 11, 27, 12, 0, tzinfo=timezone(timedelta(hours=1)))
    assert dates.advance("2026-11-27", "weekdays", now_=friday) == "2026-11-30"


def test_due_state_and_sort_key():
    assert dates.due_state("2026-11-24", now_=NOW) == "overdue"
    assert dates.due_state("2026-11-25", now_=NOW) == "today"
    assert dates.due_state("2026-11-27", now_=NOW) == "upcoming"
    assert dates.due_state("2026-12-30", now_=NOW) is None
    assert dates.due_sort_key(None)[0] == 1
    early = dates.due_sort_key("2026-11-26", now_=NOW)
    late = dates.due_sort_key("2026-11-27", now_=NOW)
    assert early < late


def test_format_when_drops_midnight_time():
    assert dates.format_when("2026-12-01") == "2026-12-01"
    assert dates.format_when("2026-12-01T00:00:00+01:00") == "2026-12-01"
    assert dates.format_when("2026-12-01T17:30:00+01:00") == (
        "2026-12-01 17:30"
    )


# C7 — the date edges had zero tests (no zoneinfo file in tests/).


@pytest.mark.parametrize(
    ("value", "repeat", "now_", "expected"),
    [
        # Month-end clamp: day 31 lands on the last day of the next month.
        ("2026-01-31", "monthly", "2026-02-01", "2026-02-28"),
        ("2026-05-31", "monthly", "2026-06-01", "2026-06-30"),
        ("2028-01-31", "monthly", "2028-02-01", "2028-02-29"),  # leap
        ("2024-02-29", "yearly", "2025-01-01", "2025-02-28"),  # no Feb 29
        # Leap-day crossing.
        ("2028-02-28", "daily", "2028-02-28T12:00", "2028-02-29"),
        ("2028-02-29", "weekly", "2028-03-01", "2028-03-07"),
        # Year crossing.
        ("2026-12-31", "weekly", "2027-01-01", "2027-01-07"),
        # A long-late repeat still lands strictly after the clock.
        ("2026-12-01", "daily", "2026-12-10", "2026-12-11"),
        ("2026-01-31", "monthly", "2026-06-15", "2026-06-28"),
    ],
)
def test_advance_month_end_leap_and_late_dates(value, repeat, now_, expected):
    moment = datetime.fromisoformat(now_).replace(tzinfo=timezone.utc)
    assert dates.advance(value, repeat, now_=moment) == expected


def test_daily_advance_holds_absolute_time_across_a_dst_sunday():
    """Stored reminders carry a fixed UTC offset (the storage format), so
    a daily step advances exactly 24 hours of real time across a DST
    Sunday — the invariant a synced reminder depends on. The wall-clock
    shift that follows is the documented cost of a fixed-offset store.
    """

    zoneinfo = pytest.importorskip("zoneinfo")
    from datetime import datetime as dt
    from zoneinfo import ZoneInfo

    berlin = ZoneInfo("Europe/Berlin")
    # 2026-03-29 is the EU spring-forward Sunday (02:00 -> 03:00).
    stored = dt(2026, 3, 28, 9, 0, tzinfo=berlin).isoformat()
    now_ = dt(2026, 3, 29, 0, 30, tzinfo=berlin)

    advanced = dates.advance(stored, "daily", now_=now_)

    before = dt.fromisoformat(stored).astimezone(timezone.utc)
    after = dt.fromisoformat(advanced).astimezone(timezone.utc)
    assert after - before == timedelta(days=1)
    # Still strictly after the clock, in absolute time.
    assert after > now_.astimezone(timezone.utc)
