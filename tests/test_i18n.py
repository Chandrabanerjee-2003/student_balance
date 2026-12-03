import json
from datetime import date

import pytest
from langchain_core.messages import AIMessage

import db
import i18n
from graph import build_graph, chat, classify, zero_day_offset
from tests.test_graph import FakeLLM

T = date(2026, 12, 10)

# A tiny fake Bengali catalog (what the LLM would produce), for routing tests.
BN = {**i18n.EN, "kw_zero": "0|কিছু না|কিছুই না", "kw_yesterday": "গতকাল|কাল",
      "kw_report": "রিপোর্ট|এই মাসে", "kw_language": "ভাষা|language",
      "zero_noted_today": "নোট ✅ আজ ₹0 খরচ। দারুণ! 🎉",
      "budget_set": "এই মাসের বাজেট {amount} সেট হলো।"}


@pytest.fixture
def locale_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(i18n, "LOCALE_DIR", tmp_path / "locales")
    i18n._cache.clear()
    yield tmp_path / "locales"
    i18n._cache.clear()


def test_28_languages_and_menu():
    assert len(i18n.LANGUAGES) == 28
    assert len({c for c, _, _ in i18n.LANGUAGES}) == 28
    menu = i18n.language_menu()
    assert "1. English" in menu and "28. Kokborok" in menu and "7. Tamil" in menu
    assert all(ch.isascii() for ch in menu if ch.isalpha())          # English letters only


def test_hinglish_has_every_key_and_placeholders_match():
    import re
    ph = re.compile(r"\{(\w+)\}")
    for k, v in i18n.HINGLISH.items():
        assert set(ph.findall(v)) == set(ph.findall(i18n.EN[k])), k


@pytest.mark.parametrize("text,code", [("7", "ta"), ("tamil", "ta"), ("தமிழ்", "ta"),
                                       ("Bengali", "bn"), ("৪", "bn"), ("29", None), ("hi", "hi")])
def test_match_language(text, code):
    assert i18n.match_language(text) == code


def test_normalize_digits():
    assert i18n.normalize_digits("চা ২০, অটো ৬০") == "চা 20, অটো 60"
    assert i18n.normalize_digits("चाय २०") == "चाय 20"
    assert i18n.normalize_digits("டீ ௨௦") == "டீ 20"


def test_missing_translation_falls_back_to_english(locale_dir):
    assert i18n.t("cancelled", "ta") == i18n.EN["cancelled"]


def test_broken_placeholder_falls_back(locale_dir):
    locale_dir.mkdir()
    (locale_dir / "bn.json").write_text(json.dumps({"budget_set": "বাজেট {oops}"}), "utf-8")
    assert i18n.t("budget_set", "bn", amount="₹8,000") == "This month's budget is set to ₹8,000."


def test_ensure_locale_validates_and_saves(locale_dir):
    class TL:
        def invoke(self, messages):
            out = {k: f"[bn] {v}" for k, v in i18n.EN.items()}
            out["budget_set"] = "বাজেট সেট"          # dropped {amount} -> must be rejected
            return AIMessage(content="```json\n" + json.dumps(out, ensure_ascii=False) + "\n```")
    assert i18n.ensure_locale("bn", llm=TL())
    saved = json.loads((locale_dir / "bn.json").read_text("utf-8"))
    assert "budget_set" not in saved and saved["cancelled"].startswith("[bn]")
    assert i18n.t("budget_set", "bn", amount="₹1") == "This month's budget is set to ₹1."


def test_ensure_locale_rejects_garbage(locale_dir):
    class Bad:
        def invoke(self, messages):
            return AIMessage(content="sorry, I can't")
    assert not i18n.ensure_locale("bn", llm=Bad())
    assert not (locale_dir / "bn.json").exists()


def test_bengali_routing(locale_dir):
    locale_dir.mkdir()
    (locale_dir / "bn.json").write_text(json.dumps(BN, ensure_ascii=False), "utf-8")
    assert zero_day_offset("কিছু না", "bn") == 0
    assert zero_day_offset("গতকাল কিছু না", "bn") == -1
    assert classify("এই মাসে", "bn") == "report"
    assert classify("ভাষা", "bn") == "language_menu"
    assert classify("0", "bn") == "zero_day"               # universal


def test_language_flow_in_graph(tmp_path, locale_dir):
    locale_dir.mkdir()
    (locale_dir / "bn.json").write_text(json.dumps(BN, ensure_ascii=False), "utf-8")
    path, app, llm = str(tmp_path / "t.db"), build_graph(), FakeLLM({})
    run = lambda txt: chat(app, txt, thread_id="x", db_path=path, today=T, llm=llm)["reply"]
    assert "28." in run("language")
    assert "Bengali" in run("4")                             # Bengali chosen
    assert db.get_setting(db.connect(path), "language") == "bn"
    assert run("budget ৮০০০") == "এই মাসের বাজেট ₹8,000 সেট হলো।"   # Bengali digits work
    assert run("কিছু না").startswith("নোট ✅")
    # numbers are no longer menu choices once a language is set
    assert "Bengali" not in run("4")

