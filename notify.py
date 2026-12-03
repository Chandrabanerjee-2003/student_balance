"""Phone reminders through ntfy (https://ntfy.sh): free, no account, no API keys.

How it works
  - The phone has the free "ntfy" app and is subscribed to a private topic name.
  - This module POSTs a message to https://ntfy.sh with that topic -> phone notification.
  - Tapping the notification opens the Streamlit app (APP_URL, default http://<PC's Wi-Fi IP>:8501).

The topic name acts as the password: anyone who knows it can read the notifications,
so it's a long random name, generated once and kept in the settings table.

Settings (.env, all optional):
  NTFY_TOPIC     use your own topic name instead of the generated one
  NTFY_SERVER    default https://ntfy.sh (or a self-hosted ntfy server)
  APP_URL        link opened when the notification is tapped
  REMINDER_TIME / FOLLOWUP_TIME   see reminders.py
"""
import logging
import os
import secrets
import socket
import threading
import time
from datetime import datetime

import requests

import db
import i18n
import reminders

log = logging.getLogger("notify")
SERVER = os.getenv("NTFY_SERVER", "https://ntfy.sh").rstrip("/")


def get_topic(conn, create: bool = True) -> str | None:
    """This student's private topic, generated once and stored in their settings.
    NTFY_TOPIC in .env overrides it for the first account (user 1) only."""
    if os.getenv("NTFY_TOPIC") and getattr(conn, "user_id", 1) == 1:
        return os.environ["NTFY_TOPIC"]
    topic = db.get_setting(conn, "ntfy_topic")
    if not topic and create:
        topic = "budget-buddy-" + secrets.token_hex(6)       # e.g. budget-buddy-3f9a1c0b7d2e
        db.set_setting(conn, "ntfy_topic", topic)
    return topic


def lan_ip() -> str:
    """This PC's Wi-Fi/LAN address (no traffic is actually sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "localhost"
    finally:
        s.close()


def app_url() -> str:
    return os.getenv("APP_URL") or f"http://{lan_ip()}:{os.getenv('APP_PORT', '8501')}"


def send(topic: str, title: str, message: str, click: str | None = None,
         post=requests.post) -> None:
    """Publish one notification. JSON publishing keeps Indian scripts and emoji intact."""
    body = {"topic": topic, "title": title, "message": message, "tags": ["moneybag"]}
    if click:
        body["click"] = click
    r = post(SERVER, json=body, timeout=15)
    r.raise_for_status()


def send_due(conn, now: datetime, post=requests.post) -> list[str]:
    """Send every reminder that is due now (each at most once). Returns kinds sent."""
    lang = i18n.get_lang(conn) or i18n.DEFAULT_LANG
    topic, sent = get_topic(conn), []
    for msg in reminders.due(conn, now):
        send(topic, i18n.t(f"notif_title_{msg['kind']}", lang), msg["text"],
             click=app_url(), post=post)
        reminders.mark_sent(conn, msg["key"])    # only after a successful send
        sent.append(msg["kind"])
    return sent


def send_test(conn, post=requests.post) -> None:
    lang = i18n.get_lang(conn) or i18n.DEFAULT_LANG
    send(get_topic(conn), "💸 Budget Buddy",
         i18n.t("notif_test", lang, time=f"{reminders.REMINDER_TIME:%H:%M}"),
         click=app_url(), post=post)


def send_due_all(db_path: str, now: datetime, post=requests.post) -> dict[int, list[str]]:
    """Check every student. Only students who opened 'Phone reminders' (so they have a
    topic) get notifications. One student's failure doesn't block the others."""
    admin = db.connect(db_path)
    try:
        user_ids = db.all_user_ids(admin) or [1]     # no accounts yet: old single-user DB
    finally:
        admin.close()
    out = {}
    for uid in user_ids:
        conn = db.connect(db_path, user_id=uid)
        try:
            if get_topic(conn, create=False):
                out[uid] = send_due(conn, now, post=post)
        except Exception:
            log.exception("reminder for user %s failed; will retry", uid)
        finally:
            conn.close()
    return out


def _loop(db_path: str, every: int) -> None:
    while True:
        try:
            for uid, kinds in send_due_all(db_path, datetime.now()).items():
                for kind in kinds:
                    log.info("sent %s reminder to user %s", kind, uid)
        except Exception:                      # offline etc. -> try again next round
            log.exception("reminder loop failed; will retry")
        time.sleep(every)


_started = False


def start_background(db_path: str = "budget.db", every: int = 30) -> None:
    """Start the reminder checker once per process (called by run_app.py)."""
    global _started
    if _started:
        return
    _started = True
    threading.Thread(target=_loop, args=(db_path, every), daemon=True,
                     name="reminders").start()
