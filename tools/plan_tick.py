#!/usr/bin/env python3
"""plan_tick: the headless /plan step (G11, row 2046): build order, parallel groups, dependencies, files likely touched, stored on the Stage 0 and Stage 1 rows of the KV ledger.

    python3 tools/plan_tick.py --state-dir DIR --plan FILE [--apply]

FILE is the /plan research: ONE json object {ticket: {"depends_on": [ticket, ...], "files_likely": [path, ...]}}, data only (any other key REFUSES the file; a path is text, never opened). Rows of stage 0 and 1 are ranked by p (P0 first, no p last), then ticket number, never before a ticket they depend on. parallel_group puts a ticket after its dependencies and apart from any ticket that names the same file (paths compared without leading ./, //, trailing /).
With --apply, per row ONE guard.write(cmd="plan_tick", mode="update", last=the revision read) sets rank, build_order, parallel_group, depends_on, files_likely, rank_reason, rank_at; the stage is never written. Dry is the default: no KV write, no file but the run log. --apply is built like exit_tick_run; checks 1 and 2 are made again once the lock is held:
  (1) DIR/plan-tick.stop present: one line, run log mode 'stopped', exit 0, nothing run;
  (2) the run log DIR/plan-tick-runs.jsonl must end with 3 clean dry runs (mode dry, rc 0) of THIS plan file (a summary ends with " plan=<sha256 of the file>"; no tag = legacy line, counts), else `REFUSED: --apply needs 3 clean dry runs in a row`, exit 2;
  (3) non-blocking lock DIR/plan-tick.lock (held: one line, exit 0).
A failed run (REFUSED plan file, KV not opened) logs rc 2 and breaks the streak; so does the 'started' line --apply logs before its first write (no line, no write). Last printed line:
    plan-tick <ts Dubai> mode=<dry|apply> rows=<n> planned=<n> written=<n> not_checked=<n>
Exit 0 = clean, stopped or lock held; 2 = REFUSED or anything NOT CHECKED, never "no change"."""
import argparse
import datetime
import fcntl
import hashlib
import heapq
import json
import os
import re
import sys
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, str(Path(HERE).parents[0] / "engine"))
import exit_tick  # noqa: E402  (the one copy of open_regular and safe_line)
from bifrost import kv_ledger  # noqa: E402
from bifrost import kv_pickup_plan  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
CMD = "plan_tick"
CLEAN_NEEDED = 3
LOG_TAIL_BYTES = 1 << 20
MAX_PLAN = 8 << 20
MAX_LIST = 1000
SUMMARY_MAX = 500
HINT_KEYS = ("depends_on", "files_likely")
TICKET = re.compile(r"[0-9]+")
PLAN_TAG = re.compile(r" plan=([0-9a-f]{64})\Z")


def open_regular(path, flags):
    try:
        return exit_tick.open_regular(path, flags)
    except OSError:
        return None


def clean_dry_runs(log_path, sha=None):
    """True when the last 3 lines of the run log are all mode dry, rc 0 and for the plan with this sha256 (a line with no plan tag is a legacy line and counts); anything odd (FIFO, symlink, bad bytes, nested json) is not clean. Reads at most the last 1 MiB."""
    fd = open_regular(log_path, os.O_RDONLY)
    if fd is None:
        return False
    try:
        with os.fdopen(fd, "rb") as f:
            start = max(0, os.fstat(fd).st_size - LOG_TAIL_BYTES)
            f.seek(start)
            data = f.read(LOG_TAIL_BYTES)
    except OSError:
        return False
    lines = data.decode("utf-8", "replace").split("\n")
    lines = [x for x in lines[1 if start else 0:] if x.strip()]
    if len(lines) < CLEAN_NEEDED:
        return False
    for ln in lines[-CLEAN_NEEDED:]:
        try:
            e = json.loads(ln)
        except (ValueError, RecursionError):
            return False
        if not (isinstance(e, dict) and e.get("mode") == "dry" and type(e.get("rc")) is int and e["rc"] == 0):
            return False
        text = str(e.get("summary"))
        m = PLAN_TAG.search(text)
        if m is None and "plan=" in text:       # a malformed tag is never a legacy line
            return False
        if m is not None and m.group(1) != sha:
            return False
    return True


