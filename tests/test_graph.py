"""End-to-end graph tests with a fake LLM (no API key, no network)."""
from datetime import date

import pytest
from langchain_core.messages import AIMessage

import db
from graph import build_graph, chat, classify
from nodes.parser import ParsedItem, ParseResult

T = date(2026, 12, 10)


class FakeLLM:
    """parses: dict of user_input -> list[ParsedItem kwargs]; advice text is fixed."""

    def __init__(self, parses: dict):
        self.parses = parses
        self.advice_calls = 0

    def with_structured_output(self, schema):
        outer = self

        class _S:
            def invoke(self, messages):
                text = messages[-1][1]
                return ParseResult(items=[ParsedItem(**kw) for kw in outer.parses[text]])
        return _S()

    def invoke(self, messages):
        self.advice_calls += 1
        return AIMessage(content="Sab theek chal raha hai.")


def exp(amount, category="food", note="", **kw):
    return {"kind": "expense", "amount": amount, "category": category, "note": note, **kw}


@pytest.fixture
def env(tmp_path):
    path = str(tmp_path / "t.db")
    app = build_graph()
    return app, path


def run(app, path, llm, text, resume=False, thread="t1"):
    return chat(app, text, thread_id=thread, resume=resume, db_path=path, today=T, llm=llm,
                lang="hinglish")


@pytest.mark.parametrize("text,intent", [
    ("chai 20, auto 60", "add_expense"),
    ("budget 8000", "set_budget"),
    ("report", "report"),
    ("is mahine kitna kharch hua", "report"),
    ("kya main 500 ka jacket le sakta hoon?", "ask_question"),
    ("udhaar kitna hai", "ledger"),
    ("Riya se settle", "ledger"),
    ("Riya ko 300 diye", "add_expense"),
])
def test_classify(text, intent):
    assert classify(text) == intent


def test_add_expense_saves_and_forecasts(env):
    app, path = env
    llm = FakeLLM({"chai 20, auto 60": [exp(20, note="chai"), exp(60, "travel", "auto")]})
    run(app, path, llm, "budget 8000")
    r = run(app, path, llm, "chai 20, auto 60")
    assert not r["waiting"]
    assert "₹20 food" in r["reply"] and "safe" in r["reply"]
    assert llm.advice_calls == 0                       # logging doesn't call the LLM
    conn = db.connect(path)
    assert sum(e["amount"] for e in db.get_expenses(conn, 2026, 12)) == 80


def test_no_budget_prompts_to_set(env):
    app, path = env
    llm = FakeLLM({"chai 20": [exp(20)]})
    assert "budget 8000" in run(app, path, llm, "chai 20")["reply"]


def test_missing_amount_interrupt_then_reparse(env):
    app, path = env
    llm = FakeLLM({
        "chai pi": [exp(None, note="chai")],
        "chai pi\n(follow-up) 25": [exp(25, note="chai")],
    })
    r = run(app, path, llm, "chai pi")
    assert r["waiting"] and "kitne" in r["reply"]
    r = run(app, path, llm, "25", resume=True)
    assert not r["waiting"] and "₹25" in r["reply"]


def test_large_amount_confirm_yes_and_no(env):
    app, path = env
    llm = FakeLLM({"jacket 3000": [exp(3000, "shopping", "jacket")]})
    r = run(app, path, llm, "jacket 3000")
    assert r["waiting"] and "Confirm" in r["reply"]
    r = run(app, path, llm, "haan", resume=True)
    assert "₹3,000 shopping" in r["reply"]

    r = run(app, path, llm, "jacket 3000", thread="t2")
    r = run(app, path, llm, "nahi", resume=True, thread="t2")
    assert "save nahi" in r["reply"]
    conn = db.connect(path)
    assert len(db.get_expenses(conn, 2026, 12)) == 1


def test_split_and_ledger(env):
    app, path = env
    llm = FakeLLM({
        "pizza 600 Riya ke saath half half": [exp(600, note="pizza", split_with=2, person="riya")],
        "Aman se 200 liye": [{"kind": "borrowed", "amount": 200, "category": "other",
                             "note": "", "person": "Aman"}],
    })
    r = run(app, path, llm, "pizza 600 Riya ke saath half half")
    assert "₹300 food" in r["reply"] and "Riya owes you ₹300" in r["reply"]
    run(app, path, llm, "Aman se 200 liye")
    r = run(app, path, llm, "udhaar kitna hai")
    assert "Riya owes you ₹300" in r["reply"] and "You owe Aman ₹200" in r["reply"]
    run(app, path, llm, "Riya se settle")
    assert "Riya" not in run(app, path, llm, "udhaar kitna hai")["reply"]


