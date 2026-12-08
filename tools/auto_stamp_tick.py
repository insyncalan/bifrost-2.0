#!/usr/bin/env python3
"""Row 1914 (G11 C17): the caller of bifrost/auto_stamp.drive. ONE sweep over a facts file.

    python3 tools/auto_stamp_tick.py --facts F [--state F] [--kv] [--live --requester NAME --write-cmd JSON --send-cmd JSON]
    python3 tools/auto_stamp_tick.py --print-cron --facts F --state F --heartbeats F [--python PATH] [--checkout DIR] [--logs-dir DIR]

--facts F: JSON list of {ticket, body, lead, lint: [{code, ok}], expected: [codes]} as the tower produces it. THIS TICK DOES NOT RUN ticket_lint OR ready_lint ITSELF (ticket_lint is not importable here); the tower side must run the same lint code as the stage 0 gate, with the READY entry, and hand the verdicts in. A missing code is "not checked", never a pass.
SHADOW is the default: drive(live=False), nothing is written or sent. One line per ticket: stamp / job / not checked, then a summary.
--kv (row 2214): the lead of the one job is the owner of the ticket's row in the live KV, READ ONLY (kv_ledger.open_live, only .get and .close are called; tower python). The KV owner wins over the facts file lead and one line names both when they differ. A failing ticket whose KV row is missing or whose owner is not one plain name is "not checked" with the reason, no job. A KV that cannot be opened or read is "not checked" for every ticket, exit 2, nothing sent, stamped or marked done. Without --kv (dry only; --live without --kv is refused, exit 2) the lead is the facts file lead through safe_code only, and no KV is opened.
--state F: JSON {done: [keys], clean_dry: n}. Done keys make a ticket+hash stamped (and its job sent) once. A shadow run with --state counts clean_dry (a run with no not-checked ticket and a readable facts file: +1; otherwise back to 0).
LIVE only with --live and --kv and --requester NAME and --state and --write-cmd and --send-cmd and clean_dry >= 3. --write-cmd / --send-cmd are JSON argv lists (never a shell string); the stamp / job is given as one JSON line on stdin; exit code not 0, a timeout or a missing binary = not checked, the key is not marked done.
Exit 0 nothing owed or all done, 1 some ticket got a job, 2 any not checked / usage / facts or state unreadable / live gate not met (nothing written).
--print-cron only PRINTS two lines (the mkdir comment and a dry crontab line every 10 minutes, under flock and `timeout -k 10 120`); it installs and writes nothing and the line never has --live, --requester, --write-cmd or --send-cmd.
The facts and state files are read safely: a regular file of at most 8 MiB (a FIFO, a symlink, a folder, bad UTF-8, NaN, json nested too deep or a bigger file is "not readable", exit 2, never a hang or a traceback; a FIFO state file is left as it is).
NOT CHECKED: the tower facts producer and the two real commands (tests use fakes)."""
import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from bifrost import auto_stamp  # noqa: E402
import exit_tick  # noqa: E402  (open_regular, MAX_INPUT: the one safe file reader)

CLEAN_NEEDED = 3
CHECKOUT = os.path.join(HERE, "..")
TIMEOUT = 60
SWEEP_BUDGET = 100      # row 2194: seconds one live sweep may spend in write/send calls; the cron wrapper kills at 120 s (+10 s grace), so no call starts that could outlive the wrapper
REQUESTER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}\Z")


class Refused(Exception):
    pass


class KVUnreadable(Refused):
    def __init__(self, why, tickets):
        super().__init__(why)
        self.tickets = list(tickets)


TICKET_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
NUM_LOOK = re.compile(r"[0-9.eE+-]+\Z")      # row 2194: an id made only of digits and number signs ("12.5", "1e3", "-1") is not a plain id unless it is all digits
NUM_LEAD0 = re.compile(r"0[0-9]+\Z")      # row 2214: digits only with a leading zero ("012") is a second key for 12: refused
BY = "auto-stamp-tick"


def open_kv():
    from bifrost import kv_ledger
    return kv_ledger.open_live(by=BY)


def read_rows(tickets, opener):
    """{ticket: KV row or None}. READ ONLY: .get and .close are the only calls. Any failure to open or read raises KVUnreadable for every ticket (the class name only, never the message)."""
    kvl = None
    try:
        kvl = opener()
        rows = {}
        for t in tickets:
            got = kvl.get(t)
            rows[t] = None if got is None else (got[0] if isinstance(got, (tuple, list)) and got else got)
        return rows
    except Exception as e:
        raise KVUnreadable("the KV cannot be read (%s)" % type(e).__name__, tickets) from None
    finally:
        if kvl is not None:
            try:
                kvl.close()
            except Exception:
                pass


def _no_constant(name):
    raise ValueError("%s is not json" % name)


