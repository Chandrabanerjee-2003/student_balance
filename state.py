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
