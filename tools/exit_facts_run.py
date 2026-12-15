#!/usr/bin/env python3
"""exit_facts_run (defect 2139, part 1): one scheduled run that makes DIR/exit-facts.json, the facts file tools/exit_tick_run.py reads.

    python3 tools/exit_facts_run.py --state-dir DIR --runlog FILE --kv [--bodies FILE] [--gh-facts-dir DIR] [--mirror DIR] [--wo-dir DIR] [--apply]

One run: (1) kill switch DIR/exit-facts.stop present (any content): one line, exit 0, nothing run; (2) lock DIR/exit-facts-run.lock (held: one line, exit 0); (3) tools/gh_facts_collect.py --open --repo insyncalan/bifrost-2.0 --out-dir G [--write]; (3b) unless --bodies FILE is given: DIR/exit-bodies.json = {"version": 2, "written": epoch seconds, "bodies": {ticket: body}} (row 2208; exit_facts is told --state-bodies and refuses a file with no marker or older than 180 minutes) from read_body(ticket) for each ticket named by a G file <ticket>-<head8>.json (a body that cannot be read: NOT CHECKED line with the reason, ticket left out; written only with --apply); with --bodies FILE that file is used, nothing is read or written; (4) tools/exit_facts.py --gh-facts G --bodies F --runlog R --kv --out DIR/exit-facts.json [--mirror M] [--write]. G defaults to DIR/gh-facts (made when it is missing and --apply is given).
Dry unless --apply is typed: --apply becomes --write on both calls and nothing else. exit_facts writes ONE file (exit-facts.json); a ticket whose facts, signal or body are missing is left OUT of it with a NOT CHECKED line (exit_facts' own), so the exit tick cannot move it.
A collector call that raises, times out (600 s) or exits other than 0 or 1 is NOT CHECKED, exit 2, and exit_facts is NOT run (the old file stays). Collector exit 1 (some open PR not checked) is kept going: exit_facts still runs on the files already in G (possibly stale, a ticket's file is its newest read) and ONE 'NOT CHECKED: ... collector exit 1' line says so. exit_facts has a 300 s timeout, same NOT CHECKED, exit 2.
Dry: the first dry run exits 2 when G does not exist yet (exit_facts: NOT CHECKED, nothing to read). The lock file DIR/exit-facts-run.lock is created even in dry mode. Every call runs with stdin closed (DEVNULL). Exit: exit_facts' own code (0 clean, 2 anything NOT CHECKED), else 2 for a failed call. Every line a call prints is printed unchanged.
The run log file must exist first: a missing --runlog stops exit_facts with the named line 'NOT CHECKED: the run log file <path> does not exist, nothing written' (exit 2); any other unreadable source keeps the generic 'a source could not be read (<error name>)' line. A dry run needs DIR/exit-bodies.json from an earlier --apply run (or --bodies FILE): without it the run says 'NOT CHECKED: <path> does not exist: a dry run never writes it, make it once with --apply (typed by a person) or give --bodies FILE'. A ticket body that cannot be read says why when the reader's own ValueError text is the reason (dume_store exit N, no body in the stored document, blank body). The READY_FOR_QA run log (--runlog) is written by its own step before this one: tools/feed_events.py --run-log FILE (trigger_log, engine/bifrost/feed.py); this tool only passes the path.
The default read_body is the one shape the repo already uses for a ticket body (tools/pickup_inputs.py Live.doc): `python3 WO/dume_store.py get TICKET`, json, key body. No WO/dume_store.py = 'NOT CHECKED: no ticket reader', exit 2, nothing run. exit_facts reads the ledger through --db (sqlite) or --kv (the live KV, read only, tower python); this tool passes whichever it was given.
LIMIT: not run against the live KV, Dum-E (the live ticket body read included), mirror or tower crontab (NOT CHECKED). With --kv the stage 2 rows come from the live KV through exit_facts (fakes only in tests, NOT CHECKED live); this producer itself reads nothing of the ledger and passes --kv, --runlog and --bodies on (--db is retired, row 2336: REFUSED, exit 2, nothing run); the run log itself comes from tools/feed_events.py --run-log FILE (not run here, NOT CHECKED)."""
import argparse
import fcntl
import json
import os
import re
import stat
import subprocess
import sys
import time
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = "insyncalan/bifrost-2.0"
COLLECT_TIMEOUT, FACTS_TIMEOUT = 600, 300
GH_FILE = re.compile(r"([^/]+)-[0-9a-f]{8}\.json\Z")      # the name tools/gh_facts_collect.py gives a facts file (same as exit_facts.GH_FILE)
BODIES_VERSION = 2      # exit-bodies.json is {"version": 2, "written": epoch seconds, "bodies": {ticket: body}} since row 2208 (it was {ticket: body})
STALE_TMP_SECONDS = 600      # a leftover exit-bodies.json.tmp (regular file) older than this is the tool's own dead temp and is removed before the write
TICKET = re.compile(r"[0-9]+\Z")      # a ticket is all ASCII digits; anything else is never passed to dume_store