def test_question_uses_llm_advice(env):
    app, path = env
    llm = FakeLLM({})
    run(app, path, llm, "budget 8000")
    r = run(app, path, llm, "kya main movie ja sakta hoon?")
    assert r["reply"] == "Sab theek chal raha hai." and llm.advice_calls == 1


class QuotaLLM(FakeLLM):
    def with_structured_output(self, schema):
        class _S:
            def invoke(self, messages):
                raise RuntimeError("429 RESOURCE_EXHAUSTED quota")
        return _S()

    def invoke(self, messages):
        raise RuntimeError("429 RESOURCE_EXHAUSTED quota")


def test_quota_exhausted_does_not_crash(env):
    app, path = env
    llm = QuotaLLM({})
    run(app, path, llm, "budget 700")
    assert "quota" in run(app, path, llm, "Riya ko 300 diye")["reply"]
    assert "₹100 food" in run(app, path, llm, "tea-100")["reply"]       # no LLM needed
    assert "₹100" in run(app, path, llm, "report")["reply"]             # template fallback


def test_question_amount():
    from graph import question_amount
    assert question_amount("kya main 500 ka jacket le sakta hoon?") == 500
    assert question_amount("1.5k ka phone case?") == 1500
    assert question_amount("kya main movie ja sakta hoon?") is None


def test_affordability_fallback_without_llm(env):
    app, path = env
    llm = QuotaLLM({})
    run(app, path, llm, "budget 8000")
    r = run(app, path, llm, "kya main 500 ka jacket le sakta hoon?")["reply"]
    assert r.startswith("Haan") and "₹500 ke baad" in r
    r = run(app, path, llm, "kya main 9000 ka phone le sakta hoon?")["reply"]
    assert r.startswith("Abhi mat lo")


@pytest.mark.parametrize("text", ["0", "aaj 0", "kuch nahi", "aaj kuch nahi kharcha",
                                  "nothing spent", "zero"])
def test_zero_day_classified(text):
    assert classify(text) == "zero_day"


def test_zero_day_flow(env):
    app, path = env
    llm = FakeLLM({})
    assert "₹0" in run(app, path, llm, "0")["reply"]
    assert "Kal ₹0" in run(app, path, llm, "kal kuch nahi")["reply"]
    run(app, path, llm, "chai 20")
    conn = db.connect(path)
    assert db.day_status(conn, T) == "spent"
    assert "pehle se" in run(app, path, llm, "0")["reply"]     # don't overwrite a spent day


@pytest.mark.parametrize("text,expected", [
    ("3 dec chai 20", (date(2026, 12, 3), "chai 20")),
    ("dec 3: 0", (date(2026, 12, 3), "0")),
    ("1st december ko auto 60", (date(2026, 12, 1), "auto 60")),
    ("3/12 xerox 30", (date(2026, 12, 3), "xerox 30")),
    ("25 nov 0", (date(2026, 11, 25), "0")),
    ("20 dec chai 20", (date(2025, 12, 20), "chai 20")),   # after today -> last year
    ("20 chai", (None, "20 chai")),                        # not a month
    ("1.5k ka jacket", (None, "1.5k ka jacket")),
    ("tea-100", (None, "tea-100")),
    ("31 feb chai 20", (None, "31 feb chai 20")),          # invalid date
])
def test_split_date_prefix(text, expected):
    from graph import split_date_prefix
    assert split_date_prefix(text, T) == expected


def test_fill_past_days(env):
    app, path = env
    llm = FakeLLM({})
    run(app, path, llm, "budget 8000")
    r = run(app, path, llm, "3 dec chai 20, auto 60")              # no LLM needed
    assert "₹20 food" in r["reply"] and not r["waiting"]
    assert "4 Dec" in run(app, path, llm, "4 dec 0")["reply"]
    conn = db.connect(path)
    assert db.day_status(conn, date(2026, 12, 3)) == "spent"
    assert db.day_status(conn, date(2026, 12, 4)) == "zero"
    assert [e["date"] for e in db.get_expenses(conn, 2026, 12)] == ["2026-12-03"] * 2
    assert "pehle se" in run(app, path, llm, "3 dec 0")["reply"]


