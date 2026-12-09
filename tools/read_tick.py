#!/usr/bin/env python3
"""read_tick --kv [--facts-dir DIR | --facts FILE ...] [--apply]: turn the READ comments held by the facts files of tools/gh_facts_collect.py ({ticket: facts}, default folder ~/wo/state/gh-facts) into read_record entries and hand them to tools/read_record_write.py (the existing writer). Only rows at KV stage 2 to 6 are written (kv_stage_of as stored under either numbering; 2 to 6 like the collector, ruling Jarvis 16:52). Dry by default: prints `entry` lines and what would be written. --apply writes through the guarded helper only. Reads local files and the KV; never calls GitHub.
A facts file that cannot be read, or whose comments were not read in full, is NOT CHECKED for that ticket only; the rest goes on. A fact for a ticket with no KV row is skipped and counted (`T: skipped: no KV row`, then one line `no KV row: skipped <n>`; not NOT CHECKED, no exit code). A ticket key that is not plain digits is NOT CHECKED and never reaches the KV. A KV read that fails, or facts that are not an object for a row that exists, is still NOT CHECKED.
AGE RULE (defect 2235, the facts FOLDER only, not a file named with --facts): a facts file whose read_at is older than facts_age.FACTS_MAX_AGE_HOURS, or has none, a future one or a read_at that is not text of the collector's form, is `<file>: NOT CHECKED: facts file <why>` (the age named), rc 2, never read as current, never deleted; so is a file name with a space, a control character or '..'. A file that cannot be read as a regular file (FIFO, symlink) is NOT CHECKED by load().
Exit 0 = every line done or unchanged, 1 = a rule refused a read (REFUSED), 2 = anything NOT CHECKED."""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import gh_facts, kv_ledger, read_tick  # noqa: E402
import read_record_write  # noqa: E402
import exit_tick  # noqa: E402      # _load: a regular file only (a FIFO or a symlink is refused, never opened), too deep nesting is ValueError
import facts_age  # noqa: E402      # FACTS_MAX_AGE_HOURS and facts_age_why: the one age rule

DEFAULT_DIR = "~/wo/state/gh-facts"


def load(path):
    """-> ({ticket: facts}, None) or (None, note)."""
    try:
        d = exit_tick._load(path)
    except (OSError, ValueError, RecursionError) as e:      # RecursionError: a deeply nested file is NOT CHECKED, not a traceback
        return None, "%s: NOT CHECKED: facts file: %s" % (os.path.basename(path), type(e).__name__)
    if not isinstance(d, dict) or not d:
        return None, "%s: NOT CHECKED: facts file is not a {ticket: facts} object" % os.path.basename(path)
    return d, None


def _ticket_ok(t):
    """True for a plain ASCII-digit ticket key of 1 to 18 characters: the only keys that may reach the KV."""
    return isinstance(t, str) and 1 <= len(t) <= 18 and t.isascii() and t.isdigit()


def _superseding(kvl, paths):
    """-> {(path, ticket): (old head8, new head8)} for a facts file whose head8 differs from the KV row's gh_state.head_sha AND another file of the same ticket in this run has a later read_at (row 1902). Anything unreadable is not superseded: it counts as before."""
    facts = {}
    for p in paths:
        d, _ = load(p)
        for t, f in (d or {}).items():
            if _ticket_ok(t) and isinstance(f, dict) and isinstance(f.get("head8"), str):
                facts.setdefault(t, []).append((p, f))
    out = {}
    for t, fs in facts.items():
        if len(fs) < 2:
            continue
        try:
            got = kvl.get(t)
        except Exception:      # the per-file loop reports the failed read
            continue
        gs = (got[0] or {}).get("gh_state") if got else None
        hd = (gs.get("head_sha") or "")[:8] if isinstance(gs, dict) and isinstance(gs.get("head_sha"), str) else ""
        if not hd:
            continue
        for p, f in fs:
            mine = gh_facts._epoch(f.get("read_at"))
            if f["head8"] == hd or mine is None:
                continue
            newer = [g for q, g in fs if g is not f and (gh_facts._epoch(g.get("read_at")) or -1) > mine]
            if newer:
                out[(p, t)] = (f["head8"], max(newer, key=lambda g: gh_facts._epoch(g["read_at"]))["head8"])
    return out


def _merged_row(row):
    """True when the KV row is at stage 5 or 6 (Merged, Released) or its gh_state.pr_state says merged."""
    gs = row.get("gh_state")
    ps = gs.get("pr_state") if isinstance(gs, dict) else None
    return kv_ledger.kv_stage_of(row) in (5, 6) or (isinstance(ps, str) and ps.split(" ")[0] == "merged")


def _comments_unread(facts):
    """True when the facts hold no comments list or say the comments were not read in full (the case entries_and_cancelled reports as NOT CHECKED)."""
    if not isinstance(facts, dict):
        return False
    nc = facts.get("not_checked")
    return not isinstance(facts.get("reads"), list) or (isinstance(nc, list) and "reads" in nc)


