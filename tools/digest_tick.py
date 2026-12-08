#!/usr/bin/env python3
"""Row 1933: the caller of digest_send.send_digest. It reads the KV read only, builds the pickup plan as tools/reentry_tick.py does (reentry_tick.plan, no second copy of its rules), runs the entry check of
each queue ticket that is Ready in the KV and has facts, and sends the digest lines (the approved words of rows 1803 and 1804, unchanged): 'ENTRY BLOCKED <ticket>: <fact> not checked or failed' and '<lead>: n of m in Build, short by k (why)'.

  python3 tools/digest_tick.py [--queue q.json] [--facts f.json] --lead Stark [--have 7] [--limit 10] [--deadline TEXT] [--send] [--state-dir DIR]

Without --send it only prints each message: no sender call, no outbox file, no folder made. With --send each line is one notifier.notify to Jarvis with ticket id 'digest' and --deadline (required, a blank one is
REFUSED before anything is sent; the code has no default text); the outbox is the notifier's database file in the state folder, so a repeat of the same line on the same Dubai day is the notifier's duplicate and goes out once.
--have has no default: without it the lead line is the approved 'not checked' line (the Build count is not read from the KV here). A line whose send failed does not stop the others.
The sender is the send command of engine/tower/daily_cut.py (python3 ~/wo/pipeline/wo.py send --from wanda --lead jarvis --no-gh TEXT); tests inject their own. It writes nothing to the KV or GitHub and installs no cron line.
LOCK: --send takes a non-blocking flock on STATE/digest-tick.lock; a held lock is one line, exit 0, the KV is not opened. STOP FILE: with STATE/digest-tick.off --send does nothing, one line, exit 0. A --queue file that is not a json list or a --facts file that is not a json object is one NOT CHECKED line, exit 2, nothing sent.
Exit: 0 every line was printed or sent; 2 REFUSED, the KV or an input could not be read (nothing sent), or something is NOT CHECKED or a send failed. Not a heartbeat job (no JOBS entry)."""
import argparse
import fcntl
import os
import re
import stat
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import digest_send, entry_check, kv_ledger, notifier  # noqa: E402
import exit_tick  # noqa: E402
import reentry_tick  # noqa: E402

WO = os.path.expanduser("~/wo/pipeline/wo.py")


def wo_sender(to, text, key):
    """The send command of daily_cut.alert_jarvis; raises on a missing wo.py or a non-zero return (the notifier keeps the row pending and escalates)."""
    if not os.path.exists(WO):
        raise RuntimeError("wo.py missing")
    r = subprocess.run(["python3", WO, "send", "--from", "wanda", "--lead", to.lower(), "--no-gh", text[:900]], cwd=os.path.dirname(WO), capture_output=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError("send returned %s" % r.returncode)


def _have(text):
    """argparse type of --have: an int in 0..1000000, else the usage error."""
    n = int(text) if re.fullmatch("[0-9]+", text) else -1      # ASCII digits only: no sign, no space, no newline, no other script
    if not 0 <= n <= 1000000:
        raise argparse.ArgumentTypeError("--have must be a whole number 0..1000000, got %r" % text)
    return n


class Refused(Exception):
    """An input that is not a regular file: its NOT CHECKED line is the message."""


def load_input(path):
    """The json of a --queue/--facts path (None for no path) through ONE open: exit_tick._load = open_regular (lstat, no block, no symlink, fstat) + MAX_INPUT, so a path swapped for a FIFO after a check cannot hang it. A file that is not regular raises Refused; a missing file or bad json raises as before (the caller says not checked)."""
    if not path:
        return None
    try:
        return exit_tick._load(path)
    except FileNotFoundError:
        raise
    except OSError as e:
        raise Refused("NOT CHECKED: %s" % e) from None


def lock(state_dir):
    """The file descriptor of the lock file with a non-blocking flock held, or None when another run holds it (as tools/sweep_tick.lock; a descriptor, so the file is no state writer)."""
    path = os.path.join(state_dir, "digest-tick.lock")
    if os.path.lexists(path) and not stat.S_ISREG(os.stat(path).st_mode):      # a FIFO would block the open for ever
        raise NotADirectoryError("%s is not a regular file" % path)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NONBLOCK | os.O_NOFOLLOW, 0o644)      # a path swapped to a FIFO or symlink after the check neither hangs nor is followed
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise NotADirectoryError("%s is not a regular file" % path)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:      # EAGAIN / EWOULDBLOCK: another run holds it
        os.close(fd)
        return None
    except BaseException:
        os.close(fd)
        raise
    return fd


