#!/usr/bin/env python3
"""read_record_write --kv --reads FILE [--apply]: store the READ line's verdict on the KV row as read_record, from a caller-made list [{ticket, pr, comment, pr_author}] where comment is the GitHub issue-comment object {id, user: {login}, body, created_at}: the READ line is its body, the commenter is its author LOGIN and at is its created_at (a `commenter`, `line` or `at` field beside it must agree or the entry is REFUSED; a commenter without the comment object is NOT CHECKED). pr_author is caller-supplied. Dry by default; KV only; never calls GitHub; never moves a stage.
Exit 0 = every line done or unchanged, 1 = a rule refused a read (REFUSED), 2 = anything NOT CHECKED."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import kv_ledger, read_record  # noqa: E402
import exit_tick  # noqa: E402

NAME = "read-record-write"


def one(kvl, e, apply, retracted=None):
    """-> (line, rc) for one reads-file entry."""
    t = str(e.get("ticket")) if isinstance(e, dict) else "?"
    if not isinstance(e, dict) or e.get("ticket") in (None, ""):
        return "?: NOT CHECKED: entry has no ticket", 2
    f0, note0 = read_record.entry_fields(e)      # the commenter is the login of the GitHub comment object, never a file field
    if f0 is None:
        return "%s: %s" % (t, note0), (1 if note0.startswith(read_record.REF) else 2)
    p = read_record.parse_read_line(f0["line"])
    if p is None:
        return "%s: NOT CHECKED: not a READ line" % t, 2
    if p["by"] is None:
        return "%s: NOT CHECKED: the reader's name is not in the READ line" % t, 2
    if e.get("pr") not in (None, "") and str(e["pr"]) != p["pr"]:
        return "%s: REFUSED: entry pr %s differs from the line's PR %s" % (t, e["pr"], p["pr"]), 1
    rd = dict(p, commenter=f0["commenter"], at=f0["at"], pr_author=e.get("pr_author"))
    try:
        r = read_record.write_read_record(kvl, t, rd, by=NAME, cmd=NAME, reason="read_record from the READ line of %s" % p["by"], apply=apply, retracted=retracted)
    except kv_ledger.NotChecked as ex:
        return "%s: %s" % (t, ex), 2
    except Exception as ex:  # a guard or read exception: this ticket only
        return "%s: NOT CHECKED: %s: %s" % (t, type(ex).__name__, ex), 2
    notes = [n if n.startswith((read_record.NC, read_record.REF)) else "no change: " + n for n in r["notes"]]
    if r["changed"]:
        return ("%s: written (rev %s)" % (t, r["rev"]) if r["applied"] else "%s: would write read_record %s on %s" % (t, r["new"]["read_record"]["verdict"], r["new"]["read_record"]["sha8"])), 0
    if r["refused"]:
        rc = 2 if any(n.startswith(read_record.NC) for n in notes) else 1
        return "%s: %s" % (t, "; ".join(notes)), rc
    return "%s: %s" % (t, "; ".join(notes) or "no change"), 0


def lines(kvl, entries, apply=False, retracted=None):
    """-> ([one line per entry], exit code)."""
    out, rc = [], 0
    for e in entries:
        ln, c = one(kvl, e, apply, retracted)
        out.append(ln)
        rc = 2 if 2 in (rc, c) else max(rc, c)
    return out, rc


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kv", action="store_true")
    ap.add_argument("--db")
    ap.add_argument("--reads")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    if not a.kv:
        print("usage: --kv is required (this tool has no sqlite mode)", file=sys.stderr)
        return 2
    r = kv_ledger.refuse_cli(a.kv, a.db)
    if r is not None:
        return r
    if not a.reads:
        print("usage: --reads FILE is required", file=sys.stderr)
        return 2
    try:
        entries = exit_tick._load(a.reads)
        if not isinstance(entries, list):
            raise ValueError("reads must be a list of {ticket, pr, comment, pr_author}")
    except (OSError, ValueError) as e:
        print("NOT CHECKED: reads file: %s" % e, file=sys.stderr)
        return 2
    kvl = kv_ledger.cli_open(NAME)
    if kvl is None:
        return 2
    try:
        out, rc = lines(kvl, entries, apply=a.apply)
    finally:
        kvl.close()
    print("\n".join(out))
    return rc


if __name__ == "__main__":
    sys.exit(main())
