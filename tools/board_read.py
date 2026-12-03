#!/usr/bin/env python3
"""NEW-N4 (G11): board_read makes the two files the Ready move (tools/ready_fix_tick.py), the board tick and the merge tick read: STATE/items.json (the board items) and STATE/board-options.json (the Status option ids). Dry by default.

    python3 tools/board_read.py --state-dir STATE [--fields FILE] [--write]
    python3 tools/board_read.py --print-cron --state-dir STATE [--fields FILE] [--python P] [--checkout D] [--logs-dir D]

Items: the ONE Dum-E READ op project.items.list {"project": 3} (requester board-read, key board-read:items:<epoch seconds>, ok only on "done"), then the store copy `python dume_store.py get project.items.3` (argv list, no shell, timeout 120). The document's `body` is the JSON list of items; it counts only when the document carries a number `fetched_at` not before the second the read was sent (minus 1 s) and not in the future, and when shadow_daily.board_from_items accepts it, board_apply.item_ids is not empty and no ticket has two cards. The list is written as it came (every field kept). Anything else is NOT CHECKED, nothing written, the old file kept.
Options: only from --fields FILE {"field_id": <int>, "options": {"<name>": "<option id>"}} (a person gives it; no Dum-E op reads the fields). The options map must hold "1 Ready for Build". board-options.json = {"status": {name: id}}. The field id is only printed (`board-read status-field <id>`), never written to a file.
Dry is the default: nothing is written. --write: temp file in the same folder, read back by the reader the ticks use, os.replace, mode 0600, items first. A target that exists and is not a regular file is REFUSED (dry too). A run that is NOT CHECKED never replaces a good file.
Output: one NOT CHECKED line per refusal, `board-read status-field <id>`, then ONE line `board-read items=<n> cards=<n> options=<n> written=<path,path or -> not_checked=<n>`. Exit 0 = both files made (or dry and both good), 2 = anything NOT CHECKED, REFUSED or a bad argument.
LIMIT: not run against the live Dum-E, store or tower crontab (NOT CHECKED); the allow rule for the requester board-read is a tower step; the layout of the --fields file is not checked against a real file. This tool is the only writer of items.json and board-options.json."""
import argparse
import json
import math
import os
import shlex
import stat
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
import board_apply  # noqa: E402
import exit_tick  # noqa: E402
import shadow_daily  # noqa: E402

REQUESTER = "board-read"
READ_OP = "project.items.list"
READY = "1 Ready for Build"
MAX_STDOUT = 64 * 1024 * 1024
MAX_DEPTH = 100
MAX_ITEMS = 200000
MAX_FIELDS_BYTES = 1024 * 1024
MAX_ID = 64
STORE_SLACK = 1      # fetched_at is whole seconds
STALE = "NOT CHECKED: the store copy of project.items.3 is not shown fresh"
CRON_SPEC = "2-57/5 * * * *"


class NotChecked(Exception):
    pass


def _no_constant(name):
    raise ValueError("not a number: %s" % name)


def parse(text):
    """json.loads that refuses NaN and Infinity; a nesting bomb is a ValueError too"""
    try:
        return json.loads(text, parse_constant=_no_constant)
    except RecursionError:
        raise ValueError("json nested too deep") from None


def too_deep(v):
    """True when the parsed json nests deeper than MAX_DEPTH (iterative, no recursion)"""
    stack = [(v, 1)]
    while stack:
        x, d = stack.pop()
        if isinstance(x, (list, dict)):
            if d > MAX_DEPTH:
                return True
            stack.extend((y, d + 1) for y in (x.values() if isinstance(x, dict) else x))
    return False


def default_send(op, repo, target, payload, requester, key):
    sys.path.insert(0, os.path.join(HERE, "..", "engine", "tower"))
    import dume_client
    return dume_client.send(op, repo, target, payload, requester, key)


def store_argv():
    return [sys.executable, os.path.join(os.path.expanduser("~"), "wo", "dume_store.py"), "get", "project.items.3"]


