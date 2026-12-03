"""Validator node: pure code. Decides if we must ask the user before saving."""
from datetime import date, timedelta

from i18n import DEFAULT_LANG, t

LARGE_AMOUNT = 2000          # single discretionary item above this gets a confirm
MAX_BACKDATE_DAYS = 7


def check_items(items: list[dict], today: date,
                confirmed: bool = False) -> tuple[str, dict] | None:
    """Return (message_key, format_args) for the first problem, or None if all good.
    confirmed=True skips the yes/no checks (large amount, old date): user already said yes."""
    if not items:
        return "v_no_items", {}

    for it in items:
        label = it.get("note") or it.get("category")
        if it.get("amount") is None:
            return "v_ask_amount", {"label": label}
        if it["amount"] <= 0:
            return "v_bad_amount", {"label": label}
        if it.get("kind") in ("lent", "borrowed") and not it.get("person"):
            return "v_who", {"amount": f"{it['amount']:.0f}"}
        if (not confirmed and it.get("kind") == "expense" and it["amount"] > LARGE_AMOUNT
                and it.get("category") not in ("mess", "fees")):
            return "v_confirm_large", {"label": label, "amount": f"₹{it['amount']:,.0f}"}
        d = date.fromisoformat(it["date"])
        if d > today:
            return "v_future", {"label": label}
        if not confirmed and d < today - timedelta(days=MAX_BACKDATE_DAYS):
            return "v_old", {"label": label}
    return None


def validate_items(items: list[dict], today: date, confirmed: bool = False,
                   lang: str = DEFAULT_LANG) -> tuple[bool, str | None]:
    problem = check_items(items, today, confirmed)
    if problem is None:
        return False, None
    key, kw = problem
    return True, t(key, lang, **kw)


def validator_node(state: dict, today: date | None = None) -> dict:
    lang = state.get("lang", DEFAULT_LANG)
    problem = check_items(state["parsed"]["items"], today or date.today(),
                          confirmed=state.get("confirmed", False))
    if problem is None:
        return {"needs_clarification": False, "clarification_q": None, "clarify_kind": None}
    key, kw = problem
    return {"needs_clarification": True, "clarification_q": t(key, lang, **kw),
            "clarify_kind": key}
