"""Languages: the 22 scheduled languages of India + English, Hinglish and the state
languages of Mizoram, Meghalaya and Tripura (28 choices, covering every state).

Every user-facing string lives in a catalog keyed by name, with {placeholders} for
numbers/names that CODE fills in (so numbers are always correct in every language).

  - "en" (English) and "hinglish" are written by hand below.
  - Every other language is translated ONCE by the LLM from the English catalog,
    checked (same keys, same placeholders), and saved to locales/<code>.json.
    Those files can be reviewed/edited by a native speaker; they're never regenerated
    unless you delete them.
"""
import json
import re
import unicodedata
from pathlib import Path

import db

LOCALE_DIR = Path(__file__).resolve().parent / "locales"
DEFAULT_LANG = "en"          # new students start in English; they can switch any time

# (code, English name, native name)
LANGUAGES = [
    ("en", "English", "English"),
    ("hinglish", "Hinglish", "Hinglish"),
    ("hi", "Hindi", "हिन्दी"),
    ("bn", "Bengali", "বাংলা"),
    ("mr", "Marathi", "मराठी"),
    ("te", "Telugu", "తెలుగు"),
    ("ta", "Tamil", "தமிழ்"),
    ("gu", "Gujarati", "ગુજરાતી"),
    ("ur", "Urdu", "اردو"),
    ("kn", "Kannada", "ಕನ್ನಡ"),
    ("or", "Odia", "ଓଡ଼ିଆ"),
    ("ml", "Malayalam", "മലയാളം"),
    ("pa", "Punjabi", "ਪੰਜਾਬੀ"),
    ("as", "Assamese", "অসমীয়া"),
    ("mai", "Maithili", "मैथिली"),
    ("sat", "Santali", "ᱥᱟᱱᱛᱟᱲᱤ"),
    ("ks", "Kashmiri", "کٲشُر"),
    ("ne", "Nepali", "नेपाली"),
    ("sd", "Sindhi", "سنڌي"),
    ("doi", "Dogri", "डोगरी"),
    ("kok", "Konkani", "कोंकणी"),
    ("mni", "Manipuri (Meitei)", "ꯃꯤꯇꯩꯂꯣꯟ"),
    ("brx", "Bodo", "बड़ो"),
    ("sa", "Sanskrit", "संस्कृतम्"),
    ("lus", "Mizo", "Mizo ṭawng"),
    ("kha", "Khasi", "Khasi"),
    ("grt", "Garo", "A·chik"),
    ("trp", "Kokborok", "Kokborok"),
]
LANG_INFO = {c: (en, native) for c, en, native in LANGUAGES}

