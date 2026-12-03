#!/usr/bin/env python3
"""live_kv_check: the ONE entry point the owner runs on the tower (tower python ~/wo/venv/bin/python) for the live reads of the KV bucket ITEMS. NOT a test file.
This script itself is READ ONLY: it never writes the KV (the only writer in the whole run is live_kv.check_moves, and only on the reserved key _test/step1),
never prints a credential, and says NOT CHECKED (exit 2, one line) when the KV cannot be reached. Written without NATS access: the live path has not been run by its author.

  ~/wo/venv/bin/python engine/live_kv/live_kv_check.py [all]      rows count, KV stage -> engine view table, rows outside the stage rules, rows missing ready_hash / entry_head, then live_kv.check_moves.run and live_kv.check_reads.run
  ~/wo/venv/bin/python engine/live_kv/live_kv_check.py pickup 1388 1389 --quote "<pickup words>" [--queue q.json ... the pickup_path input files]
Exit 0 all ok, 1 a check failed, 2 NOT CHECKED.
"""
import argparse
import importlib
import json
import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import kv_ledger  # noqa: E402
import pickup_path  # noqa: E402


def check_pickup(kvl, tickets, quote="live_kv_check", head=None, inputs=None):
    """Read the live rows and print the pickup plan for `tickets` (dry: apply is never passed). -> the run_kv result (also printed as JSON)."""
    head = head or subprocess.run(["git", "-C", ROOT, "rev-parse", "origin/main"], capture_output=True, text=True, check=True).stdout.strip()
    out = pickup_path.run_kv(kvl, [str(t) for t in tickets], head, quote, inputs or {}, apply=False)
    print(json.dumps(out, indent=1, sort_keys=True))
    for r in out["rows"]:
        print("%s: %s%s" % (r["ticket"], r["action"], " (%s)" % r["skipped"] if r.get("skipped") else ""))
    return out


def stage_table_n(rows):
    """Pure. {ticket: row} -> sorted list of (KV stage, engine stage or None, provisional, numbering, count) over the rows with an int stage; numbering is 1 (old numbers, `stage_numbering` absent or 1), 2 (new numbers) or None (an unknown numbering: NOT CHECKED)."""
    c = {}
    for r in rows.values():
        s = r.get("stage") if isinstance(r, dict) else None
        if not isinstance(s, int) or isinstance(s, bool):
            continue
        try:
            e, prov = kv_ledger.engine_view(r)
        except kv_ledger.NotChecked:      # row 1878 step 6b: an old-numbering row or a stage 7/8 is refused by engine_view: listed as outside the rules
            e, prov = None, False
        k = (s, e, prov, kv_ledger.numbering_of(r))
        c[k] = c.get(k, 0) + 1
    return [k + (n,) for k, n in sorted(c.items(), key=lambda x: (x[0][0], -1 if x[0][1] is None else x[0][1], x[0][2], str(x[0][3])))]


def stage_table(rows):
    """Pure. {ticket: row} -> sorted list of (KV stage, engine stage or None, provisional, count) over the rows with an int stage (the numbering is stage_table_n's)."""
    c = {}
    for s, e, p, _n, k in stage_table_n(rows):
        c[(s, e, p)] = c.get((s, e, p), 0) + k
    return [(s, e, p, n) for (s, e, p), n in sorted(c.items(), key=lambda x: (x[0][0], -1 if x[0][1] is None else x[0][1], x[0][2]))]


def _engine_or_none(r):
    """Pure. The engine stage of a row, None when engine_view refuses it (NotChecked: not numbering 2, stage 7/8) or the pair is outside the rules."""
    try:
        return kv_ledger.engine_view(r)[0]
    except kv_ledger.NotChecked:
        return None


def outside_rules(rows):
    """Pure. [(ticket, stage, sub_state)] of the rows whose (stage, sub_state) pair is outside the stage rules (NOT CHECKED), sorted by ticket number."""
    out = [(t, r.get("stage") if isinstance(r, dict) else None, r.get("sub_state") if isinstance(r, dict) else None) for t, r in rows.items()
           if _engine_or_none(r) is None]
    return sorted(out, key=lambda x: (int(x[0]) if str(x[0]).isdigit() else 1 << 60, str(x[0])))


def missing_r2(rows):
    """Pure. -> {"ready_hash": n, "entry_head": n}: rows without the field (absent, None or empty)."""
    return {f: sum(1 for r in rows.values() if not (isinstance(r, dict) and r.get(f))) for f in ("ready_hash", "entry_head")}


def summary_lines(rows):
    """Pure. The printed summary of the rows."""
    L = ["rows: %d" % len(rows), "KV stage -> engine view (engine stage, provisional):"]
    for s, e, p, num, n in stage_table_n(rows):
        name = "old numbering, refused" if num == 1 else kv_ledger.STAGE_NAMES_KV.get(s, "?") + ", stage_numbering 2" if num == 2 else "?, stage_numbering unknown"
        L.append("  KV %d (%s) -> %s%s: %d" % (s, name, "NOT CHECKED (outside the rules)" if e is None else "engine %d" % e, " provisional" if p else "", n))
    bad = outside_rules(rows)
    L.append("rows outside the stage rules (NOT CHECKED): %d" % len(bad))
    L += ["  %s: stage %r sub_state %r" % b for b in bad]
    m = missing_r2(rows)
    L.append("rows missing ready_hash: %d, missing entry_head: %d (of %d)" % (m["ready_hash"], m["entry_head"], len(rows)))
    return L


def run_all(kvl, out=print):
    """Print the summary, then the live checks of live_kv.check_moves and live_kv.check_reads (each returns [(name, ok, detail)]; a missing module is said, not skipped silently). -> exit code 0 or 1."""
    for line in summary_lines(kvl.rows()):
        out(line)
    failed = False
    for mod in ("check_moves", "check_reads"):
        try:
            m = importlib.import_module("live_kv." + mod)
        except ImportError:
            out("%s: NOT CHECKED (module not present)" % mod)
            continue
        for name, ok, detail in m.run(kvl):
            out("%s %s %s: %s" % (mod, "ok  " if ok else "FAIL", name, detail))
            failed = failed or not ok
    return 1 if failed else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("what", nargs="?", choices=["all", "pickup"], default="all")
    ap.add_argument("tickets", nargs="*")
    ap.add_argument("--quote", default="live_kv_check")
    ap.add_argument("--head")
    for k in pickup_path.INPUTS:
        ap.add_argument("--" + k.replace("_", "-"), dest=k)
    a = ap.parse_args(argv)
    if a.what == "pickup" and not a.tickets:
        ap.error("pickup needs tickets")
    try:
        kvl = kv_ledger.open_live(by="live-kv-check")
    except kv_ledger.NotChecked as e:
        print(str(e))
        return 2
    try:
        if a.what == "all":
            return run_all(kvl)
        out = check_pickup(kvl, a.tickets, a.quote, a.head, {k: getattr(a, k) for k in pickup_path.INPUTS})
    finally:
        kvl.close()
    return pickup_path.kv_exit(out)


if __name__ == "__main__":
    sys.exit(main())