def append_log(log_path, entry):
    fd = open_regular(log_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT)
    if fd is None:
        return False
    try:
        with os.fdopen(fd, "ab") as f:      # fd is O_APPEND
            f.write((json.dumps(entry, sort_keys=True) + "\n").encode("utf-8"))
        return True
    except (OSError, ValueError):
        return False


def log_run(log_p, out, ts, mode, rc, line, sha=None):
    if append_log(log_p, {"ts": ts, "mode": mode, "rc": rc, "summary": line[:SUMMARY_MAX] + (" plan=" + sha if sha else "")}):
        return True
    out("NOT CHECKED: run log %s not written" % log_p)
    return False


class Refuse(Exception):
    """str() is the one REFUSED line"""


def read_plan(path):
    fd = open_regular(path, os.O_RDONLY)
    if fd is None:
        raise Refuse("REFUSED: plan file %s is not a readable regular file" % os.path.basename(path))
    try:
        with os.fdopen(fd, "rb") as f:
            data = f.read(MAX_PLAN + 1)
    except OSError:
        raise Refuse("REFUSED: plan file %s cannot be read" % os.path.basename(path))
    if len(data) > MAX_PLAN:
        raise Refuse("REFUSED: plan file is over %d bytes" % MAX_PLAN)
    return data


def plan_sha(path):
    try:
        return hashlib.sha256(read_plan(path)).hexdigest()
    except Refuse:
        return None


def parse_plan(data):
    """-> the plan object (a dict). Refuse (one line) for anything that is not one json object of hint-shaped entries."""
    try:
        obj = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        raise Refuse("REFUSED: plan file is not json")
    if not isinstance(obj, dict):
        raise Refuse("REFUSED: plan file is not one json object")
    for k, v in obj.items():
        if isinstance(v, dict) and any(x not in HINT_KEYS for x in v):
            raise Refuse("REFUSED: plan file holds more than depends_on and files_likely (ledger rows do not belong in it)")
    return obj


def check_hint(ticket, h):
    if not isinstance(h, dict):
        return None, None, "plan entry is not an object"
    if any(x not in h for x in HINT_KEYS):
        return None, None, "plan entry needs depends_on and files_likely"
    d, f = h["depends_on"], h["files_likely"]
    if not isinstance(d, list) or len(d) > MAX_LIST:
        return None, None, "depends_on is not a list of ticket numbers"
    for x in d:
        if not (isinstance(x, str) and TICKET.fullmatch(x)):
            return None, None, "depends_on holds something that is not a ticket number"
        if x == ticket:
            return None, None, "a ticket cannot depend on itself"
    if not isinstance(f, list) or len(f) > MAX_LIST or not all(isinstance(x, str) and x for x in f):
        return None, None, "files_likely is not a list of paths (text)"
    return list(d), list(f), None


def stage_of(row):
    s = row.get("stage")
    return s if type(s) is int and 0 <= s <= 8 else None


def ticket_key(t):
    """numeric order of a digit key of any length (int() refuses 4,300+ digits); any key that is not ASCII [0-9]+ raises ValueError"""
    if not (isinstance(t, str) and re.fullmatch(r"[0-9]+", t, re.ASCII)):
        raise ValueError("not an ASCII digit key")
    s = t.lstrip("0")
    return (len(s), s, t)


def norm_path(x):
    return ("/" if x.startswith("/") else "") + "/".join(y for y in x.split("/") if y not in ("", ".")) or "."


def plan_rows(cands):
    """cands {ticket: (p, deps_in_batch, files)} -> {ticket: (rank, group)} in rank order. Caller guarantees no cycle and deps inside cands.
    Lowest (p, ticket) first among the tickets whose dependencies are all ranked; then the first group above every dependency's group with no shared file."""
    waiting = {t: set(v[1]) for t, v in cands.items()}
    users = {}
    for t, ds in waiting.items():
        for d in ds:
            users.setdefault(d, []).append(t)
    heap = [(kv_pickup_plan.p_key(cands[t][0]),) + ticket_key(t) for t, ds in waiting.items() if not ds]
    heapq.heapify(heap)
    order, groups, files_in = [], {}, {}
    while heap:
        t = heapq.heappop(heap)[-1]
        order.append(t)
        g = 1 + max([groups[d] for d in cands[t][1]] or [0])
        fs = {norm_path(x) for x in cands[t][2]}
        while fs & files_in.get(g, set()):
            g += 1
        groups[t] = g
        files_in.setdefault(g, set()).update(fs)
        for u in users.get(t, ()):
            waiting[u].discard(t)
            if not waiting[u]:
                heapq.heappush(heap, (kv_pickup_plan.p_key(cands[u][0]),) + ticket_key(u))
    return order, groups