def _read_json(path):
    """the json in a regular file of at most exit_tick.MAX_INPUT bytes; anything unsafe raises OSError or ValueError (KeyboardInterrupt and SystemExit pass)"""
    fd = exit_tick.open_regular(path, os.O_RDONLY)
    try:
        data = b""
        while len(data) <= exit_tick.MAX_INPUT:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            data += chunk
    finally:
        os.close(fd)
    if len(data) > exit_tick.MAX_INPUT:
        raise ValueError("file too big")
    try:
        return json.loads(data.decode("utf-8"), parse_constant=_no_constant)
    except RecursionError:
        raise ValueError("json nested too deep") from None


def load_facts(path):
    try:
        d = _read_json(path)
    except (OSError, ValueError):
        raise Refused("the facts file is not readable")
    if not isinstance(d, list) or not all(isinstance(x, dict) and isinstance(x.get("ticket"), (str, int)) for x in d):
        raise Refused("the facts file must be a list of {ticket, body, lead, lint, expected}")
    if not all((type(x["ticket"]) is int and x["ticket"] > 0) or (isinstance(x["ticket"], str) and TICKET_KEY.match(x["ticket"]) and not NUM_LEAD0.match(x["ticket"]) and not (NUM_LOOK.match(x["ticket"]) and not x["ticket"].isdigit()) and x["ticket"] != "0") for x in d):
        raise Refused("a ticket key in the facts file is not a plain id")
    ids = [str(x["ticket"]) for x in d]
    if len(set(ids)) != len(ids):
        raise Refused("a ticket is twice in the facts file")
    return {str(x["ticket"]): {k: x.get(k) for k in ("body", "lead", "lint", "expected")} for x in d}


def load_state(path):
    if not path:
        return {"done": [], "clean_dry": 0}
    try:
        os.lstat(path)
    except FileNotFoundError:
        return {"done": [], "clean_dry": 0}
    except OSError:
        raise Refused("the state file is not readable")
    try:
        d = _read_json(path)
        if not (isinstance(d, dict) and isinstance(d.get("done", []), list)
                and all(isinstance(k, str) for k in d.get("done", [])) and type(d.get("clean_dry", 0)) is int):
            raise ValueError
        return {"done": list(d.get("done", [])), "clean_dry": d.get("clean_dry", 0)}
    except (OSError, ValueError):
        raise Refused("the state file is not readable")


def save_state(path, st):
    """the state file or OSError: a failed write leaves the old file as it was and removes the .tmp"""
    tmp = path + ".tmp"
    try:
        with open(tmp, "w") as f:
            json.dump(st, f, sort_keys=True)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def argv_of(text, name):
    try:
        v = json.loads(text)
    except (TypeError, ValueError):
        v = None
    if not (isinstance(v, list) and v and all(isinstance(x, str) and x for x in v)):
        raise Refused("%s must be a JSON list of strings (an argv, not a shell string)" % name)
    return v


def runner(argv, name, requester=None, deadline=None):
    def call(item):
        left = TIMEOUT if deadline is None else min(TIMEOUT, deadline - time.monotonic())
        if left <= 0:
            raise RuntimeError("%s command not started: the sweep time budget is used up" % name)
        env = dict(os.environ, AUTO_STAMP_REQUESTER=requester) if requester else None      # row 2194: the requester reaches the command in its environment (the stdin item is unchanged)
        try:
            r = subprocess.run(argv, input=json.dumps(item, sort_keys=True), text=True, capture_output=True, timeout=left, shell=False, env=env)
        except (OSError, subprocess.SubprocessError) as e:
            raise RuntimeError("%s command did not run (%s)" % (name, type(e).__name__))
        if r.returncode != 0:
            raise RuntimeError("%s command exit %s" % (name, r.returncode))
        if name == "write":      # row 2194 (Romanoff 15:11): a write command that prints no valid success result ({"ok": true}) is a failed write, whatever its exit code
            try:
                got = json.loads((r.stdout or "").strip())
            except ValueError:
                got = None
            if not (isinstance(got, dict) and got.get("ok") is True and not got.get("error")):
                raise RuntimeError("write command printed no valid success result")
        return True
    return call


def cron_lines(a):
    logs = a.logs_dir or os.path.dirname(os.path.abspath(a.state))
    tool = os.path.join(a.checkout or CHECKOUT, "tools", "auto_stamp_tick.py")
    lock = a.state + ".cron.lock"                 # not a file the tool opens itself
    cmd = "%s %s --facts %s --state %s" % (shlex.quote(a.python), shlex.quote(tool), shlex.quote(a.facts), shlex.quote(a.state))
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs),
            "*/10 * * * * BIFROST_HEARTBEATS=%s flock -n %s timeout -k 10 120 %s >> %s 2>&1" % (
                shlex.quote(a.heartbeats), shlex.quote(lock), cmd, shlex.quote(os.path.join(logs, "auto-stamp-tick.out")))]


