from datetime import date

from nodes.validator import validate_items

T = date(2026, 12, 2)


def item(**kw):
    base = {"kind": "expense", "amount": 40, "category": "food", "note": "chai",
            "date": T.isoformat(), "person": None}
    base.update(kw)
    return base


def test_ok():
    assert validate_items([item()], T) == (False, None)


def test_empty():
    assert validate_items([], T)[0] is True


def test_missing_amount():
    needs, q = validate_items([item(amount=None)], T)
    assert needs and "How much" in q
    assert "kitne" in validate_items([item(amount=None)], T, lang="hinglish")[1]


def test_lent_without_person():
    assert validate_items([item(kind="lent", person=None)], T)[0] is True


def test_large_amount_confirm_but_not_for_fees():
    assert validate_items([item(amount=5000, category="shopping")], T)[0] is True
    assert validate_items([item(amount=5000, category="fees")], T)[0] is False


def test_future_and_old_dates():
    assert validate_items([item(date="2026-12-05")], T)[0] is True
    assert validate_items([item(date="2026-11-01")], T)[0] is True
