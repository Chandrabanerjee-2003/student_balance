"""LangGraph wiring for the student budget agent.

Flow:
    router ─┬─ add_expense ─> parser ─> validator ─┬─> save ─> forecast ─> advice ─> END
            │                    ^                  └─> clarify (interrupt)
            │                    └──────── re-parse with answer ┘   (or back to validator / END)
            ├─ ask_question / report ─> forecast ─> advice ─> END
            ├─ ledger ─> ledger ─> END
            ├─ set_budget / zero_day ─> END
            └─ language_menu / choose_language ─> END

Language: the user's choice is stored in settings ("language"); every reply is built
from i18n catalogs, and the LLM advice is written in that language.

Runtime config (config["configurable"]):
    thread_id  required (checkpointer is needed for clarification interrupts)
    db_path    sqlite file, default "budget.db"
    user_id    which student's data to use (default 1); also put it in thread_id
    today      datetime.date override (tests)
    llm        chat model override (tests); default llm.get_llm()
    lang       language override (tests); default = saved setting or Hinglish
"""
import json
import re
from datetime import date

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

import db
from forecast import category_breakdown, forecast_month, what_if
import i18n
from i18n import t, words
from nodes.parser import learnable, parse_text, quick_parse, to_records, vocabulary
from nodes.validator import validator_node
from state import BudgetState, is_monthly


# ---------- helpers ----------
def _cfg(config: RunnableConfig) -> dict:
    return (config or {}).get("configurable", {})


def _today(config) -> date:
    return _cfg(config).get("today") or date.today()


def _conn(config):
    return db.connect(_cfg(config).get("db_path", "budget.db"),
                      user_id=_cfg(config).get("user_id", 1))


def _llm(config):
    llm = _cfg(config).get("llm")
    if llm is None:
        from llm import get_llm
        llm = get_llm()
    return llm


def _rs(x: float) -> str:
    return f"₹{x:,.0f}"


def _lang_of(config) -> str:
    if _cfg(config).get("lang"):
        return _cfg(config)["lang"]
    conn = _conn(config)
    try:
        return i18n.get_lang(conn) or i18n.DEFAULT_LANG
    finally:
        conn.close()


def _cat(category: str, lang: str) -> str:
    return t(f"cat_{category}", lang) if f"cat_{category}" in i18n.EN else category


# ---------- router (pure code: cheap, predictable, testable) ----------
QUESTION_START = ("kya ", "kaise ", "kitna ", "kitne ", "kab ", "can i", "should i",
                  "how ", "what ", "am i", "will i")


_ZERO = re.compile(
    r"^(?P<day>aaj|today|kal|yesterday)?\s*(?:ka|ki|ke)?\s*(?:hisaab|kharcha|kharch)?\s*[:\-]?\s*"
    r"(?:₹\s*)?(?:0+|zero|nil|nothing|none|kuch\s*(?:bhi\s*)?nahi|kuchh\s*nahi|"
    r"koi\s*kharcha\s*nahi|no\s*spend(?:ing)?|nothing\s*spent)"
    r"(?:\s*(?:rs|rupees|kharcha|kharch|spent|hua|kiya|ka|today|aaj|kal|yesterday))*\s*[.!]*$",
    re.I)


def _has(text: str, ws: list[str]) -> bool:
    """Whole-word match for Latin words, substring match for other scripts."""
    for w in ws:
        if w.isascii():
            if re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", text):
                return True
        elif w in text:
            return True
    return False


def zero_day_offset(text: str, lang: str = i18n.DEFAULT_LANG):
    """'0', 'aaj kuch nahi', 'kal 0', 'আজ ০' -> day offset (0 or -1); otherwise None."""
    s = text.strip().lower()
    yesterday = _has(s, words("kw_yesterday", lang))
    if _ZERO.match(s):
        return -1 if yesterday else 0
    # Other languages: whole message is a "nothing" word, optionally with yesterday/today.
    rest = s
    for w in sorted(words("kw_yesterday", lang), key=len, reverse=True):
        rest = rest.replace(w, " ")
    rest = re.sub(r"[\s.!,:₹\-]+", " ", rest).strip()
    if rest and (rest in words("kw_zero", lang) or re.fullmatch(r"0+", rest)):
        return -1 if yesterday else 0
    return None


