#!/usr/bin/env python3
"""byeye_tick (row 2010, N7c): lists the tickets at QA (KV engine stage 3) that still owe a by-eye look and hands each to an INJECTED runner command that starts a fresh reader; what comes back is checked with the rules of bifrost.byeye
and the `BYEYE <pr> <head8> OK (<Name>, widths 1400 900)` comment line is appended to an outbox file. No model call and no GitHub call in repo code: posting the outbox lines is the relay's job (docs/byeye-tick-install.md).

  python3 tools/byeye_tick.py --kv --facts FILE --gh-facts DIR --outbox FILE [--run --runner-cmd PATH --live-file FILE [--timeout 600] [--max-runs 1]]

Dry (default): prints the orders as one json document {"orders": [...], "not_checked": [...], "notes": [...]} and the line `byeye_tick orders=<n> ran=0 lines=0 not_checked=<n>`; calls NO runner, opens the KV read-only, writes nothing (not even the outbox).
--run needs --runner-cmd PATH (one argv entry, never a shell) and --live-file FILE (a regular file a person made), else `REFUSED: --run needs ...`, exit 2, nothing started. Each order goes as ONE json line on the STDIN of the runner; its stdout (at most 64 KiB, first line only)
is the answer {"reader", "ok", "note"}; a timeout, an exit other than 0 or an unreadable answer is `NOT CHECKED: ticket <t>: ...`. At most --max-runs orders per pass. An ok line is appended once per (ticket, head8) to the outbox as {ticket, pr, head8, body}.
A reader the byeye rules refuse is `REFUSED: ticket <t>: reader <name>: <reason>` (no line); ok false is `no by-eye ok: <note>` (no line).
AGE RULE (defect 2235): a --gh-facts file whose read_at is older than facts_age.FACTS_MAX_AGE_HOURS (or missing, in the future, not text of the collector's form, or any hostile shape) is `NOT CHECKED: ticket <t>: facts file <name>: <why>` with the age named; no order is made from it and the file is never deleted. Only the default loader is gated (an injected load is the caller's).
Exit: 0 all done or nothing to do, 1 a REFUSED reader (nothing NOT CHECKED), 2 anything NOT CHECKED or a REFUSED --run/--outbox.
LIMIT: not run against the live KV, a real reader, GitHub or the tower (NOT CHECKED); the tool has a JOBS key (3600 s) and beats once per run; no cron line is installed here."""
import argparse
import fcntl
import json
import os
import select
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "engine"))
sys.path.insert(0, HERE)
import exit_tick  # noqa: E402  (the one copy of open_regular and safe_line)
import facts_age  # noqa: E402  (FACTS_MAX_AGE_HOURS and facts_age_why: the one age rule)
from bifrost import byeye_run, kv_ledger  # noqa: E402

ANSWER_MAX = 64 * 1024
FILE_MAX = 8 * 1024 * 1024
DEFAULT_TIMEOUT = 600
DEFAULT_MAX_RUNS = 1


def _no_const(x):
    raise ValueError("%s is not json" % x)


def json_loads(data):
    """data (bytes or text) -> the parsed json; NaN, bad UTF-8 and too deep nesting are ValueError."""
    try:
        text = data.decode("utf-8") if isinstance(data, bytes) else data
        return json.loads(text, parse_constant=_no_const)
    except RecursionError:
        raise ValueError("json nested too deep") from None


def read_file(path, limit=FILE_MAX):
    """The bytes of a regular file (lstat, O_NOFOLLOW, fstat: a FIFO, a symlink or a folder is OSError) of at most limit bytes (else ValueError)."""
    fd = exit_tick.open_regular(path, os.O_RDONLY)
    try:
        data = b""
        while len(data) <= limit:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            data += chunk
    finally:
        os.close(fd)
    if len(data) > limit:
        raise ValueError("file too big (over %d bytes)" % limit)
    return data


def json_load(path):
    return json_loads(read_file(path))


def _fresh_loader(stale):
    """json_load plus the age rule; a file that is too old (or has no readable read_at) is recorded in `stale` as (name, why) and raises ValueError, so qa_feed says it has no readable facts file."""
    def load(path):
        d = json_load(path)
        why = facts_age.facts_age_why(d)
        if why:
            stale.append((os.path.basename(path), why))
            raise ValueError(why)
        return d
    return load


