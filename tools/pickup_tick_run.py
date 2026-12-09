#!/usr/bin/env python3
"""pickup_tick_run (row 1925): one scheduled run of tools/pickup_path.py --kv, dry first, then one logged live command.

    python3 tools/pickup_tick_run.py --state-dir DIR --queue FILE --quote WORDS [--checkout DIR] [--python PATH] [--claims FILE] [--deps FILE] [--files FILE] [--bodies FILE] [--ready-hash FILE] [--stamps FILE] [--adds FILE] [--on-main FILE] [--open-prs FILE] [--repos FILE] [--heads FILE] [--merged-prs FILE] [--plan FILE --digest-deadline TEXT [--sender MODULE:FUNC --outbox FILE]] [--titles FILE] [--builders FILE] [--apply]
    python3 tools/pickup_tick_run.py --print-cron --state-dir DIR --queue FILE --quote WORDS [--checkout DIR] [--python PATH] [--logs-dir DIR] [--plan FILE --digest-deadline TEXT [--sender MODULE:FUNC --outbox FILE]] [input files]

One run: (1) lock DIR/pickup-tick.lock (a held lock = one line, exit 0, nothing started, no log line); (2) the stop file DIR/pickup-tick.stop: present = one line, a json line with mode "stopped", exit 0, nothing started, for a dry and a live run;
(3) with --apply: a blank or missing --quote is "REFUSED: --apply needs --quote", exit 2, nothing started, nothing logged. There is no dry-run count any more (row 2132, Alan 06-12 22:07 via Wanda: "No dry count of 3 any more"): a live run may be the first run. A row that passes is moved and a row that fails or is skipped is pushed back on its own with its reason; one failure never holds up the others (pickup_path does that per row);
(4) the tickets are the json list of the --queue file (an unreadable or empty queue is NOT CHECKED, exit 2, nothing started); (5) ONE command, timeout 600 s:
    PYTHON CHECKOUT/tools/pickup_path.py TICKETS --kv --quote WORDS --repo CHECKOUT [--queue F] [--claims F] [--deps F] [--files F] [--bodies F] [--ready-hash F] [--stamps F] [--adds F] [--on-main F] [--open-prs F] [--apply]
--apply is added only by the explicit --apply flag of this tool; the input files are only passed on (who builds them is another row). Every line pickup_path prints is printed unchanged; a call that raises, an exit code other than 0, 1, 2, or no output is "NOT CHECKED: pickup_path did not run (<reason>)", exit 2.
(6) one run line:
    pickup-tick-run <ts Dubai> mode=<dry|live> tickets=<n> picked=<n> skipped=<n> exit=<code>
tickets = len(rows) of the one json document pickup_path prints, picked = rows with action pick, skipped = rows with action skip; a count that cannot be read prints "-". (7) one json line in DIR/pickup-tick-runs.jsonl: {ts, mode dry|apply|stopped, rc, clean, tickets, picked, skipped}.
clean = a dry run with exit 0 and a not-checked count of 0 (row 2189: counted from the structured result, the not_checked_reads and row not_checked lists of the one json document, plus every NOT CHECKED or REFUSED in any letter case in it or around it; no gate reads it; shadow_report reads the .out run lines, not this log).
Exit = pickup_path's exit (0 all passed, 1 a ticket failed or was skipped, 2 not checked); 2 for anything else.
--print-cron only PRINTS two lines (a comment with the one-time mkdir and the every-5-minutes crontab line); it installs and writes nothing, and the line never carries --apply (a live run is typed into the crontab by a person).
Files: lock, log, queue and the stop file are lstat-checked and opened with O_NONBLOCK|O_NOFOLLOW plus S_ISREG on the fd (a link, FIFO or folder is refused: NOT CHECKED, exit 2, with a run line); a run log that cannot be written is "NOT CHECKED: run log <path> not written", exit 2; the cron line starts with "timeout -k 10 600".
(8) with --plan FILE (a json {entries, shortfall} pickup plan, made by another row): after the run line, ONE digest_send.send_digest call with that plan and --digest-deadline; dry unless --apply (0 sends, the messages are printed); with --apply a sender and con are handed in by the caller or by --sender MODULE:FUNC and --outbox FILE (read only with --apply and --plan; the module is imported only then; none: NOT CHECKED; the repo ships no sender). A plan that cannot be read, or a call that fails: "NOT CHECKED: digest not sent (<reason>)", nothing sent; the exit and the log line are the pickup run's. No --plan: no digest, no new line.
(9) row 2123, the builder signal (needs the --claims input; without it nothing is done or printed): after the run line, ONE order to the claim owner of each row that the run moved to Build (a row with action pick and a `moved` that has applied true and to 2, written and read back; a noop or a failed move sends nothing). The owner is the one lead in the --claims file; no owner, or more than one, sends nothing and prints "NOT SENT: row N has no claim owner ...". The text is the one Jarvis approved on clark-plan #2123 (tools/builder_order.py order_text): "Jarvis (pickup): row <N> '<title>' is yours at stage 2 Build. Branch <branch> in <repo> exists at <sha8>. Ticket: <ticket link>. Build now: commit on the branch, open the PR 'Row <N>: ...' citing the row and Built by: <owner>, run ci_scan first, then tell Jarvis the PR number." Dry (no --apply): nothing is sent and one line "WOULD SEND to <owner>: <text>" is printed per row with action pick. With --apply the sender is handed in by the caller, else builder_order:tower_sender (or --order-sender MODULE:FUNC). A failed send is one "NOT CHECKED: builder order not sent for row N (<reason>)" line and the tick ends exit 2 (row 2165, fourth read; the next row is still tried). A pending order older than 24 h is dropped unsent with a NOT CHECKED line (exit 2); orders that neither the pending file nor the send kept are named in a "builder orders LOST" line (exit 2). Delivery is at-least-once (see signal_builders). Row 2165: the order is kept in DIR/pickup-tick-pending-orders.json and re-sent at the next live tick until it is sent or the row leaves stage 2; only an exact True, or a dict with ok exactly True and no non-empty error, is a send (fifth read; None, 1, text, NaN, {} are failures; tower_sender returns True); a pending stamp more than 5 min in the future is dropped with a NOT CHECKED line; an order dropped as older than 24 h is told once to jarvis ("SENT drop notice" or a NOT CHECKED line); SystemExit and KeyboardInterrupt propagate. --titles FILE is an optional json {ticket: title} (not passed to pickup_path); a row without a title there reads "(no title in the inputs)". Row 2162: the owner is never trimmed; a name with a space or a control character in it or around it, or (--builders FILE, a json list of the lead names the tower keeps, not passed to pickup_path; entries that are not one name are ignored) a name that is not exactly in that list, sends nothing and prints "NOT CHECKED: builder order not sent for row N (claim owner is not one known lead name)"; a --builders file that cannot be read is the one NOT CHECKED line of an unreadable input. Without --builders nothing is sent: one NOT CHECKED line per row (no --builders lead registry given).
LIMIT: --apply needs no prior clean dry record (no gate is built; row 2132, row 2189). LIMIT: not run against the live KV (NOT CHECKED here); the tower python, crontab and timezone are NOT CHECKED; the tower send call of the builder order (tools/builder_order.py) is NOT CHECKED against the live tower."""
import argparse
import datetime
import fcntl
import importlib
import json
import os
import re
import shlex
import stat
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKOUT = os.path.dirname(HERE)
DUBAI = datetime.timezone(datetime.timedelta(hours=4))
TIMEOUT = 600
DEFAULT_ORDER_SENDER = "builder_order:tower_sender"      # tools/builder_order.py, the send call of the builder order (row 2123)
QUEUE_READ_MAX = 1048576
CRON_TIMEOUT = "timeout -k 10 600"      # the cron line kills a stuck run: TERM at 600 s, KILL 10 s later
SENDER_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*:[A-Za-z_][A-Za-z0-9_]*")      # one module path, one name (used with fullmatch)
ORDER_REPO_NAMES = {"code": "insyncalan/clark", "insyncalan/bifrost-2.0": "insyncalan/bifrost-2.0"}      # row 2169: the repos.json names and the owner/name the builder order prints
INPUTS = ("queue", "claims", "deps", "files", "bodies", "ready_hash", "stamps", "adds", "on_main", "open_prs", "repos", "heads", "merged_prs")      # the pickup_path input flags, in its order