def read_items(send, run, clock):
    """-> the items list (as it came). Raises NotChecked(line)."""
    t0 = int(clock())
    key = "board-read:items:%d" % t0
    try:
        res = send(READ_OP, "plan", "", {"project": 3}, REQUESTER, key)
    except Exception as e:      # noqa: BLE001  (a raise is NOT CHECKED)
        raise NotChecked("NOT CHECKED: board items: the Dum-E read raised (%s)" % type(e).__name__)
    if not isinstance(res, dict) or res.get("status") != "done":
        raise NotChecked("NOT CHECKED: board items: Dum-E did not answer done for %s (%s)" % (READ_OP, res.get("status") if isinstance(res, dict) else "no reply"))
    try:
        r = run(store_argv(), capture_output=True, timeout=120)
    except Exception as e:      # noqa: BLE001  (a timeout or an unstartable command)
        raise NotChecked("NOT CHECKED: board items: the store copy could not be read (%s)" % type(e).__name__)
    out = r.stdout
    if r.returncode != 0 or not isinstance(out, bytes):
        raise NotChecked("NOT CHECKED: board items: the store copy could not be read (exit %s)" % r.returncode)
    if len(out) > MAX_STDOUT:
        raise NotChecked("NOT CHECKED: board items: the store copy is over %d bytes" % MAX_STDOUT)
    try:
        doc = parse(out.decode("utf-8"))
    except ValueError:
        raise NotChecked("NOT CHECKED: board items: the store copy is not json")
    if not isinstance(doc, dict):
        raise NotChecked("NOT CHECKED: board items: the store copy is not an object")
    f, t1 = doc.get("fetched_at"), int(clock())
    if isinstance(f, bool) or not isinstance(f, (int, float)) or not math.isfinite(f) or f < t0 - STORE_SLACK or f > t1 + STORE_SLACK:
        raise NotChecked(STALE)
    body = doc.get("body")
    if not isinstance(body, str):
        raise NotChecked("NOT CHECKED: board items: the store body is not text")
    try:
        items = parse(body)
    except ValueError:
        raise NotChecked("NOT CHECKED: board items: the store body is not json")
    if isinstance(items, list) and (len(items) > MAX_ITEMS or too_deep(items)):
        raise NotChecked("NOT CHECKED: board items: the list is too big or nested too deep")
    return items


def check_items(items):
    """-> n cards. Raises NotChecked(line): the readers' own rules."""
    if not isinstance(items, list):
        raise NotChecked("NOT CHECKED: board items: not a list")
    if shadow_daily.board_from_items(items) is None:
        raise NotChecked("NOT CHECKED: board items: an item breaks the shape")
    ids = board_apply.item_ids(items)
    if not ids:
        raise NotChecked("NOT CHECKED: board items: no card of a plan ticket")
    seen, dup = {}, set()
    for it in items:
        c = it.get("content") if isinstance(it.get("content"), dict) else {}
        if it.get("type") == "Issue" and c.get("repository") == shadow_daily.PLAN_REPO and it.get("id") and isinstance(c.get("number"), int):
            n = str(c["number"])
            if n in seen:
                dup.add(n)
            seen[n] = True
    if dup:
        raise NotChecked("NOT CHECKED: board items: " + "; ".join("ticket %s has two cards" % n for n in sorted(dup, key=lambda s: (len(s), s))))
    return len(ids)


def read_fields(path):
    """-> (field_id, {name: id}). Raises NotChecked(line)."""
    if not path:
        raise NotChecked("NOT CHECKED: board options: no --fields file given")
    try:
        fd = exit_tick.open_regular(path, os.O_RDONLY)
    except OSError:
        raise NotChecked("NOT CHECKED: board options: fields file not readable")
    try:
        data = b""
        while len(data) <= MAX_FIELDS_BYTES:
            chunk = os.read(fd, 1 << 16)
            if not chunk:
                break
            data += chunk
    except OSError:
        raise NotChecked("NOT CHECKED: board options: fields file not readable")
    finally:
        os.close(fd)
    bad = NotChecked("NOT CHECKED: board options: fields file too big or not json")
    if len(data) > MAX_FIELDS_BYTES:
        raise bad
    try:
        d = parse(data.decode("utf-8"))
    except ValueError:
        raise bad
    if not isinstance(d, dict):
        raise bad
    fid = d.get("field_id")
    if isinstance(fid, bool) or not isinstance(fid, int) or fid < 1:
        raise NotChecked("NOT CHECKED: board options: field_id is not a positive int")
    opts = d.get("options")
    if not isinstance(opts, dict) or not opts or not all(isinstance(k, str) and k and isinstance(v, str) and 0 < len(v) <= MAX_ID for k, v in opts.items()):
        raise NotChecked("NOT CHECKED: board options: an option name or id is not text")
    if READY not in opts:
        raise NotChecked('NOT CHECKED: board options: no option named "%s" (NEEDS JARVIS)' % READY)
    return fid, dict(opts)