# ---------------------------------------------------------------- English (master)
EN = {
    # errors
    "quota_error": "The AI's free daily limit is used up 😅 Simple entries like 'tea 20, auto 60' "
                   "still work. Try the rest later, or change GEMINI_MODEL in .env.",
    "no_api_key": "GOOGLE_API_KEY is not set. Check your .env file.",
    "model_error": "Google has retired the AI model set in .env (GEMINI_MODEL). "
                   "Change it to a current one, e.g. gemini-3.5-flash-lite, and restart the app. "
                   "Simple entries like 'tea 20' still work meanwhile.",
    "ai_error": "Couldn't reach the AI ({err}). Please try again in a bit.",
    "generic_error": "Something went wrong ({err}). Please send it again?",
    # saving
    "cancelled": "Okay, nothing was saved.",
    "saved_head": "Saved: {items}",
    "item_expense": "{amount} {category} ({note})",
    "item_split": " — your share of {total} / {n}",
    "item_owes_you": "{person} owes you {amount}",
    "item_you_owe": "You owe {person} {amount}",
    "item_monthly": " · monthly payment (not counted in daily spending)",
    # forecast / advice
    "status_safe": "You can safely spend {safe} a day from today ({days} days left).",
    "status_shortfall": " ⚠️ At this pace your money runs out on {date}.",
    "need_budget": "First set this month's budget, for example: budget 8000",
    "verdict_yes": "Yes, you can buy it",
    "verdict_tight": "You can, but it will be tight",
    "verdict_no": "Not now — it's over your budget",
    "whatif_line": "{verdict}. After spending {amount}, you can safely spend {after} a day (now {now}).",
    "month_summary": "This month you've spent {spent} of your {budget} budget. ",
    # ledger / budget / zero day
    "settled": "{person}'s balance is settled ✅",
    "no_udhaar": "Nobody owes anything 🎉",
    "zero_already_today": "Today's expenses are already saved, so I didn't record ₹0. Send anything else you spent.",
    "zero_already_yesterday": "Yesterday's expenses are already saved, so I didn't record ₹0. Send anything else you spent.",
    "zero_noted_today": "Noted ✅ ₹0 spent today. Great, a no-spend day! 🎉",
    "zero_noted_yesterday": "Noted ✅ ₹0 spent yesterday. Great, a no-spend day! 🎉",
    "zero_noted_date": "Noted ✅ ₹0 spent on {date}. Great, a no-spend day! 🎉",
    "zero_already_date": "{date} already has expenses saved, so I didn't record ₹0.",
    "budget_set": "This month's budget is set to {amount}.",
    "one_task": "(Send \"{rest}\" as a separate message — one task per message.)",
    # validator
    "v_no_items": "I couldn't find an expense in that. Can you send it again with the amount?",
    "v_ask_amount": "How much did '{label}' cost?",
    "v_bad_amount": "The amount for '{label}' doesn't look right. Can you send it again?",
    "v_who": "Who did you give {amount} to / take it from?",
    "v_confirm_large": "{amount} on '{label}'? Please confirm: reply 1 for yes, 2 for no.",
    "v_future": "The date for '{label}' is in the future. When did you spend it?",
    "v_old": "'{label}' is more than a week old. Is the date right?",
    # reminders
    "r_evening_none": "How much did you spend today? Tap to open the app and add it (e.g. tea 20, auto 60).\n"
                      "Spent nothing? Just type 0.",
    "r_evening_zero": "Today is noted as ₹0 — a no-spend day! 🎉 If you did spend something, tap to add it.",
    "r_evening_spent": "{amount} noted today. Anything else? Tap to add it, or ignore this.",
    "r_summary": "this month {spent} / {budget} spent, {safe} a day is safe",
    "r_summary_shortfall": ", at this pace money runs out on {date}",
    "r_no_budget": "budget not set (send: budget 8000)",
    "r_week_missing": "⚠️ {n} days from the last week are missing.",
    "r_morning": "Yesterday's expenses are missing. Tap to open the app and type: yesterday tea 20, auto 60\n"
                 "Spent nothing yesterday? Type: yesterday 0",
    "notif_title_evening": "🌙 Budget check-in",
    "notif_title_morning": "☀️ Yesterday's expenses",
    "notif_test": "✅ Test notification from Budget Buddy. Reminders will come at {time}.",
    # language
    "lang_set": "✅ Language set to {name}.",
    "welcome": "Send expenses like: tea 20, auto 60\n"
               "Other things you can send: report · who owes · budget 8000 · 0 (no spending today)\n"
               "To change the language later, send: language",
    # categories
    "cat_food": "food", "cat_travel": "travel", "cat_subscriptions": "subscriptions",
    "cat_academics": "academics", "cat_shopping": "shopping", "cat_fun": "fun",
    "cat_health": "health", "cat_mess": "mess", "cat_fees": "fees", "cat_other": "other",
    # app UI
    "ui_title": "💸 Budget Buddy",
    "ui_greeting": "Hi! Send expenses like **tea 20, auto 60**, or ask **report**, "
                   "**who owes**, **can I buy a 500 jacket?**",
    "ui_budget_input": "Monthly budget (₹)",
    "ui_spent": "Spent", "ui_left": "Left to spend", "ui_safe_day": "Safe / day",
    "ui_days_left": "Days left",
    "ui_progress": "{pct} of budget used",
    "ui_runs_out": "At this pace your money runs out on **{date}**",
    "ui_overshoot": "Projected to go over budget by {amount}",
    "ui_on_track": "On track · projected {amount}",
    "ui_confidence": "Forecast confidence: {level}",
    "ui_set_budget_info": "Set a monthly budget to see your forecast.",
    "ui_checkin": "Daily check-in",
    "ui_checkin_caption": "✅ logged · 0️⃣ no-spend day · ❓ missing — send 0 if you spent nothing",
    "ui_where": "Where it went", "ui_category": "Category",
    "ui_udhaar": "Money owed", "ui_owes_you": "**{person}** owes you {amount}",
    "ui_you_owe": "You owe **{person}** {amount}", "ui_settle": "Settle",
    "ui_this_month": "This month", "ui_no_expenses": "No expenses yet.",
    "ui_learned": "🧠 Learned words",
    "ui_learned_help": "Words the app learned from you — next time they're saved instantly, "
                       "without the AI. Delete one if its category is wrong.",
    "ui_learned_empty": "Nothing learned yet. New words you type get learned automatically.",
    "ui_logout": "Log out",
    "ui_clear_chat": "Clear chat",
    "ui_history": "📅 Day-by-day history",
    "ui_month": "Month",
    "ui_month_total": "Month total",
    "ui_days_filled": "Days filled",
    "ui_zero_day": "₹0 ✅ no-spend day",
    "ui_missing_day": "❓ not filled — type `{date} tea 20` or `{date} 0`",
    "ui_saved_note": "💾 Everything is saved on this PC (budget.db) and stays when you close the app.",
    "ui_fixed": "monthly", "ui_delete": "Delete",
    "ui_make_monthly": "Mark as a monthly payment (not daily spending)",
    "ui_make_daily": "Mark as daily spending",
    "ui_chat_placeholder": "tea 20, auto 60 · report · who owes",
    "ui_answer_placeholder": "Answer the question above…",
    "ui_thinking": "Thinking…",
    "ui_language": "Language",
    "ui_choose_language": "Choose your language",
    "ui_phone": "📱 Phone reminders",
    "ui_phone_help": "1. Install the free **ntfy** app (Play Store / App Store).\n\n"
                     "2. Tap **+** and subscribe to this topic: `{topic}`\n\n"
                     "3. You'll get a reminder every night at {time}. Tap it to open this app "
                     "(phone and PC on the same Wi-Fi).",
    "ui_test_notif": "Send test notification",
    "ui_test_sent": "Sent! Check your phone.",
    "ui_test_failed": "Couldn't send ({err}). Is the PC online?",
    # words the router should understand in this language ("|"-separated, lowercase)
    "kw_report": "report|summary|this month|total",
    "kw_ledger": "udhaar|owe|who owes|ledger|settle",
    "kw_zero": "0|zero|nothing|nil|no spend|nothing spent",
    "kw_yesterday": "yesterday",
    "kw_yes": "yes|y|ok|okay|sure|confirm",
    "kw_no": "no|n|cancel|wrong",
    "kw_budget": "budget",
    "kw_language": "language|lang",
}