_MONTHS = ["january", "february", "march", "april", "may", "june", "july",
           "august", "september", "october", "november", "december"]
_DATE_PREFIX = re.compile(
    r"^\s*(?:(?P<d1>\d{1,2})\s*(?:st|nd|rd|th)?\s+(?P<m1>[a-z]{3,9})"
    r"|(?P<m2>[a-z]{3,9})\s+(?P<d2>\d{1,2})(?:st|nd|rd|th)?"
    r"|(?P<d3>\d{1,2})[/-](?P<m3>\d{1,2}))(?![\w])\s*(?:ko|ka|ke|ki|on)?\s*[:,\-]?\s*", re.I)


_RELATIVE_WORDS = {"day before yesterday": -2, "parso": -2, "yesterday": -1, "kal": -1,
                   "today": 0, "aaj": 0}
_RELATIVE_DAY = re.compile(
    r"^\s*(day\s+before\s+yesterday|parso|yesterday|kal|today|aaj)\b\s*[:,\-]?\s*", re.I)


def split_date_prefix(text: str, today: date) -> tuple[date | None, str]:
    """'3 dec chai 20' / 'dec 3: 0' / '3/12 ko auto 60' -> (date(…,12,3), 'chai 20').
    'yesterday tea 20' / 'kal chai 20' / 'today ...' work too.
    No date at the start -> (None, text). Dates after today mean last year."""
    rel = _RELATIVE_DAY.match(text)
    if rel and text[rel.end():].strip():
        word = rel.group(1).lower().replace("  ", " ")
        offset = next(v for k, v in _RELATIVE_WORDS.items() if word.startswith(k))
        return date.fromordinal(today.toordinal() + offset), text[rel.end():]
    m = _DATE_PREFIX.match(text)
    if not m or not text[m.end():].strip():
        return None, text
    if m["d3"]:
        day, month = int(m["d3"]), int(m["m3"])
    else:
        word = (m["m1"] or m["m2"]).lower()
        month = next((i + 1 for i, name in enumerate(_MONTHS) if name.startswith(word)), None)
        if month is None or len(word) < 3:
            return None, text
        day = int(m["d1"] or m["d2"])
    try:
        d = date(today.year, month, day)
    except ValueError:
        return None, text
    if d > today:
        try:
            d = date(today.year - 1, month, day)
        except ValueError:
            return None, text
    return d, text[m.end():]


def classify(text: str, lang: str = i18n.DEFAULT_LANG, today: date | None = None) -> str:
    t_ = text.strip().lower()
    _, rest = split_date_prefix(t_, today or date.today())
    if zero_day_offset(rest, lang) is not None:
        return "zero_day"
    if t_.strip(" .!") in words("kw_language", lang):
        return "language_menu"
    budget_words = "|".join(re.escape(w) for w in words("kw_budget", lang))
    if re.match(rf"^(set\s+)?(?:{budget_words})\s*[:=]?\s*₹?\s*\d", t_):
        return "set_budget"
    if _has(t_, words("kw_ledger", lang)):
        return "ledger"
    if _has(t_, words("kw_report", lang)) and not re.search(r"\d", t_):
        return "report"
    if "?" in t_ or t_.startswith(QUESTION_START):
        return "ask_question"
    # Default: treat as a log. "chai pi" (no amount) -> parser -> validator asks kitne.
    return "add_expense"


