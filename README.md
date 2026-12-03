# 💸 Budget Buddy: a student budget assistant

A budget assistant for Indian college students. Type expenses the way you'd text a friend
(`chai 20, auto 60`, `Riya ko 300 diye`, `kal 0`) in **any of 28 Indian languages**. It
tracks spending and udhaar, forecasts the month, and sends a free phone reminder every
night so no day is missed.

Built with **LangGraph**, **Gemini**, **Streamlit** and **SQLite**.

## Features
- **Student accounts**: sign up / log in. Each student has their own expenses, udhaar,
  budget, language, learned words, reminders and **saved chat history**. Passwords are
  stored as salted PBKDF2 hashes, and refreshing or bookmarking the page keeps you logged in.
- **Natural-language entry**: Hinglish, English or any Indian script (`চা ২০`, `चाय २०`).
  Past days work too: `3 dec chai 20`, `3 dec 0`.
- **Numbers never come from the AI.** Forecasts, safe daily spend and "can I afford it?"
  answers are calculated in plain Python. The LLM only parses text and writes the advice.
- **Uses the AI as little as possible.** Simple entries are parsed with rules. Words the AI
  categorises once are *learned* and handled instantly afterwards, and typos are fuzzy-matched.
- **Udhaar ledger**: lent, borrowed and split costs (`pizza 600 Riya ke saath half half`).
- **Day-by-day history**: every day shows as spent, ₹0 or missing, for every month.
- **Daily phone reminder** at 10 PM through the free [ntfy](https://ntfy.sh) app (no account).
- **28 languages**: the 22 scheduled languages + English, Hinglish, Mizo, Khasi, Garo and
  Kokborok. Bot text is translated once and cached in `locales/`.
- **Safety checks**: asks before saving a missing amount, a big purchase, or an odd date.

## Setup
```bash
pip install -r requirements.txt
cp .env.example .env        # then put your Gemini key in .env
python run_app.py           # opens http://localhost:8501
```
Get a free Gemini API key at <https://aistudio.google.com/apikey>.

Terminal version: `python graph.py`

## Phone reminders
In the app sidebar, open **📱 Phone reminders**, install the free **ntfy** app on your phone,
and subscribe to the topic shown there. Reminders arrive at 10 PM (and at 9 AM if you missed
yesterday). Change the times with `REMINDER_TIME` / `FOLLOWUP_TIME` in `.env`.

## Project layout
| File | What it does |
|---|---|
| `graph.py` | LangGraph flow: router → parser → validator → save → forecast → advice |
| `nodes/parser.py` | Rule-based fast parser + learned words + typo matching + Gemini fallback |
| `nodes/validator.py` | Decides when to ask a follow-up question |
| `forecast.py` | Month-end forecast and "what if I buy it" (pure Python) |
| `db.py` | SQLite: expenses, ledger, daily check-ins, learned words, settings |
| `i18n.py` | 28 languages, message catalog, one-time translation |
| `reminders.py`, `notify.py` | When to remind, and sending through ntfy |
| `app.py`, `run_app.py` | Streamlit dashboard and launcher |

## Tests
```bash
python -m pytest -q
```
The tests use a fake LLM, so they need no API key.