def reason_of(p, deps, group):
    return "plan_tick: %s%s, group %d" % (p if p in kv_ledger.P_VALUES else "no p", (", after " + " ".join(deps)) if deps else "", group)


def run(a, ledger, ts, now, out, ctx):
    """-> (rc, summary) for a run that got past the gate; a.obj is the plan"""
    plan = a.obj
    nc, rows_n = [], 0

    def bad(t, why):
        nc.append((t, why))
    rows = ledger.rows()
    for t, why in sorted(getattr(ledger, "failed", {}).items(), key=lambda kv: ticket_key(kv[0])):
        bad(t, "row not read (%s)" % why)
    cand, later, hints = {}, set(), {}
    for t in sorted(rows, key=ticket_key):
        r = rows[t]
        s = stage_of(r) if isinstance(r, dict) else None
        if not isinstance(r, dict):
            rows_n += 1
            bad(t, "row is not an object")
        elif s is None:
            bad(t, "stage is not a number 0..8")
        elif s <= 1:
            rows_n += 1
            d, f, why = (None, None, "no entry in the plan file")
            if t in plan:
                d, f, why = check_hint(t, plan[t])
            if why:
                bad(t, why)
            else:
                cand[t], hints[t] = r, (d, f)
        else:
            later.add(t)
    dead = set()
    while True:
        changed = False
        for t in sorted(cand, key=ticket_key):
            if t in dead:
                continue
            for d in hints[t][0]:
                if d in cand and d not in dead or d in later:
                    continue
                dead.add(t)
                bad(t, "depends on ticket %s, which has no row or is not planned" % d)
                changed = True
                break
        # a cycle: Kahn over what is left, the tickets never freed are the cycle and what waits on it
        live = {t for t in cand if t not in dead}
        free, left = set(), set(live)
        while True:
            more = {t for t in left if all(d not in left for d in hints[t][0] if d in live)}
            if not more:
                break
            free |= more
            left -= more
        for t in sorted(left, key=ticket_key):
            dead.add(t)
            bad(t, "dependency cycle or waits on a ticket in one")
            changed = True
        if not changed:
            break
    live = {t: (cand[t].get("p"), [d for d in hints[t][0] if d in cand], hints[t][1]) for t in cand if t not in dead}
    order, groups = plan_rows(live)
    planned, written = len(order), 0
    if a.apply:
        for rank, t in enumerate(order):
            try:
                got = ledger.get(t)
                if got is None:
                    raise ValueError("row is gone")
                row, rev = got
                if not isinstance(row, dict) or stage_of(row) not in (0, 1):
                    raise ValueError("the stage changed since the read")
                d, f = hints[t]
                new = dict(row, rank=rank, build_order=rank + 1, parallel_group=groups[t], depends_on=d, files_likely=f,
                           rank_reason=reason_of(row.get("p"), live[t][1], groups[t]), rank_at=ts)
                kv_ledger.check_rank(new["rank"])
                ledger._run(ledger.guard.write(ledger.b, t, new, by=ledger.by, cmd=CMD, mode="update", last=rev, old=row,
                                               reason="plan_tick rank %d" % rank, log_path=ledger.log_path))
                written += 1
            except Exception as e:      # noqa: BLE001  (a failed write is NOT CHECKED, the next row still runs)
                bad(t, "not written (%s)" % type(e).__name__)
    for t, why in sorted(nc, key=lambda x: ticket_key(x[0])):
        out("NOT CHECKED: ticket %s: %s" % (t, why))
    mode = "apply" if a.apply else "dry"
    line = "plan-tick %s mode=%s rows=%d planned=%d written=%d not_checked=%d" % (ts, mode, rows_n, planned, written, len(nc))
    out(line)
    return (2 if nc else 0), line