# ---------------------------------------------------------------- Hinglish (by hand)
HINGLISH = {
    **EN,
    "quota_error": "Gemini ka free quota khatam ho gaya 😅 Simple entries jaise 'chai 20, auto 60' "
                   "ab bhi kaam karengi. Baaki baad mein try karo, ya .env mein GEMINI_MODEL badlo.",
    "no_api_key": "GOOGLE_API_KEY set nahi hai. .env file check karo.",
    "model_error": ".env mein jo AI model hai (GEMINI_MODEL) wo Google ne band kar diya. "
                   "Use badal ke gemini-3.5-flash-lite karo aur app restart karo. "
                   "Tab tak 'chai 20' jaisi simple entries kaam karengi.",
    "ai_error": "AI se baat nahi ho payi ({err}). Thodi der baad try karo.",
    "generic_error": "Kuch gadbad ho gayi ({err}). Dobara bhejo?",
    "cancelled": "Theek hai, kuch save nahi kiya.",
    "saved_head": "Save kiya: {items}",
    "item_split": " — tumhara hissa, total {total} / {n}",
    "item_monthly": " · mahine ka payment (roz ke kharche mein nahi gina)",
    "ui_fixed": "mahine ka",
    "ui_make_monthly": "Mahine ka payment banao (roz ka kharcha nahi)",
    "ui_make_daily": "Roz ka kharcha banao",
    "status_safe": "Aaj se roz {safe} tak safe hai ({days} din bache).",
    "status_shortfall": " ⚠️ Is speed pe paise {date} tak khatam ho jayenge.",
    "need_budget": "Pehle is mahine ka budget set karo, jaise: budget 8000",
    "verdict_yes": "Haan, le sakte ho",
    "verdict_tight": "Le sakte ho, par tight hoga",
    "verdict_no": "Abhi mat lo — budget se bahar hai",
    "whatif_line": "{verdict}. {amount} ke baad roz {after} tak safe rahega (abhi {now}).",
    "month_summary": "Is mahine {spent} kharch hua, budget {budget}. ",
    "settled": "{person} ka hisaab settle kar diya ✅",
    "no_udhaar": "Koi udhaar baaki nahi hai 🎉",
    "zero_already_today": "Aaj ke kharche pehle se save hain, toh ₹0 nahi likha. Kuch aur add karna ho toh bhejo.",
    "zero_already_yesterday": "Kal ke kharche pehle se save hain, toh ₹0 nahi likha. Kuch aur add karna ho toh bhejo.",
    "zero_noted_today": "Noted ✅ Aaj ₹0 kharcha. Badhiya, no-spend day! 🎉",
    "zero_noted_yesterday": "Noted ✅ Kal ₹0 kharcha. Badhiya, no-spend day! 🎉",
    "zero_noted_date": "Noted ✅ {date} ko ₹0 kharcha. Badhiya, no-spend day! 🎉",
    "zero_already_date": "{date} ke kharche pehle se save hain, toh ₹0 nahi likha.",
    "budget_set": "Is mahine ka budget {amount} set kar diya.",
    "one_task": "(\"{rest}\" ko alag message mein bhejo — ek message mein ek kaam.)",
    "v_no_items": "Mujhe isme koi kharcha nahi dikha. Amount ke saath dobara likhoge?",
    "v_ask_amount": "'{label}' ke liye kitne rupaye lage?",
    "v_bad_amount": "'{label}' ka amount sahi nahi lag raha. Dobara batao?",
    "v_who": "{amount} rupaye kisko diye / kisse liye?",
    "v_confirm_large": "'{label}' pe {amount}? Confirm karo (haan/nahi).",
    "v_future": "'{label}' ki date future mein aa rahi hai. Kab ka kharcha tha?",
    "v_old": "'{label}' ek hafte se purana hai. Date sahi hai?",
    "r_evening_none": "Aaj kitna kharch hua? Tap karke app kholo aur likho (jaise chai 20, auto 60).\n"
                      "Kuch nahi kharcha toh bas 0 likho.",
    "r_evening_zero": "Aaj ₹0 note hai — no-spend day! 🎉 Kuch kharcha hua ho toh tap karke add karo.",
    "r_evening_spent": "Aaj {amount} note hua. Kuch aur kharcha hua? Tap karke add karo, nahi toh ignore karo.",
    "r_summary": "is mahine {spent} / {budget} kharch, roz {safe} tak safe",
    "r_summary_shortfall": ", is speed pe paise {date} tak khatam",
    "r_no_budget": "budget set nahi hai (bhejo: budget 8000)",
    "r_week_missing": "⚠️ Pichhle hafte {n} din ka hisaab missing hai.",
    "r_morning": "Kal ka hisaab nahi mila. Tap karke app kholo aur likho: kal chai 20, auto 60\n"
                 "Kal kuch nahi kharcha tha toh: kal 0",
    "notif_title_evening": "🌙 Aaj ka hisaab",
    "notif_title_morning": "☀️ Kal ka hisaab",
    "notif_test": "✅ Budget Buddy se test notification. Reminder roz {time} baje aayega.",
    "ui_phone_help": "1. Phone mein free **ntfy** app install karo (Play Store / App Store).\n\n"
                     "2. **+** dabao aur ye topic subscribe karo: `{topic}`\n\n"
                     "3. Roz raat {time} baje reminder aayega. Tap karte hi ye app khulega "
                     "(phone aur PC same Wi-Fi pe hon).",
    "ui_test_sent": "Bhej diya! Phone check karo.",
    "ui_test_failed": "Nahi bhej paya ({err}). PC online hai?",
    "lang_set": "✅ Bhasha set: {name}.",
    "welcome": "Kharcha aise bhejo: chai 20, auto 60\n"
               "Aur bhi: report · udhaar · budget 8000 · 0 (aaj kuch nahi kharcha)\n"
               "Bhasha badalni ho toh bhejo: language",
    "ui_greeting": "Namaste! Kharcha likho jaise **chai 20, auto 60**, ya poocho **report**, "
                   "**udhaar kitna hai**, **kya main movie ja sakta hoon?**",
    "ui_answer_placeholder": "Upar wale sawaal ka jawab do…",
    "ui_thinking": "Soch raha hoon…",
    "ui_no_expenses": "Abhi tak koi kharcha nahi.",
    "ui_learned": "🧠 Seekhe hue words",
    "ui_learned_help": "Ye words app ne tumse seekhe hain — agli baar bina AI ke turant save honge. "
                       "Category galat ho toh delete kar do.",
    "ui_learned_empty": "Abhi kuch nahi seekha. Naye words likhoge toh apne aap seekh lega.",
    "ui_logout": "Log out",
    "ui_clear_chat": "Chat saaf karo",
    "ui_udhaar": "Udhaar",
    "ui_chat_placeholder": "chai 20, auto 60 · report · udhaar",
    "ui_history": "📅 Roz ka hisaab",
    "ui_month": "Mahina",
    "ui_month_total": "Mahine ka total",
    "ui_days_filled": "Din bhare",
    "ui_zero_day": "₹0 ✅ no-spend day",
    "ui_missing_day": "❓ nahi bhara — likho `{date} chai 20` ya `{date} 0`",
    "ui_saved_note": "💾 Sab kuch is PC pe save hai (budget.db) — app band karne pe bhi rahega.",
    "ui_checkin_caption": "✅ logged · 0️⃣ no-spend day · ❓ missing — kuch nahi kharcha toh 0 bhejo",
    "kw_report": "report|summary|breakdown|hisaab|is mahine|this month|kitna kharch|kitna kharcha|total",
    "kw_ledger": "udhaar|udhar|owe|kisko dena|kitna dena|kitna lena|ledger|settle|kaun kitna|who owes",
    "kw_zero": "0|zero|nil|nothing|kuch nahi|kuchh nahi|kuch bhi nahi|koi kharcha nahi|no spend",
    "kw_yesterday": "kal|yesterday",
    "kw_yes": "haan|han|ha|haa|yes|y|ok|okay|theek|sahi|confirm|hmm",
    "kw_no": "nahi|nahin|na|no|n|cancel|mat|galat",
    "kw_language": "language|lang|bhasha",
}