def main(argv=None, out=print, opener=None):
    ap = argparse.ArgumentParser(description="Row 1914: one auto stamp sweep (shadow by default)")
    ap.add_argument("--facts")
    ap.add_argument("--state")
    ap.add_argument("--kv", action="store_true")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--requester")
    ap.add_argument("--write-cmd")
    ap.add_argument("--send-cmd")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--heartbeats")
    ap.add_argument("--python", default="python3")
    ap.add_argument("--checkout")
    ap.add_argument("--logs-dir")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    if a.print_cron:
        if not (a.facts and a.state and a.heartbeats):
            out("REFUSED: --print-cron needs --facts, --state and --heartbeats")
            return 2
        for ln in cron_lines(a):
            out(ln)
        return 0
    st = None
    try:
        if not a.facts:
            raise Refused("--facts is required")
        st = load_state(a.state)
        write = send = None
        if a.live:
            if not (a.requester and a.requester.strip() and a.state and a.write_cmd and a.send_cmd):      # row 2178: a blank requester is none
                raise Refused("--live needs --requester, --state, --write-cmd and --send-cmd")
            if st["clean_dry"] < CLEAN_NEEDED:
                raise Refused("--live needs %d clean dry runs in the state file (have %d)" % (CLEAN_NEEDED, st["clean_dry"]))
            if not REQUESTER.match(a.requester):
                raise Refused("--requester must be one plain name (letters, digits . _ -, at most 32)")
            if not a.kv:
                raise Refused("--live needs --kv (the job lead is the KV owner, never the facts file lead)")
            deadline = time.monotonic() + SWEEP_BUDGET
            write, send = runner(argv_of(a.write_cmd, "--write-cmd"), "write", a.requester, deadline), runner(argv_of(a.send_cmd, "--send-cmd"), "send", a.requester, deadline)
        tickets = load_facts(a.facts)
        rows = read_rows(list(tickets), opener or open_kv) if a.kv else None
    except Refused as e:
        if isinstance(e, KVUnreadable):
            for t in e.tickets:
                out("not checked %s: %s" % (t, e))
        out("not checked: %s, nothing written" % e)
        if a.state and st is not None and not a.live:
            st["clean_dry"] = 0
            try:
                save_state(a.state, st)
            except OSError:
                out("NOT CHECKED: the state file was not written, the old file is kept")
        return 2
    def persist(done):
        # row 2214: write-ahead, one save per key BEFORE its write or send; a save that fails stops that call (fail closed)
        st["done"] = list(done)
        try:
            save_state(a.state, st)
        except OSError:
            out("NOT CHECKED: the state file was not written, nothing is sent for this key")
            raise

    try:
        rep = auto_stamp.drive(tickets, live=a.live, write=write, send=send, done=st["done"], owners=rows, persist=persist if a.live else None)
    except Exception as e:
        out("NOT CHECKED: %s, nothing written" % str(e)[:120])
        return 2
    out("auto stamp tick: the lint verdicts come from the facts file; this tick does not run ticket_lint")
    # row 2178: in live mode a stamp or job whose call failed (or whose key could not be saved first) is printed as failed, never as done
    failed = {(n["ticket"], n["why"].split(" ", 1)[0]) for n in rep["not_checked"]} if a.live else set()
    for it in rep["items"]:
        for s in it["stamps"]:
            out("stamp %s: hash %s%s" % (it["ticket"], s["hash"][:12], (" (shadow, not written)" if not a.live else " failed, not written" if (it["ticket"], "stamp") in failed else "")))
        for j in it["jobs"]:
            out("job %s: %s to %s (%s)%s" % (it["ticket"], j["job"], j["lead"], ",".join(j["codes"]), (" (shadow, not sent)" if not a.live else " failed, not sent" if (it["ticket"], "job") in failed else "")))
    for m in rep.get("lead_mismatch", ()):
        out("lead differs %s: facts file lead %s, KV owner %s: the KV owner is used" % (m["ticket"], m["facts_lead"], m["kv_owner"]))
    for n in rep["not_checked"]:
        out("not checked %s: %s" % (n["ticket"], n["why"]))
    jobs = sum(len(i["jobs"]) for i in rep["items"])
    out("summary %s: tickets=%d stamps=%d jobs=%d written=%d skipped=%d not_checked=%d" % (
        "shadow" if rep["shadow"] else "live", len(tickets), sum(len(i["stamps"]) for i in rep["items"]), jobs, len(rep["written"]), len(rep["skipped"]), len(rep["not_checked"])))
    if a.state:
        if a.live:
            st["done"] = rep["done"]
        else:
            st["clean_dry"] = 0 if rep["not_checked"] else st["clean_dry"] + 1
        try:
            save_state(a.state, st)
        except OSError:
            out("NOT CHECKED: the state file was not written, the old file is kept")
            return 2
    return 2 if rep["not_checked"] else (1 if jobs else 0)


if __name__ == "__main__":
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run_exit1_ok("auto_stamp_tick", main, os.environ.get("BIFROST_HEARTBEATS")))
