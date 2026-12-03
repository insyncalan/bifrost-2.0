#!/usr/bin/env python3
"""Row 1924 piece C (AP10): check ticket N again and give one verdict.

    python3 tools/recheck.py <N> --by NAME [--bodies FILE] [--stamps FILE] [--controls DIR]      (tower python: ~/wo/venv/bin/python)

Reads the row from the live KV (read only, kv_ledger.cli_open), the body from --bodies ({"<ticket>": "<body>"}) and the stamp from --stamps ({"<ticket>": "<five-items hash>"}); a file not given or not read is NOT CHECKED, never a pass.
One line per check, then one last line: PASS (exit 0), FAIL (exit 1), NOT CHECKED (exit 2). A row at engine stage 2 or later never passes. 0 KV writes. One line holding the verdict is added to <controls>/controls-log.jsonl
(--controls, else env BIFROST_CONTROLS_DIR, else ~/wo/state/bifrost-controls); a log that cannot be written is NOT CHECKED, exit 2. --by must not be blank. Not checked here: the live KV and the reply of Dum-E issue.get (this tool does not call it; give --bodies)."""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from bifrost import kv_ledger, recheck  # noqa: E402
sys.path.insert(0, HERE)
import exit_tick  # noqa: E402      # the one open_regular + _load: a FIFO input file is refused, never opened


def controls_dir(arg):
    return arg or os.environ.get("BIFROST_CONTROLS_DIR") or os.path.expanduser("~/wo/state/bifrost-controls")


def _json(path):
    import json
    if not path:
        return None
    try:
        v = exit_tick._load(path)
    except (OSError, ValueError):
        return None
    return v if isinstance(v, dict) else None


def main(argv=None, kv_open=kv_ledger.cli_open, ts=None, out=print):
    ap = argparse.ArgumentParser(prog="recheck")
    ap.add_argument("ticket")
    ap.add_argument("--by", default="")
    ap.add_argument("--bodies")
    ap.add_argument("--stamps")
    ap.add_argument("--controls")
    try:
        a = ap.parse_args(sys.argv[1:] if argv is None else argv)
    except SystemExit:
        return 2
    if not a.by.strip() or not (a.ticket.isascii() and a.ticket.isdigit()):
        out("REFUSED: a ticket number and --by NAME are required")
        return 2
    if ts is None:
        import time
        ts = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())  # noqa: E731
    row, notes = None, []
    kvl = kv_open("recheck")
    if kvl is None:
        notes.append("NOT CHECKED row: the KV was not opened")
    else:
        try:
            rows = kvl.rows()
            notes += kvl.failed_lines()
            row = rows.get(a.ticket)
        except Exception as e:
            notes.append("NOT CHECKED row: the KV read raised %s" % type(e).__name__)
        finally:
            kvl.close()
    bodies, stamps = _json(a.bodies), _json(a.stamps)
    body = bodies.get(a.ticket) if bodies else None
    lines, v = recheck.verdict(a.ticket, row, body, stamps)
    if notes and v == recheck.PASS:
        v = recheck.NC
    before = "row %s" % ("none" if row is None else "stage %r hash %s" % (row.get("stage"), str(row.get("ready_hash"))[:12]))
    d = controls_dir(a.controls)
    try:
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "controls-log.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(recheck.log_line(ts(), a.ticket, a.by.strip(), before, v) + "\n")
    except OSError as e:
        out("NOT CHECKED: the log was not written (%s)" % type(e).__name__)
        return 2
    for ln in notes + lines:
        out(ln)
    out(v)
    return recheck.EXIT[v]


if __name__ == "__main__":
    sys.exit(main())
