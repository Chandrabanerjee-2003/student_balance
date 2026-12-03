import sqlite3
from datetime import date, datetime

import pytest

import db
import notify
from graph import build_graph, chat
from tests.test_graph import FakeLLM
from tests.test_notify import FakePost

D = date(2026, 12, 3)


@pytest.fixture
def path(tmp_path):
    return str(tmp_path / "t.db")


def test_signup_login_and_password_rules(path):
    c = db.connect(path)
    uid = db.create_user(c, "chandra_03", "secret123")
    assert db.authenticate(c, "chandra_03", "secret123") == uid
    assert db.authenticate(c, "CHANDRA_03", "secret123") == uid       # username not case-sensitive
    assert db.authenticate(c, "chandra_03", "wrong") is None
    assert db.authenticate(c, "nobody", "secret123") is None
    for bad_user, pw, err in [("ab", "secret123", "bad_username"),
                              ("has space", "secret123", "bad_username"),
                              ("riya", "123", "short_password"),
                              ("Chandra_03", "secret123", "username_taken")]:
        with pytest.raises(ValueError, match=err):
            db.create_user(c, bad_user, pw)


def test_password_is_hashed_not_stored(path):
    c = db.connect(path)
    db.create_user(c, "riya", "my-password")
    stored = c.execute("SELECT pw_hash FROM users").fetchone()[0]
    assert "my-password" not in stored and stored.startswith("pbkdf2_sha256$")


def test_sessions(path):
    c = db.connect(path)
    uid = db.create_user(c, "riya", "secret123")
    tok = db.new_session(c, uid)
    assert len(tok) >= 30 and db.session_user(c, tok) == uid
    assert db.session_user(c, "made-up") is None and db.session_user(c, None) is None
    db.end_session(c, tok)
    assert db.session_user(c, tok) is None


def test_students_never_see_each_others_data(path):
    admin = db.connect(path)
    a, b = db.create_user(admin, "aman", "secret123"), db.create_user(admin, "riya", "secret123")
    ca, cb = db.connect(path, user_id=a), db.connect(path, user_id=b)
    eid = db.add_expense(ca, 50, "food", D, "chai")
    db.add_ledger(ca, "Riya", 300, "owes_me", D)
    db.set_setting(ca, "month_budget", 5000)
    db.mark_day(ca, D, "spent")
    db.learn_word(ca, "ciggerate", "other", D)
    db.add_chat(ca, "user", "chai 50")

    assert db.get_expenses(cb, 2026, 12) == [] and db.ledger_balances(cb) == {}
    assert db.get_setting(cb, "month_budget") is None and db.day_status(cb, D) is None
    assert db.learned_words(cb) == {} and db.get_chat(cb) == []
    db.delete_expense(cb, eid)                                    # can't delete someone else's
    assert len(db.get_expenses(ca, 2026, 12)) == 1
    db.mark_day(cb, D, "zero")                                    # same date, different student
    assert db.day_status(ca, D) == "spent" and db.day_status(cb, D) == "zero"


def test_chat_history_saved(path):
    c = db.connect(path, user_id=1)
    db.add_chat(c, "user", "chai 20")
    db.add_chat(c, "assistant", "Save kiya: ₹20 food (chai)")
    c.close()
    again = db.connect(path, user_id=1)                           # "reopening the app"
    assert [m["role"] for m in db.get_chat(again)] == ["user", "assistant"]
    db.clear_chat(again)
    assert db.get_chat(again) == []


def test_old_single_user_db_migrates_to_first_account(path):
    old = sqlite3.connect(path)
    old.executescript("""
        CREATE TABLE expenses (id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT NOT NULL,
            amount REAL NOT NULL, category TEXT NOT NULL, note TEXT DEFAULT '',
            is_fixed INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE daily_log (date TEXT PRIMARY KEY, status TEXT NOT NULL);
        INSERT INTO expenses (date, amount, category, note) VALUES ('2026-12-03', 34, 'other', 'ciggerate');
        INSERT INTO settings VALUES ('month_budget', '8000');
        INSERT INTO daily_log VALUES ('2026-12-02', 'zero');
    """)
    old.commit(); old.close()
    c = db.connect(path)
    first = db.create_user(c, "chandra", "secret123")
    assert first == 1
    mine = db.connect(path, user_id=first)
    assert db.get_expenses(mine, 2026, 12)[0]["note"] == "ciggerate"
    assert db.get_setting(mine, "month_budget") == "8000"
    assert db.day_status(mine, date(2026, 12, 2)) == "zero"
    second = db.connect(path, user_id=db.create_user(c, "riya", "secret123"))
    assert db.get_expenses(second, 2026, 12) == []
    db.connect(path).close()                                      # migrating twice is harmless
    assert len(db.get_expenses(mine, 2026, 12)) == 1


def test_graph_uses_the_logged_in_student(path):
    admin = db.connect(path)
    a, b = db.create_user(admin, "aman", "secret123"), db.create_user(admin, "riya", "secret123")
    app, llm = build_graph(), FakeLLM({})
    run = lambda uid, txt: chat(app, txt, thread_id=f"user-{uid}", db_path=path,
                                user_id=uid, today=D, llm=llm)["reply"]
    run(a, "budget 8000"); run(a, "chai 20")
    assert "budget 8000" in run(b, "chai 30")              # riya has no budget yet
    assert sum(e["amount"] for e in db.get_expenses(db.connect(path, user_id=a), 2026, 12)) == 20
    assert sum(e["amount"] for e in db.get_expenses(db.connect(path, user_id=b), 2026, 12)) == 30


def test_reminders_go_to_each_students_own_topic(path, monkeypatch):
    monkeypatch.delenv("NTFY_TOPIC", raising=False)
    admin = db.connect(path)
    a, b, c = (db.create_user(admin, n, "secret123") for n in ("aman", "riya", "dev"))
    ta = notify.get_topic(db.connect(path, user_id=a))     # opened "Phone reminders"
    tb = notify.get_topic(db.connect(path, user_id=b))
    db.mark_day(db.connect(path, user_id=b), date(2026, 12, 10), "zero")
    post = FakePost()
    sent = notify.send_due_all(path, datetime(2026, 12, 10, 22, 0), post=post)
    assert sent == {a: ["evening"], b: ["evening"]}        # dev never set up reminders
    topics = {body["topic"]: body["message"] for _, body in post.calls}
    assert ta != tb and set(topics) == {ta, tb}
    assert "How much did you spend" in topics[ta] and "no-spend" in topics[tb]
