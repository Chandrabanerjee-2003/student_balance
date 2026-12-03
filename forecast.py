"""Month-end forecast. Pure Python on purpose: numbers must never come from an LLM."""
import calendar
from datetime import date, timedelta


def forecast_month(expenses: list[dict], month_budget: float, today: date) -> dict:
    """
    expenses: rows for the current month, each with 'amount', 'is_fixed', 'category'.
    month_budget: total money available for the month.
    Fixed expenses (mess, fees) are subtracted from the budget first; the burn rate
    is computed only on discretionary spending.
    """
    days_in_month = calendar.monthrange(today.year, today.month)[1]
    days_elapsed = max(today.day, 1)
    days_left = days_in_month - today.day

    fixed_total = sum(e["amount"] for e in expenses if e["is_fixed"])
    disc_spent = sum(e["amount"] for e in expenses if not e["is_fixed"])
    total_spent = fixed_total + disc_spent

    disc_budget = month_budget - fixed_total
    daily_burn = disc_spent / days_elapsed
    projected_disc = daily_burn * days_in_month
    projected_total = fixed_total + projected_disc

    remaining = disc_budget - disc_spent
    shortfall_date = None
    if remaining <= 0 and disc_spent > 0:
        shortfall_date = today                      # already out of money
    elif daily_burn > 0:
        days_until_empty = remaining / daily_burn
        if days_until_empty < days_left:
            shortfall_date = today + timedelta(days=int(days_until_empty))

    safe_daily = remaining / days_left if days_left > 0 else remaining

    if days_elapsed < 5:
        confidence = "low"
    elif days_elapsed < 12:
        confidence = "medium"
    else:
        confidence = "high"

    return {
        "days_elapsed": days_elapsed,
        "days_left": days_left,
        "fixed_total": round(fixed_total, 2),
        "discretionary_spent": round(disc_spent, 2),
        "total_spent": round(total_spent, 2),
        "discretionary_budget": round(disc_budget, 2),
        "remaining_discretionary": round(remaining, 2),
        "daily_burn": round(daily_burn, 2),
        "safe_daily_spend": round(max(safe_daily, 0.0), 2),
        "projected_total": round(projected_total, 2),
        "projected_overshoot": round(max(projected_total - month_budget, 0.0), 2),
        "shortfall_date": shortfall_date.isoformat() if shortfall_date else None,
        "confidence": confidence,
    }


def category_breakdown(expenses: list[dict]) -> dict[str, float]:
    out: dict[str, float] = {}
    for e in expenses:
        out[e["category"]] = out.get(e["category"], 0.0) + e["amount"]
    return {k: round(v, 2) for k, v in sorted(out.items(), key=lambda kv: -kv[1])}


def what_if(fc: dict, amount: float) -> dict:
    """Effect of spending `amount` today on the rest of the month (pure code)."""
    remaining_after = fc["remaining_discretionary"] - amount
    days = fc["days_left"]
    safe_after = remaining_after / days if days > 0 else remaining_after
    return {
        "purchase_amount": round(amount, 2),
        "remaining_after_purchase": round(remaining_after, 2),
        "safe_daily_after_purchase": round(max(safe_after, 0.0), 2),
        "safe_daily_drop": round(fc["safe_daily_spend"] - max(safe_after, 0.0), 2),
        "affordable": remaining_after >= 0,
        # Comfortable = still leaves at least half of today's safe daily amount.
        "comfortable": safe_after >= 0.5 * fc["safe_daily_spend"],
    }
