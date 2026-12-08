#!/usr/bin/env python3
"""check_moves: the checks that REALLY need the live KV (bucket ITEMS) and so are not unit tests. NOT a test file: it is not collected by unittest discovery and runs only when asked.
Run on the tower with the tower python, as the owner:   ~/wo/venv/bin/python engine/live_kv/check_moves.py

run(kvl) -> [(name, ok, detail)]; ok is True, False, or None (= NOT CHECKED / NOT DONE: said, never guessed).
Reads only, except ONE write check on the reserved key _test/step1 (not an item key: item keys are digits and are never touched here): created through ledger_guard.write(..., mode='create') or, when an earlier run left it (title 'check_moves test key'), reset to stage 2 by write(mode='update'); moved once through back_move.run_kv, then removed with ledger_guard.remove_test_key when the module has it (tower-patch/ledger_guard_test_cleanup.patch), else NOT DONE and the key stays. A key with another title is never touched.
The guard's log line for a non-item key goes to guard.KEYLOG (ledger-keys.log), which this reads to count lines.
Written without NATS access: the author could not run it. Never prints a credential.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import back_move, kv_ledger  # noqa: E402

KEY = "_test/step1"


def guard_sender(kvl, g):
    """Row 2276: a TEST-ONLY stage_sender for this live check of the guard on the throwaway key _test/step1. This file is not a tick; a tick never writes in its own process, but this check exists to see the guard accept or refuse a write, so its sender applies the request straight to ledger_guard.write (the request is the one KVLedger.send_stage built)."""
    def sender(op, row, payload, key, by, reason):
        got = kvl.get(row)
        old, rev = got
        new = dict(old, stage=payload["stage"])
        if payload["sub_state"] is None:
            new.pop("sub_state", None)
        else:
            new["sub_state"] = payload["sub_state"]
        new.update(payload["fields"] or {})
        return kvl._run(g.write(kvl.b, row, new, by=by, cmd=key[len("tick-"):].rsplit("-", 2)[0], mode="update", last=payload["if_rev"], old=old, reason=reason, log_path=kvl.log_path))
    return sender
NOT_DONE_LEFT = "NOT DONE: test key %s left, the owner removes it" % KEY


TITLE = "check_moves test key"
NOT_DONE_NO_CLEANUP = "NOT DONE: no guarded cleanup on this ledger_guard: apply tower-patch/ledger_guard_test_cleanup.patch"


def expected_log_fields(key, by, cmd, fields=()):
    """The parts a guard log line must carry, as text: the cmd, the row label ('row N' for an item key, 'key K' otherwise), 'by NAME', and the changed field names. Pure."""
    label = ("row %s" if str(key).isdigit() else "key %s") % key
    return [cmd, label, "by %s" % by] + list(fields)


def log_line_ok(line, key, by, cmd, fields=()):
    """True when one guard log line (ledger_guard.line(): dubai time, cmd, label, by, desc, reason, APPLIED, rev N, tab separated) has the right cmd, row label, by, a description naming every changed field, 'APPLIED' and a numeric rev. Pure."""
    p = (line or "").split("\t")
    if len(p) < 8:
        return False
    time_, c, label, who, desc = p[0], p[1], p[2], p[3], p[4]
    want = expected_log_fields(key, by, cmd, fields)
    return (c == want[0] and label == want[1] and who == want[2] and p[5].startswith("reason:")
            and all(f in desc for f in fields) and p[-2] == "APPLIED" and re.fullmatch(r"rev \d+", p[-1]) is not None)


def _log_lines(path):
    try:
        with open(path, errors="replace") as f:
            return f.read().splitlines()
    except OSError:
        return None


def run(kvl):
    """The live checks over a KVLedger from kv_ledger.open_live (over the GuardedKV bucket). Always returns a list; NOT CHECKED when the KV cannot be reached."""
    out = []

    def add(name, ok, detail=""):
        out.append((name, ok, detail))

    if kvl is None:
        return [("kv reachable", None, "NOT CHECKED: live KV not reachable (no KVLedger given)")]
    g = kvl.guard
    try:
        keys = kvl._run(kvl.b.keys())
    except Exception as e:
        if type(e).__name__ not in ("NoKeysError", "KeyNotFound"):      # an empty bucket is reachable; anything else is not
            return [("kv reachable", None, "NOT CHECKED: live KV not reachable: %s" % (str(e)[:120] or type(e).__name__))]
        keys = []
    add("kv reachable", True, "%d keys" % len(list(keys)))

    # reads
    rows = kvl.rows()
    add("rows() are the item keys only", all(k.isdigit() for k in rows) and KEY not in rows, "%d item rows" % len(rows))
    add("get() of a missing key is None", kvl.get("_test/never-written") is None)

    guarded = isinstance(kvl.b, getattr(g, "GuardedKV", ()))
    if not guarded:
        add("bucket is the guarded one", None, "NOT CHECKED: the bucket is not a GuardedKV, the write checks were not run (a write could be unlogged)")
        return out
    add("bucket is the guarded one", True)

    # refusals that write nothing
    try:
        kvl._run(kvl.b.put(KEY, b"{}"))
        add("a direct write to the guarded bucket is refused", False, "put was accepted: %s written directly, the owner removes it" % KEY)
        return out
    except g.DirectWriteRefused:
        add("a direct write to the guarded bucket is refused", True)
    except Exception as e:
        add("a direct write to the guarded bucket is refused", None, "NOT CHECKED: %s" % type(e).__name__)
    try:
        kvl._run(g.write(kvl.b, KEY, {"stage": 2}, by="", cmd="check_moves", mode="create", reason="empty by"))
        add("an empty by is refused", False, "write with by='' was accepted")
        return out
    except g.DirectWriteRefused:
        add("an empty by is refused", True)
    except Exception as e:
        add("an empty by is refused", None, "NOT CHECKED: %s" % type(e).__name__)

    me = kvl.by or "check-moves"
    have = kvl.get(KEY)
    create = have is None
    if have is not None:
        if not isinstance(have[0], dict) or have[0].get("title") != TITLE:
            add("test key is ours", None, "NOT DONE: %s exists and is not the check_moves test key (title differs), left alone; the write checks were not run" % KEY)
            return out
        try:
            kvl._run(g.write(kvl.b, KEY, {"row": 0, "stage": 2, "title": TITLE}, by=me, cmd="check_moves reset", mode="update", last=have[1], reason="live check reset"))
        except Exception as e:
            add("the test key is reset to stage 2", False, "%s: %s" % (type(e).__name__, str(e)[:160]))
            return out
        add("the test key is reset to stage 2", True, "left by an earlier run")

    # the write check on the reserved key
    log = getattr(g, "KEYLOG", None)
    n0 = _log_lines(log) if log else None
    if create:
        try:
            rev0 = kvl._run(g.write(kvl.b, KEY, {"row": 0, "stage": 2, "title": TITLE}, by=me, cmd="check_moves", mode="create", reason="live check create"))
        except Exception as e:
            add("a create through ledger_guard.write", False, "%s: %s" % (type(e).__name__, str(e)[:160]))
            return out
        n1 = _log_lines(log) if log else None
        add("a create through ledger_guard.write writes one log line", None if n0 is None or n1 is None else (len(n1) - len(n0) == 1 and log_line_ok(n1[-1], KEY, me, "check_moves", ("row", "stage", "title"))),
            "NOT CHECKED: log %s not readable" % log if n0 is None or n1 is None else n1[-1][:160])
    try:
        got = kvl.get(KEY)
        add("the created row is read back", got is not None and got[0].get("stage") == 2, "rev %s" % (got[1] if got else None))

        # a dry run leaves the revision and the log unchanged
        before = kvl.get(KEY)
        nb = _log_lines(log) if log else None
        r = kvl.move(KEY, 1, "check_moves", "live dry", apply=False)
        after = kvl.get(KEY)
        na = _log_lines(log) if log else None
        add("a dry move leaves the revision and the log unchanged", before[1] == after[1] and not r["applied"] and (nb is None or na == nb), "rev %s" % after[1])
        r = back_move.run_kv(kvl, KEY, "1", apply=False)
        add("run_kv dry leaves the revision unchanged", r[0] == 0 and kvl.get(KEY)[1] == before[1], r[1][0] if r[1] else "")

        # an empty name is refused by the guard, nothing written
        k0 = kv_ledger.KVLedger(kvl.b, g, by=" ", loop=kvl.loop, stage_sender=guard_sender(kvl, g))      # row 2276: a test-only sender, the check is of the guard
        try:
            k0.move(KEY, 1, "check_moves", "live empty by", apply=True)
            add("a move with an empty by is refused and writes nothing", False, "the move was accepted")
        except g.DirectWriteRefused:
            add("a move with an empty by is refused and writes nothing", kvl.get(KEY)[1] == before[1])

        # the apply path: one write, one log line, the other fields kept
        nb = _log_lines(log) if log else None
        kvs = kv_ledger.KVLedger(kvl.b, g, by=kvl.by, log_path=kvl.log_path, loop=kvl.loop, stage_sender=guard_sender(kvl, g))      # row 2276: the same test-only sender for the apply path of this check
        code, lines = back_move.run_kv(kvs, KEY, "1", apply=True)
        row = kvl.get(KEY)
        na = _log_lines(log) if log else None
        add("run_kv apply moves the row through the guard", code == 0 and row is not None and row[0].get("stage") == 1 and row[0].get("title") == "check_moves test key" and row[1] != before[1], "; ".join(lines))
        add("a move writes one log line through ledger_guard.write", None if nb is None or na is None else (len(na) - len(nb) == 1 and log_line_ok(na[-1], KEY, me, "back_move", ("stage",))),
            "NOT CHECKED: log %s not readable" % log if nb is None or na is None else na[-1][:160])
    except Exception as e:
        add("the write checks ran to the end", False, "%s: %s" % (type(e).__name__, str(e)[:160]))
    finally:
        rm = getattr(g, "remove_test_key", None)
        if rm is None:
            add("test key removed", None, NOT_DONE_NO_CLEANUP)
        else:
            try:
                kvl._run(rm(kvl.b, KEY, by=me, reason="check_moves cleanup"))
                gone = kvl.get(KEY) is None
                add("test key removed", gone, "" if gone else NOT_DONE_LEFT)
            except g.DirectWriteRefused as e:
                add("test key removed", None, "NOT DONE: %s" % str(e)[:160])
            except Exception as e:
                add("test key removed", None, "%s (%s)" % (NOT_DONE_LEFT, type(e).__name__))
    return out


def main(argv=None):
    try:
        kvl = kv_ledger.open_live(by="check-moves")
    except kv_ledger.NotChecked as e:
        print(str(e))
        return 2
    try:
        res = run(kvl)
    finally:
        kvl.close()
    for name, ok, detail in res:
        print("%s: %s%s" % ({True: "OK", False: "FAIL", None: "NOT CHECKED"}[ok], name, (" (%s)" % detail) if detail else ""))
    if any(ok is False for _, ok, _ in res):
        return 1
    return 2 if any(ok is None for _, ok, _ in res) else 0


if __name__ == "__main__":
    sys.exit(main())