def outbox_keys(path):
    """-> the set of (ticket, head8) already in the outbox; a missing file is empty. Raises OSError/ValueError for anything that is not a readable regular file."""
    try:
        data = read_file(path)
    except FileNotFoundError:
        return set()
    keys = set()
    for ln in data.decode("utf-8", "replace").splitlines():
        try:
            d = json_loads(ln)
        except ValueError:
            continue
        if isinstance(d, dict) and isinstance(d.get("ticket"), str) and isinstance(d.get("head8"), str):
            keys.add((d["ticket"], d["head8"]))
    return keys


def append_outbox(path, entry):
    """-> True only when the whole json line was appended (O_APPEND, regular file only)."""
    try:
        fd = exit_tick.open_regular(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT)
    except OSError:
        return False
    try:
        data = (json.dumps(entry, sort_keys=True) + "\n").encode("utf-8")
        while data:
            n = os.write(fd, data)
            if not n or n < 0:
                return False
            data = data[n:]
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


def default_runner(cmd, stdin, timeout):
    """Starts cmd (an argv list, no shell, own process group, the full environment of this tool: no env=), writes stdin, then reads stdout to the END within the timeout and keeps only the first ANSWER_MAX bytes (the rest is read and dropped), so a runner that writes more after its first line is never cut off and exits on its own.
    -> (exit code, stdout bytes of at most ANSWER_MAX). Raises TimeoutExpired (the whole process group is killed)."""
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
    end = time.monotonic() + timeout
    data = b""
    try:
        try:
            p.stdin.write(stdin)
            p.stdin.close()
        except OSError:
            pass
        while True:
            left = end - time.monotonic()
            if left <= 0:
                raise subprocess.TimeoutExpired(cmd, timeout)
            if not select.select([p.stdout], [], [], min(left, 1.0))[0]:
                continue
            chunk = os.read(p.stdout.fileno(), 65536)
            if not chunk:
                break
            data += chunk[:max(0, ANSWER_MAX - len(data))]
        p.stdout.close()
        p.wait(timeout=max(0.1, end - time.monotonic()))
        return p.returncode, data
    finally:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        if p.poll() is None:
            p.kill()
        p.wait()


def main(argv=None, runner=None, kv_open=None, numstat=None, load=None, merge_base=None, now=None, out=print):
    """-> the exit code. Never a traceback for a named case; KeyboardInterrupt and SystemExit from the runner propagate."""
    raw, out = out, (lambda x: raw(exit_tick.safe_line(x)))
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kv", action="store_true", required=True, help="the ledger is the KV (the only ledger)")
    ap.add_argument("--facts", required=True)
    ap.add_argument("--gh-facts", required=True)
    ap.add_argument("--outbox", required=True)
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--runner-cmd")
    ap.add_argument("--live-file")
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    ap.add_argument("--max-runs", type=int, default=DEFAULT_MAX_RUNS)
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    if a.run:
        if not a.live_file or not _is_regular(a.live_file):
            out("REFUSED: --run needs --live-file FILE and that file must exist")
            return 2
        if not a.runner_cmd or not a.runner_cmd.strip():
            out("REFUSED: --run needs --runner-cmd PATH")
            return 2
        if a.timeout < 1:
            out("REFUSED: --timeout %s: must be at least 1" % a.timeout)
            return 2
        if a.max_runs < 0:
            out("REFUSED: --max-runs %s: must be at least 0" % a.max_runs)
            return 2
    rc = kv_ledger.refuse_cli(a.kv, None)
    if rc is not None:
        return rc
    lock_fd = None
    if a.run:       # one live pass at a time per outbox: held across read-dedup-append, a second holder does nothing
        try:
            lock_fd = exit_tick.open_regular(a.outbox + ".lock", os.O_RDWR | os.O_CREAT, 0o600)
        except OSError as e:
            out("NOT CHECKED: lock file cannot be opened")
            return 2
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(lock_fd)
            out("NOT CHECKED: another run holds the lock, nothing done")
            return 2
    try:
        return _pass(a, out, raw, runner, kv_open, numstat, load, merge_base, now)
    finally:
        if lock_fd is not None:
            os.close(lock_fd)