def test_old_date_yes_saves_instead_of_looping(env):
    app, path = env
    llm = FakeLLM({})
    run(app, path, llm, "budget 8000")
    r = run(app, path, llm, "25 nov chai 20")                      # >7 days before 10 Dec
    assert r["waiting"] and "purana" in r["reply"]
    r = run(app, path, llm, "haan", resume=True)
    assert not r["waiting"] and "₹20 food" in r["reply"]
    assert db.get_expenses(db.connect(path), 2026, 11)[0]["amount"] == 20


def test_retired_model_message():
    from graph import llm_error_reply

    class GoogleModelNotFoundError(Exception):
        pass
    msg = llm_error_reply(GoogleModelNotFoundError("404 NOT_FOUND no longer available"), "en")
    assert "GEMINI_MODEL" in msg and "gemini-3.5-flash-lite" in msg


def test_new_word_learned_then_no_llm(env):
    app, path = env
    llm = FakeLLM({"ciggerate-34,lunch-200": [exp(34, "other", "ciggerate"), exp(200, note="lunch")]})
    run(app, path, llm, "budget 8000")
    run(app, path, llm, "ciggerate-34,lunch-200")                    # LLM used once
    assert db.learned_words(db.connect(path)) == {"ciggerate": "other"}

    class NoLLM(FakeLLM):
        def with_structured_output(self, schema):
            raise AssertionError("LLM should not be called for a learned word")
    r = run(app, path, NoLLM({}), "ciggerate 20, samosaa 15")      # learned + typo: no LLM
    assert "₹20 other" in r["reply"] and "₹15 food" in r["reply"]


def test_english_is_default_and_has_no_hinglish(env):
    """No language chosen -> plain English replies (no 'kiya', 'kal', 'udhaar' ...)."""
    import re
    app, path = env

    class EnglishLLM(FakeLLM):
        def invoke(self, messages):
            assert "simple, casual English" in messages[0][1]    # advice asked in English
            return AIMessage(content="You're on track this month.")
    llm = EnglishLLM({})
    say = lambda txt: chat(app, txt, thread_id="en", db_path=path, today=T, llm=llm)["reply"]
    replies = [say("budget 8000"), say("tea 20, auto 60"), say("yesterday tea 10"),
               say("day before yesterday 0"), say("who owes"), say("report")]
    assert replies[1].startswith("Saved: ₹20 food (tea)")
    assert "₹0 spent on" in replies[3] or "yesterday" in replies[3]
    hinglish = re.compile(r"\b(kiya|kal|aaj|udhaar|hai|nahi|roz|bache|kharch\w*|tak)\b", re.I)
    for r in replies:
        assert not hinglish.search(r), r
    conn = db.connect(path)
    assert db.day_status(conn, date(2026, 12, 9)) == "spent"      # 'yesterday tea 10'
    assert db.day_status(conn, date(2026, 12, 8)) == "zero"


def test_english_ui_strings_have_no_hindi_words():
    import re
    import i18n
    bad = re.compile(r"\b(chai|kal|udhaar|udhar|aaj|kitna|haan|nahi|hisaab|bhejo|kiya|hai)\b", re.I)
    for k, v in i18n.EN.items():
        if not k.startswith("kw_"):                 # kw_* are words we UNDERSTAND, not show
            assert not bad.search(v), (k, v)
            assert all(ch.isascii() for ch in v if ch.isalpha()), (k, v)


def test_monthly_payments_saved_as_fixed(env):
    app, path = env
    llm = FakeLLM({"yoga class 800 monthly": [exp(800, "fun", "yoga class")]})
    say = lambda txt: chat(app, txt, thread_id="m", db_path=path, today=T, llm=llm)["reply"]
    say("budget 8000")
    assert "monthly payment" in say("gym 1000, tea 20")
    assert "monthly payment" in say("yoga class 800 monthly")
    rows = {e["note"]: e["is_fixed"] for e in db.get_expenses(db.connect(path), 2026, 12)}
    assert rows == {"gym": 1, "tea": 0, "yoga class": 1}


def test_toggle_fixed(tmp_path):
    c = db.connect(str(tmp_path / "t.db"))
    eid = db.add_expense(c, 1000, "health", T, "gym")
    db.set_fixed(c, eid, True)
    assert db.get_expenses(c, 2026, 12)[0]["is_fixed"] == 1
    other = db.connect(str(tmp_path / "t.db"), user_id=2)
    db.set_fixed(other, eid, False)                    # another student can't change it
    assert db.get_expenses(c, 2026, 12)[0]["is_fixed"] == 1
