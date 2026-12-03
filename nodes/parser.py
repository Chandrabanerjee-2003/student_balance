"""Parser node: Hinglish free text -> structured expense / ledger items.
Simple messages are parsed with rules (free, instant); the rest go to the LLM."""
import difflib
import re
from datetime import date, timedelta
from typing import Literal, Optional

from pydantic import BaseModel, Field

from state import CATEGORIES

Category = Literal[tuple(CATEGORIES)]  # type: ignore[valid-type]


class ParsedItem(BaseModel):
    kind: Literal["expense", "lent", "borrowed"] = Field(
        description="expense = I spent money; lent = I gave money to someone (they owe me); "
                    "borrowed = someone paid/gave me money (I owe them)")
    amount: Optional[float] = Field(description="Amount in rupees. null if not mentioned.")
    category: Category = Field(description="Best category for the item")
    note: str = Field(description="Short description, e.g. 'chai samosa', 'auto'")
    day_offset: int = Field(0, description="0 = today, -1 = kal/yesterday, -2 = parso")
    person: Optional[str] = Field(None, description="Friend's name for lent/borrowed/split")
    split_with: int = Field(1, description="Number of people sharing the cost including me; 1 = not split")


class ParseResult(BaseModel):
    items: list[ParsedItem]


SYSTEM = f"""You extract expenses from short messages written by an Indian college student.
Messages may be in English, Hinglish or ANY Indian language and script (Hindi, Bengali, Tamil,
Telugu, Marathi, Gujarati, Kannada, Malayalam, Odia, Punjabi, Urdu, Assamese, etc.).
Return one item per separate purchase or money transfer.
- category must be one of the English category names below; note = short description in the
  user's own words/script.
- Words for yesterday in any language (kal, গতকাল, நேற்று, నిన్న, काल ...) -> day_offset = -1.
Categories: {", ".join(CATEGORIES)}.
- 'mess' and 'fees' only for mess bills and hostel/tuition fees.
- chai, samosa, canteen, Zomato, Swiggy -> food. auto, cab, bus, train, Rapido -> travel.
- Netflix, Spotify, recharge -> subscriptions. books, xerox, printout -> academics.
- "Riya ko 300 diye" -> lent. "Riya ne mere 200 diye / Riya se 200 liye" -> borrowed.
- If the cost was split ("3 logon mein", "half half"), keep the FULL amount and set split_with.
- Never invent amounts. If no number is given, amount = null.
- "kal" in a past-tense sentence means yesterday (day_offset = -1).
- A line starting with "(follow-up)" is the user's answer to a clarifying question about the
  message above it. Merge it into the original items; do not create duplicate items."""


# ---------- fast path: simple "item amount" lists, no LLM call ----------
KEYWORDS = {
    "food": ["chai", "tea", "coffee", "samosa", "canteen", "lunch", "dinner", "breakfast",
             "nashta", "snacks", "snack", "maggi", "zomato", "swiggy", "pizza", "burger",
             "juice", "biryani", "momos", "dosa", "paratha", "food", "khana", "cold drink",
             "water", "pani", "biscuit", "chips", "icecream", "ice cream", "fruits"],
    "travel": ["auto", "cab", "uber", "ola", "rapido", "bus", "train", "metro", "petrol",
               "rickshaw", "taxi", "travel", "ticket"],
    "subscriptions": ["netflix", "spotify", "prime", "hotstar", "recharge", "youtube",
                      "subscription", "wifi", "data pack"],
    "academics": ["book", "books", "xerox", "printout", "printouts", "print", "notes",
                  "pen", "pens", "notebook", "stationery", "assignment", "course"],
    "shopping": ["shopping", "clothes", "tshirt", "t-shirt", "shirt", "jeans", "shoes",
                 "amazon", "flipkart", "myntra", "jacket", "bag"],
    "fun": ["movie", "movies", "party", "fest", "trip", "outing", "game", "gaming", "bowling"],
    "health": ["medicine", "medicines", "doctor", "pharmacy", "tablet", "tablets", "gym"],
    "mess": ["mess"],
    "fees": ["hostel fees", "hostel", "tuition", "fees"],
}
_WORD2CAT = {w: c for c, ws in KEYWORDS.items() for w in ws}

# Anything hinting at people, dates or splitting needs the LLM.
_NEEDS_LLM = re.compile(
    r"\b(ko|ne|se|diye|diya|liye|liya|udhaar|udhar|kal|parso|yesterday|split|half|"
    r"logon|share|owe|lent|borrowed|follow-up|ke saath|with)\b", re.I)