def router(state: BudgetState, config: RunnableConfig) -> dict:
    lang = _lang_of(config)
    conn = _conn(config)
    try:
        awaiting = db.get_setting(conn, "awaiting_language") == "1"
    finally:
        conn.close()
    text = state["user_input"]
    intent = ("choose_language" if awaiting and i18n.match_language(text)
              else classify(text, lang, today=_today(config)))
    return {"intent": intent, "lang": lang, "confirmed": False, "cancelled": False,
            "saved": None, "advice": None, "clarify_kind": None}

# ---------- nodes ----------
def llm_error_reply(e: Exception, lang: str = i18n.DEFAULT_LANG) -> str:
    s = str(e)
    if "RESOURCE_EXHAUSTED" in s or "429" in s:
        return t("quota_error", lang)
    if "GOOGLE_API_KEY" in s:
        return t("no_api_key", lang)
    if "NOT_FOUND" in s or "ModelNotFound" in type(e).__name__:
        return t("model_error", lang)
    return t("ai_error", lang, err=type(e).__name__)

def parser(state: BudgetState, config: RunnableConfig) -> Command:
    text, today = state["user_input"], _today(config)
    try:
        # quick_parse first so simple messages never need an LLM (or an API key).
        # "3 dec chai 20": strip the date, quick-parse the rest, then set the day.
        conn = _conn(config)
        try:
            learned = db.learned_words(conn)       # words taught by earlier LLM parses
        finally:
            conn.close()
        day, rest = split_date_prefix(text, today)
        result = quick_parse(rest, learned)
        if result is not None and day is not None:
            for it in result.items:
                it.day_offset = (day - today).days
        if result is None:
            result = parse_text(text, llm=_llm(config), today=today, learned=learned)
    except Exception as e:
        return Command(goto=END, update={"reply": llm_error_reply(e, state.get("lang"))})
    return Command(goto="validator",
                   update={"parsed": {"items": to_records(result, today)}})


def validator(state: BudgetState, config: RunnableConfig) -> dict:
    return validator_node(state, today=_today(config))


def clarify(state: BudgetState) -> Command:
    lang = state.get("lang", i18n.DEFAULT_LANG)
    answer = i18n.normalize_digits(str(interrupt(state["clarification_q"]))).strip()
    a = answer.lower()
    # Yes/no questions: big amount, or a date more than a week old ("Date sahi hai?").
    if state.get("clarify_kind") in ("v_confirm_large", "v_old"):
        yes = a == "1" or _has(a, [w for w in words("kw_yes", lang) if not w.isdigit()])
        no = a == "2" or _has(a, [w for w in words("kw_no", lang) if not w.isdigit()])
        if yes and not no:
            return Command(goto="validator", update={"confirmed": True})
        if no:
            return Command(goto=END, update={"cancelled": True, "reply": t("cancelled", lang)})
    # Any other answer is new information: re-parse original message + answer.
    return Command(goto="parser", update={
        "user_input": f"{state['user_input']}\n(follow-up) {answer}"})