BUILTIN = {"en": EN, "hinglish": HINGLISH}
_cache: dict[str, dict] = {}
_PH = re.compile(r"\{(\w+)\}")


# ---------------------------------------------------------------- lookup
def catalog(lang: str) -> dict:
    """Full catalog for a language (missing keys fall back to English)."""
    if lang in BUILTIN:
        return BUILTIN[lang]
    if lang not in _cache:
        path = LOCALE_DIR / f"{lang}.json"
        loaded = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        _cache[lang] = {**EN, **loaded}
    return _cache[lang]


def t(key: str, lang: str = DEFAULT_LANG, **kw) -> str:
    s = catalog(lang).get(key) or EN[key]
    try:
        return s.format(**kw)
    except (KeyError, IndexError, ValueError):   # broken translation -> English
        return EN[key].format(**kw)


def words(key: str, lang: str) -> list[str]:
    """Keyword list for this language, always including English + Hinglish ones."""
    out = []
    for src in (catalog(lang), EN, HINGLISH):
        out += [w.strip().lower() for w in src.get(key, "").split("|") if w.strip()]
    return list(dict.fromkeys(out))


def lang_name(lang: str) -> str:
    """English name of the language ("Tamil"), so English pages stay English-only."""
    return LANG_INFO.get(lang, (lang, lang))[0]