def _blank(text):
    """True when nothing is left after removing whitespace and Unicode format (Cf, zero-width) characters"""
    return not "".join(c for c in text if not c.isspace() and unicodedata.category(c) != "Cf")


def store_reader(wo):
    """-> read_body(ticket) -> the body text, over the Dum-E store (the shape of pickup_inputs.Live.doc); raises when it cannot be read; None when there is no dume_store.py"""
    store = os.path.join(wo, "dume_store.py")
    if not os.path.isfile(store):
        return None

    def read_body(t):
        r = subprocess.run([sys.executable, store, "get", "--", str(t)], capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            raise ValueError("dume_store exit %s" % r.returncode)
        d = json.loads(r.stdout)
        if not isinstance(d, dict) or not isinstance(d.get("body"), str):
            raise ValueError("no body in the stored document")
        return d["body"]
    return read_body


def real_run(argv, timeout, env):
    r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env, stdin=subprocess.DEVNULL)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def main(argv=None, run=None, out=print, home=None, read_body=None, now=None):
    sys.path.insert(0, os.path.join(HERE, "..", "engine"))
    from bifrost import heartbeat  # noqa: E402
    rc = heartbeat.print_cron_if_asked("exit_facts_run", argv, os.path.dirname(HERE), out)      # row 2315
    if rc is not None:
        return rc
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], allow_abbrev=False)
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--runlog", required=True)
    ap.add_argument("--db", help="RETIRED (row 2336): refused with one line, nothing run")
    ap.add_argument("--kv", action="store_true", help="the ledger is the live KV (read only); passed on to exit_facts")
    ap.add_argument("--bodies")
    ap.add_argument("--gh-facts-dir")
    ap.add_argument("--mirror")
    ap.add_argument("--wo-dir")
    ap.add_argument("--apply", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    if a.db:
        out("REFUSED: --db is retired (row 2336): the SQLite ledger path is gone, use --kv; nothing run")
        return 2
    if not a.kv:
        out("REFUSED: --kv is required, nothing run")
        return 2
    if not os.path.isdir(a.state_dir):
        out("REFUSED: --state-dir %s is not a folder" % a.state_dir)
        return 1
    if os.path.lexists(os.path.join(a.state_dir, "exit-facts.stop")):
        out("exit facts run: stopped (exit-facts.stop), nothing done")
        return 0
    for flag, v in (("--bodies", a.bodies), ("--mirror", a.mirror)):
        if v is not None and v == "":
            out("REFUSED: %s is empty" % flag)
            return 2
    lock_path = os.path.join(a.state_dir, "exit-facts-run.lock")
    try:      # only a regular file or nothing; never a link, folder or FIFO (O_NOFOLLOW, O_NONBLOCK: a FIFO never blocks the open)
        try:
            if not stat.S_ISREG(os.lstat(lock_path).st_mode):
                raise OSError("not a regular file")
        except FileNotFoundError:
            pass
        fd = os.open(lock_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK, 0o644)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            raise OSError("not a regular file")
    except OSError as e:
        out("NOT CHECKED: exit facts run: the lock file cannot be opened (%s), nothing done" % type(e).__name__)
        return 2
    lock = os.fdopen(fd, "a")
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            out("exit facts run: another run holds the lock, nothing done")
            return 0
        return _run(a, run or real_run, out, home or os.path.expanduser("~"), read_body, now)
    finally:
        lock.close()


def _call(run, argv, timeout, env, out):
    """-> (exit code, or None when the call raised or timed out; reason)"""
    try:
        rc, text = run(argv, timeout, env)
    except subprocess.TimeoutExpired:
        return None, "timeout after %d s" % timeout
    except Exception as e:      # noqa: BLE001
        return None, type(e).__name__
    if text:
        out(text.rstrip("\n"))
    return rc, "exit %s" % rc


def _bodies(a, gh_dir, read_body, out, now=None):
    """-> the --bodies path for exit_facts; builds DIR/exit-bodies.json (with --apply) when --bodies was not given"""
    path = os.path.join(a.state_dir, "exit-bodies.json")
    tickets = set()
    try:
        names = os.listdir(gh_dir)
    except OSError:
        names = []
    for n in names:
        m = GH_FILE.match(n)
        if m:
            tickets.add(m.group(1))
    bodies = {}
    for t in sorted(tickets):
        try:
            if not TICKET.match(t):
                raise ValueError("not a ticket number")
            b = read_body(t)
            if not isinstance(b, str):
                raise ValueError("not text")
            if _blank(b):
                raise ValueError("blank body")
            bodies[t] = b
        except Exception as e:      # noqa: BLE001
            out("NOT CHECKED: %s: ticket body not read (%s)" % (t, type(e).__name__ + (": %s" % e if type(e) is ValueError else "")))      # a plain ValueError is the reader's own fixed text (dume_store exit N, no body in the stored document, blank body); any other error keeps the type only
    if a.apply and not bodies:      # defect 2284: no body read: the old exit-bodies.json stays untouched; caller exits 2
        out("NOT CHECKED: exit-bodies.json not written: no ticket body was read, the old file stays")
        return None
    if a.apply:
        tmp = path + ".tmp"      # fixed name; a stale regular file (STALE_TMP_SECONDS) is removed first; anything else already there (fresh file, link, folder, FIFO) is NOT CHECKED and left alone; our own temp is removed when the write fails
        try:      # a stale regular temp (older than STALE_TMP_SECONDS) is ours and goes; a fresh one, a link, folder or FIFO stays
            ts = os.lstat(tmp)
            if stat.S_ISREG(ts.st_mode) and time.time() - ts.st_mtime > STALE_TMP_SECONDS:
                os.unlink(tmp)
        except OSError:
            pass
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_NONBLOCK, 0o644)
        except OSError as e:
            out("NOT CHECKED: exit-bodies.json not written: the temp file cannot be created (%s)" % type(e).__name__)
            return None
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"version": BODIES_VERSION, "written": int(time.time()) if now is None else now, "bodies": bodies}, f)      # row 2208: the written-at marker; a run that fails before this leaves the old file and its old time
            os.replace(tmp, path)
        except OSError as e:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            out("NOT CHECKED: exit-bodies.json not written (%s)" % type(e).__name__)
            return None
    return path


