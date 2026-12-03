"""LangGraph state schema for the student budget agent."""
from typing import Literal, Optional, TypedDict

Intent = Literal["add_expense", "ask_question", "report", "ledger", "set_budget", "zero_day",
                 "language_menu", "choose_language"]

CATEGORIES = [
    "food",        # mess extras, chai, snacks, eating out
    "travel",      # auto, cab, bus, train
    "subscriptions",
    "academics",   # books, printouts, course fees
    "shopping",
    "fun",         # movies, fests, trips
    "health",
    "mess",        # fixed: mess fees
    "fees",        # fixed: hostel / tuition
    "other",
]

# Categories treated as fixed (not part of day-to-day discretionary burn)
FIXED_CATEGORIES = {"mess", "fees"}

# Monthly payments: paid once a month, so they must not inflate the daily spending rate.
# (A ₹1,000 gym fee on day 3 would otherwise look like "₹333 a day".)
MONTHLY_CATEGORIES = FIXED_CATEGORIES | {"subscriptions"}
MONTHLY_WORDS = {
    "gym", "rent", "pg", "membership", "netflix", "spotify", "prime", "hotstar", "youtube",
    "subscription", "wifi", "wi-fi", "broadband", "recharge", "emi", "insurance",
    "coaching", "tuition", "hostel", "mess", "fees", "fee", "monthly",
}
_MONTHLY_PHRASES = ("per month", "every month", "a month", "/month", "/mo", "mahine ka", "har mahine")


def is_monthly(category: str, note: str | None) -> bool:
    """True for mess/fees/subscriptions and notes like 'gym', 'rent', 'yoga class monthly'."""
    import re
    if category in MONTHLY_CATEGORIES:
        return True
    n = (note or "").lower()
    return (any(w in MONTHLY_WORDS for w in re.split(r"[^a-z\-]+", n))
            or any(p in n for p in _MONTHLY_PHRASES))


class BudgetState(TypedDict, total=False):
    user_input: str
    intent: Intent
    parsed: Optional[dict]            # {amount, category, date, note, shared_with}
    needs_clarification: bool
    clarification_q: Optional[str]
    lang: str                         # i18n language code for replies
    clarify_kind: Optional[str]       # validator message key, e.g. "v_confirm_large"
    confirmed: bool                   # user said haan to a large-amount check
    cancelled: bool                   # user said nahi -> nothing saved
    saved: Optional[list]             # human-readable lines of what was saved
    month_budget: float
    spent_so_far: float
    forecast: Optional[dict]          # output of forecast.forecast_month
    advice: Optional[str]
    reply: str
