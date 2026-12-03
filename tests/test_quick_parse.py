import pytest

from nodes.parser import quick_parse


@pytest.mark.parametrize("text,expected", [
    ("tea-100", [(100, "food")]),
    ("chai 20, auto 100", [(20, "food"), (100, "travel")]),
    ("chai 20,auto 100", [(20, "food"), (100, "travel")]),
    ("40 samosa", [(40, "food")]),
    ("netflix ₹199", [(199, "subscriptions")]),
    ("xerox 30 aur auto 50", [(30, "academics"), (50, "travel")]),
    ("mess 3000", [(3000, "mess")]),
    ("canteen lunch 90", [(90, "food")]),
])
def test_simple(text, expected):
    got = [(i.amount, i.category) for i in quick_parse(text).items]
    assert got == expected


@pytest.mark.parametrize("text", [
    "Riya ko 300 diye",            # ledger -> LLM
    "kal chai 20",                 # date -> LLM
    "pizza 600 half half",         # split -> LLM
    "chai pi",                     # no amount -> LLM
    "gift 500",                    # unknown item -> LLM
    "canteen mein lunch kiya 90 ka",  # free sentence -> LLM
])
def test_falls_back_to_llm(text):
    assert quick_parse(text) is None


def test_eval_regressions():
    assert quick_parse("1.5k ka jacket") is None
    assert quick_parse("mess mein extra egg 20") is None   # 'egg' unknown, mess not exact
    assert quick_parse("mess 3000").items[0].category == "mess"


@pytest.mark.parametrize("text,cat", [
    ("samosaa 20", "food"), ("coffe 40", "food"), ("lunchh 90", "food"),
    ("pizzza 300", "food"), ("rapdo 80", "travel"), ("notebok 60", "academics"),
])
def test_typos_matched(text, cat):
    assert quick_parse(text).items[0].category == cat


@pytest.mark.parametrize("text", ["boots 900", "retro 50", "mess 30x", "ciggerate 34"])
def test_no_false_typo_match(text):
    assert quick_parse(text) is None


def test_learned_words_used():
    assert quick_parse("ciggerate 34") is None
    r = quick_parse("ciggerate 34, chai 20", learned={"ciggerate": "other"})
    assert [(i.category, i.amount) for i in r.items] == [("other", 34), ("food", 20)]
    # typo of a learned word also works
    assert quick_parse("ciggerates 10", learned={"ciggerate": "other"}).items[0].category == "other"


def test_learnable():
    from nodes.parser import learnable, vocabulary
    v = vocabulary()
    assert learnable("ciggerate", "ciggerate-34,lunch-200", v) == "ciggerate"
    assert learnable("chai", "chai 20", v) is None                       # already known
    assert learnable("cigarette", "ciggerate-34", v) is None             # LLM's spelling, not typed
    assert learnable("riya ko", "riya ko 300", v) is None                # names / ledger words
    assert learnable("gift 2", "gift 2 500", v) is None                  # digits
    assert learnable("चाय", "चाय 20", v) is None                         # non-Latin: skipped
    assert learnable("a very long note here", "a very long note here 50", v) is None