def _run(a, run, out, home, read_body=None, now=None):
    wo = a.wo_dir or os.path.join(home, "wo")
    if a.bodies is None:
        bp = os.path.join(a.state_dir, "exit-bodies.json")
        try:
            st = os.lstat(bp)
        except FileNotFoundError:
            st = None
        except OSError as e:
            out("NOT CHECKED: exit-bodies.json cannot be examined (%s), nothing run" % type(e).__name__)
            return 2
        if st is not None and not stat.S_ISREG(st.st_mode):
            out("NOT CHECKED: %s is not a regular file (a link or a folder), nothing run" % bp)
            return 2
    if a.bodies is None and read_body is None:
        read_body = store_reader(wo)
        if read_body is None:
            out("NOT CHECKED: no ticket reader (no %s), nothing run" % os.path.join(wo, "dume_store.py"))
            return 2
    env = dict(os.environ)
    env["BIFROST_WO"] = wo
    env["PATH"] = wo + os.pathsep + env.get("PATH", "")
    gh_dir = a.gh_facts_dir or os.path.join(a.state_dir, "gh-facts")
    w = ["--write"] if a.apply else []
    if a.apply:
        os.makedirs(gh_dir, exist_ok=True)
    c, why = _call(run, [sys.executable, os.path.join(HERE, "gh_facts_collect.py"), "--open", "--repo", REPO, "--out-dir", gh_dir] + w, COLLECT_TIMEOUT, env, out)
    if c not in (0, 1):
        out("NOT CHECKED: exit facts run: collector did not finish: %s; exit_facts not run, the old file stays" % why)
        return 2
    if c == 1:
        out("NOT CHECKED: exit facts run: collector exit 1 (some open PR not checked); exit_facts runs on the files already in %s, which may be stale" % gh_dir)
    bodies = a.bodies if a.bodies is not None else _bodies(a, gh_dir, read_body, out, now)
    if bodies is not None and a.bodies is None and not a.apply and not os.path.exists(bodies):
        out("NOT CHECKED: %s does not exist: a dry run never writes it, make it once with --apply (typed by a person) or give --bodies FILE" % bodies)
    if bodies is None:
        out("NOT CHECKED: exit facts run: no bodies file, exit_facts not run, the old file stays")
        return 2
    cmd = [sys.executable, os.path.join(HERE, "exit_facts.py"), "--gh-facts", gh_dir, "--bodies", bodies] + ([] if a.bodies is not None else ["--state-bodies"]) + ["--runlog", a.runlog] + ["--kv"] + [
           "--out", os.path.join(a.state_dir, "exit-facts.json")] + (["--mirror", a.mirror] if a.mirror else []) + w
    c, why = _call(run, cmd, FACTS_TIMEOUT, env, out)
    if c is None:
        out("NOT CHECKED: exit facts run: exit_facts did not finish: %s" % why)
        return 2
    return c if c in (0, 2) else 2


if __name__ == "__main__":
    sys.path.insert(0, os.path.join(HERE, "..", "engine"))
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("exit_facts_run", main, os.environ.get("BIFROST_HEARTBEATS")))