def save(state: BudgetState, config: RunnableConfig) -> dict:
    lang = state.get("lang", i18n.DEFAULT_LANG)
    conn = _conn(config)
    lines = []
    try:
        vocab = vocabulary(db.learned_words(conn))
        single = len(state["parsed"]["items"]) == 1   # "yoga 800 monthly" applies to it
        for it in state["parsed"]["items"]:
            # Remember new words ("ciggerate" -> other) so next time no LLM is needed.
            if it["kind"] == "expense":
                word = learnable(it.get("note"), state["user_input"], vocab)
                if word:
                    db.learn_word(conn, word, it["category"], _today(config))
                    vocab[word] = it["category"]
            on = date.fromisoformat(it["date"])
            note = it.get("note") or ""
            if it["kind"] == "expense":
                share = it["my_share"]
                # Monthly payments (mess, gym, rent, Netflix, "... monthly") are fixed costs:
                # they don't count toward the daily spending rate in the forecast.
                fixed = is_monthly(it["category"], note) or (
                    single and is_monthly("", state["user_input"]))
                db.add_expense(conn, share, it["category"], on, note, is_fixed=fixed)
                db.mark_day(conn, on, "spent")          # the student reported on this day
                line = t("item_expense", lang, amount=_rs(share),
                         category=_cat(it["category"], lang), note=note)
                if fixed:
                    line += t("item_monthly", lang)
                if it.get("split_with", 1) > 1:
                    line += t("item_split", lang, total=_rs(it["amount"]), n=it["split_with"])
                    if it.get("person"):
                        others = round(it["amount"] - share, 2)
                        db.add_ledger(conn, it["person"], others, "owes_me", on, note)
                        line += "; " + t("item_owes_you", lang, person=it["person"].title(),
                                         amount=_rs(others))
                lines.append(line)
            elif it["kind"] == "lent":
                db.add_ledger(conn, it["person"], it["amount"], "owes_me", on, note)
                lines.append(t("item_owes_you", lang, person=it["person"].title(),
                               amount=_rs(it["amount"])))
            else:  # borrowed
                db.add_ledger(conn, it["person"], it["amount"], "i_owe", on, note)
                lines.append(t("item_you_owe", lang, person=it["person"].title(),
                               amount=_rs(it["amount"])))
    finally:
        conn.close()
    return {"saved": lines}


def forecast_node(state: BudgetState, config: RunnableConfig) -> dict:
    today = _today(config)
    conn = _conn(config)
    try:
        budget = float(db.get_setting(conn, "month_budget", "0"))
        expenses = db.get_expenses(conn, today.year, today.month)
    finally:
        conn.close()
    fc = forecast_month(expenses, budget, today) if budget > 0 else None
    if fc is not None:
        fc["breakdown"] = category_breakdown([e for e in expenses if not e["is_fixed"]])
    return {"month_budget": budget, "forecast": fc,
            "spent_so_far": round(sum(e["amount"] for e in expenses), 2)}


def question_amount(text: str) -> float | None:
    """'kya main 500 ka jacket le sakta hoon?' -> 500;  '1.5k' -> 1500."""
    m = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*(k\b)?", text, re.I)
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    return v * 1000 if m.group(2) else v


def _status_line(fc: dict, lang: str = i18n.DEFAULT_LANG) -> str:
    s = t("status_safe", lang, safe=_rs(fc["safe_daily_spend"]), days=fc["days_left"])
    if fc["shortfall_date"]:
        s += t("status_shortfall", lang, date=fc["shortfall_date"])
    return s


def _reply_language(lang: str) -> str:
    if lang == "hinglish":
        return "casual Hinglish (Hindi-English mix in Roman script)"
    if lang == "en":
        return "simple, casual English — English words only, no Hindi or Hinglish words"
    en, native = i18n.LANG_INFO.get(lang, ("English", "English"))
    return f"{en} ({native}), written in its native script, casual and simple"


ADVICE_SYSTEM = """You are a friendly budget buddy for an Indian college student.
Reply in {language}, max 4 short lines. The user may write in any Indian language.
Use ONLY the numbers in FACTS — never calculate or invent new numbers.
Amounts are in rupees; write them like ₹1,200.
If confidence is "low", say the forecast is early/rough.
If FACTS has "if_you_buy_it", answer the purchase question directly first: yes / soch ke /
no, based on "affordable" and "comfortable", and quote safe_daily_after_purchase.
Keep the ₹ symbol and Western digits for amounts.
Be specific (name the top category) and practical, never preachy."""