def has_locale(lang: str) -> bool:
    return lang in BUILTIN or (LOCALE_DIR / f"{lang}.json").exists()


# ---------------------------------------------------------------- user setting
def get_lang(conn) -> str | None:
    return db.get_setting(conn, "language")


def set_lang(conn, lang: str) -> None:
    db.set_setting(conn, "language", lang)


def language_menu() -> str:
    lines = ["🌐 Choose your language — reply with the number", ""]
    lines += [f"{i}. {lang_name(c)}" for i, (c, _, _) in enumerate(LANGUAGES, 1)]
    return "\n".join(lines)


def match_language(text: str) -> str | None:
    """'5', 'tamil', 'தமிழ்', 'ta' -> 'ta'."""
    s = normalize_digits(text).strip().lower().strip(".")
    if s.isdigit() and 1 <= int(s) <= len(LANGUAGES):
        return LANGUAGES[int(s) - 1][0]
    for code, en, native in LANGUAGES:
        if s in (code, en.lower(), native.lower()) or s == en.lower().split(" ")[0]:
            return code
    return None


# ---------------------------------------------------------------- input helpers
def normalize_digits(text: str) -> str:
    """Any script's digits -> ASCII: '২০' / '२०' / '٢٠' -> '20'."""
    return "".join(str(unicodedata.decimal(ch)) if ch.isdigit() and not ch.isascii()
                   and unicodedata.decimal(ch, None) is not None else ch for ch in text)