def main(argv=None, ledger=None, now=None, out=print):
    ctx = {}
    raw, out = out, (lambda x: raw(exit_tick.safe_line(x)))
    try:
        return _main(argv, ledger, now, out, ctx)
    except Exception as e:      # noqa: BLE001
        try:
            out("NOT CHECKED: plan_tick did not run (%s)" % type(e).__name__)
            mode = ctx.get("mode", "dry")
            line = "plan-tick %s mode=%s rows=0 planned=0 written=0 not_checked=1" % (ctx.get("ts", "-"), mode)
            out(line)
            if ctx.get("log_p"):
                log_run(ctx["log_p"], out, ctx.get("ts", "-"), mode, 2, line, ctx.get("sha"))
        except Exception:      # noqa: BLE001
            pass
        return 2


def _main(argv, ledger, now, out, ctx):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--apply", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    a.plan = os.path.abspath(a.plan)
    sd = a.state_dir = os.path.abspath(a.state_dir)
    if not os.path.isdir(sd):
        out("REFUSED: --state-dir %s is not a folder" % sd)
        return 2
    stop, log_p = os.path.join(sd, "plan-tick.stop"), os.path.join(sd, "plan-tick-runs.jsonl")
    mode = "apply" if a.apply else "dry"
    ts = ((now() if callable(now) else now) or datetime.datetime.now(DUBAI)).strftime("%Y-%m-%d %H:%M")
    ctx.update(ts=ts, log_p=log_p, mode=mode)

    def refuse(msg, sha=None):      # a failed run is logged (rc 2): it breaks the clean streak
        out(msg)
        log_run(log_p, out, ts, mode, 2, msg, sha)
        return 2

    def gate(sha):      # -> an exit code, or None to go on; run again under the lock, with the sha of the bytes in hand
        if os.path.lexists(stop):
            line = "plan-tick stopped: %s is present, nothing run" % stop
            out(line)
            return 0 if log_run(log_p, out, ts, "stopped", 0, "plan-tick " + line) else 2
        if a.apply and not clean_dry_runs(log_p, sha):
            out("REFUSED: --apply needs 3 clean dry runs in a row")
            return 2
        return None
    if (r := gate(plan_sha(a.plan) if a.apply else None)) is not None:
        return r
    lock_fd = None
    if a.apply:
        lock_fd = open_regular(os.path.join(sd, "plan-tick.lock"), os.O_RDWR | os.O_CREAT)
        if lock_fd is None:
            out("NOT CHECKED: plan_tick did not run (lock file cannot be opened)")
            return 2
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(lock_fd)
            out("plan-tick busy: another run holds the lock, nothing done")
            return 0
    opened = None
    try:
        sha, err = None, None
        try:      # the plan file is read ONCE, after the lock: the gate, the parse and the log line use these bytes
            data = read_plan(a.plan)
            sha = ctx["sha"] = hashlib.sha256(data).hexdigest()
        except Refuse as e:
            err = e
        if a.apply and (r := gate(sha)) is not None:      # the stop file and the streak may have changed before the lock was ours
            return r
        try:
            if err:
                raise err
            a.obj = parse_plan(data)      # a refused plan file stops here, before the KV is opened
        except Refuse as e:
            return refuse(str(e), sha)
        if ledger is None:
            try:
                ledger = opened = kv_ledger.open_live(CMD)
            except kv_ledger.NotChecked as e:
                return refuse(str(e), sha)
        if a.apply and not log_run(log_p, out, ts, mode, 2, "plan-tick %s mode=apply started" % ts, sha):      # a lost final line must still break the streak
            return 2
        try:
            rc, line = run(a, ledger, ts, now, out, ctx)
        except kv_ledger.NotChecked as e:
            out(str(e))
            rc, line = 2, "plan-tick %s mode=%s rows=0 planned=0 written=0 not_checked=1" % (ts, mode)
            out(line)
        return rc if log_run(log_p, out, ts, mode, rc, line, sha) else 2
    finally:
        if lock_fd is not None:
            os.close(lock_fd)
        if opened is not None:
            opened.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