def advice(state: BudgetState, config: RunnableConfig) -> dict:
    lang = state.get("lang", i18n.DEFAULT_LANG)
    fc = state.get("forecast")
    saved = state.get("saved")
    head = t("saved_head", lang, items="; ".join(saved)) if saved else ""

    if fc is None:
        return {"reply": f"{head}\n{t('need_budget', lang)}".strip()}

    if state["intent"] == "add_expense":       # no LLM call needed for a log
        return {"reply": f"{head}\n{_status_line(fc, lang)}".strip()}

    facts = {"month_budget": state["month_budget"], "question": state["user_input"],
             **{k: v for k, v in fc.items()}}
    amount = question_amount(state["user_input"]) if state["intent"] == "ask_question" else None
    if amount:
        facts["if_you_buy_it"] = what_if(fc, amount)
    try:
        msg = _llm(config).invoke([
            ("system", ADVICE_SYSTEM.format(language=_reply_language(lang))),
            ("human", "FACTS:\n" + json.dumps(facts, ensure_ascii=False, indent=1)),
        ]).content
        if isinstance(msg, list):  # some providers return content blocks
            msg = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in msg)
    except Exception:  # quota / network: fall back to a plain numbers reply
        w = facts.get("if_you_buy_it")
        if w:
            verdict = t("verdict_yes" if w["comfortable"] else
                        "verdict_tight" if w["affordable"] else "verdict_no", lang)
            msg = t("whatif_line", lang, verdict=verdict, amount=_rs(w["purchase_amount"]),
                    after=_rs(w["safe_daily_after_purchase"]), now=_rs(fc["safe_daily_spend"]))
        else:
            msg = (t("month_summary", lang, spent=_rs(fc["total_spent"]),
                     budget=_rs(state["month_budget"])) + _status_line(fc, lang))
    return {"advice": msg, "reply": msg.strip()}


def ledger(state: BudgetState, config: RunnableConfig) -> dict:
    lang = state.get("lang", i18n.DEFAULT_LANG)
    text = state["user_input"].strip()
    conn = _conn(config)
    try:
        m = re.search(r"([A-Za-z]+)\s+(?:se\s+|ke\s+saath\s+|with\s+)?settle", text, re.I) \
            or re.search(r"settle\s+(?:with\s+)?([A-Za-z]+)", text, re.I)
        if m and m.group(1).lower() not in {"sab", "all", "kya", "ko"}:
            person = m.group(1).title()
            db.settle_person(conn, person)
            return {"reply": t("settled", lang, person=person)}
        bal = db.ledger_balances(conn)
    finally:
        conn.close()
    if not bal:
        return {"reply": t("no_udhaar", lang)}
    lines = [t("item_owes_you", lang, person=p, amount=_rs(v)) if v > 0
             else t("item_you_owe", lang, person=p, amount=_rs(-v))
             for p, v in sorted(bal.items(), key=lambda kv: -abs(kv[1]))]
    return {"reply": "\n".join(lines)}


def zero_day(state: BudgetState, config: RunnableConfig) -> dict:
    lang = state.get("lang", i18n.DEFAULT_LANG)
    today = _today(config)
    day, rest = split_date_prefix(state["user_input"].strip().lower(), today)  # "3 dec 0"
    if day is None:
        offset = zero_day_offset(state["user_input"], lang)
        day = date.fromordinal(today.toordinal() + offset)
    which = {0: "today", 1: "yesterday"}.get((today - day).days, "date")
    label = f"{day.day} {day:%b}"
    conn = _conn(config)
    try:
        if db.day_status(conn, day) == "spent":
            return {"reply": t(f"zero_already_{which}", lang, date=label)}
        db.mark_day(conn, day, "zero")
    finally:
        conn.close()
    return {"reply": t(f"zero_noted_{which}", lang, date=label)}

def set_budget(state: BudgetState, config: RunnableConfig) -> dict:
    lang = state.get("lang", i18n.DEFAULT_LANG)
    text = state["user_input"]
    m = re.search(r"\d[\d,]*", text)
    amount = float(m.group().replace(",", ""))
    conn = _conn(config)
    try:
        db.set_setting(conn, "month_budget", amount)
    finally:
        conn.close()
    reply = t("budget_set", lang, amount=_rs(amount))
    rest = text[m.end():].strip(" ,;.")
    if rest:
        reply += "\n" + t("one_task", lang, rest=rest)
    return {"month_budget": amount, "reply": reply}


