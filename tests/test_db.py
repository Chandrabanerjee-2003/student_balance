from datetime import date

import pytest

import db


@pytest.fixture
def conn(tmp_path):
    return db.connect(str(tmp_path / "t.db"))


def test_add_and_get_expenses_by_month(conn):
    db.add_expense(conn, 50, "food", date(2026, 11, 3), "chai")
    db.add_expense(conn, 80, "travel", date(2026, 12, 1), "auto")
    nov = db.get_expenses(conn, 2026, 11)
    assert len(nov) == 1 and nov[0]["note"] == "chai"


def test_rejects_non_positive_amount(conn):
    with pytest.raises(Exception):
        db.add_expense(conn, 0, "food", date(2026, 11, 3))


def test_ledger_balances_net_and_settle(conn):
    db.add_ledger(conn, "riya", 300, "owes_me", date(2026, 11, 2))
    db.add_ledger(conn, "riya", 100, "i_owe", date(2026, 11, 4))
    db.add_ledger(conn, "amit", 200, "i_owe", date(2026, 11, 5))
    assert db.ledger_balances(conn) == {"Riya": 200.0, "Amit": -200.0}
    db.settle_person(conn, "riya")
    assert db.ledger_balances(conn) == {"Amit": -200.0}


def test_settings_upsert(conn):
    db.set_setting(conn, "month_budget", 8000)
    db.set_setting(conn, "month_budget", 9000)
    assert db.get_setting(conn, "month_budget") == "9000"
    assert db.get_setting(conn, "missing", "x") == "x"


def test_months_with_data_and_day_history(conn):
    today = date(2026, 12, 3)
    db.add_expense(conn, 3000, "mess", date(2026, 12, 1), "mess", is_fixed=True)
    db.add_expense(conn, 20, "food", date(2026, 12, 1), "chai")
    db.mark_day(conn, date(2026, 12, 2), "zero")
    db.add_expense(conn, 50, "food", date(2026, 11, 28), "maggi")
    assert db.months_with_data(conn, today) == [(2026, 12), (2026, 11)]

    h = db.day_history(conn, 2026, 12, today)
    assert [x["date"].day for x in h] == [3, 2, 1]           # newest first, stops at today
    assert h[0]["status"] is None and h[0]["total"] == 0      # 3 Dec: not filled
    assert h[1]["status"] == "zero"                           # 2 Dec: no-spend day
    assert h[2]["total"] == 3020 and len(h[2]["items"]) == 2  # 1 Dec: mess + chai
    assert len(db.day_history(conn, 2026, 11, today)) == 30   # past month: all days
    assert db.day_history(conn, 2027, 1, today) == []         # future month