def _pass(a, out, raw, runner, kv_open, numstat, load, merge_base, now):
    try:
        done = outbox_keys(a.outbox)
    except (OSError, ValueError) as e:
        out("REFUSED: --outbox %s is not a regular file" % a.outbox)
        return 2
    try:
        facts = json_load(a.facts)
        if not isinstance(facts, dict) or not all(isinstance(v, dict) for v in facts.values()):
            raise ValueError("the facts file must be an object of ticket -> facts (an object)")
    except (OSError, ValueError) as e:
        out("NOT CHECKED: facts file %s: %s" % (a.facts, str(e) or type(e).__name__))
        return 2
    kvl = (kv_open or (lambda: kv_ledger.cli_open("byeye-tick")))()
    if kvl is None:
        return 2
    try:
        rows = kvl.rows()
        f = getattr(kvl, "failed_lines", None)
        nc = list(f()) if callable(f) else []
    except kv_ledger.NotChecked as e:
        out(str(e))
        return 2
    finally:
        kvl.close()
    gh_dir = os.path.expanduser(a.gh_facts)
    stale = []
    orders, nc2, notes = byeye_run.orders(rows, facts, gh_dir, numstat or _numstat, load or _fresh_loader(stale), merge_base or _merge_base)
    for name, why in stale:      # the generic "no readable facts file" of that ticket becomes the line that names the age
        t = name.split("-")[0]
        gen = "NOT CHECKED: ticket %s: no readable facts file" % t
        nc2 = [("NOT CHECKED: ticket %s: facts file %s: %s" % (t, exit_tick.safe_line(name)[:80], why)) if x.startswith(gen) else x for x in nc2]
    nc += nc2
    orders = [o for o in orders if (o["ticket"], o["head8"]) not in done]
    ran = lines = 0
    refused = []
    if not a.run:
        raw(json.dumps({"orders": orders, "not_checked": nc, "notes": notes}, indent=1, sort_keys=True))
    else:
        runner = runner or default_runner
        clock = now or (lambda: int(time.time()))
        for o in orders[:a.max_runs]:
            t = o["ticket"]
            ran += 1
            try:
                code, data = runner([a.runner_cmd], (json.dumps(o, sort_keys=True) + "\n").encode("utf-8"), a.timeout)
            except Exception as e:      # noqa: BLE001  (a crash or a timeout is NOT CHECKED for that ticket; KeyboardInterrupt and SystemExit go on)
                nc.append("NOT CHECKED: ticket %s: the runner did not finish (%s)" % (t, type(e).__name__))
                continue
            if type(code) is not int or code != 0:
                nc.append("NOT CHECKED: ticket %s: the runner exited with %s" % (t, code if type(code) is int and abs(code) < 10 ** 6 else "?"))
                continue
            try:
                if not isinstance(data, (bytes, bytearray)):
                    raise ValueError("the runner's output is not bytes")
                first = bytes(data[:ANSWER_MAX]).split(b"\n", 1)[0]
                answer = json_loads(first)
                if not isinstance(answer, dict):
                    raise ValueError("the answer is not a json object")
            except ValueError as e:
                nc.append("NOT CHECKED: ticket %s: the answer is not readable (%s)" % (t, str(e)[:100] or "ValueError"))
                continue
            got = byeye_run.take(o, answer, clock())
            if got["kind"] == "line":
                if append_outbox(a.outbox, {"ticket": t, "pr": o["pr"], "head8": o["head8"], "body": got["line"]}):
                    lines += 1
                else:
                    nc.append("NOT CHECKED: ticket %s: the outbox line was not written" % t)
            elif got["kind"] == "refused":
                reader = answer.get("reader")
                refused.append("REFUSED: ticket %s: reader %s: %s" % (t, str(reader)[:100], got["msg"]))
            elif got["kind"] == "no_ok":
                out(got["msg"])
            else:
                nc.append("NOT CHECKED: ticket %s: %s" % (t, got["msg"]))
    for ln in refused + nc:
        out(ln)
    out("byeye_tick orders=%d ran=%d lines=%d not_checked=%d" % (len(orders), ran, lines, len(nc)))
    return 2 if nc else 1 if refused else 0


def _is_regular(path):
    import stat
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def _numstat(repo, base, head):
    return qa_tick_cli().git_numstat(repo, base, head)


def _merge_base(repo, head):
    return qa_tick_cli().git_merge_base(repo, head)


def qa_tick_cli():
    import qa_tick as cli  # the git readers of tools/qa_tick.py (reads only)
    return cli


if __name__ == "__main__":
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run_exit1_ok("byeye_tick", main, os.environ.get("BIFROST_HEARTBEATS")))