_SEG = re.compile(
    r"^\s*(?:(?P<w1>[a-z][a-z \-]*?)\s*[-:=]?\s*(?:rs\.?|₹)?\s*(?P<a1>\d+(?:\.\d+)?)"
    r"|(?:rs\.?|₹)?\s*(?P<a2>\d+(?:\.\d+)?)\s*(?:rs|rupees|ka|ki|ke)?\s*(?P<w2>[a-z][a-z \-]*?))"
    r"\s*(?:rs|rupees|/-)?\s*$", re.I)


TYPO_CUTOFF = 0.85   # 'samosaa'~'samosa' 0.92 ok; 'boots'~'books' 0.80 rejected
TYPO_MIN_LEN = 4
_FIXED = ("mess", "fees")


def vocabulary(learned: dict[str, str] | None = None) -> dict[str, str]:
    """Built-in keywords + words learned from this user (learned ones win)."""
    return {**_WORD2CAT, **(learned or {})}


def _category(words: str, vocab: dict[str, str] | None = None) -> str | None:
    vocab = vocab or _WORD2CAT
    w = words.lower().strip(" -")
    if w in vocab:
        return vocab[w]
    tokens = [t for t in re.split(r"[\s\-]+", w) if t]
    # Fixed categories only on an exact match: "mess mein extra egg" is food, not mess fees.
    cats = {vocab[t] for t in tokens if t in vocab and vocab[t] not in _FIXED}
    if cats:
        return cats.pop() if len(cats) == 1 else None
    # Typo matching, only for a single unknown word ("samosaa", "coffe", "lunchh").
    if len(tokens) == 1 and len(w) >= TYPO_MIN_LEN:
        keys = [k for k, c in vocab.items() if c not in _FIXED and " " not in k]
        close = difflib.get_close_matches(w, keys, n=1, cutoff=TYPO_CUTOFF)
        if close:
            return vocab[close[0]]
    return None


def quick_parse(text: str, learned: dict[str, str] | None = None) -> ParseResult | None:
    """Parse 'chai 20, auto 100' / 'tea-100' / '40 samosa' without an LLM.
    `learned` = words this user taught earlier (db.learned_words).
    Returns None if any part is not obviously simple (then use the LLM)."""
    vocab = vocabulary(learned)
    if _NEEDS_LLM.search(text) or re.search(r"\d\s*k\b", text, re.I):  # "1.5k" -> LLM
        return None
    parts = [p for p in re.split(r",|;|\n|\band\b|\baur\b|\+", text, flags=re.I) if p.strip()]
    items = []
    for p in parts:
        m = _SEG.match(p)
        if not m:
            return None
        words = (m["w1"] or m["w2"]).strip(" -")
        amount = float(m["a1"] or m["a2"])
        cat = _category(words, vocab)
        if cat is None:
            return None
        items.append(ParsedItem(kind="expense", amount=amount, category=cat, note=words,
                                day_offset=0, person=None, split_with=1))
    return ParseResult(items=items) if items else None


def learnable(note: str | None, user_input: str, vocab: dict[str, str]) -> str | None:
    """The word to remember after a save, or None. Only short Latin-script words the
    user actually TYPED (not the LLM's rewording), never names/numbers/known words."""
    w = (note or "").strip().lower()
    if (not w or not w.isascii() or len(w) < 3 or len(w.split()) > 3
            or any(ch.isdigit() for ch in w) or w in vocab or _NEEDS_LLM.search(w)):
        return None
    if not re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", user_input.lower()):
        return None
    return w


def parse_text(text: str, llm=None, today: date | None = None,
               learned: dict[str, str] | None = None) -> ParseResult:
    quick = quick_parse(text, learned)
    if quick is not None:
        return quick
    if llm is None:
        from llm import get_llm
        llm = get_llm()
    today = today or date.today()
    system = (SYSTEM + f"\nToday is {today:%A, %d %B %Y}. For a date like '3 dec' or '1/12', "
              "set day_offset = (that date - today) in days, e.g. -2 for two days ago.")
    structured = llm.with_structured_output(ParseResult)
    return structured.invoke([("system", system), ("human", text)])


def to_records(result: ParseResult, today: date) -> list[dict]:
    """Convert to plain dicts with real dates and my share of split costs."""
    out = []
    for it in result.items:
        rec = it.model_dump()
        rec["date"] = (today + timedelta(days=it.day_offset)).isoformat()
        if it.amount is not None and it.split_with > 1:
            rec["my_share"] = round(it.amount / it.split_with, 2)
        else:
            rec["my_share"] = it.amount
        out.append(rec)
    return out


def parser_node(state: dict) -> dict:
    result = parse_text(state["user_input"])
    return {"parsed": {"items": to_records(result, date.today())}}
