from datetime import date, datetime

import pytest

import db
import notify

T = date(2026, 12, 10)


class FakePost:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def __call__(self, url, json, timeout):
        if self.fail:
            raise ConnectionError("offline")
        self.calls.append((url, json))

        class R:
            def raise_for_status(self): pass
        return R()


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.delenv("NTFY_TOPIC", raising=False)
    monkeypatch.setenv("APP_URL", "http://192.168.0.5:8501")
    c = db.connect(str(tmp_path / "t.db"))
    db.set_setting(c, "month_budget", 8000)
    return c


def test_topic_generated_once_and_private(conn):
    t1 = notify.get_topic(conn)
    assert t1.startswith("budget-buddy-") and len(t1) >= 20
    assert notify.get_topic(conn) == t1


def test_topic_from_env(conn, monkeypatch):
    monkeypatch.setenv("NTFY_TOPIC", "my-own-topic")
    assert notify.get_topic(conn) == "my-own-topic"


def test_evening_reminder_sent_once_with_click_link(conn):
    post = FakePost()
    assert notify.send_due(conn, datetime(2026, 12, 10, 22, 0), post=post) == ["evening"]
    url, body = post.calls[0]
    assert url == "https://ntfy.sh" and body["topic"] == notify.get_topic(conn)
    assert body["click"] == "http://192.168.0.5:8501"
    assert "How much did you spend" in body["message"] and body["title"] == "🌙 Budget check-in"
    assert notify.send_due(conn, datetime(2026, 12, 10, 22, 30), post=post) == []


def test_reminder_in_chosen_language(conn):
    db.set_setting(conn, "language", "hinglish")
    post = FakePost()
    notify.send_due(conn, datetime(2026, 12, 10, 22, 0), post=post)
    assert post.calls[0][1]["title"] == "🌙 Aaj ka hisaab"


def test_failed_send_is_retried_later(conn):
    with pytest.raises(ConnectionError):
        notify.send_due(conn, datetime(2026, 12, 10, 22, 0), post=FakePost(fail=True))
    post = FakePost()
    assert notify.send_due(conn, datetime(2026, 12, 10, 22, 1), post=post) == ["evening"]


def test_send_test(conn):
    post = FakePost()
    notify.send_test(conn, post=post)
    assert "22:00" in post.calls[0][1]["message"]
