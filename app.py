"""Streamlit UI.  Run:  python run_app.py"""
import os
from datetime import date

import pandas as pd
import streamlit as st

import db
import i18n
import notify
import reminders
from forecast import category_breakdown, forecast_month
from graph import build_graph, chat

DB_PATH = os.getenv("BUDGET_DB", "budget.db")

st.set_page_config(page_title="Student Budget Buddy", page_icon="💸", layout="wide")


@st.cache_resource
def get_app():
    # One compiled graph (and its in-memory checkpointer) for the whole server.
    return build_graph()


def rs(x: float) -> str:
    return f"₹{x:,.0f}"


CODES = [c for c, _, _ in i18n.LANGUAGES]
today = date.today()
ss = st.session_state

# ---------- login ----------
# The session token lives in the URL (?s=...), so refreshing or bookmarking the page
# keeps you logged in. "Log out" deletes the token.
AUTH_ERRORS = {
    "bad_username": f"Username must be {db.USERNAME_RULES}.",
    "short_password": "Password must be at least 6 characters.",
    "username_taken": "That username is taken — pick another one.",
    "wrong": "Wrong username or password.",
    "mismatch": "The two passwords don't match.",
}


def login_screen(admin) -> None:
    st.title("💸 Budget Buddy")
    st.caption("Log in to see your own expenses.")
    first_account = not db.all_user_ids(admin)
    tab_login, tab_signup = st.tabs(["🔑 Log in", "✨ Sign up"])
    with tab_login, st.form("login"):
        u = st.text_input("Username")
        p = st.text_input("Password", type="password")
        if st.form_submit_button("Log in", type="primary"):
            uid = db.authenticate(admin, u, p)
            if uid is None:
                st.error(AUTH_ERRORS["wrong"])
            else:
                st.query_params["s"] = db.new_session(admin, uid)
                st.rerun()
    with tab_signup, st.form("signup"):
        if first_account:
            st.info("You're the first user — your existing data will be moved into this account.")
        u = st.text_input("Choose a username", help=db.USERNAME_RULES)
        p1 = st.text_input("Password (min 6 characters)", type="password")
        p2 = st.text_input("Repeat password", type="password")
        if st.form_submit_button("Create account", type="primary"):
            if p1 != p2:
                st.error(AUTH_ERRORS["mismatch"])
            else:
                try:
                    uid = db.create_user(admin, u, p1)
                except ValueError as e:
                    st.error(AUTH_ERRORS.get(str(e), str(e)))
                else:
                    st.query_params["s"] = db.new_session(admin, uid)
                    st.rerun()


admin = db.connect(DB_PATH)
user_id = db.session_user(admin, st.query_params.get("s"))
if user_id is None:
    login_screen(admin)
    admin.close()
    st.stop()
username = db.username_of(admin, user_id)
admin.close()

conn = db.connect(DB_PATH, user_id=user_id)      # everything below is this student's data
lang = i18n.get_lang(conn)

# ---------- language: English by default, changeable in the sidebar ----------
if lang is None:
    lang = i18n.DEFAULT_LANG
    i18n.set_lang(conn, lang)


def T(key: str, **kw) -> str:
    return i18n.t(key, lang, **kw)


def cat(c: str) -> str:
    return T(f"cat_{c}") if f"cat_{c}" in i18n.EN else c


# ---------- session ----------
# Chat history is saved per student in the database, so it survives reopening the app.
WAITING = f"waiting_{user_id}"                    # a follow-up question is pending
ss.setdefault(WAITING, False)
history = db.get_chat(conn)
messages = history or [{"role": "assistant", "content": T("ui_greeting")}]

budget = float(db.get_setting(conn, "month_budget", "0"))
expenses = db.get_expenses(conn, today.year, today.month)
balances = db.ledger_balances(conn)