class NotRegular(OSError):
    """the path is a FIFO, a link, a folder or another file that is not a plain file"""


def open_regular(path, flags):
    """-> an fd of a plain file. lstat first (a link, a FIFO or a folder is refused), then os.open with O_NONBLOCK|O_NOFOLLOW (never blocks, never follows a link), then S_ISREG on the opened fd.
    Raises NotRegular, or the OSError of the open. A missing file is FileNotFoundError unless O_CREAT is in flags."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        if not flags & os.O_CREAT:
            raise
    else:
        if not stat.S_ISREG(st.st_mode):
            raise NotRegular("not a regular file")
    fd = os.open(path, flags | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC, 0o644)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise NotRegular("not a regular file")
    except BaseException:
        os.close(fd)
        raise
    return fd


def read_tail(path, limit):
    """-> (bytes of at most `limit` bytes from the end of a plain file, True when the file was longer). Raises as open_regular."""
    fd = open_regular(path, os.O_RDONLY)
    try:
        size = os.fstat(fd).st_size
        start = max(0, size - limit)
        os.lseek(fd, start, os.SEEK_SET)
        chunks = []
        while True:
            b = os.read(fd, 65536)
            if not b:
                break
            chunks.append(b)
        return b"".join(chunks), start > 0
    finally:
        os.close(fd)


def real_run(argv, timeout, env):
    """-> (exit code, printed text of stdout and stderr); raises subprocess.TimeoutExpired or OSError."""
    r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def flag(k):
    return "--" + k.replace("_", "-")


def logs_dir(a):
    return a.logs_dir or os.path.join(a.state_dir, "logs")


def input_args(a):
    out = []
    for k in INPUTS:
        v = getattr(a, k)
        if v:
            out += [flag(k), v]
    return out


def cron_lines(a):
    """-> [comment line with the one-time mkdir, the crontab line]; never --apply."""
    lock = os.path.join(a.state_dir, "pickup-tick.cron.lock")
    tool = os.path.join(a.checkout, "tools", "pickup_tick_run.py")
    cmd = [a.python, tool, "--state-dir", a.state_dir, "--checkout", a.checkout, "--quote", a.quote or ""] + input_args(a)
    if a.plan:
        cmd += ["--plan", os.path.abspath(a.plan)]
    if a.digest_deadline:
        cmd += ["--digest-deadline", a.digest_deadline]
    if a.sender:
        cmd += ["--sender", a.sender]
    if a.titles:
        cmd += ["--titles", os.path.abspath(a.titles)]
    if a.builders:
        cmd += ["--builders", os.path.abspath(a.builders)]
    if a.outbox:
        cmd += ["--outbox", os.path.abspath(a.outbox)]
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs_dir(a)),
            "*/5 * * * * flock -n %s %s %s >> %s 2>&1" % (shlex.quote(lock), CRON_TIMEOUT, " ".join(shlex.quote(x) for x in cmd), shlex.quote(os.path.join(logs_dir(a), "pickup-tick.out")))]


def counts(text):
    """-> (tickets, picked, skipped) as text from the one json document of pickup_path; '-' where it cannot be read."""
    dec = json.JSONDecoder()
    pos = 0
    while pos < len(text):
        i = text.find("{", pos)
        if i < 0:
            break
        if i == 0 or text[i - 1] == "\n":
            try:
                doc, _ = dec.raw_decode(text, i)
            except ValueError:
                doc = None      # (a RecursionError is not caught here: the caller says NOT CHECKED)
            if isinstance(doc, dict) and isinstance(doc.get("rows"), list) and all(isinstance(r, dict) for r in doc["rows"]):
                rows = doc["rows"]
                return str(len(rows)), str(sum(1 for r in rows if r.get("action") == "pick")), str(sum(1 for r in rows if r.get("action") == "skip"))
        pos = i + 1
    return "-", "-", "-"


def no_result(text):
    """row 2170: True when the text has no readable pickup result (a nested one that cannot be read counts as readable: the caller says so)."""
    try:
        return counts(text)[0] == "-"
    except RecursionError:
        return False


def read_queue(path):
    """-> the ticket list as text; raises ValueError (with the reason) when it is not a non-empty list of tickets."""
    try:
        data, _ = read_tail(path, QUEUE_READ_MAX + 1)
        if len(data) > QUEUE_READ_MAX:
            raise ValueError("too big")
        v = json.loads(data.decode("utf-8"))
    except (OSError, ValueError, RecursionError) as e:
        raise ValueError("queue file not readable: %s" % type(e).__name__)
    if not isinstance(v, list) or not v or not all(isinstance(t, (str, int)) and not isinstance(t, bool) and str(t).strip() for t in v):
        raise ValueError("queue file is not a non-empty list of tickets")
    return [str(t).strip() for t in v]


def main(argv=None, run=None, now=None, out=print, digest=None, sender=None, con=None, notify=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--checkout", default=CHECKOUT, help="the checkout whose origin/main is the head and whose tools/ holds pickup_path.py")
    ap.add_argument("--python", default="python3")
    ap.add_argument("--quote", help="the pickup words and time as relayed")
    ap.add_argument("--apply", action="store_true", help="the live run: --kv --apply (refused without a quote)")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--logs-dir")
    ap.add_argument("--plan", help="a json file with the pickup plan {entries, shortfall}: the digest lines of it go to digest_send.send_digest once per run (dry unless --apply)")
    ap.add_argument("--digest-deadline", help="the deadline text of the digest messages (needed with --plan)")
    ap.add_argument("--sender", help="MODULE:FUNC, a sender(to, text, key) that a person wrote; read only with --apply and --plan; the repo ships none")
    ap.add_argument("--outbox", help="the outbox sqlite file of the digest; read only with --apply and --plan")
    ap.add_argument("--order-sender", help="MODULE:FUNC, a sender(to, text, key) for the builder order of row 2123; default builder_order:tower_sender; read only with --apply")
    ap.add_argument("--builders", help="a json list of the lead names the tower keeps (the file builder_assign_tick reads) for the builder order of row 2162: an owner that is not exactly one of them is NOT CHECKED, nothing is sent; not passed to pickup_path")
    ap.add_argument("--titles", help="a json {ticket: title} for the builder order of row 2123; not passed to pickup_path")
    for k in INPUTS:
        ap.add_argument(flag(k), dest=k)
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    if a.print_cron:
        for ln in cron_lines(a):
            out(ln)
        return 0
    sd = a.state_dir
    if not os.path.isdir(sd):
        out("REFUSED: --state-dir %s is not a folder" % sd)
        return 2
    now = now or datetime.datetime.now(DUBAI)
    try:
        lock = open_regular(os.path.join(sd, "pickup-tick.lock"), os.O_RDWR | os.O_CREAT)
    except OSError as e:
        return finish(a, now, 2, "NOT CHECKED: pickup_path did not run (lock file not usable: %s)" % type(e).__name__, ("-", "-", "-"), out)
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            out("pickup-tick-run busy: another run holds the lock, nothing done")
            return 0
        return _run(a, run or real_run, now, out, (digest, sender, con, notify))
    finally:
        os.close(lock)


def log_line(a, entry):
    """-> True when the whole line was appended to the log (a plain file, no link followed). Row 2165: a NaN or infinity is refused (strict json); a log whose last byte is not a newline (a fragment) is refused, never appended to; a short or failed write is cut back to the size before it, so no partial line is left."""
    try:
        data = (json.dumps(entry, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
        fd = open_regular(os.path.join(a.state_dir, "pickup-tick-runs.jsonl"), os.O_RDWR | os.O_APPEND | os.O_CREAT)
    except (OSError, ValueError, TypeError, RecursionError):
        return False
    size = 0
    try:
        size = os.fstat(fd).st_size
        if size and os.pread(fd, 1, size - 1) != b"\n":
            return False
        if os.write(fd, data) == len(data):
            return True
        os.ftruncate(fd, size)      # a short write: remove what was written
        return False
    except OSError:
        try:
            os.ftruncate(fd, size)
        except OSError:
            pass
        return False
    finally:
        os.close(fd)


NC_WORDS = re.compile(r"not checked|refused", re.I)
NC_KEYS = ("not_checked", "not_checked_reads")


def _nc_walk(v, listed, depth=0):
    """-> the number of not-checked facts in a decoded value: every non-empty string under a not_checked key, and any other string with the words in any letter case."""
    if depth > 60:
        return 1      # too deep to read: not clean
    if isinstance(v, str):
        return 1 if (listed and v.strip()) or NC_WORDS.search(v) else 0
    if isinstance(v, dict):
        return sum(_nc_walk(x, listed or k in NC_KEYS, depth + 1) + (1 if k in NC_KEYS and x is True else 0) for k, x in v.items())
    if isinstance(v, list):
        return sum(_nc_walk(x, listed, depth + 1) for x in v)
    return 0


def not_checked_count(text):
    """row 2189: the explicit count of not-checked facts of one pickup run: those of the one json document (see pickup_rows) plus the lines around it, any letter case. A document that cannot be read counts 1 when the text has the words, else the lines are all there is."""
    dec, pos, rest = json.JSONDecoder(), 0, text
    while pos < len(text):
        i = text.find("{", pos)
        if i < 0:
            break
        if i == 0 or text[i - 1] == "\n":
            try:
                d, end = dec.raw_decode(text, i)
            except (ValueError, RecursionError):
                d, end = None, i
            if isinstance(d, dict) and isinstance(d.get("rows"), list):
                try:
                    n = _nc_walk(d, False)
                except RecursionError:
                    n = 1
                return n + sum(1 for ln in (text[:i] + text[end:]).splitlines() if NC_WORDS.search(ln))
        pos = i + 1
    return sum(1 for ln in rest.splitlines() if NC_WORDS.search(ln))


def finish(a, now, rc, text, c, out, reason=None):
    """print the text, the run line, write the log line; a log that cannot be written is NOT CHECKED and exit 2, never silent."""
    mode = "apply" if a.apply else "dry"
    ts = now.strftime("%Y-%m-%d %H:%M")
    if text:
        out(text.rstrip("\n"))
    nc = not_checked_count(text)
    clean = mode == "dry" and rc == 0 and nc == 0
    out("pickup-tick-run %s mode=%s tickets=%s picked=%s skipped=%s exit=%d" % (ts, "live" if a.apply else "dry", c[0], c[1], c[2], rc))
    entry = {"ts": ts, "mode": mode, "rc": rc, "clean": clean, "tickets": c[0], "picked": c[1], "skipped": c[2]}
    if reason:
        entry["not_checked"] = reason      # row 2170: the log shows why clean is False
    if not log_line(a, entry):
        out("NOT CHECKED: run log %s not written" % os.path.join(a.state_dir, "pickup-tick-runs.jsonl"))
        return 2
    return rc


def read_plan(path):
    """-> the pickup plan {entries, shortfall} from the json file; raises ValueError (with the reason) when it cannot be read or is not that shape."""
    try:
        data, _ = read_tail(path, QUEUE_READ_MAX + 1)
        if len(data) > QUEUE_READ_MAX:
            raise ValueError("too big")
        v = json.loads(data.decode("utf-8"))
    except (OSError, ValueError, RecursionError) as e:
        raise ValueError("plan file not readable: %s" % type(e).__name__)
    if not isinstance(v, dict) or not isinstance(v.get("entries"), list) or not isinstance(v.get("shortfall"), list):
        raise ValueError("plan file has no entries and shortfall lists")
    return v


def safe_name(e):
    n = type(e).__name__
    return n if n.isascii() and n.isidentifier() else "Error"


def load_sender(spec):
    """-> the callable named by spec 'MODULE:FUNC'. Raises ValueError with the whole text inside 'NOT CHECKED: digest not sent (...)'; the reason is a fixed word or an exception class name, never the spec or a traceback. SystemExit and KeyboardInterrupt propagate."""
    if not isinstance(spec, str) or not SENDER_RE.fullmatch(spec):
        raise ValueError("sender not loadable: bad spec")
    mod, name = spec.split(":")
    try:
        m = importlib.import_module(mod)
    except Exception as e:      # noqa: BLE001  (any exception of the import; SystemExit and KeyboardInterrupt are not Exception)
        raise ValueError("sender not loadable: %s" % safe_name(e))
    fn = getattr(m, name, None)
    if fn is None:
        raise ValueError("sender not loadable: name missing")
    if not callable(fn):
        raise ValueError("sender not loadable: not callable")
    return fn


def open_outbox_checked(path):
    """-> an open sqlite connection of the outbox. The path is checked with open_regular first (a link, FIFO, folder or device is refused, never opened blocking); a missing path is made by notifier.open_outbox. Raises ValueError with the whole text."""
    try:
        try:
            os.close(open_regular(path, os.O_RDONLY))
        except FileNotFoundError:
            pass
        sys.path.insert(0, os.path.join(CHECKOUT, "engine"))
        from bifrost import notifier
        return notifier.open_outbox(os.path.abspath(path))
    except Exception as e:      # noqa: BLE001
        raise ValueError("outbox not usable: %s" % safe_name(e))


def live_hooks(a, sender, con):
    """-> (sender, con, opened): injected hooks win; with --apply and the options, the loaded sender and the opened outbox (opened = True: the caller closes it). Nothing is imported or opened without --apply."""
    if not a.apply or (sender is not None and con is not None) or not (a.sender or a.outbox):
        return sender, con, False
    if not (a.sender and a.outbox):
        raise ValueError("a live send needs --sender and --outbox")
    fn = load_sender(a.sender)
    return fn, open_outbox_checked(a.outbox), True


def send_plan_digest(a, now, out, hooks):
    """ONE send_digest call per run with the plan of --plan (no --plan: nothing). Dry unless --apply; a message is printed as it goes out or would go out. A plan or call that fails is one NOT CHECKED line and nothing is sent."""
    if not a.plan:
        return
    send, sender, con = hooks[:3]
    opened = False
    try:
        plan = read_plan(a.plan)
        sender, con, opened = live_hooks(a, sender, con)
        if send is None:
            sys.path.insert(0, os.path.join(CHECKOUT, "engine"))
            from bifrost import digest_send
            send = digest_send.send_digest
        res = send(a.digest_deadline, int(now.timestamp()), plan=plan, con=con, sender=sender, dry=not a.apply)
        msgs = res["messages"]
        if not isinstance(msgs, list) or not all(isinstance(m, str) for m in msgs):
            raise ValueError("the sender returned no list of messages")
        for m in msgs:
            out(m)
    except Exception as e:      # noqa: BLE001  (a plan that cannot be read or a send that cannot start is NOT CHECKED, never "no change")
        out("NOT CHECKED: digest not sent (%s)" % (e if isinstance(e, ValueError) else type(e).__name__))
    finally:
        if opened:
            con.close()


def pickup_rows(text):
    """-> (the rows list, the printed head) of the one json document of pickup_path; ([], '') when there is none."""
    dec = json.JSONDecoder()
    pos = 0
    while pos < len(text):
        i = text.find("{", pos)
        if i < 0:
            break
        if i == 0 or text[i - 1] == "\n":
            try:
                doc, _ = dec.raw_decode(text, i)
            except (ValueError, RecursionError):
                doc = None      # deep or broken json: no builder order, the run line already says it
            if isinstance(doc, dict) and isinstance(doc.get("rows"), list):
                return [r for r in doc["rows"] if isinstance(r, dict)], str(doc.get("head") or "")
        pos = i + 1
    return [], ""


def read_map(path):
    """-> the json object of a plain file ({} when no path is given); raises ValueError(reason) when it cannot be read or is not an object."""
    if not path:
        return {}
    try:
        data, _ = read_tail(path, QUEUE_READ_MAX + 1)
        if len(data) > QUEUE_READ_MAX:
            raise ValueError("too big")
        v = json.loads(data.decode("utf-8"))
    except (OSError, ValueError, RecursionError) as e:
        raise ValueError("%s not readable: %s" % (os.path.basename(path), type(e).__name__))
    if not isinstance(v, dict):
        raise ValueError("%s is not a json object" % os.path.basename(path))
    return v


def single_name(s):
    """Row 2162: the shape of one lead name, the same rule as kv_pickup_plan.single_name (1..64 printable ASCII characters (a look-alike or dash letter is not one), no whitespace, no leading dash)."""
    return isinstance(s, str) and s.isascii() and 0 < len(s) <= 64 and s.isprintable() and not any(c.isspace() for c in s) and not s.startswith("-")


def read_leads(path):
    """-> None when no --builders file is given, else the list of lead names in it (row 2162); raises ValueError(reason) when it cannot be read or is not a list of texts."""
    if not path:
        return None
    try:
        data, _ = read_tail(path, QUEUE_READ_MAX + 1)
        if len(data) > QUEUE_READ_MAX:
            raise ValueError("too big")
        v = json.loads(data.decode("utf-8"))
    except (OSError, ValueError, RecursionError) as e:
        raise ValueError("%s not readable: %s" % (os.path.basename(path), type(e).__name__))
    if not isinstance(v, list) or not v or not all(isinstance(x, str) for x in v):
        raise ValueError("%s is not a non-empty list of names" % os.path.basename(path))
    v = [x for x in v if single_name(x)]      # a registry entry that is not one name (blank, a space, "--help", zero-width) never matches
    if not v:
        raise ValueError("%s has no usable lead name" % os.path.basename(path))
    return v


PENDING_MAX_AGE = datetime.timedelta(hours=24)      # row 2165 (fourth read): a pending order older than this is dropped with a NOT CHECKED line (24 h = 288 ticks at 5 min)
FUTURE_SKEW = datetime.timedelta(minutes=5)      # row 2165 (fifth read): a pending stamp further ahead than this is bad (never aged out otherwise)
ESCALATE_TO = "jarvis"
PENDING = "pickup-tick-pending-orders.json"      # row 2165: in the state dir, {ticket: {owner, msg, key}} of the orders that were not sent


def sent_ok(ret):
    """row 2165 (fifth read): strict. SENT only when the sender answers exactly True, or a dict whose "ok" is exactly True and that has no non-empty "error". Everything else (None, 1, text, NaN, {}, {"ok": 1} ...) is a failure; a sender signals failure by raising or by any other answer. The real sender (builder_order.tower_sender) returns True after a zero exit of the tower send command and raises otherwise."""
    if ret is True:
        return True
    if isinstance(ret, dict):
        return ret.get("ok") is True and not ret.get("error")
    return False


def read_pending(a, out=None):
    """-> {ticket: {owner, msg, key}} from the pending-orders file; {} when there is none; raises ValueError when it cannot be read.
    Row 2165 (second read): a file that is not a json object is set aside as PENDING.corrupt with one NOT CHECKED line (the run goes on with no old orders, so a new order is not lost); an entry that is malformed is dropped with a NOT CHECKED line naming its row."""
    try:
        data, _ = read_tail(os.path.join(a.state_dir, PENDING), QUEUE_READ_MAX + 1)
    except FileNotFoundError:
        return {}
    except OSError as e:      # row 2165 (third read): a link, FIFO or folder in its place must not lose the new order: said, the run goes on with no old orders
        if out:
            out("NOT CHECKED: pending orders file not readable (%s); its orders are not re-sent" % type(e).__name__)
        return {}
    path = os.path.join(a.state_dir, PENDING)
    try:
        v = json.loads(data.decode("utf-8"))
        if not isinstance(v, dict):
            raise ValueError("not an object")
    except (ValueError, RecursionError):
        try:
            os.replace(path, path + ".corrupt")
        except OSError:
            raise ValueError("pending orders not readable: not json")
        if out:
            out("NOT CHECKED: pending orders file was not a json object, set aside as %s.corrupt; its orders are not re-sent" % path)
        return {}
    good = {k: e for k, e in v.items() if isinstance(e, dict) and all(isinstance(e.get(f), str) for f in ("owner", "msg", "key"))}
    if out and len(good) != len(v):
        out("NOT CHECKED: pending orders dropped as malformed for rows: %s" % ", ".join(sorted(str(k)[:40] for k in v if k not in good)))
    return good


def write_pending(a, pend):
    """write the pending-orders file whole (a temp file, then rename); an empty map removes the file. -> True when written."""
    path = os.path.join(a.state_dir, PENDING)
    try:
        if not pend:
            if os.path.lexists(path):
                os.unlink(path)
            return True
        tmp = path + ".tmp"
        fd = open_regular(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
        try:
            data = json.dumps(pend, sort_keys=True).encode("utf-8")
            if os.write(fd, data) != len(data):
                return False
        finally:
            os.close(fd)
        os.replace(tmp, path)
        return True
    except (OSError, ValueError):
        return False


def signal_builders(a, text, out, notify, now=None):
    """Row 2123: one order to the claim owner of each row this run moved to Build (dry: print what would be sent). Never changes the run's exit; an exception of the sender is NOT CHECKED, but SystemExit and KeyboardInterrupt propagate (row 2165: an interrupt must stop the run).
    Row 2165: a live order is first written to DIR/pickup-tick-pending-orders.json and removed only when sent, so a failed or interrupted order is re-sent at the next live tick; it is dropped when a later run moves that row on from stage 2. A dry tick never reads or writes the file.
    Row 2165 (fourth read): -> True when a live order was not sent (a failed send, an order dropped for age, or an order lost because the pending file could not be written before or after the sends); the caller makes the tick end exit 2. A new order gets an "at" stamp; an entry older than PENDING_MAX_AGE (24 h) is dropped with a NOT CHECKED line naming the row and owner.
    LIMIT (at-least-once, row 2165): the order is written to the pending file BEFORE the send and removed after it. The sender contract has no acknowledgement that can be committed together with that removal, so exactly-once is impossible: a process killed after a send and before the removal is written sends that order again at the next tick. The key (builder-order:<row>:<branch>) is passed on every send so the receiver can drop a repeat; pinned by test_a_crash_after_a_send_sends_again_at_least_once."""
    failed = False
    if not a.claims:      # no claims input: the owner cannot be known, the step is not configured and prints nothing
        return False
    try:
        sys.path.insert(0, HERE)
        from builder_order import order_text      # a tick copied without its neighbour says so and carries on
    except ImportError:
        out("NOT CHECKED: builder order not sent (builder_order.py not found next to this tool)")
        return False
    try:
        rows, head = pickup_rows(text)
        live = a.apply
        todo = [r for r in rows if r.get("action") == "pick" and (not live or (isinstance(r.get("moved"), dict) and r["moved"].get("applied") is True and str(r["moved"].get("to")) == "2"))]
        pend = read_pending(a, out) if live else {}
        if not todo and not pend:
            return False
        claims, repos, heads, titles = (read_map(a.claims), read_map(a.repos), read_map(a.heads), read_map(a.titles)) if todo else ({}, {}, {}, {})
        leads = read_leads(a.builders)
    except Exception as e:      # noqa: BLE001  (an input that cannot be read is NOT CHECKED, the tick goes on)
        out("NOT CHECKED: builder order not sent (%s)" % (e if isinstance(e, ValueError) else type(e).__name__))
        return False
    now_dt = now if isinstance(now, datetime.datetime) and now.tzinfo else datetime.datetime.now(datetime.timezone.utc)
    stamp = now_dt.isoformat()
    for r in rows:      # the row left stage 2: its pending order is dropped
        mv = r.get("moved")
        if live and isinstance(mv, dict) and mv.get("applied") is True and str(mv.get("from")) == "2" and str(mv.get("to")) != "2":
            pend.pop(str(r.get("ticket")), None)
    queue = []      # the tickets of this run's new orders, first written to pending
    for r in todo:
        t = str(r.get("ticket"))
        own = claims.get(t)
        if not (isinstance(own, list) and len(own) == 1 and isinstance(own[0], str) and own[0].strip()):
            out("NOT SENT: row %s has no claim owner in the claims map" % t)
            continue
        if leads is None:      # row 2162: no tower registry given = no known name = no order
            out("NOT CHECKED: builder order not sent for row %s (no --builders lead registry given)" % t)
            continue
        owner = own[0]      # row 2162: never trimmed into a send; one name, no whitespace or control character, and one of the registry when it is given
        if not (single_name(owner) and owner in leads):
            out("NOT CHECKED: builder order not sent for row %s (claim owner is not one known lead name)" % t)
            continue
        repo = repos.get(t)      # row 2169: no default repo
        if not isinstance(repo, str) or repo not in ORDER_REPO_NAMES:      # a list or dict value is unhashable: never a TypeError
            out("NOT CHECKED: builder order not sent for row %s (no repo in the repos input)" % t)
            continue
        title = titles.get(t)
        if not (isinstance(title, str) and title.strip()):
            out("NOT CHECKED: builder order not sent for row %s (no title in the inputs)" % t)
            continue
        sha = heads.get(repo) if isinstance(heads.get(repo), str) else head
        msg = order_text(t, owner, title, r.get("branch") or "row-%s" % t, ORDER_REPO_NAMES[repo], (sha or "-")[:8])
        if not live:
            out("WOULD SEND to %s: %s" % (owner, msg))
            continue
        pend[t] = {"owner": owner, "msg": msg, "key": "builder-order:%s:%s" % (t, r.get("branch") or "row-%s" % t), "at": stamp}
        queue.append(t)
    if not live:
        return False
    escalate = []      # (row, owner, key, since) of the orders dropped as too old: ONE message each to ESCALATE_TO, sent once because the entry is gone after this tick
    for t in sorted(pend):      # the age bound: an entry with no readable stamp is stamped now, an entry past the bound is dropped and said
        at = None
        try:
            at = datetime.datetime.fromisoformat(pend[t].get("at", ""))
        except (ValueError, TypeError):
            pass
        if at is None or at.tzinfo is None:
            pend[t]["at"] = stamp
        elif t not in queue and at - now_dt > FUTURE_SKEW:      # a stamp in the future would never age out: dropped, said, not re-sent
            out("NOT CHECKED: pending builder order for row %s to %s dropped unsent, its stamp is in the future (%s)" % (t, pend[t]["owner"], pend[t]["at"]))
            escalate.append((t, pend[t]["owner"], pend[t]["key"], pend[t]["at"]))      # Hawkeye 2165: never dropped silently, ONE message to ESCALATE_TO like an order that is too old
            del pend[t]
            failed = True
        elif t not in queue and now_dt - at > PENDING_MAX_AGE:
            out("NOT CHECKED: pending builder order for row %s to %s dropped unsent, older than %d h (since %s)" % (t, pend[t]["owner"], PENDING_MAX_AGE.total_seconds() // 3600, pend[t]["at"]))
            escalate.append((t, pend[t]["owner"], pend[t]["key"], pend[t]["at"]))
            del pend[t]
            failed = True
    order = queue + [t for t in sorted(pend) if t not in queue]      # this run's orders, then the older pending ones
    first_ok = True
    try:
        if not write_pending(a, pend):
            first_ok = False
            out("NOT CHECKED: pending builder orders not written to %s" % os.path.join(a.state_dir, PENDING))
        for t, o, k, since in escalate:
            try:
                if notify is None:
                    notify = load_sender(a.order_sender or DEFAULT_ORDER_SENDER)
                msg = "Pickup tick: builder order for row %s to %s was never sent and is dropped (pending since %s: older than 24 h, or a stamp in the future). Please look." % (t, o, since)
                if not sent_ok(notify(ESCALATE_TO, msg, "builder-order-dropped:%s:%s" % (t, k))):
                    raise RuntimeError("sender returned a failure")
                out("SENT drop notice for row %s to %s" % (t, ESCALATE_TO))
            except Exception as ex:      # noqa: BLE001  (the entry is already gone: a failed notice is said, it cannot be retried)
                out("NOT CHECKED: drop notice for row %s not sent (%s); the order is dropped and not re-sent" % (t, ex if isinstance(ex, ValueError) else type(ex).__name__))
        for t in order:
            e = pend.get(t)
            if e is None:
                continue
            try:
                o = e["owner"]
                if not (o and o.isprintable() and not any(ch.isspace() for ch in o)):      # the same shape as a new order's owner: no whitespace or control character
                    raise ValueError("owner not valid")
                if notify is None:
                    notify = load_sender(a.order_sender or DEFAULT_ORDER_SENDER)
                if not sent_ok(notify(e["owner"], e["msg"], e["key"])):
                    raise RuntimeError("sender returned a failure")
                out("SENT builder order for row %s to %s" % (t, e["owner"]))
                del pend[t]
            except Exception as ex:      # noqa: BLE001  (a failed send is NOT CHECKED, never silent, never stops the tick; the order stays pending)
                out("NOT CHECKED: builder order not sent for row %s (%s)" % (t, ex if isinstance(ex, ValueError) else type(ex).__name__))
                failed = True
    finally:      # a send removes its order from the file; an interrupt leaves what was not sent pending
        if not write_pending(a, pend):
            out("NOT CHECKED: pending builder orders not written to %s after the sends; a sent order may be sent again at the next tick" % os.path.join(a.state_dir, PENDING))
            if not first_ok and pend:      # neither write worked: the unsent orders are kept nowhere
                out("NOT CHECKED: builder orders LOST (not sent, not saved) for rows: %s" % ", ".join("%s to %s" % (t, pend[t]["owner"]) for t in sorted(pend)))
                failed = True
    return failed


def bad_input(a):
    """row 2201: -> the first given input file (not the queue) that is missing, empty or unreadable as 'NOT CHECKED: input ...', else None."""
    for k in INPUTS:
        v = getattr(a, k)
        if not v or k == "queue":
            continue
        try:
            fd = open_regular(v, os.O_RDONLY)
        except OSError as e:
            return "NOT CHECKED: input %s %s is missing or unreadable (%s)" % (flag(k), v, type(e).__name__)
        try:
            if os.fstat(fd).st_size == 0:
                return "NOT CHECKED: input %s %s is empty" % (flag(k), v)
        finally:
            os.close(fd)
    return None


KNOWN_SKIPS = ("not picked: no free slot", "stopped: ", "claim lead ", "held: ")      # decided for a known reason: no free slot, another lead's claim or stop, a held row


UNREAD_WORDS = re.compile(r"not checked|unreadable|not readable|cannot be read|could not be read", re.I)


def unread_skip(r):
    """row 2201: True when a skipped row was NOT decided: its reason says not checked or unreadable, an empty held reason, a failing check behind it says not checked, a malformed queue_skipped or check, or the reason is not one of the known decided ones. Decided (False): no free slot, another lead's claim, a held row with a named holder, a stage past 1, a failed entry check whose failing gates (unmet depends, a clash that was read) were all read."""
    why = str(r.get("skipped") or "")
    fails = []
    qs, chk = r.get("queue_skipped"), r.get("check")
    if qs is None:
        qs = []
    if not isinstance(qs, list) or not (chk is None or isinstance(chk, dict)):
        return True      # a string, a number or a dict where a list/dict belongs is unreadable, never decided
    for q in qs + [{"failing": (chk or {}).get("failing")}]:
        if isinstance(q, dict):
            f = q.get("failing")
            if f is not None and not isinstance(f, list):
                return True
            fails += [x for x in f or [] if isinstance(x, dict)]
    if UNREAD_WORDS.search(" ".join([why] + [str(f.get("why")) for f in fails])):
        return True
    if why.startswith("held:") and not why[len("held:"):].strip():
        return True      # a held row with no holder named was not read
    if why.startswith(KNOWN_SKIPS) or re.match(r"stage \d+.*, not 1", why):
        return False
    return not (why.startswith("entry check failed") and fails)


