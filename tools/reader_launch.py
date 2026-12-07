#!/usr/bin/env python3
"""reader_launch --kv --state FILE [--live --switch FILE --spawn-cmd JSON]: start ONE reader session for each KV row at stage 3 whose exact head owes a read (engine/bifrost/reader_launcher.py). Row 2224.
DRY by default: prints one `would launch` line per row and starts nothing. --live needs: --switch FILE (a regular file, not a link, not empty, a person makes it), 3 clean dry runs counted in the --state file, and --spawn-cmd (a JSON argv list, never a shell string; the spec is given as one JSON line on stdin, the session id is its first stdout line).
The --state file is JSON {launched: {"<ticket> <head40>": session}, clean_dry: n}; it is written whole to a temp file next to it and renamed, so a failed write leaves the old bytes. Reads no token, secret or environment value; the KV is opened by kv_ledger.cli_open (the existing login). A dry run with no NOT CHECKED line counts +1 clean, any other dry run resets the count to 0.
Exit 0 = done, 2 = REFUSED or anything NOT CHECKED. LIMIT: the real transport and the live notifier are NOT CHECKED."""
import argparse
import json
import os
import stat
import select
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import kv_ledger, reader_launcher  # noqa: E402

CLEAN_NEEDED = 3
MAX_STATE = 1000000
BY = "reader-launch"
SPAWN_TIMEOUT = 60
MAX_OUT = 4096        # bytes of spawn output read; more kills the command and is a failed launch


class Refused(Exception):
    pass


def switch_ok(path):
    """True when path is a regular file (lstat and fstat, never through a link, never blocks) and not empty."""
    try:
        if stat.S_ISLNK(os.lstat(path).st_mode):
            return False
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except (OSError, TypeError, ValueError):
        return False
    try:
        st = os.fstat(fd)
        return stat.S_ISREG(st.st_mode) and st.st_size > 0
    finally:
        os.close(fd)