# ---------- sidebar: numbers (pure code, no LLM) ----------
with st.sidebar:
    who, out = st.columns([3, 2])
    who.markdown(f"👤 **{username}**")
    if out.button(T("ui_logout")):
        db.end_session(conn, st.query_params.get("s", ""))
        st.query_params.clear()
        conn.close()
        st.rerun()

    new_lang = st.selectbox("🌐 " + T("ui_language"), CODES, index=CODES.index(lang),
                            format_func=i18n.lang_name)
    if new_lang != lang:
        with st.spinner("…"):
            i18n.choose_language(conn, new_lang)
        st.rerun()

    st.header(today.strftime("%B %Y"))
    new_budget = st.number_input(T("ui_budget_input"), min_value=0, step=500,
                                 value=int(budget))
    if new_budget != int(budget):
        db.set_setting(conn, "month_budget", new_budget)
        st.rerun()

    if budget > 0:
        fc = forecast_month(expenses, budget, today)
        c1, c2 = st.columns(2)
        c1.metric(T("ui_spent"), rs(fc["total_spent"]))
        c2.metric(T("ui_left"), rs(fc["remaining_discretionary"]))
        c1.metric(T("ui_safe_day"), rs(fc["safe_daily_spend"]))
        c2.metric(T("ui_days_left"), fc["days_left"])
        st.progress(min(fc["total_spent"] / budget, 1.0),
                    text=T("ui_progress", pct=f"{fc['total_spent'] / budget:.0%}"))
        if fc["shortfall_date"]:
            st.error(T("ui_runs_out", date=fc["shortfall_date"]))
        elif fc["projected_overshoot"] > 0:
            st.warning(T("ui_overshoot", amount=rs(fc["projected_overshoot"])))
        else:
            st.success(T("ui_on_track", amount=rs(fc["projected_total"])))
        st.caption(T("ui_confidence", level=fc["confidence"]))
    else:
        st.info(T("ui_set_budget_info"))

    st.subheader(T("ui_checkin"))
    days = [date.fromordinal(today.toordinal() - i) for i in range(6, -1, -1)]
    icons = {"spent": "✅", "zero": "0️⃣", None: "❓"}
    for col, d in zip(st.columns(7), days):
        col.markdown(f"<div style='text-align:center'>{icons[db.day_status(conn, d)]}"
                     f"<br><small>{d:%d}</small></div>", unsafe_allow_html=True)
    st.caption(T("ui_checkin_caption"))

    breakdown = category_breakdown([e for e in expenses if not e["is_fixed"]])
    if breakdown:
        st.subheader(T("ui_where"))
        st.dataframe(pd.DataFrame({T("ui_category"): [cat(c) for c in breakdown],
                                   "₹": breakdown.values()}),
                     hide_index=True, width="stretch")

    st.subheader(T("ui_udhaar"))
    if balances:
        for p, v in sorted(balances.items(), key=lambda kv: -abs(kv[1])):
            col, btn = st.columns([3, 1])
            col.write(T("ui_owes_you", person=p, amount=rs(v)) if v > 0
                      else T("ui_you_owe", person=p, amount=rs(-v)))
            if btn.button(T("ui_settle"), key=f"settle_{p}"):
                db.settle_person(conn, p)
                st.rerun()
    else:
        st.caption(T("no_udhaar"))

    with st.expander(T("ui_learned")):
        learned = db.learned_words(conn)
        if learned:
            st.caption(T("ui_learned_help"))
            for word, c in learned.items():
                a, b = st.columns([4, 1])
                a.write(f"**{word}** → {cat(c)}")
                if b.button("✕", key=f"forget_{word}", help=T("ui_delete")):
                    db.forget_word(conn, word)
                    st.rerun()
        else:
            st.caption(T("ui_learned_empty"))

    with st.expander(T("ui_phone")):
        st.markdown(T("ui_phone_help", topic=notify.get_topic(conn),
                      time=f"{reminders.REMINDER_TIME:%H:%M}"))
        if st.button(T("ui_test_notif")):
            try:
                notify.send_test(conn)
                st.success(T("ui_test_sent"))
            except Exception as e:
                st.error(T("ui_test_failed", err=type(e).__name__))

# ---------- main: chat + recent expenses ----------
chat_col, list_col = st.columns([3, 2])

with chat_col:
    title, clear = st.columns([4, 1])
    title.title(T("ui_title"))
    if history and clear.button(T("ui_clear_chat")):
        db.clear_chat(conn)
        ss[WAITING] = False
        st.rerun()
    for m in messages:
        st.chat_message(m["role"]).markdown(m["content"])

    prompt = st.chat_input(T("ui_answer_placeholder") if ss[WAITING]
                           else T("ui_chat_placeholder"))
    if prompt:
        db.add_chat(conn, "user", prompt)
        try:
            with st.spinner(T("ui_thinking")):
                r = chat(get_app(), prompt, thread_id=f"user-{user_id}",
                         resume=ss[WAITING], db_path=DB_PATH, user_id=user_id)
            ss[WAITING] = r["waiting"]
            reply = r["reply"]
        except Exception as e:
            ss[WAITING] = False
            reply = T("generic_error", err=type(e).__name__)
        db.add_chat(conn, "assistant", reply)
        st.rerun()

with list_col:
    st.subheader(T("ui_history"))
    months = db.months_with_data(conn, today)
    year, month = st.selectbox(T("ui_month"), months,
                               format_func=lambda ym: date(ym[0], ym[1], 1).strftime("%B %Y"))
    history = db.day_history(conn, year, month, today)

    m1, m2 = st.columns(2)
    m1.metric(T("ui_month_total"), rs(sum(d["total"] for d in history)))
    m2.metric(T("ui_days_filled"),
              f"{sum(1 for d in history if d['status'] or d['items'])} / {len(history)}")

    for i, d in enumerate(history):
        label = d["date"].strftime("%d %b, %a")
        if d["items"]:
            with st.expander(f"**{label}** — {rs(d['total'])}", expanded=(i == 0)):
                for e in d["items"]:
                    a, pin, b = st.columns([5, 1, 1])
                    fixed = f" · 📌 {T('ui_fixed')}" if e["is_fixed"] else ""
                    a.write(f"**{rs(e['amount'])}** {cat(e['category'])}"
                            f"{' · ' + e['note'] if e['note'] else ''}{fixed}")
                    # 📌 = monthly payment (not in the daily rate); ↩ = back to daily spending
                    if pin.button("↩" if e["is_fixed"] else "📌", key=f"fix_{e['id']}",
                                  help=T("ui_make_daily" if e["is_fixed"] else "ui_make_monthly")):
                        db.set_fixed(conn, e["id"], not e["is_fixed"])
                        st.rerun()
                    if b.button("🗑", key=f"del_{e['id']}", help=T("ui_delete")):
                        db.delete_expense(conn, e["id"])
                        st.rerun()
        elif d["status"] == "zero":
            st.markdown(f"**{label}** — {T('ui_zero_day')}")
        else:
            short = f"{d['date'].day} {d['date']:%b}".lower()      # "3 dec"
            st.markdown(f"**{label}** — {T('ui_missing_day', date=short)}")

    st.caption(T("ui_saved_note"))

conn.close()