# ---------------------------------------------------------------- translation
TRANSLATE_PROMPT = """Translate the VALUES of this JSON object from English into {name}.
Rules:
- Output ONLY a JSON object with exactly the same keys.
- Use {name}'s native script ({native}). Keep it short, friendly and casual, like texting a college friend.
- Keep every {{placeholder}} exactly as it is (same name, in braces). Keep emoji, ₹, *bold* markers and line breaks.
- Keep these as typed commands, untranslated: "budget 8000", "chai 20", "auto 60", "kal", "kal 0", "report", "udhaar", "language", and the digits 0/1/2.
- "cat_*" values: one or two words.
- "kw_*" values: "|"-separated lowercase words a user might TYPE in {name} for that meaning
  (native script, plus common romanised spellings). Keep the English words too.
"""


def _check(translated: dict) -> dict:
    """Keep only keys whose placeholders match the English master."""
    good = {}
    for k, v in translated.items():
        if k in EN and isinstance(v, str) and v.strip() \
                and set(_PH.findall(v)) == set(_PH.findall(EN[k])):
            good[k] = v
    return good


def ensure_locale(lang: str, llm=None) -> bool:
    """Create locales/<lang>.json with one LLM call if it doesn't exist. Returns success."""
    if has_locale(lang):
        return True
    if llm is None:
        from llm import get_llm
        llm = get_llm()
    en, native = LANG_INFO[lang]
    prompt = TRANSLATE_PROMPT.format(name=en, native=native)
    raw = llm.invoke([("system", prompt), ("human", json.dumps(EN, ensure_ascii=False))]).content
    if isinstance(raw, list):
        raw = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in raw)
    m = re.search(r"\{.*\}", raw, re.S)
    good = _check(json.loads(m.group())) if m else {}
    if len(good) < 0.8 * len(EN):      # mostly failed -> don't save a broken file
        return False
    LOCALE_DIR.mkdir(exist_ok=True)
    (LOCALE_DIR / f"{lang}.json").write_text(
        json.dumps(good, ensure_ascii=False, indent=1), encoding="utf-8")
    _cache.pop(lang, None)
    return True


def choose_language(conn, lang: str, llm=None) -> str:
    """Save the choice, translate the catalog if needed, return the confirmation text."""
    set_lang(conn, lang)
    try:
        ensure_locale(lang, llm)
    except Exception:
        pass   # quota/network: English messages for now, retried next time
    note = "" if has_locale(lang) else \
        "\n(Translation will be ready later — showing English for now.)"
    return f"{t('lang_set', lang, name=lang_name(lang))}{note}\n\n{t('welcome', lang)}"


if __name__ == "__main__":   # python i18n.py hi bn ta   -> pre-translate languages
    import sys
    for code in sys.argv[1:] or [c for c, _, _ in LANGUAGES if c not in BUILTIN]:
        print(code, "ok" if ensure_locale(code) else "FAILED")
