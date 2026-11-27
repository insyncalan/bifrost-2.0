"""P9b: which key maps a project #3 card to a ledger row? Reads two files, writes nothing, calls nothing.
  python3 engine/tools/card_key_check.py --cards CARDS.json --rows ROWS.json
CARDS.json: a list (or {"cards": [...]}) of {number, title, ...} (Jarvis's board dump, 27-11). ROWS.json: `python3 ledger.py list --json` output ({"rows": [...]}) or a list.
Prints counts for: (A) card number == ledger row id, (B) card title == ledger title (trimmed, lowercase, spaces collapsed), both, either, neither, and the ledger rows with a real release (1.3, 1.3.6 ...)
that no card reaches. Samples are capped at 8. Exit 0; exit 2 when a file cannot be read."""
import argparse
import json
import re
import sys

REAL = re.compile(r"^\d+(\.\d+)+$")


def norm(t):
    return re.sub(r"\s+", " ", str(t or "").strip().lower())


def load(path, key):
    data = json.load(open(path, encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get(key)
    if not isinstance(data, list):
        raise ValueError("%s: no list of %s" % (path, key))
    return data


def analyse(cards, rows):
    by_row = {r["row"]: r for r in rows}
    by_title = {}
    for r in rows:
        by_title.setdefault(norm(r["title"]), []).append(r["row"])
    a = [c for c in cards if c["number"] in by_row]
    b = [c for c in cards if norm(c["title"]) in by_title]
    both = [c for c in cards if c["number"] in by_row and norm(c["title"]) in by_title]
    same = [c for c in both if c["number"] in by_title[norm(c["title"])]]
    either = {c["number"] for c in a} | {c["number"] for c in b}
    reached_num = {c["number"] for c in cards} & set(by_row)
    reached_title = {row for c in b for row in by_title[norm(c["title"])]}
    real = [r for r in rows if isinstance(r.get("release"), str) and REAL.match(r["release"].strip())]
    s = lambda xs: xs[:8]
    return {
        "cards": len(cards), "rows": len(rows), "distinct_card_numbers": len({c["number"] for c in cards}),
        "A_number_is_a_row_id": len(a), "B_title_equals_a_ledger_title": len(b), "both": len(both), "both_and_same_row": len(same),
        "number_and_title_point_at_different_rows": [(c["number"], by_title[norm(c["title"])]) for c in both if c["number"] not in by_title[norm(c["title"])]][:8],
        "neither": len(cards) - len({id(c) for c in a} | {id(c) for c in b}),
        "neither_sample": [(c["number"], c["title"][:50]) for c in cards if c["number"] not in by_row and norm(c["title"]) not in by_title][:8],
        "number_matches_title_differs_sample": [(c["number"], c["title"][:40], by_row[c["number"]]["title"][:40]) for c in a if norm(c["title"]) != norm(by_row[c["number"]]["title"])][:8],
        "number_matches_title_differs": len([c for c in a if norm(c["title"]) != norm(by_row[c["number"]]["title"])]),
        "rows_reached_by_number": len(reached_num), "rows_reached_by_title": len(reached_title), "rows_reached_by_either": len(reached_num | reached_title),
        "rows_with_real_release": len(real), "real_release_rows_with_no_card_by_number": len([r for r in real if r["row"] not in reached_num]),
        "real_release_rows_with_no_card_by_number_or_title": len([r for r in real if r["row"] not in reached_num | reached_title]),
        "real_release_rows_without_card_sample": [(r["row"], r["release"], r["stage"], r["title"][:40]) for r in real if r["row"] not in reached_num | reached_title][:8],
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--cards", required=True)
    ap.add_argument("--rows", required=True)
    a = ap.parse_args(argv)
    try:
        cards, rows = load(a.cards, "cards"), load(a.rows, "rows")
    except (OSError, ValueError) as e:
        print("NOT CHECKED: %s" % e)
        return 2
    for k, v in analyse(cards, rows).items():
        print("%s: %s" % (k, v))
    return 0


if __name__ == "__main__":
    sys.exit(main())
