"""SQLite persistence, one database for all students.

Every row belongs to a user (user_id). A connection is opened FOR one user:
    conn = db.connect("budget.db", user_id=3)
and every function below only sees / changes that user's rows (conn.user_id).
user_id defaults to 1, so single-user scripts and tests keep working.

Older single-user databases are migrated automatically: their rows go to user 1,
i.e. the first account that signs up.
"""
import hashlib
import hmac
import secrets
import sqlite3
from datetime import date, datetime
from typing import Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    pw_hash TEXT NOT NULL,           -- pbkdf2_sha256$iterations$salt$hash
    created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,          -- random, kept in the browser URL (?s=...)
    user_id INTEGER NOT NULL,
    created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL DEFAULT 1,
    date TEXT NOT NULL,              -- ISO yyyy-mm-dd
    amount REAL NOT NULL CHECK (amount > 0),
    category TEXT NOT NULL,
    note TEXT DEFAULT '',
    is_fixed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL DEFAULT 1,
    date TEXT NOT NULL,
    person TEXT NOT NULL,
    amount REAL NOT NULL CHECK (amount > 0),
    direction TEXT NOT NULL CHECK (direction IN ('i_owe', 'owes_me')),
    note TEXT DEFAULT '',
    settled INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS daily_log (
    user_id INTEGER NOT NULL DEFAULT 1,
    date TEXT NOT NULL,              -- a day the user reported on
    status TEXT NOT NULL CHECK (status IN ('spent', 'zero')),
    PRIMARY KEY (user_id, date)
);
CREATE TABLE IF NOT EXISTS learned_words (
    user_id INTEGER NOT NULL DEFAULT 1,
    word TEXT NOT NULL,              -- lowercase, as the user typed it ("ciggerate")
    category TEXT NOT NULL,
    learned_on TEXT NOT NULL,
    PRIMARY KEY (user_id, word)
);
CREATE TABLE IF NOT EXISTS settings (
    user_id INTEGER NOT NULL DEFAULT 1,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (user_id, key)
);
CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    created TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_expenses_user_date ON expenses (user_id, date);
CREATE INDEX IF NOT EXISTS ix_ledger_user ON ledger (user_id);
CREATE INDEX IF NOT EXISTS ix_chat_user ON chat_messages (user_id, id);
"""

# Tables from the old single-user version that need a user_id (rows -> user 1).
_OLD_TABLES = {
    "expenses": "id, date, amount, category, note, is_fixed",
    "ledger": "id, date, person, amount, direction, note, settled",
    "daily_log": "date, status",
    "learned_words": "word, category, learned_on",
    "settings": "key, value",
}


class UserConnection(sqlite3.Connection):
    """A sqlite connection that remembers which user it works for."""
    user_id: int = 1


def _migrate(conn) -> None:
    for table, cols in _OLD_TABLES.items():
        info = conn.execute(f"PRAGMA table_info({table})").fetchall()
        if info and "user_id" not in [c[1] for c in info]:
            conn.execute(f"ALTER TABLE {table} RENAME TO _old_{table}")
    conn.executescript(SCHEMA)
    for table, cols in _OLD_TABLES.items():
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?",
                        (f"_old_{table}",)).fetchone():
            conn.execute(f"INSERT INTO {table} (user_id, {cols}) "
                         f"SELECT 1, {cols} FROM _old_{table}")
            conn.execute(f"DROP TABLE _old_{table}")
    conn.commit()


def connect(path: str = "budget.db", user_id: int = 1) -> UserConnection:
    conn = sqlite3.connect(path, factory=UserConnection, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.user_id = user_id
    _migrate(conn)
    return conn


def _uid(conn) -> int:
    return getattr(conn, "user_id", 1)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ---------- accounts ----------
PBKDF2_ITERATIONS = 200_000
USERNAME_RULES = "3–20 letters, digits, . _ or -"


def _hash_password(password: str, salt: Optional[str] = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt),
                                 PBKDF2_ITERATIONS).hex()
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${digest}"


def _check_password(password: str, stored: str) -> bool:
    try:
        _, iters, salt, digest = stored.split("$")
        test = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt),
                                   int(iters)).hex()
    except ValueError:
        return False
    return hmac.compare_digest(test, digest)


def valid_username(username: str) -> bool:
    import re
    return bool(re.fullmatch(r"[A-Za-z0-9._-]{3,20}", username or ""))


def create_user(conn, username: str, password: str) -> int:
    """Returns the new user's id. Raises ValueError for a bad / taken username or
    a too-short password."""
    username = (username or "").strip()
    if not valid_username(username):
        raise ValueError("bad_username")
    if len(password or "") < 6:
        raise ValueError("short_password")
    try:
        cur = conn.execute("INSERT INTO users (username, pw_hash, created) VALUES (?,?,?)",
                           (username, _hash_password(password), _now()))
    except sqlite3.IntegrityError:
        raise ValueError("username_taken") from None
    conn.commit()
    return cur.lastrowid


def authenticate(conn, username: str, password: str) -> Optional[int]:
    row = conn.execute("SELECT id, pw_hash FROM users WHERE username = ?",
                       ((username or "").strip(),)).fetchone()
    if row and _check_password(password or "", row["pw_hash"]):
        return row["id"]
    # Same work even for unknown users, so timing doesn't reveal who has an account.
    _check_password(password or "", _hash_password("x"))
    return None


def username_of(conn, user_id: int) -> Optional[str]:
    row = conn.execute("SELECT username FROM users WHERE id = ?", (user_id,)).fetchone()
    return row["username"] if row else None


def all_user_ids(conn) -> list[int]:
    return [r["id"] for r in conn.execute("SELECT id FROM users ORDER BY id")]


def new_session(conn, user_id: int) -> str:
    token = secrets.token_urlsafe(24)
    conn.execute("INSERT INTO sessions (token, user_id, created) VALUES (?,?,?)",
                 (token, user_id, _now()))
    conn.commit()
    return token


def session_user(conn, token: Optional[str]) -> Optional[int]:
    if not token:
        return None
    row = conn.execute("SELECT user_id FROM sessions WHERE token = ?", (token,)).fetchone()
    return row["user_id"] if row else None


def end_session(conn, token: str) -> None:
    conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
    conn.commit()


# ---------- chat history ----------
def add_chat(conn, role: str, content: str) -> None:
    conn.execute("INSERT INTO chat_messages (user_id, role, content, created) VALUES (?,?,?,?)",
                 (_uid(conn), role, content, _now()))
    conn.commit()


def get_chat(conn, limit: int = 60) -> list[dict]:
    rows = conn.execute(
        "SELECT role, content FROM chat_messages WHERE user_id = ? ORDER BY id DESC LIMIT ?",
        (_uid(conn), limit)).fetchall()
    return [dict(r) for r in reversed(rows)]


def clear_chat(conn) -> None:
    conn.execute("DELETE FROM chat_messages WHERE user_id = ?", (_uid(conn),))
    conn.commit()


# ---------- expenses ----------
def add_expense(conn, amount: float, category: str, on: date,
                note: str = "", is_fixed: bool = False) -> int:
    cur = conn.execute(
        "INSERT INTO expenses (user_id, date, amount, category, note, is_fixed) "
        "VALUES (?,?,?,?,?,?)",
        (_uid(conn), on.isoformat(), amount, category, note, int(is_fixed)),
    )
    conn.commit()
    return cur.lastrowid


def get_expenses(conn, year: int, month: int) -> list[dict]:
    prefix = f"{year:04d}-{month:02d}-"
    rows = conn.execute(
        "SELECT * FROM expenses WHERE user_id = ? AND date LIKE ? ORDER BY date, id",
        (_uid(conn), prefix + "%"),
    ).fetchall()
    return [dict(r) for r in rows]


def day_total(conn, on: date) -> float:
    """Discretionary (non-fixed) spending on one day."""
    row = conn.execute("SELECT COALESCE(SUM(amount), 0) AS s FROM expenses "
                       "WHERE user_id = ? AND date = ? AND is_fixed = 0",
                       (_uid(conn), on.isoformat())).fetchone()
    return float(row["s"])


def set_fixed(conn, expense_id: int, is_fixed: bool) -> None:
    """Switch an expense between 'monthly payment' (fixed) and daily spending."""
    conn.execute("UPDATE expenses SET is_fixed = ? WHERE id = ? AND user_id = ?",
                 (int(is_fixed), expense_id, _uid(conn)))
    conn.commit()


def delete_expense(conn, expense_id: int) -> None:
    conn.execute("DELETE FROM expenses WHERE id = ? AND user_id = ?", (expense_id, _uid(conn)))
    conn.commit()


# ---------- ledger ----------
def add_ledger(conn, person: str, amount: float, direction: str,
               on: date, note: str = "") -> int:
    cur = conn.execute(
        "INSERT INTO ledger (user_id, date, person, amount, direction, note) "
        "VALUES (?,?,?,?,?,?)",
        (_uid(conn), on.isoformat(), person.strip().title(), amount, direction, note),
    )
    conn.commit()
    return cur.lastrowid


def ledger_balances(conn) -> dict[str, float]:
    """Net per person: positive = they owe me, negative = I owe them. Unsettled only."""
    rows = conn.execute(
        "SELECT person, direction, amount FROM ledger WHERE user_id = ? AND settled = 0",
        (_uid(conn),),
    ).fetchall()
    out: dict[str, float] = {}
    for r in rows:
        sign = 1 if r["direction"] == "owes_me" else -1
        out[r["person"]] = out.get(r["person"], 0.0) + sign * r["amount"]
    return {p: round(v, 2) for p, v in out.items() if abs(v) > 1e-9}


def settle_person(conn, person: str) -> None:
    conn.execute("UPDATE ledger SET settled = 1 WHERE user_id = ? AND person = ?",
                 (_uid(conn), person.strip().title()))
    conn.commit()


# ---------- settings (per user) ----------
def set_setting(conn, key: str, value) -> None:
    conn.execute(
        "INSERT INTO settings (user_id, key, value) VALUES (?, ?, ?) "
        "ON CONFLICT(user_id, key) DO UPDATE SET value = excluded.value",
        (_uid(conn), key, str(value)),
    )
    conn.commit()


def get_setting(conn, key: str, default: Optional[str] = None) -> Optional[str]:
    row = conn.execute("SELECT value FROM settings WHERE user_id = ? AND key = ?",
                       (_uid(conn), key)).fetchone()
    return row["value"] if row else default


# ---------- daily check-in ----------
def mark_day(conn, on: date, status: str) -> None:
    """status: 'spent' or 'zero'. 'spent' always wins over an earlier 'zero'."""
    conn.execute(
        "INSERT INTO daily_log (user_id, date, status) VALUES (?, ?, ?) "
        "ON CONFLICT(user_id, date) DO UPDATE SET status = CASE "
        "WHEN excluded.status = 'spent' THEN 'spent' ELSE daily_log.status END",
        (_uid(conn), on.isoformat(), status),
    )
    conn.commit()


def day_status(conn, on: date) -> Optional[str]:
    """'spent', 'zero' or None (not reported). Any expense that day counts as spent."""
    row = conn.execute("SELECT status FROM daily_log WHERE user_id = ? AND date = ?",
                       (_uid(conn), on.isoformat())).fetchone()
    if row:
        return row["status"]
    hit = conn.execute("SELECT 1 FROM expenses WHERE user_id = ? AND date = ? "
                       "AND is_fixed = 0 LIMIT 1", (_uid(conn), on.isoformat())).fetchone()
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
        "SELECT substr(date, 1, 7) AS ym FROM expenses WHERE user_id = ? UNION "
        "SELECT substr(date, 1, 7) FROM daily_log WHERE user_id = ?",
        (_uid(conn), _uid(conn)),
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
        "INSERT INTO learned_words (user_id, word, category, learned_on) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(user_id, word) DO UPDATE SET category = excluded.category",
        (_uid(conn), word.strip().lower(), category, on.isoformat()),
    )
    conn.commit()


def learned_words(conn) -> dict[str, str]:
    rows = conn.execute("SELECT word, category FROM learned_words WHERE user_id = ? "
                        "ORDER BY word", (_uid(conn),)).fetchall()
    return {r["word"]: r["category"] for r in rows}


def forget_word(conn, word: str) -> None:
    conn.execute("DELETE FROM learned_words WHERE user_id = ? AND word = ?",
                 (_uid(conn), word.strip().lower()))
    conn.commit()
