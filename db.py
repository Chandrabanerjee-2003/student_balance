"""SQLite persistence: expenses, ledger (udhaar/split), settings."""
import sqlite3
from datetime import date
from typing import Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,              -- ISO yyyy-mm-dd
    amount REAL NOT NULL CHECK (amount > 0),
    category TEXT NOT NULL,
    note TEXT DEFAULT '',
    is_fixed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    person TEXT NOT NULL,
    amount REAL NOT NULL CHECK (amount > 0),
    direction TEXT NOT NULL CHECK (direction IN ('i_owe', 'owes_me')),
    note TEXT DEFAULT '',
    settled INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS daily_log (
    date TEXT PRIMARY KEY,           -- a day the user reported on
    status TEXT NOT NULL CHECK (status IN ('spent', 'zero'))
);
CREATE TABLE IF NOT EXISTS learned_words (
    word TEXT PRIMARY KEY,           -- lowercase, as the user typed it ("ciggerate")
    category TEXT NOT NULL,
    learned_on TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def connect(path: str = "budget.db") -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


# ---------- expenses ----------
def add_expense(conn, amount: float, category: str, on: date,
                note: str = "", is_fixed: bool = False) -> int:
    cur = conn.execute(
        "INSERT INTO expenses (date, amount, category, note, is_fixed) VALUES (?,?,?,?,?)",
        (on.isoformat(), amount, category, note, int(is_fixed)),
    )
    conn.commit()
    return cur.lastrowid


def get_expenses(conn, year: int, month: int) -> list[dict]:
    prefix = f"{year:04d}-{month:02d}-"
    rows = conn.execute(
        "SELECT * FROM expenses WHERE date LIKE ? ORDER BY date, id", (prefix + "%",)
    ).fetchall()
    return [dict(r) for r in rows]


def delete_expense(conn, expense_id: int) -> None:
    conn.execute("DELETE FROM expenses WHERE id = ?", (expense_id,))
    conn.commit()


# ---------- ledger ----------
def add_ledger(conn, person: str, amount: float, direction: str,
               on: date, note: str = "") -> int:
    cur = conn.execute(
        "INSERT INTO ledger (date, person, amount, direction, note) VALUES (?,?,?,?,?)",
        (on.isoformat(), person.strip().title(), amount, direction, note),
    )
    conn.commit()
    return cur.lastrowid


def ledger_balances(conn) -> dict[str, float]:
    """Net per person: positive = they owe me, negative = I owe them. Unsettled only."""
    rows = conn.execute(
        "SELECT person, direction, amount FROM ledger WHERE settled = 0"
    ).fetchall()
    out: dict[str, float] = {}
    for r in rows:
        sign = 1 if r["direction"] == "owes_me" else -1
        out[r["person"]] = out.get(r["person"], 0.0) + sign * r["amount"]
    return {p: round(v, 2) for p, v in out.items() if abs(v) > 1e-9}


def settle_person(conn, person: str) -> None:
    conn.execute("UPDATE ledger SET settled = 1 WHERE person = ?", (person.strip().title(),))
    conn.commit()


# ---------- settings ----------
def set_setting(conn, key: str, value) -> None:
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )
    conn.commit()


def get_setting(conn, key: str, default: Optional[str] = None) -> Optional[str]:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


# ---------- daily check-in ----------
def mark_day(conn, on: date, status: str) -> None:
    """status: 'spent' or 'zero'. 'spent' always wins over an earlier 'zero'."""
    conn.execute(
        "INSERT INTO daily_log (date, status) VALUES (?, ?) "
        "ON CONFLICT(date) DO UPDATE SET status = CASE "
        "WHEN excluded.status = 'spent' THEN 'spent' ELSE daily_log.status END",
        (on.isoformat(), status),
    )
    conn.commit()


def day_status(conn, on: date) -> Optional[str]:
    """'spent', 'zero' or None (not reported). Any expense that day counts as spent."""
    row = conn.execute("SELECT status FROM daily_log WHERE date = ?",
                       (on.isoformat(),)).fetchone()
    if row:
        return row["status"]
    hit = conn.execute("SELECT 1 FROM expenses WHERE date = ? AND is_fixed = 0 LIMIT 1",
                       (on.isoformat(),)).fetchone()
    return "spent" if hit else None


def missing_days(conn, start: date, end: date) -> list[date]:
    """Days in [start, end] with no report at all."""
    out, d = [], start
    while d <= end:
        if day_status(conn, d) is None:
            out.append(d)
        d = date.fromordinal(d.toordinal() + 1)
    return out


# ---------- history (day-by-day view) ----------
def months_with_data(conn, today: date) -> list[tuple[int, int]]:
    """(year, month) pairs that have any expense or check-in, newest first.
    The current month is always included."""
    rows = conn.execute(
        "SELECT substr(date, 1, 7) AS ym FROM expenses UNION "
        "SELECT substr(date, 1, 7) FROM daily_log"
    ).fetchall()
    months = {(int(r["ym"][:4]), int(r["ym"][5:7])) for r in rows}
    months.add((today.year, today.month))
    return sorted(months, reverse=True)


def day_history(conn, year: int, month: int, today: date) -> list[dict]:
    """One entry per day of the month (newest first, never past today):
    {"date", "status": 'spent'|'zero'|None, "total", "items": [expense rows]}."""
    import calendar
    last = calendar.monthrange(year, month)[1]
    if (year, month) == (today.year, today.month):
        last = today.day
    elif (year, month) > (today.year, today.month):
        return []
    by_day: dict[str, list[dict]] = {}
    for e in get_expenses(conn, year, month):
        by_day.setdefault(e["date"], []).append(e)
    out = []
    for d in range(last, 0, -1):
        day = date(year, month, d)
        items = by_day.get(day.isoformat(), [])
        out.append({"date": day, "status": day_status(conn, day),
                    "total": round(sum(e["amount"] for e in items), 2), "items": items})
    return out


# ---------- learned words (so the same word never needs the LLM twice) ----------
def learn_word(conn, word: str, category: str, on: date) -> None:
    conn.execute(
        "INSERT INTO learned_words (word, category, learned_on) VALUES (?, ?, ?) "
        "ON CONFLICT(word) DO UPDATE SET category = excluded.category",
        (word.strip().lower(), category, on.isoformat()),
    )
    conn.commit()


def learned_words(conn) -> dict[str, str]:
    rows = conn.execute("SELECT word, category FROM learned_words ORDER BY word").fetchall()
    return {r["word"]: r["category"] for r in rows}


def forget_word(conn, word: str) -> None:
    conn.execute("DELETE FROM learned_words WHERE word = ?", (word.strip().lower(),))
    conn.commit()
