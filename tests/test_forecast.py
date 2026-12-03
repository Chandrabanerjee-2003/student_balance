from datetime import date

from forecast import category_breakdown, forecast_month


def ex(amount, cat="food", fixed=False):
    return {"amount": amount, "category": cat, "is_fixed": fixed}


def test_basic_projection():
    # 10 days in, Nov (30 days): 1000 discretionary spent -> 100/day -> 3000 projected
    exps = [ex(3000, "mess", True), ex(1000)]
    f = forecast_month(exps, month_budget=8000, today=date(2026, 11, 10))
    assert f["daily_burn"] == 100.0
    assert f["projected_total"] == 3000 + 3000
    assert f["projected_overshoot"] == 0
    assert f["shortfall_date"] is None


def test_shortfall_date_predicted():
    # budget 5000, fixed 3000 -> 2000 discretionary. Burn 200/day after 5 days (1000 spent)
    exps = [ex(3000, "mess", True), ex(1000)]
    f = forecast_month(exps, month_budget=5000, today=date(2026, 11, 5))
    assert f["remaining_discretionary"] == 1000
    assert f["shortfall_date"] == "2026-11-10"   # 1000 / 200 = 5 more days
    assert f["projected_overshoot"] > 0


def test_already_out_of_money():
    exps = [ex(3000, "mess", True), ex(2500)]
    f = forecast_month(exps, month_budget=5000, today=date(2026, 11, 12))
    assert f["shortfall_date"] == "2026-11-12"
    assert f["safe_daily_spend"] == 0.0


def test_no_spending_no_crash():
    f = forecast_month([], month_budget=5000, today=date(2026, 11, 1))
    assert f["daily_burn"] == 0
    assert f["shortfall_date"] is None
    assert f["confidence"] == "low"


def test_last_day_of_month():
    f = forecast_month([ex(500)], month_budget=5000, today=date(2026, 11, 30))
    assert f["days_left"] == 0
    assert f["safe_daily_spend"] == f["remaining_discretionary"]


def test_confidence_levels():
    e = [ex(100)]
    assert forecast_month(e, 5000, date(2026, 11, 3))["confidence"] == "low"
    assert forecast_month(e, 5000, date(2026, 11, 8))["confidence"] == "medium"
    assert forecast_month(e, 5000, date(2026, 11, 20))["confidence"] == "high"


def test_category_breakdown_sorted():
    b = category_breakdown([ex(50, "food"), ex(300, "travel"), ex(70, "food")])
    assert list(b) == ["travel", "food"]
    assert b["food"] == 120


def test_what_if():
    from forecast import what_if
    fc = {"remaining_discretionary": 1000, "days_left": 10, "safe_daily_spend": 100}
    w = what_if(fc, 400)
    assert w["remaining_after_purchase"] == 600 and w["safe_daily_after_purchase"] == 60
    assert w["affordable"] and w["comfortable"]
    w = what_if(fc, 1200)
    assert not w["affordable"] and w["safe_daily_after_purchase"] == 0
