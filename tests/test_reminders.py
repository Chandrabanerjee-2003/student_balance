from datetime import date, datetime

import pytest

import db
import reminders

T = date(2026, 12, 10)


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "t.db"))
    db.set_setting(c, "month_budget", 8000)
    return c


def at(h, m=0, d=T):
    return datetime(d.year, d.month, d.day, h, m)


def test_daily_log_spent_beats_zero(conn):
    assert db.day_status(conn, T) is None
    db.mark_day(conn, T, "zero")
    assert db.day_status(conn, T) == "zero"
    db.mark_day(conn, T, "spent")
    db.mark_day(conn, T, "zero")
    assert db.day_status(conn, T) == "spent"


def test_expense_counts_as_reported_but_fixed_does_not(conn):
    db.add_expense(conn, 3000, "mess", T, is_fixed=True)
    assert db.day_status(conn, T) is None
    db.add_expense(conn, 20, "food", T)
    assert db.day_status(conn, T) == "spent"


def test_evening_due_once_after_10pm(conn):
    assert reminders.due(conn, at(21, 59)) == []
    msgs = reminders.due(conn, at(22, 0))
    assert [m["kind"] for m in msgs] == ["evening"]
    assert "0" in msgs[0]["text"]
    reminders.mark_sent(conn, msgs[0]["key"])
    assert reminders.due(conn, at(23, 30)) == []


def test_evening_text_depends_on_status(conn):
    assert "How much did you spend" in reminders.evening_message(conn, T)
    db.mark_day(conn, T, "zero")
    assert "no-spend" in reminders.evening_message(conn, T)
    db.add_expense(conn, 120, "food", T); db.mark_day(conn, T, "spent")
    assert "₹120 noted" in reminders.evening_message(conn, T)


def test_morning_followup_only_if_yesterday_missing(conn):
    nxt = date(2026, 12, 11)
    assert [m["kind"] for m in reminders.due(conn, at(9, 0, nxt))] == ["morning"]
    assert reminders.due(conn, at(8, 59, nxt)) == []
    assert reminders.due(conn, at(12, 0, nxt)) == []
    db.mark_day(conn, T, "zero")
    assert reminders.due(conn, at(9, 0, nxt)) == []


def test_missing_days_warning(conn):
    db.mark_day(conn, date(2026, 12, 9), "zero")
    assert "5 days" in reminders.evening_message(conn, T)    # 4..8 missing