def not_regular(path):
    try:
        return not stat.S_ISREG(os.lstat(path).st_mode)
    except FileNotFoundError:
        return False
    except OSError:
        return True


def write_atomic(path, text, readback):
    """temp file in the same folder (mode 0600), read back by the tick's reader, then os.replace; any failure leaves the old file and no temp file"""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", prefix=".board_read.")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if not readback(tmp):
            raise NotChecked("NOT CHECKED: the file written to %s was not read back by the reader that uses it" % os.path.basename(path))
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def cron_lines(a):
    lock = os.path.join(a.state_dir, "board-read.cron.lock")
    logs = a.logs_dir or os.path.join(a.state_dir, "logs")
    tool = os.path.join(a.checkout or os.path.dirname(HERE), "tools", "board_read.py")
    cmd = "%s %s --state-dir %s" % (shlex.quote(a.python), shlex.quote(tool), shlex.quote(a.state_dir))
    if a.fields:
        cmd += " --fields %s" % shlex.quote(a.fields)
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs),
            "%s flock -n %s timeout -k 10 300 %s >> %s 2>&1" % (CRON_SPEC, shlex.quote(lock), cmd, shlex.quote(os.path.join(logs, "board-read.out")))]


def main(argv=None, out=print, send=None, run=None, clock=time.time):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--fields", help='the Status field id and option ids: {"field_id": <int>, "options": {"<name>": "<option id>"}}')
    ap.add_argument("--write", action="store_true", help="write the files (default: dry)")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--python", default="python3")
    ap.add_argument("--logs-dir")
    ap.add_argument("--checkout")
    a = ap.parse_args(argv)
    if a.print_cron:
        for ln in cron_lines(a):
            out(ln)
        return 0
    try:
        return _run(a, out, send or default_send, run or subprocess.run, clock)
    except Exception as e:      # noqa: BLE001  (never a traceback)
        out("NOT CHECKED: board_read crashed (%s), nothing more done" % type(e).__name__)
        return 2


def _run(a, out, send, run, clock):
    sd = a.state_dir
    items_p, opt_p = os.path.join(sd, "items.json"), os.path.join(sd, "board-options.json")
    nc, lines, written = 0, [], []
    n_items = n_cards = n_opts = 0

    def end(rc):
        for ln in lines:
            out(exit_tick.safe_line(ln))
        out(exit_tick.safe_line("board-read items=%d cards=%d options=%d written=%s not_checked=%d" % (n_items, n_cards, n_opts, ",".join(written) or "-", nc)))
        return rc
    if not os.path.isdir(sd):
        lines.append("REFUSED: --state-dir %s is not a folder" % sd)
        return end(2)
    refused = [p for p in (items_p, opt_p) if not_regular(p)]
    if refused:
        lines += ["REFUSED: %s exists and is not a regular file" % p for p in refused]
        return end(2)
    items = items_text = None
    try:
        items = read_items(send, run, clock)
        n_cards = check_items(items)
        n_items = len(items)
        items_text = json.dumps(items)
    except NotChecked as e:
        lines.append(str(e))
        nc += 1
        n_items = n_cards = 0
    fid = opts = opts_text = None
    try:
        fid, opts = read_fields(a.fields)
        n_opts = len(opts)
        opts_text = json.dumps({"status": opts})
    except NotChecked as e:
        lines.append(str(e))
        nc += 1
    if fid is not None:
        lines.append("board-read status-field %d" % fid)
    if a.write:
        def items_ok(p):
            got = shadow_daily.load_json(p)
            return isinstance(got, list) and shadow_daily.board_from_items(got) is not None and board_apply.item_ids(got) == board_apply.item_ids(items) and got == items

        def opts_ok(p):
            got = shadow_daily.load_json(p)
            return got == {"status": opts}
        for path, text, ok in ((items_p, items_text, items_ok), (opt_p, opts_text, opts_ok)):
            if text is None:
                continue
            try:
                write_atomic(path, text, ok)
                written.append(path)
            except NotChecked as e:
                lines.append(str(e))
                nc += 1
            except OSError as e:
                lines.append("NOT CHECKED: %s could not be written (%s)" % (os.path.basename(path), type(e).__name__))
                nc += 1
    return end(2 if (nc or any(ln.startswith("REFUSED") for ln in lines)) else 0)


if __name__ == "__main__":
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("board_read", main, os.environ.get("BIFROST_HEARTBEATS")))