def language_menu(state: BudgetState, config: RunnableConfig) -> dict:
    conn = _conn(config)
    try:
        db.set_setting(conn, "awaiting_language", "1")
    finally:
        conn.close()
    return {"reply": i18n.language_menu()}


def choose_language(state: BudgetState, config: RunnableConfig) -> dict:
    lang = i18n.match_language(state["user_input"])
    conn = _conn(config)
    try:
        db.set_setting(conn, "awaiting_language", "0")
        reply = i18n.choose_language(conn, lang, llm=_cfg(config).get("llm"))
    finally:
        conn.close()
    return {"lang": lang, "reply": reply}


# ---------- graph ----------
def build_graph(checkpointer=None):
    g = StateGraph(BudgetState)
    g.add_node("router", router)
    g.add_node("parser", parser, destinations=("validator", END))
    g.add_node("validator", validator)
    g.add_node("clarify", clarify, destinations=("parser", "validator", END))
    g.add_node("save", save)
    g.add_node("forecast", forecast_node)
    g.add_node("advice", advice)
    g.add_node("ledger", ledger)
    g.add_node("set_budget", set_budget)
    g.add_node("zero_day", zero_day)
    g.add_node("language_menu", language_menu)
    g.add_node("choose_language", choose_language)

    g.add_edge(START, "router")
    g.add_conditional_edges("router", lambda s: s["intent"], {
        "add_expense": "parser",
        "ask_question": "forecast",
        "report": "forecast",
        "ledger": "ledger",
        "set_budget": "set_budget",
        "zero_day": "zero_day",
        "language_menu": "language_menu",
        "choose_language": "choose_language",
    })
    g.add_conditional_edges("validator",
                            lambda s: "clarify" if s["needs_clarification"] else "save")
    g.add_edge("save", "forecast")
    g.add_edge("forecast", "advice")
    g.add_edge("advice", END)
    g.add_edge("ledger", END)
    g.add_edge("set_budget", END)
    g.add_edge("zero_day", END)
    g.add_edge("language_menu", END)
    g.add_edge("choose_language", END)
    return g.compile(checkpointer=checkpointer or InMemorySaver())


def chat(app, text: str, thread_id: str = "default", resume: bool = False, **cfg) -> dict:
    """Send a message (or the answer to a pending clarification) and return
    {"reply": str, "waiting": bool}. waiting=True means the next message is an answer."""
    config = {"configurable": {"thread_id": thread_id, **cfg}}
    text = i18n.normalize_digits(text)          # '২০' / '२०' -> '20' 
    payload = Command(resume=text) if resume else {"user_input": text}
    out = app.invoke(payload, config)
    if "__interrupt__" in out:
        return {"reply": out["__interrupt__"][0].value, "waiting": True}
    return {"reply": out.get("reply", ""), "waiting": False}


if __name__ == "__main__":  # tiny CLI: python graph.py
    import sys
    sys.stdout.reconfigure(encoding="utf-8")          # Windows console + Indian scripts
    app = build_graph()
    waiting = False
    _c = db.connect("budget.db")
    if i18n.get_lang(_c) is None:
        print(i18n.language_menu())
        while not (code := i18n.match_language(input("> "))):
            print("1-28?")
        print(i18n.choose_language(_c, code))
    _c.close()
    print("Student budget bot. 'quit' to exit. Try: budget 8000 | chai 20, auto 60 | report")
    while (msg := input("> ").strip()) not in {"quit", "exit"}:
        try:
            r = chat(app, msg, resume=waiting)
        except Exception as e:  # never crash the chat loop
            print(f"Error: {type(e).__name__}: {str(e)[:200]}")
            waiting = False
            continue
        waiting = r["waiting"]
        print(r["reply"])