def undecided(rc, text, c, tickets=None):
    """row 2201: -> the one NOT CHECKED line when the run could not decide a row (no readable result, fewer rows than the queue, a row with no action or an error, a row skipped because a fact was unread, a blocked queue), else None. Never raises."""
    if rc == 2 and re.search(r"NOT CHECKED|REFUSED", text):
        return None
    if c[0] == "-" and rc == 0:      # an exit 1 with no readable result stays 1 (the main test of row 2164 pins it); an exit 0 with none is never a pass
        return "NOT CHECKED: pickup_path gave no readable result, the queue is not decided"
    try:
        rows, _ = pickup_rows(text)
        bad = []
        for r in rows:
            act = r.get("action")
            act = act.strip().lower() if isinstance(act, str) else None
            if act in ("pick", "resume"):
                continue
            if act != "skip" or unread_skip(r):      # no action, an error or an unknown action is never decided
                bad.append(str(r.get("ticket")))
        if bad:
            return "NOT CHECKED: %d of %d rows not decided (%s), the queue is not fully decided" % (len(bad), len(rows), ", ".join(bad))
        if tickets is not None and len(rows) < len(tickets) and (rc != 1 or rows):
            return "NOT CHECKED: pickup_path decided %d of %d queue tickets, the queue is not fully decided" % (len(rows), len(tickets))
    except Exception as e:      # noqa: BLE001  (a row shape this code cannot read is NOT CHECKED, never a traceback)
        return "NOT CHECKED: pickup_path rows not readable (%s), the queue is not decided" % type(e).__name__
    if rc == 2:
        return "NOT CHECKED: pickup_path exit 2, the queue is blocked"
    return None


