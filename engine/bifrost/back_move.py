"""Back-moves: put a ticket back to stage 0 or 1 through the real engine events, never by editing the ledger.
The plan is the shortest chain of PR_REVERTED, QA_FAILED, BUILD_STOPPED and BODY_CHANGED rows of rules/transitions.json (the file the engine reads: BIFROST_TRANSITIONS or <repo>/rules/transitions.json)
from the ticket's current state to the target; only rows that need nothing but the event type count (no `when`, no `ctx`), so no fact is invented. No path = refused, with the reason.
Each step is one ledger.submit: source "back-move", source_id <ticket>:<STEP>:<ts>, so a repeat is a duplicate. Default: a dry run on a COPY. --apply first replays the plan on a copy and writes only if the copy ends at the target.
  python3 -m bifrost.back_move --db ledger.sqlite --ts SECONDS --ticket ID --to 0|1 [--apply]      (from engine/)
Exit: 0 done or nothing to do, 1 refused (no legal path, a step not accepted, or the copy does not end at the target), 2 bad input or not checked (no ticket, no db, engine failure). Standard library only."""
import argparse
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from collections import deque
from pathlib import Path

from . import db, ledger
from .decide import EngineError

BACK_EVENTS = ("PR_REVERTED", "QA_FAILED", "BUILD_STOPPED", "BODY_CHANGED")
SOURCE, ACTOR, ROLE = "back-move", "back-move", "Dum-E"      # Dum-E is the one ledger writer (ledger.QA_RESULT_ROLES); the actor names this tool
RULES = Path(__file__).resolve().parent.parent.parent / "rules" / "transitions.json"


def load_rules(path=None):
    return json.loads(Path(path or os.environ.get("BIFROST_TRANSITIONS") or RULES).read_text(encoding="utf-8"))


def plan(rules, frm, to):
    """-> [(state before, event, state after)] shortest chain, [] when already there, None when the table has no legal path."""
    if frm == to:
        return []
    edges = {}
    for r in rules["rows"]:
        if r["event"] in BACK_EVENTS and not r["when"] and not r["ctx"] and r["to"] != "=":
            for s in r["from"]:
                if s != r["to"]:
                    edges.setdefault(s, []).append((r["event"], r["to"]))
    seen, q = {frm: None}, deque([frm])
    while q:
        s = q.popleft()
        for ev, nxt in edges.get(s, []):
            if nxt not in seen:
                seen[nxt] = (s, ev)
                if nxt == to:
                    out = []
                    while seen[nxt]:
                        p, e = seen[nxt]
                        out.append((p, e, nxt))
                        nxt = p
                    return out[::-1]
                q.append(nxt)
    return None


def _replay(con, ticket, steps, ts):
    """Submit each step. -> (lines, ok). Stops at the first step that is not accepted."""
    lines = []
    for before, ev, after in steps:
        sid = "%s:%s:%d" % (ticket, ev, ts)
        env = {"ticket": ticket, "source": SOURCE, "source_id": sid, "event": {"type": ev, "evidence": {"back_move": sid}}, "actor": ACTOR, "role": ROLE, "ts": ts}
        got = ledger.submit(con, env, now=ts)
        now = (ledger.load_state(con, ticket) or {}).get("state")
        lines.append("%s: %s -[%s]-> %s (%s%s)" % (ticket, before, ev, now, got["status"], ", " + got["reason"] if got.get("reason") else ""))
        if got["status"] != "accepted":
            return lines, False
    return lines, True


def _copy_open(path, d):
    copy = os.path.join(d, "copy.db")
    shutil.copyfile(path, copy)
    return db.migrate(db.connect(copy))


def run(path, ts, ticket, to, apply=False):
    """-> (exit code, output lines)."""
    if to not in ("0", "1") or isinstance(ts, bool) or not isinstance(ts, int) or ts <= 0 or not ticket or not os.path.isfile(path):
        return 2, ["not checked: needs an existing --db, --ts whole seconds above 0, a ticket and --to 0 or 1"]
    try:
        with tempfile.TemporaryDirectory() as d:
            con = _copy_open(path, d)
            try:
                st = ledger.load_state(con, ticket)
                if st is None:
                    return 2, ["not checked: ticket %s is not in the ledger" % ticket]
                steps = plan(load_rules(), st["state"], to)
                if steps is None:
                    return 1, ["refused: no legal path from %s to %s with %s in the transition table (the ticket was not touched)" % (st["state"], to, ", ".join(BACK_EVENTS))]
                if not steps:
                    return 0, ["%s already at %s: nothing to do" % (ticket, to)]
                lines, ok = _replay(con, ticket, steps, ts)
                end = (ledger.load_state(con, ticket) or {}).get("state")
            finally:
                con.close()
            if not ok or end != to:
                return 1, lines + ["refused: the copy does not end at %s (ends at %s%s); nothing was written to the db" % (to, end, "" if ok else ", a step was not accepted")]
        if not apply:
            return 0, lines + ["dry run %s: %d step(s), the copy ends at %s; the db was not touched (add --apply)" % (ticket, len(steps), to)]
        con = db.migrate(db.connect(path))
        try:
            lines, ok = _replay(con, ticket, steps, ts)
            end = (ledger.load_state(con, ticket) or {}).get("state")
        finally:
            con.close()
        if not ok or end != to:
            return 1, lines + ["refused: the db ends at %s, not %s (a step was not accepted)" % (end, to)]
        return 0, lines + ["applied %s: %d step(s), now at %s" % (ticket, len(steps), to)]
    except (OSError, ValueError, sqlite3.Error, EngineError, ledger.Conflict) as e:
        return 2, ["not checked: %s" % e]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", required=True)
    ap.add_argument("--ts", required=True)
    ap.add_argument("--ticket", required=True)
    ap.add_argument("--to", required=True)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    try:
        ts = int(a.ts)
    except ValueError:
        ts = 0
    code, lines = run(a.db, ts, a.ticket, a.to, apply=a.apply)
    for ln in lines:
        print(ln, file=sys.stderr if code == 2 else sys.stdout)
    return code


if __name__ == "__main__":
    sys.exit(main())
