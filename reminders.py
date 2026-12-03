"""Daily check-in reminders: decides WHAT to send and WHEN. Pure logic; notify.py does the sending.

Rules
  - Evening (REMINDER_TIME, default 22:00): always one message for today.
      not reported yet -> "Aaj kitna kharch hua? ... kuch nahi toh 0 bhejo"
      already reported -> short summary + "kuch aur?"
  - Morning follow-up (FOLLOWUP_TIME, default 09:00, until noon): only if YESTERDAY
    is still unreported -> "Kal ka hisaab nahi mila ... 'kal chai 20' ya 'kal 0'".
  - Each message is sent at most once (remembered in the settings table).
"""
import os
from datetime import date, datetime, time, timedelta

import db
import i18n
from forecast import forecast_month
from i18n import t


def _parse_hhmm(s: str) -> time:
    h, m = s.strip().split(":")
    return time(int(h), int(m))


REMINDER_TIME = _parse_hhmm(os.getenv("REMINDER_TIME", "22:00"))
FOLLOWUP_TIME = _parse_hhmm(os.getenv("FOLLOWUP_TIME", "09:00"))
FOLLOWUP_UNTIL = time(12, 0)


def _rs(x: float) -> str:
    return f"₹{x:,.0f}"


def day_total(conn, on: date) -> float:
    row = conn.execute("SELECT COALESCE(SUM(amount), 0) AS s FROM expenses "
                       "WHERE date = ? AND is_fixed = 0", (on.isoformat(),)).fetchone()
    return float(row["s"])


def _lang(conn) -> str:
    return i18n.get_lang(conn) or i18n.DEFAULT_LANG


def summary_line(conn, today: date) -> str:
    lang = _lang(conn)
    budget = float(db.get_setting(conn, "month_budget", "0"))
    if budget <= 0:
        return t("r_no_budget", lang)
    fc = forecast_month(db.get_expenses(conn, today.year, today.month), budget, today)
    s = t("r_summary", lang, spent=_rs(fc["total_spent"]), budget=_rs(budget),
          safe=_rs(fc["safe_daily_spend"]))
    if fc["shortfall_date"]:
        s += t("r_summary_shortfall", lang, date=fc["shortfall_date"])
    return s


def evening_message(conn, today: date) -> str:
    lang = _lang(conn)
    status = db.day_status(conn, today)
    week_missing = len(db.missing_days(conn, today - timedelta(days=6), today - timedelta(days=1)))
    if status is None:
        msg = t("r_evening_none", lang)
    elif status == "zero":
        msg = t("r_evening_zero", lang)
    else:
        msg = t("r_evening_spent", lang, amount=_rs(day_total(conn, today)))
    msg += f"\n📊 {summary_line(conn, today)}"
    if week_missing:
        msg += "\n" + t("r_week_missing", lang, n=week_missing)
    return msg


def morning_message(conn, today: date) -> str:
    return t("r_morning", _lang(conn))


def _sent_key(kind: str, on: date) -> str:
    return f"reminder_sent:{kind}:{on.isoformat()}"


def due(conn, now: datetime) -> list[dict]:
    """Messages that should go out now and haven't been sent yet.
    Each: {"key", "kind", "text"}. Call mark_sent(key) after a successful send."""
    today, now_t = now.date(), now.time()
    out = []
    if now_t >= REMINDER_TIME and not db.get_setting(conn, _sent_key("evening", today)):
        out.append({"key": _sent_key("evening", today), "kind": "evening",
                     "text": evening_message(conn, today)})
    yesterday = today - timedelta(days=1)
    if (FOLLOWUP_TIME <= now_t < FOLLOWUP_UNTIL
            and db.day_status(conn, yesterday) is None
            and not db.get_setting(conn, _sent_key("morning", today))):
        out.append({"key": _sent_key("morning", today), "kind": "morning",
                     "text": morning_message(conn, today)})
    return out


def mark_sent(conn, key: str) -> None:
    db.set_setting(conn, key, datetime.now().isoformat(timespec="seconds"))
