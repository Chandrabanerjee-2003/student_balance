"""Generate synthetic expense data for testing (reproducible)."""
import random
from datetime import date

import db

DAILY_PATTERNS = [
    ("food", "chai + samosa", 30, 80, 0.9),
    ("food", "canteen lunch", 60, 150, 0.5),
    ("travel", "auto", 40, 150, 0.4),
    ("fun", "movie / outing", 150, 500, 0.08),
    ("academics", "printouts", 20, 100, 0.12),
    ("shopping", "misc shopping", 100, 600, 0.06),
    ("subscriptions", "OTT / app", 99, 299, 0.02),
]


def seed(path: str, year: int, month: int, up_to_day: int,
         budget: float = 8000, fixed: tuple = (3000, 1500), rng_seed: int = 42) -> None:
    rng = random.Random(rng_seed)
    conn = db.connect(path)
    db.set_setting(conn, "month_budget", budget)
    db.add_expense(conn, fixed[0], "mess", date(year, month, 1), "mess fees", is_fixed=True)
    db.add_expense(conn, fixed[1], "fees", date(year, month, 1), "hostel fees", is_fixed=True)
    for day in range(1, up_to_day + 1):
        for cat, note, lo, hi, p in DAILY_PATTERNS:
            if rng.random() < p:
                db.add_expense(conn, round(rng.uniform(lo, hi) / 10) * 10, cat,
                               date(year, month, day), note)
    conn.close()


if __name__ == "__main__":
    t = date.today()
    seed("budget.db", t.year, t.month, t.day)
    print("Seeded budget.db")