def run(kvl, paths, apply=False):
    """-> ([lines], exit code). One facts file or ticket never stops the others."""
    out, rc = [], 0
    merged_unread = 0
    no_row = 0

    def bump(c):
        nonlocal rc
        rc = 2 if 2 in (rc, c) else max(rc, c)
    later = _superseding(kvl, paths)
    for p in paths:
        d, note = load(p)
        if d is None:
            out.append(note)
            bump(2)
            continue
        for t, facts in d.items():
            if not _ticket_ok(t):
                out.append("NOT CHECKED: ticket key %s in %s is not plain digits" % (json.dumps(t[:40]), os.path.basename(p)))
                bump(2)
                continue
            if (p, t) in later:
                out.append("%s: skipped: facts file for head %s is older than the file for head %s" % (t, later[(p, t)][0], later[(p, t)][1]))
                continue
            try:
                got = kvl.get(t)
            except Exception as e:      # a failed read: this ticket only
                out.append("%s: NOT CHECKED: KV read: %s" % (t, type(e).__name__))
                bump(2)
                continue
            row = got[0] if got else None
            if row is None:
                out.append("%s: skipped: no KV row" % t)
                no_row += 1
                continue
            if not isinstance(facts, dict):
                out.append("%s: NOT CHECKED: facts are not an object" % t)
                bump(2)
                continue
            if not read_tick.stage_ok(row):
                out.append("%s: skipped: KV stage %s is not 2 to 6" % (t, row.get("stage")))
                continue
            if _merged_row(row) and _comments_unread(facts):
                merged_unread += 1
                continue
            entries, notes, cancelled = read_tick.entries_and_cancelled(t, facts, owner=row.get("owner"))
            survivors = bool(entries)
            if cancelled and not entries:
                e_, ln_ = read_tick.retraction_entry(t, facts, cancelled, row.get("read_record"))
                if e_ is not None:      # the stored record IS the retracted APPROVE: a CHANGES by the retracter replaces it (no "left as it is" note then)
                    entries = [e_]
                    notes = [n for n in notes if "no standing read" not in n]
                    out.extend(notes)
                    out.append(ln_)
                else:
                    out.extend(notes)
            else:
                out.extend(notes)
            if any(": REFUSED" in n for n in notes):
                bump(1)
            if any(": NOT CHECKED" in n for n in notes):
                bump(2)
            hd = ((row.get("gh_state") or {}).get("head_sha") or "")[:8] if isinstance(row.get("gh_state"), dict) else ""
            if entries and facts.get("head8") != hd:
                out.append("%s: skipped: facts are for head %s, the row's head is %s" % (t, facts.get("head8"), hd or "not recorded"))
                continue
            if not apply:
                out.extend("entry " + json.dumps(e, sort_keys=True) for e in entries)
            ls, c = read_record_write.lines(kvl, entries, apply=apply, retracted=cancelled)
            out.extend(ls)
            bump(c)
            if cancelled and survivors:      # the writer may have refused every survivor (repost marker, no reader name, a name with a space): the retracted APPROVE would stay stored, so it is retracted now
                if apply:
                    try:
                        got2 = kvl.get(t)
                    except Exception as e:
                        out.append("%s: NOT CHECKED: KV read after the writes: %s" % (t, type(e).__name__))
                        bump(2)
                        continue
                    stored = ((got2[0] if got2 else None) or {}).get("read_record")
                else:
                    stored = row.get("read_record") if not any(": would write read_record" in x for x in ls) else None      # dry: stuck only when no survivor line would write
                e2, ln2 = read_tick.retraction_entry(t, facts, cancelled, stored)
                if e2 is not None:
                    out.append(ln2)
                    if not apply:
                        out.append("entry " + json.dumps(e2, sort_keys=True))
                    ls, c = read_record_write.lines(kvl, [e2], apply=apply, retracted=cancelled)
                    out.extend(ls)
                    bump(c)
    if merged_unread:
        out.append("merged: not read %d" % merged_unread)
    if no_row:
        out.append("no KV row: skipped %d" % no_row)
    return out, rc


def _age_gate(paths):
    """-> (paths that may be read, NOT CHECKED lines). Reads only regular files (exit_tick._load); a file that cannot be read goes on to run(), whose load() says why."""
    ok, notes = [], []
    for p in paths:
        base = os.path.basename(p)
        if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in base) or ".." in base:
            notes.append("%s: NOT CHECKED: facts file name has a space, a control character or '..'" % facts_age.printable(base))
            continue
        try:
            d = exit_tick._load(p)
        except (OSError, ValueError, RecursionError):
            ok.append(p)
            continue
        why = facts_age.facts_age_why(d)
        if why:
            notes.append("%s: NOT CHECKED: facts file %s" % (facts_age.printable(base), why))
        else:
            ok.append(p)
    return ok, notes


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kv", action="store_true")
    ap.add_argument("--db")
    ap.add_argument("--facts-dir")
    ap.add_argument("--facts", action="append")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    if not a.kv:
        print("usage: --kv is required (this tool has no sqlite mode)", file=sys.stderr)
        return 2
    r = kv_ledger.refuse_cli(a.kv, a.db)
    if r is not None:
        return r
    if a.facts:
        paths = list(a.facts)
    else:
        d = Path(os.path.expanduser(a.facts_dir or DEFAULT_DIR))
        if not d.is_dir():
            print("NOT CHECKED: facts folder %s is not a folder" % d, file=sys.stderr)
            return 2
        paths = sorted(str(x) for x in d.glob("*-*.json"))
    stale = []
    if not a.facts:      # the folder (the cron path) is age-gated; a file named with --facts is the caller's own choice
        paths, stale = _age_gate(paths)
    kvl = kv_ledger.cli_open(read_record_write.NAME)
    if kvl is None:
        return 2
    try:
        out, rc = run(kvl, paths, apply=a.apply)
    finally:
        kvl.close()
    out = stale + out
    print("\n".join(out))
    return 2 if stale else rc


if __name__ == "__main__":
    import os  # noqa: E402
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("read_tick", main, os.environ.get("BIFROST_HEARTBEATS")))
