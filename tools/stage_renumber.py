#!/usr/bin/env python3
"""Row 1878 steps 3 + 5 (AP5, AP6, AP9): the KV stage renumbering. DRY by default: it writes nothing anywhere. Only --kv --apply writes (step 5, Jarvis, live); --kv --back undoes it.

    python3 tools/stage_renumber.py --kv                 the live KV (bucket ITEMS, kv_ledger.cli_open('stage-renumber'); tower python)
    python3 tools/stage_renumber.py --rows-json FILE     {ticket: KV row dict} from a file (tests, offline)

The OLD KV numbers (0 Ticket review .. 8 Released; `stage_numbering` absent or 1) become the NEW ones (stage = engine stage 0..6, `stage_numbering` 2, sub_state kept):
7 -> 5, 8 -> 6, 3/4/5 + qa -> 3 + qa, 3..6 + ready_to_merge -> 4 + ready_to_merge, 3..6 + rework -> 4 + rework, 0/1/2 unchanged; a row already numbering 2 is listed 'already 2' and skipped.
A row at 3..6 with NO sub_state is PROVISIONAL (its engine stage is inferred from the number alone): REFUSED, a person places it first. With --place-provisional the engine_view reading is used instead (3/4/5 -> 3 + qa, 6 -> 4 + ready_to_merge).
Any REFUSED row (also a pair outside the rules or an unknown stage_numbering) = NOTHING is planned for any ticket (all-or-nothing). The engine stage of every planned row must equal the engine stage of the old row (the one mapping of the old rows is this tool's own _old_engine_view; the new row is checked by kv_ledger.engine_view): a row that does not is REFUSED too.
Prints one `plan:` line per row, the rows skipped, and the count by (old stage, new stage). Exit 0 planned (or nothing to do), 1 a row REFUSED, 2 NOT CHECKED (input unreadable, a key whose read failed, the KV not reachable).
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from bifrost import kv_ledger, stage_queue  # noqa: E402


def _key(t):
    return (len(str(t)), str(t))


OLD_MAX = 8      # the OLD numbers 0..8 (stage_numbering absent or 1): this tool reads them ITSELF, kv_ledger.engine_view refuses them since row 1878 step 6b (ruling WO-M41431)


def _old_stage(row):
    """PURE. The KV stage int of an OLD-numbering row (0..8), else None."""
    s = row.get("stage")
    return s if isinstance(s, int) and not isinstance(s, bool) and 0 <= s <= OLD_MAX else None


def _old_engine_view(row):
    """PURE. (engine stage, provisional) of an OLD-numbering row (the reader kv_ledger.engine_view had before step 6b, kept HERE): 0,1,2 same, 7 -> 5, 8 -> 6 (no sub_state); 3..6 + qa = 3 (3,4,5 only), + ready_to_merge or rework = 4, no sub_state = provisional (6 = 4, else 3). (None, False) outside the rules."""
    s, sub = _old_stage(row), row.get("sub_state")
    if s is None or (sub is not None and sub not in ("qa", "ready_to_merge", "rework")):
        return None, False
    if s in (0, 1, 2, 7, 8):
        return ({0: 0, 1: 1, 2: 2, 7: 5, 8: 6}[s], False) if sub is None else (None, False)
    if sub == "qa":
        return (3, False) if s in (3, 4, 5) else (None, False)
    if sub in ("ready_to_merge", "rework"):
        return 4, False
    return (4 if s == 6 else 3), True


def plan_row(ticket, row, place_provisional=False):
    """PURE. One row dict -> ('skip', reason) | ('refused', reason) | ('plan', dict(ticket, old, sub, new, new_sub, new_row))."""
    n = kv_ledger.numbering_of(row)
    if n is None:
        return "refused", "ticket %s: stage_numbering %r is not 1 or 2" % (ticket, row.get("stage_numbering") if isinstance(row, dict) else None)
    if n == 2:
        return "skip", "already 2"
    s, sub = _old_stage(row), row.get("sub_state")
    ev = _old_engine_view(row)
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


BY = "stage-renumber"
FIX_LOG = os.path.join(os.path.expanduser(os.environ.get("BIFROST_WO") or "~/wo"), "state", "ledger-fixes.log")


def apply_rows(k, rows, place_provisional=False, out=print):
    """I/O. Step 5 (AP6): plan_rows over `rows`, then ONE Dum-E queue request per planned row (row 2276: k.send_stage, if_rev = the revision read, by stage-renumber); only stage, sub_state and stage_numbering change.
    Returns (code, written, skipped): 0 done, 1 a row refused (nothing written), 2 NOT CHECKED (a row changed or is gone since the read, or a write failed): the run STOPS there. A numbering-2 row is skipped, so a second run writes 0."""
    res = plan_rows(rows, place_provisional)
    if res["refused"]:
        for x in lines_of(res):
            out(x)
        return 1, 0, len(res["skipped"])
    written = 0
    for p in res["plan"]:
        t = p["ticket"]
        try:
            got = k.get(t)
            if got is None or got[0] != rows[t]:
                out("NOT CHECKED: ticket %s changed since the read, stopped after %d written" % (t, written))
                return 2, written, len(res["skipped"])
            k.send_stage(t, p["new_row"].get("stage"), p["new_row"].get("sub_state"), stage_queue.diff_fields(got[0], p["new_row"]) or None, got[1], "stage-renumber", "row 1878 step 5: stage %s -> %s" % (p["old"], p["new"]), by=BY)      # row 2276: one Dum-E request, no guard.write
        except kv_ledger.QueueUnreachable:      # row 2276: one line, the run stops, no direct write
            out(kv_ledger.QUEUE_UNREACHABLE)
            return 2, written, len(res["skipped"])
        except Exception as e:
            out("NOT CHECKED: ticket %s not written (%s), stopped after %d written" % (t, type(e).__name__, written))
            return 2, written, len(res["skipped"])
        written += 1
    return 0, written, len(res["skipped"])


_FIELD = re.compile(r"^(stage|sub_state|stage_numbering) (\S+) -> (\S+)\Z")


def _val(v):
    return None if v == "null" else int(v) if v.isascii() and v.lstrip("-").isdigit() else v


def logged_moves(path):
    """{ticket: {field: (old, new)}} of the LAST `by stage-renumber` line of each row in the guard log; OSError when the log cannot be read."""
    out = {}
    with open(path, errors="replace") as f:
        for ln in f:
            c = ln.rstrip("\n").split("\t")
            if len(c) < 5 or c[1] != "stage-renumber" or c[3] != "by " + BY or not c[2].startswith("row "):
                continue
            ch = {}
            for part in c[4].split("; "):
                m = _FIELD.match(part)
                if m:
                    ch[m.group(1)] = (_val(m.group(2)), _val(m.group(3)))
            out[c[2][4:]] = ch
    return out


def back_rows(k, log_path, out=print):
    """I/O. Step 5 rollback (AP9): each row the log shows renumbered gets its old stage, sub_state and stage_numbering back by compare-and-set. A row already back is skipped; a row at neither value is NOT CHECKED and the run stops.
    Returns (code, written, skipped)."""
    try:
        moves = logged_moves(log_path)
    except OSError:
        out("NOT CHECKED: the guard log could not be read: %s" % log_path)
        return 2, 0, 0
    if not moves:
        out("NOT CHECKED: no stage-renumber line in %s" % log_path)
        return 2, 0, 0
    written = skipped = 0
    for t in sorted(moves, key=_key):
        ch = moves[t]
        try:
            got = k.get(t)
            if got is None:
                out("NOT CHECKED: ticket %s is gone, stopped after %d written" % (t, written))
                return 2, written, skipped
            row = dict(got[0])
            if all(row.get(f) == old for f, (old, new) in ch.items()):
                skipped += 1      # already back
                continue
            if not all(row.get(f) == new for f, (old, new) in ch.items()):
                out("NOT CHECKED: ticket %s is not at the renumbered values, stopped after %d written" % (t, written))
                return 2, written, skipped
            for f, (old, new) in ch.items():
                if old is None:
                    row.pop(f, None)
                else:
                    row[f] = old
            k.send_stage(t, row.get("stage"), row.get("sub_state"), stage_queue.diff_fields(got[0], row) or None, got[1], "stage-renumber-back", "row 1878 step 5 rollback", by=BY)      # row 2276: one Dum-E request, no guard.write
        except kv_ledger.QueueUnreachable:      # row 2276: one line, the run stops, no direct write
            out(kv_ledger.QUEUE_UNREACHABLE)
            return 2, written, skipped
        except Exception as e:
            out("NOT CHECKED: ticket %s not written (%s), stopped after %d written" % (t, type(e).__name__, written))
            return 2, written, skipped
        written += 1
    return 0, written, skipped


def _open_regular(path):
    """open a text file only if it is a regular file (a FIFO would block the open forever; a symlink is refused): the repo helper exit_tick.open_regular. Raises OSError."""
    import exit_tick
    return open(exit_tick.open_regular(path, os.O_RDONLY))


def load_rows(path):
    """{ticket: row dict} from a json file; ValueError when it is not a json object of objects."""
    with _open_regular(path) as f:
        d = json.load(f)
    if not isinstance(d, dict) or not all(isinstance(v, dict) for v in d.values()):
        raise ValueError("not a json object of rows")
    return {str(k): v for k, v in d.items()}


def main(argv=None, out=print, kvl=None, log_path=None):
    ap = argparse.ArgumentParser(description="row 1878: the dry plan of the KV stage renumbering (writes nothing)")
    ap.add_argument("--kv", action="store_true", help="the live KV (bucket ITEMS); read only; tower python only")
    ap.add_argument("--rows-json", help="{ticket: KV row} from a file instead of the KV")
    ap.add_argument("--place-provisional", action="store_true", help="place a 3..6 row with no sub_state by engine_view instead of refusing it")
    ap.add_argument("--apply", action="store_true", help="WRITE the plan to the live KV, one guarded compare-and-set write per row (needs --kv)")
    ap.add_argument("--back", action="store_true", help="undo --apply from the guard log lines by stage-renumber (needs --kv)")
    a = ap.parse_args(argv)
    if bool(a.kv) == bool(a.rows_json):
        ap.error("exactly one of --kv and --rows-json")
    if (a.apply or a.back) and (not a.kv or (a.apply and a.back)):
        ap.error("--apply or --back (not both) need --kv")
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
            if kvl is None:
                k.close()
            return 2
        except Exception:
            if kvl is None:
                k.close()
            raise
    if nc:
        for x in nc:
            out(x)
        out("NOT CHECKED: a key could not be read, NOTHING planned")
        if not a.rows_json and kvl is None:
            k.close()
        return 2
    if a.apply or a.back:
        try:
            code, w, sk = apply_rows(k, rows, a.place_provisional, out) if a.apply else back_rows(k, log_path or FIX_LOG, out)
        finally:
            if kvl is None:
                k.close()
        if code == 0:
            out("stage_renumber %s: %d written, %d skipped" % ("apply" if a.apply else "back", w, sk))
        return code
    if not a.rows_json and kvl is None:
        k.close()
    res = plan_rows(rows, a.place_provisional)
    for x in lines_of(res):
        out(x)
    return 1 if res["refused"] else 0


if __name__ == "__main__":
    sys.exit(main())