def load_state(path):
    """-> {launched, clean_dry}; a missing file is the empty state; anything unreadable raises Refused (never guessed as empty)."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return {"launched": {}, "clean_dry": 0}
    except OSError as e:
        raise Refused("state file: %s" % type(e).__name__)
    if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_STATE:
        raise Refused("state file is not a regular file of at most %d bytes" % MAX_STATE)
    try:
        with open(path) as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        raise Refused("state file is not JSON")
    ok = (isinstance(d, dict) and isinstance(d.get("launched"), dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in d["launched"].items())
          and type(d.get("clean_dry")) is int and d["clean_dry"] >= 0)
    if not ok:
        raise Refused("state file is not {launched, clean_dry}")
    return {"launched": dict(d["launched"]), "clean_dry": d["clean_dry"]}


def save_state(path, state):
    """whole file to a temp file in the same folder, then rename; on any failure the old file is untouched and the temp file is removed"""
    d = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".reader-launch-", dir=d)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(state, f, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def argv_of(text):
    try:
        v = json.loads(text)
    except (TypeError, ValueError):
        raise Refused("--spawn-cmd is not JSON")
    if not (isinstance(v, list) and v and all(isinstance(x, str) and x and "\0" not in x for x in v)):
        raise Refused("--spawn-cmd must be a JSON list of non-empty strings")
    return v


def runner(argv):
    """-> spawn(spec): argv run without a shell, the spec as one JSON line on stdin (from a temp file); at most MAX_OUT bytes of stdout are read, more kills the command; exit not 0, a timeout, a missing binary or a first line over MAX_SID raises; the session id is the first stdout line."""
    def spawn(spec):
        with tempfile.TemporaryFile("w+") as fin:
            fin.write(json.dumps(spec) + "\n")
            fin.seek(0)
            p = subprocess.Popen(argv, stdin=fin, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, shell=False)
            try:
                end = time.monotonic() + SPAWN_TIMEOUT
                buf = b""
                fd = p.stdout.fileno()
                while True:
                    left = end - time.monotonic()
                    if left <= 0:
                        raise RuntimeError("spawn command timed out")
                    if not select.select([fd], [], [], min(left, 0.5))[0]:
                        continue
                    chunk = os.read(fd, MAX_OUT + 1 - len(buf))
                    if not chunk:
                        break
                    buf += chunk
                    if len(buf) > MAX_OUT:
                        raise RuntimeError("spawn output over %d bytes" % MAX_OUT)
                try:
                    rc = p.wait(timeout=max(end - time.monotonic(), 0.1))
                except subprocess.TimeoutExpired:
                    raise RuntimeError("spawn command timed out")
            finally:
                if p.poll() is None:
                    p.kill()
                    p.wait()
                p.stdout.close()
        if rc != 0:
            raise RuntimeError("spawn command exit %d" % rc)
        text = buf.decode("utf-8", "replace")
        first = text.splitlines()[0].strip() if text.strip() else ""
        if len(first) > reader_launcher.MAX_SID:
            raise RuntimeError("session id over %d characters" % reader_launcher.MAX_SID)
        return first
    return spawn


def main(a, out=print, rows=None, read_load=None, read_cores=None, active=None, escalate=None):
    """a: parsed args. rows / read_load / read_cores / active / escalate are injected by tests; the real ones are used when None."""
    try:
        if not a.state:
            raise Refused("--state is required")
        st = load_state(a.state)
        spawn = None
        if a.live:
            if not (a.switch and a.spawn_cmd):
                raise Refused("--live needs --switch and --spawn-cmd")
            if not switch_ok(a.switch):
                raise Refused("--switch is not a regular, non-empty file")
            if st["clean_dry"] < CLEAN_NEEDED:
                raise Refused("--live needs %d clean dry runs in the state file (have %d)" % (CLEAN_NEEDED, st["clean_dry"]))
            if escalate is None:
                raise Refused("--live needs the live notifier, which is not wired here (NOT CHECKED)")
            spawn = runner(argv_of(a.spawn_cmd))
    except Refused as e:
        out("REFUSED: %s, nothing started" % e)
        return 2
    kvl = None
    if rows is None:
        kvl = kv_ledger.cli_open(BY)
        if kvl is None:
            return 2
    notes = []
    try:
        if rows is None:
            try:
                rows = kvl.rows()
            except kv_ledger.NotChecked as e:
                out(str(e))
                return 2
            notes = kvl.failed_lines()
        rl = read_load or (lambda: os.getloadavg()[0])
        rc_ = read_cores or (lambda: os.cpu_count())

        def record(key, sid):
            new = {"launched": dict(st["launched"]), "clean_dry": st["clean_dry"]}
            new["launched"][key] = sid
            save_state(a.state, new)
            st["launched"] = new["launched"]
        if active is None:
            def active():
                return reader_launcher.running_count(rows, st["launched"])
        rep = reader_launcher.sweep(rows, rl, rc_, spawn=spawn, record=record, escalate=escalate, live=a.live, launched=st["launched"],
                                    active=active, escalated=set() if a.live else None)
    finally:
        if kvl is not None:
            kvl.close()
    bad = list(notes) + [("%s: %s" % (n["ticket"], n["why"])) for n in rep["not_checked"]]
    for s in rep["items"]:
        out(("launched" if a.live else "would launch") + " reader: ticket %s PR %s head %s" % (s["ticket"], s["pr"], s["head"]))
    for ln in bad:
        out(" ".join(ln.split()))
    if not a.live:
        st["clean_dry"] = st["clean_dry"] + 1 if not bad else 0
        try:
            save_state(a.state, st)
        except OSError as e:
            out("NOT CHECKED: state file not written: %s" % type(e).__name__)
            return 2
    return 2 if bad else 0


def cli(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kv", action="store_true")
    ap.add_argument("--db")
    ap.add_argument("--state")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--switch")
    ap.add_argument("--spawn-cmd")
    a = ap.parse_args(argv)
    if not a.kv:
        print("usage: --kv is required (this tool has no sqlite mode)", file=sys.stderr)
        return 2
    r = kv_ledger.refuse_cli(a.kv, a.db)
    if r is not None:
        return r
    return main(a)


if __name__ == "__main__":
    sys.exit(cli())