def entries_of(rows, queue, facts, head_reader=None):
    """PURE. [(ticket, entry_check result)] of the queue tickets that are Ready for Build in the KV (engine stage 1), have facts, and fail their entry check, whether or not the lead has a free slot.
    A ticket the KV does not hold, holds at another stage or cannot be staged is not checked here (reentry_tick.plan lists it as not checked)."""
    got = []
    for t in queue:
        f = facts.get(t) if isinstance(facts, dict) else None
        try:
            ready = t in rows and kv_ledger.row_engine_stage(rows[t], t)[0] == 1
        except kv_ledger.NotChecked:
            ready = False
        if ready and isinstance(f, dict):
            r = entry_check.entry_check(dict(reentry_tick.own_branch(t, f)), **({} if head_reader is None else {"head_reader": head_reader}))
            if r["result"] == "fail":
                got.append((t, r))
    return got


def pickup_plan_of(plan):
    """PURE. The reentry_tick plan as the dict pickup.digest_lines reads: {"entries": [(lead, ticket)], "shortfall": [(lead, have, short, why)]}."""
    return {"entries": [(e["lead"], e["ticket"]) for e in plan["enter"]], "shortfall": [(x["lead"], x["have"], x["short"], x["why"]) for x in plan["shortfall"]]}


def run(kvl, queue, facts, lead, have, limit, deadline, send, con, sender, now, out=print, head_reader=None):
    """-> (exit code, [NOT CHECKED lines]). One read of the KV; the messages are printed; with send each goes through digest_send.send_digest."""
    rows = kvl.rows()
    got = reentry_tick.plan(rows, queue, facts, lead, have, limit, reentry_tick.kv_failed(kvl), **({} if head_reader is None else {"head_reader": head_reader}))
    nc, plan, ents = list(got["not_checked"]), pickup_plan_of(got), entries_of(rows, got["queue"], facts, **({} if head_reader is None else {"head_reader": head_reader}))
    lines = []
    for t, r in ents:
        lines += digest_send.lines_of(entry=(t, r))
    lines += digest_send.lines_of(plan=plan)
    if not send:
        for line in lines:
            out(line if deadline is None or not str(deadline).strip() else notifier._text(digest_send.TICKET, line, deadline))
        return (2 if nc else 0), nc
    res = [digest_send.send_digest(deadline, now, entry=(t, r), con=con, sender=sender, dry=False) for t, r in ents]
    res.append(digest_send.send_digest(deadline, now, plan=plan, con=con, sender=sender, dry=False))
    for r in res:
        for m, s in zip(r["messages"], r["sent"]):
            out(m)
            if s["status"] not in ("sent", "duplicate"):
                nc.append("NOT CHECKED: send of '%s' %s" % (s["line"], s["status"]))
    return (2 if nc else 0), nc


def main(argv=None, opener=None, sender=None, now=None, out=print):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--queue")
    ap.add_argument("--facts")
    ap.add_argument("--lead", default="lead")
    ap.add_argument("--have", type=_have, default=None)
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--deadline")
    ap.add_argument("--send", action="store_true")
    ap.add_argument("--state-dir", default=os.path.expanduser("~/wo/state"))
    a = ap.parse_args(argv)
    if a.send and (a.deadline is None or not a.deadline.strip()):
        print("REFUSED: --send needs a non-blank --deadline", file=sys.stderr)
        return 2
    if a.send and os.path.lexists(os.path.join(a.state_dir, "digest-tick.off")):      # the stop file: read first, nothing is made, opened or sent
        print("digest tick: stop file set, nothing sent")
        return 0
    kvl = con = lk = None
    try:
        queue, facts = (load_input(a.queue) if a.queue else []), load_input(a.facts)
    except Refused as e:
        print(e, file=sys.stderr)
        return 2
    except Exception as e:
        print("not checked: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 2
    if not isinstance(queue, list):
        print("NOT CHECKED: the queue file must hold a json list (nothing sent)", file=sys.stderr)
        return 2
    if a.facts and not isinstance(facts, dict):
        print("NOT CHECKED: the facts file must hold a json object (nothing sent)", file=sys.stderr)
        return 2
    try:
        if a.send:
            os.makedirs(a.state_dir, exist_ok=True)
            try:
                lk = lock(a.state_dir)
            except OSError as e:
                print("NOT CHECKED: %s (nothing done)" % (e if isinstance(e, NotADirectoryError) else "cannot take the lock in %s: %s" % (a.state_dir, type(e).__name__)))
                return 2
            if lk is None:
                print("digest-tick busy: another run holds the lock, nothing done")
                return 0
        kvl = opener() if opener else kv_ledger.open_live("digest-tick")
        if a.send:
            con = notifier.open_outbox(os.path.join(a.state_dir, "notifier.db"))
        code, nc = run(kvl, queue, facts, a.lead, a.have, a.limit, a.deadline, a.send, con, sender or wo_sender, int(now if now is not None else time.time()), out)
    except Exception as e:      # nothing is sent before the one read of the KV has worked
        print("not checked: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 2
    finally:
        for c in (con, kvl):
            if c is not None:
                c.close()
        if lk is not None:
            os.close(lk)
    for line in nc:
        print(line if line.startswith("NOT CHECKED") else "NOT CHECKED: " + line, file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
