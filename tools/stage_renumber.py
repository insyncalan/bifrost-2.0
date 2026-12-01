#!/usr/bin/env python3
"""Row 1878 step 3 (AP5): the DRY plan of the KV stage renumbering, nothing else. NO apply, NO --back, it writes nothing anywhere.

    python3 tools/stage_renumber.py --kv                 the live KV (bucket ITEMS, kv_ledger.cli_open('stage-renumber'); tower python)
    python3 tools/stage_renumber.py --rows-json FILE     {ticket: KV row dict} from a file (tests, offline)

The OLD KV numbers (0 Ticket review .. 8 Released; `stage_numbering` absent or 1) become the NEW ones (stage = engine stage 0..6, `stage_numbering` 2, sub_state kept):
7 -> 5, 8 -> 6, 3/4/5 + qa -> 3 + qa, 3..6 + ready_to_merge -> 4 + ready_to_merge, 3..6 + rework -> 4 + rework, 0/1/2 unchanged; a row already numbering 2 is listed 'already 2' and skipped.
A row at 3..6 with NO sub_state is PROVISIONAL (its engine stage is inferred from the number alone): REFUSED, a person places it first. With --place-provisional the engine_view reading is used instead (3/4/5 -> 3 + qa, 6 -> 4 + ready_to_merge).
Any REFUSED row (also a pair outside the rules or an unknown stage_numbering) = NOTHING is planned for any ticket (all-or-nothing). The engine stage of every planned row must equal the engine stage of the old row (kv_ledger.engine_view is the one mapping): a row that does not is REFUSED too.
Prints one `plan:` line per row, the rows skipped, and the count by (old stage, new stage). Exit 0 planned (or nothing to do), 1 a row REFUSED, 2 NOT CHECKED (input unreadable, a key whose read failed, the KV not reachable).
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from bifrost import kv_ledger  # noqa: E402


def _key(t):
    return (len(str(t)), str(t))


def plan_row(ticket, row, place_provisional=False):
    """PURE. One row dict -> ('skip', reason) | ('refused', reason) | ('plan', dict(ticket, old, sub, new, new_sub, new_row))."""
    n = kv_ledger.numbering_of(row)
    if n is None:
        return "refused", "ticket %s: stage_numbering %r is not 1 or 2" % (ticket, row.get("stage_numbering") if isinstance(row, dict) else None)
    if n == 2:
        return "skip", "already 2"
    s, sub = kv_ledger.kv_stage_of(row), row.get("sub_state")
    ev = kv_ledger.engine_view(row)
    if s is None or ev[0] is None:
        return "refused", "ticket %s: KV stage %r with sub_state %r is outside the stage rules" % (ticket, row.get("stage"), sub)
    if ev[1] and not place_provisional:
        return "refused", "ticket %s: KV stage %r with no sub_state is provisional, a person places it first" % (ticket, s)
    new_sub = sub
    if s in (3, 4, 5, 6):
        new_sub = sub or ("ready_to_merge" if ev[0] == 4 else "qa")
    new = ev[0]
    new_row = dict(row, stage=new, stage_numbering=2)
    if new_sub is None:
        new_row.pop("sub_state", None)
    else:
        new_row["sub_state"] = new_sub
    if kv_ledger.engine_view(new_row)[0] != ev[0]:      # the single mapping must agree with itself: else nothing is planned
        return "refused", "ticket %s: the new row (stage %r sub_state %r) does not read as engine stage %r" % (ticket, new, new_sub, ev[0])
    return "plan", dict(ticket=str(ticket), old=s, sub=sub, new=new, new_sub=new_sub, new_row=new_row)


def plan_rows(rows, place_provisional=False):
    """PURE. {ticket: row} -> dict(plan=[...], skipped=[(ticket, reason)], refused=[line], counts={(old, new): n}); a non-dict row is REFUSED. plan is EMPTY when anything is refused."""
    plan, skipped, refused, counts = [], [], [], {}
    for t in sorted(rows, key=_key):
        r = rows[t]
        if not isinstance(r, dict):
            refused.append("ticket %s: not a row" % t)
            continue
        kind, v = plan_row(t, r, place_provisional)
        if kind == "skip":
            skipped.append((str(t), v))
        elif kind == "refused":
            refused.append(v)
        else:
            plan.append(v)
            counts[(v["old"], v["new"])] = counts.get((v["old"], v["new"]), 0) + 1
    if refused:
        plan, counts = [], {}
    return dict(plan=plan, skipped=skipped, refused=refused, counts=counts)


def lines_of(res):
    """PURE. The printed lines of plan_rows' result."""
    if res["refused"]:
        return ["REFUSED: %s" % x for x in res["refused"]] + ["REFUSED: %d row(s) refused, NOTHING planned for any ticket" % len(res["refused"])]
    out = ["plan: ticket %s stage %s sub_state %s -> stage %s sub_state %s stage_numbering 2" % (p["ticket"], p["old"], p["sub"] or "-", p["new"], p["new_sub"] or "-") for p in res["plan"]]
    out += ["skipped: ticket %s: %s" % (t, why) for t, why in res["skipped"]]
    out += ["count: old %s -> new %s: %d" % (o, n, c) for (o, n), c in sorted(res["counts"].items())]
    out.append("stage_renumber dry: %d planned, %d skipped, nothing written" % (len(res["plan"]), len(res["skipped"])))
    return out


def load_rows(path):
    """{ticket: row dict} from a json file; ValueError when it is not a json object of objects."""
    with open(path) as f:
        d = json.load(f)
    if not isinstance(d, dict) or not all(isinstance(v, dict) for v in d.values()):
        raise ValueError("not a json object of rows")
    return {str(k): v for k, v in d.items()}


def main(argv=None, out=print, kvl=None):
    ap = argparse.ArgumentParser(description="row 1878: the dry plan of the KV stage renumbering (writes nothing)")
    ap.add_argument("--kv", action="store_true", help="the live KV (bucket ITEMS); read only; tower python only")
    ap.add_argument("--rows-json", help="{ticket: KV row} from a file instead of the KV")
    ap.add_argument("--place-provisional", action="store_true", help="place a 3..6 row with no sub_state by engine_view instead of refusing it")
    a = ap.parse_args(argv)
    if bool(a.kv) == bool(a.rows_json):
        ap.error("exactly one of --kv and --rows-json")
    nc = []
    if a.rows_json:
        try:
            rows = load_rows(a.rows_json)
        except (OSError, ValueError):
            out("NOT CHECKED: the rows file could not be read: %s" % a.rows_json)
            return 2
    else:
        k = kvl if kvl is not None else kv_ledger.cli_open("stage-renumber")
        if k is None:
            return 2
        try:
            rows = k.rows()
            nc = k.failed_lines()
        except kv_ledger.NotChecked as e:
            out(str(e))
            return 2
        finally:
            if kvl is None:
                k.close()
    if nc:
        for x in nc:
            out(x)
        out("NOT CHECKED: a key could not be read, NOTHING planned")
        return 2
    res = plan_rows(rows, a.place_provisional)
    for x in lines_of(res):
        out(x)
    return 1 if res["refused"] else 0


if __name__ == "__main__":
    sys.exit(main())
