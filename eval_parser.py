"""Measure parser accuracy on data/parser_eval.jsonl.

Usage:  python eval_parser.py            (needs GOOGLE_API_KEY)
Metrics:
  exact_match   - whole message parsed perfectly (same items, amounts, categories, kinds)
  amount_acc    - expected items whose amount was found
  category_acc  - of matched items, category correct
  kind_acc      - of matched items, expense/lent/borrowed correct
"""
import json
import time

from nodes.parser import parse_text


def match(expected: list[dict], got: list[dict]):
    """Greedy match items by amount. Returns list of (exp, got_or_None)."""
    pool = list(got)
    pairs = []
    for e in expected:
        hit = next((g for g in pool if g["amount"] == e["amount"]), None)
        if hit:
            pool.remove(hit)
        pairs.append((e, hit))
    return pairs, pool


def main(path="data/parser_eval.jsonl", sleep=0.5):
    rows = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    n_items = n_amount = n_cat = n_kind = n_exact = 0
    failures = []
    for r in rows:
        got = [i.model_dump() for i in parse_text(r["text"]).items]
        pairs, extra = match(r["items"], got)
        ok = not extra and len(got) == len(r["items"])
        for e, g in pairs:
            n_items += 1
            if g is None:
                ok = False
                continue
            n_amount += 1
            n_cat += g["category"] == e["category"]
            n_kind += g["kind"] == e["kind"]
            ok &= g["category"] == e["category"] and g["kind"] == e["kind"]
        n_exact += ok
        if not ok:
            failures.append({"text": r["text"], "expected": r["items"], "got": got})
        time.sleep(sleep)  # stay under free-tier rate limits

    print(f"messages      : {len(rows)}")
    print(f"exact_match   : {n_exact / len(rows):.1%}")
    print(f"amount_acc    : {n_amount / n_items:.1%}")
    print(f"category_acc  : {n_cat / max(n_amount, 1):.1%}")
    print(f"kind_acc      : {n_kind / max(n_amount, 1):.1%}")
    with open("data/parser_failures.json", "w", encoding="utf-8") as f:
        json.dump(failures, f, ensure_ascii=False, indent=2)
    print(f"{len(failures)} failures written to data/parser_failures.json")


if __name__ == "__main__":
    main()