def _run(a, run, now, out, hooks=(None, None, None, None)):
    sd = a.state_dir
    ts = now.strftime("%Y-%m-%d %H:%M")
    stop = os.path.join(sd, "pickup-tick.stop")
    if os.path.lexists(stop):      # any kind of entry counts, a link or a FIFO is never opened
        out("pickup-tick-run stopped: %s is present, nothing run" % stop)
        if not log_line(a, {"ts": ts, "mode": "stopped", "rc": 0, "clean": False}):
            out("NOT CHECKED: run log %s not written" % os.path.join(sd, "pickup-tick-runs.jsonl"))
            return 2
        return 0
    if a.apply:
        if not (a.quote or "").strip():
            out("REFUSED: --apply needs --quote")
            return 2
    text, c, nc_input, reason = "", ("-", "-", "-"), None, None
    try:
        tickets = read_queue(a.queue) if a.queue else None
        if tickets is None:
            raise ValueError("no --queue file given")
    except ValueError as e:
        rc, text = 2, "NOT CHECKED: pickup_path did not run (%s)" % e
    else:
        nc_input = bad_input(a)
    if nc_input:
        rc, text = 2, "NOT CHECKED: pickup_path did not run (%s)" % nc_input[len("NOT CHECKED: "):]
    elif not text:
        cmd = [a.python, os.path.join(a.checkout, "tools", "pickup_path.py")] + tickets + ["--kv", "--quote", a.quote or "", "--repo", a.checkout] + input_args(a) + (["--apply"] if a.apply else [])
        try:
            rc, text = run(cmd, TIMEOUT, dict(os.environ))
        except subprocess.TimeoutExpired:
            rc, text = 2, "NOT CHECKED: pickup_path did not run (timeout after %d s)" % TIMEOUT
        except Exception as e:      # noqa: BLE001  (a call that raises is NOT CHECKED, never "no change")
            rc, text = 2, "NOT CHECKED: pickup_path did not run (%s)" % type(e).__name__
        else:
            first = next((x.strip() for x in (text or "").splitlines() if x.strip()), "")[:200]
            if rc not in (0, 1, 2) or (rc == 1 and first and not first.startswith("REFUSED") and no_result(text)):
                # row 2170: only 0, 2 and a 1 with a readable result or REFUSED as the first line are documented; any other exit is a crash
                text, rc, reason = "NOT CHECKED: pickup_path exited %s: %s" % (rc, first or "(no output)"), 2, "pickup_path rc %s" % rc
            elif not (text or "").strip():
                text, rc = "NOT CHECKED: pickup_path did not run (no output)", 2
            else:
                try:
                    c = counts(text)
                except RecursionError:
                    text, rc = text.rstrip("\n") + "\nNOT CHECKED: pickup_path did not run (output nested too deep)", 2
                else:
                    line = undecided(rc, text, c, tickets)      # row 2201: a skipped row, a blocked queue or no readable result is never a pass
                    if line:
                        text, rc = text.rstrip("\n") + "\n" + line, 2
    buf, failed = [], False
    try:
        failed = signal_builders(a, text, buf.append, hooks[3] if len(hooks) > 3 else None, now)
    finally:      # the order lines come after the run line, which must carry the final exit (row 2165: a failed live send is exit 2); an interrupt still logs the run
        if failed:
            rc = 2
        rc = finish(a, now, rc, text, c, out, reason)
        for line in buf:
            out(line)
    send_plan_digest(a, now, out, hooks)
    return rc


if __name__ == "__main__":
    sys.path.insert(0, os.path.join(HERE, "..", "engine"))
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("pickup_tick_run", main, os.environ.get("BIFROST_HEARTBEATS")))
