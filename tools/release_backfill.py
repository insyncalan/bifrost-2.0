#!/usr/bin/env python3
"""Row 2221 (N45): the release backfill for the KV rows whose release is empty.

    python3 tools/release_backfill.py --evidence FILE --known 1.1,1.2 --events LOG [--by NAME] [--apply]

FILE = JSON {ticket: {"merge_tag": text, "board_release": text}}: the row's OWN recorded evidence. A release is planned only when every evidence value present is the same known release; no evidence, a value outside the known list or two values that disagree = NOT CHECKED, the row stays empty. Nothing is guessed.
Dry by default (lists the plan, writes 0). With --apply it writes ONLY the release field, one row at a time, through KVLedger.set_release (the guarded KV path, one event line per row), and stops with rc 2 naming the row at the first failed write.
Exit 0 = ran, 2 = NOT CHECKED (no live KV, bad input, a write failed). The live KV and the live apply are Jarvis's: this tool is tested on fakes only."""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from bifrost import kv_ledger  # noqa: E402

SOURCES = ("merge_tag", "board_release")


def _empty(v):
    return v is None or v == ""


def _plan_row(t, r, ev, known):
    nc = lambda why: dict(ticket=t, status="NOT CHECKED", release=None, evidence=None, reason=why)
    if not isinstance(r, dict):
        return nc("the row is not an object")
    if kv_ledger.numbering_of(r) != 2:
        return nc("the stage_numbering is not 2 (old-number rows are not read)")
    if isinstance(r.get("stage"), bool) or not isinstance(r.get("stage"), int):
        return nc("the stage is not a whole number")
    if r["stage"] != 6:
        return nc("the stage is %s, a release is set only at stage 6" % r["stage"])
    if not isinstance(ev, dict):
        return nc("no recorded evidence (merge tag or board Release)")
    got = {s: ev[s] for s in SOURCES if not _empty(ev.get(s))}
    if not got:
        return nc("no recorded evidence (merge tag or board Release)")
    for s, v in got.items():
        if not isinstance(v, str) or v not in known or not v.isprintable():
            return nc("%s is not a known release" % s)
    if len(set(got.values())) > 1:
        return nc("the evidence disagrees (%s)" % ", ".join("%s %s" % (s, v) for s, v in sorted(got.items())))
    s = next(x for x in SOURCES if x in got)
    return dict(ticket=t, status="plan", release=got[s], evidence=s, reason=None)


def plan(rows, evidence, known):
    """PURE. One entry per row whose release is empty (and per row that is not an object): {ticket, status 'plan'|'NOT CHECKED', release, evidence, reason}. A row that holds a release is not listed. Ticket order."""
    ev = evidence if isinstance(evidence, dict) else {}
    out = []
    for t in sorted(rows, key=lambda x: (len(str(x)), str(x))):
        r = rows[t]
        if isinstance(r, dict) and not _empty(r.get("release")):
            continue
        out.append(_plan_row(str(t), r, ev.get(str(t)), known))
    return out


def run(kvl, evidence, known, apply=False, out=print):
    """-> rc. Reads the rows, prints the plan; with apply writes the planned rows one at a time and stops at the first failure (rc 2, the row named)."""
    try:
        rows = kvl.rows()
    except kv_ledger.NotChecked as e:
        out(str(e) + "\n")
        return 2
    pl = plan(rows, evidence, known)
    for p in pl:
        out("row %s: %s\n" % (p["ticket"], ("release %s from %s" % (p["release"], p["evidence"])) if p["status"] == "plan" else "NOT CHECKED, %s" % p["reason"]))
    todo = [p for p in pl if p["status"] == "plan"]
    out("%d rows with release empty, %d planned, %d NOT CHECKED, %s\n" % (len(pl), len(todo), len(pl) - len(todo), "applying" if apply else "dry, nothing written"))
    if not apply:
        return 0
    done = skipped = 0
    for p in todo:
        try:
            res = kvl.set_release(p["ticket"], p["release"], known, cmd="release_backfill", reason="release backfill row 2221 from %s" % p["evidence"], apply=True)
        except BaseException as e:
            if isinstance(e, KeyboardInterrupt):
                raise
            out("NOT CHECKED: stopped at row %s: %s; %d written before it\n" % (p["ticket"], str(e)[:120] or type(e).__name__, done))
            return 2
        if isinstance(res, dict) and res.get("applied") is True:
            done += 1
        elif isinstance(res, dict) and res.get("applied") is False and isinstance(res.get("release"), str) and res["release"] in known:
            skipped += 1      # READ 1056 (2): a row that gained a valid release meanwhile is kept, 0 writes, named, not counted
            out("row %s skipped: it already holds release %s, nothing written\n" % (p["ticket"], res["release"]))
        else:      # READ 1056 (Hawkeye): any other result is not a write that happened
            out("NOT CHECKED: stopped at row %s: set_release returned %s, not an applied write; %d written before it\n" % (p["ticket"], repr(res)[:80], done))
            return 2
    out("%d rows written%s\n" % (done, ", %d skipped" % skipped if skipped else ""))
    return 0


def main(argv=None, opener=None, out=sys.stdout.write):
    ap = argparse.ArgumentParser()
    ap.add_argument("--evidence", required=True)
    ap.add_argument("--known", required=True)
    ap.add_argument("--events", required=True)
    ap.add_argument("--by", default="release_backfill")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    try:
        with open(a.evidence, encoding="utf-8") as f:
            evidence = json.load(f)
    except (OSError, ValueError):
        out("NOT CHECKED: the evidence file is not readable JSON\n")
        return 2
    known = tuple(x for x in a.known.split(",") if x)
    try:
        kvl = (opener or kv_ledger.open_live)(a.by)
        kvl.events = kv_ledger.WriteLog(a.events)
    except kv_ledger.NotChecked as e:
        out(str(e) + "\n")
        return 2
    try:
        return run(kvl, evidence, known, apply=a.apply, out=out)
    finally:
        kvl.close()


if __name__ == "__main__":
    sys.exit(main())
