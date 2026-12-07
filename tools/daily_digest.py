#!/usr/bin/env python3
"""Row 2228 (plan row N10): the daily escalation and stuck-row digest FILE. READ ONLY: it writes the one day file and nothing else (no ledger, no KV write, no send, no network, no GitHub, no retro, no cron line).

    python3 tools/daily_digest.py --out DIR --outbox OUTBOX.db [--sweep sweep.json] [--day YYYY-MM-DD]

--out is a directory that must exist (a symlink, a file or a missing folder is REFUSED, rc 2, nothing written). The one file is DIR/retro-feed/<YYYY-MM-DD>.md (the retro-feed folder is made when absent; it must not be a symlink).
The day is the Dubai day (UTC+4). Without --day it is the Dubai day of (now minus 4 hours): a run before 04:00 Dubai gives the day that just ended, a later run the current day.
Written atomically: a temp file in the same folder, fsync, os.replace; a failed write keeps the old file byte for byte, leaves no temp file, prints the path and exits 2. A second run over the same data rewrites the same file with the same bytes.
Sources (each unreadable one is a NOT CHECKED line in the file and rc 2, never an empty list that looks clean; the file is still written with what was read):
  outbox: --outbox, the notifier outbox file opened read only (sqlite mode=ro). One line per row of the Dubai day (created_ts) whose kind is NOTIFY_ESCALATION or NOTIFY_NOLEAD, or whose send failed (status 'failed', or 'pending' with attempts above 0: the notifier leaves a failed send pending, notifier._send). A row counts once. The line shows ticket, kind and the reason of its payload; a payload that is not a JSON object with a text reason is a NOT CHECKED line.
  KV: kv_ledger.cli_open('daily-digest') -> rows() (read only; the object is asked for rows(), failed_lines(), close() only). The stage-entry time is the row field `entered` (row 2207); ts is not used.
  sweep.json: --sweep, default engine/rules/sweep.json. The rung hour of a stage is the LAST whole-number rung hour of that stage in the file; a row is stuck when its time in the stage is over it (more than, exactly the hour is not). A stage with no whole-number rung hour (0, 1) or a terminal stage (5 Merged, 6 Released, even though sweep.json has a rung at hour 0 for 5) or a limit of 0 has no limit: its rows are counted in one info line, never guessed. A row with no whole-number `entered` (or one before MIN_ENTERED_EPOCH, 2020-01-01 UTC, or more than ENTERED_FUTURE_SLACK seconds in the future) is NOT CHECKED with the reason. A KV whose rows() is empty is NOT CHECKED ("KV has no rows: not a clean read"): an empty or wiped KV is not a clean one. A row with closed_by_hand set is on the sweep skip list and is left out.
Hostile text (a newline, a heading, a control character, 100000 characters) is escaped to one printable line and cut at 200 characters; every listed line starts with '- ', so no hostile text starts a line as its own heading.
Exit 0 = every source read and the file written; 2 = anything NOT CHECKED, a failed write, a refused --out or a usage error. Never a traceback.
NOT CHECKED: the live KV, the tower python and the real outbox (tests use stubs and temp folders). No cron line: Wanda installs it."""
import argparse
import datetime
import json
import os
import re
import sqlite3
import stat
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from bifrost import kv_ledger  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
DEFAULT_SWEEP = os.path.join(HERE, "..", "engine", "rules", "sweep.json")
HOUR = 3600
MIN_ENTERED_EPOCH = 1577836800      # 2020-01-01 00:00 UTC: an `entered` below it (0, 1, a counter) is not a real stage-entry time
ENTERED_FUTURE_SLACK = 300         # seconds a stage-entry time may lie ahead of the clock (clock skew); beyond it is NOT CHECKED
MAX_FILE = 8 * 1024 * 1024
MAX_ITEMS = 5000
CUT = 200
KV_BY = "daily-digest"
TERMINAL_STAGES = frozenset(k for k, v in kv_ledger.STAGE_NAMES_KV.items() if v in ("Merged", "Released"))      # a Merged or Released row is done: never stuck
ESC_KINDS = ("NOTIFY_ESCALATION", "NOTIFY_NOLEAD")
DAY_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
_CTRL = re.compile("[\x00-\x1f\x7f-\x9f  ]")


def esc(x, n=CUT):
    """One printable line: control characters (also unicode line breaks) are escaped, a lone surrogate never raises, the text is cut at n characters."""
    try:
        t = str(x)
    except Exception:
        t = "<unprintable %s>" % type(x).__name__
    t = t[:n + 1].encode("utf-8", "backslashreplace").decode("utf-8")
    t = _CTRL.sub(lambda m: "\\x%02x" % ord(m.group()) if ord(m.group()) < 256 else "\\u%04x" % ord(m.group()), t)
    return t[:n] + ("...[cut]" if len(t) > n else "")


def dubai_day_of(ts):
    return datetime.datetime.fromtimestamp(ts, DUBAI).strftime("%Y-%m-%d")


def day_window(day):
    start = int(datetime.datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=DUBAI).timestamp())
    return start, start + 86400


def default_day(now):
    return dubai_day_of(now - 4 * HOUR)


def _int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def read_regular(path, limit=MAX_FILE):
    """bytes of a regular file (no symlink, no folder, no FIFO), at most limit. Raises OSError/ValueError."""
    if not stat.S_ISREG(os.lstat(path).st_mode):
        raise OSError("not a regular file")
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("not a regular file")
        data = os.read(fd, limit + 1)
    finally:
        os.close(fd)
    if len(data) > limit:
        raise ValueError("file is over %d bytes" % limit)
    return data


# ---- sources: each returns (items, not_checked lines); an item list is None when the source could not be read at all

def read_escalations(outbox, day):
    """-> (lines or None, [NOT CHECKED])."""
    if not outbox:
        return None, ["NOT CHECKED: outbox: no --outbox given"]
    try:
        if not stat.S_ISREG(os.lstat(outbox).st_mode):
            return None, ["NOT CHECKED: outbox: %s is not a regular file" % esc(outbox)]
        con = sqlite3.connect("file:%s?mode=ro" % outbox.replace("%", "%25").replace("?", "%3f").replace("#", "%23"), uri=True)
    except (OSError, sqlite3.Error, ValueError) as e:
        return None, ["NOT CHECKED: outbox: cannot open (%s)" % type(e).__name__]
    try:
        rows = con.execute("SELECT id, ticket, kind, status, attempts, payload, created_ts FROM outbox ORDER BY created_ts, id").fetchall()
    except (sqlite3.Error, ValueError) as e:
        return None, ["NOT CHECKED: outbox: cannot read the outbox table (%s)" % type(e).__name__]
    finally:
        con.close()
    start, end = day_window(day)
    lines, bad = [], []
    for rid, ticket, kind, status, attempts, payload, created in rows:
        if not _int(created):
            bad.append("NOT CHECKED: outbox row %s: created_ts is not a whole number" % esc(rid, 40))
            continue
        if not start <= created < end:
            continue
        failed = status == "failed" or (status == "pending" and _int(attempts) and attempts > 0)
        if kind not in ESC_KINDS and not failed:
            continue
        try:
            p = json.loads(payload)
        except (TypeError, ValueError, RecursionError):
            p = None
        reason = p.get("reason") if isinstance(p, dict) else None
        if not isinstance(reason, str) or not reason.strip():
            bad.append("NOT CHECKED: outbox row %s (ticket %s): payload is not a JSON object with a text reason" % (esc(rid, 40), esc(ticket, 60)))
            continue
        lines.append("ticket %s | %s%s | %s" % (esc(ticket, 60), esc(kind, 60), " (failed send)" if failed else "", esc(reason)))
    if len(lines) > MAX_ITEMS:
        bad.append("NOT CHECKED: outbox: %d lines over the limit of %d, the rest are not listed" % (len(lines), MAX_ITEMS))
        lines = lines[:MAX_ITEMS]
    return lines, bad


def load_rung_hours(path):
    """-> ({stage text: last whole-number rung hour}, [NOT CHECKED])."""
    try:
        sweep = json.loads(read_regular(path).decode("utf-8"))
        rungs = sweep["rungs"]
        if not isinstance(rungs, list):
            raise ValueError("rungs is not a list")
        hours = {}
        for r in rungs:
            if not isinstance(r, dict) or "stage" not in r:
                raise ValueError("a rung is not an object with a stage")
            h = r.get("hour")
            if _int(h) and h >= 0:
                k = str(r["stage"])
                hours[k] = max(hours.get(k, h), h)
        return hours, []
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as e:
        return None, ["NOT CHECKED: sweep.json: cannot be read (%s)" % type(e).__name__]


def stuck_rows(rows, hours, now):
    """PURE. -> (lines, unrated count, [NOT CHECKED])."""
    lines, bad, unrated = [], [], 0
    for t in sorted(rows, key=lambda x: (len(str(x)), str(x))):
        r = rows[t]
        if not isinstance(r, dict):
            bad.append("NOT CHECKED: ticket %s: the KV row is not an object" % esc(t, 60))
            continue
        try:
            st = kv_ledger.row_engine_stage(r, t)[0]
        except (kv_ledger.NotChecked, ValueError, OverflowError) as e:
            bad.append("NOT CHECKED: %s" % esc(e if isinstance(e, kv_ledger.NotChecked) else "ticket %s: stage cannot be read (%s)" % (t, type(e).__name__)))
            continue
        if r.get("sub_state") == "rework":
            st = "4R"
        if r.get("closed_by_hand"):
            continue
        lim = hours.get(str(st))
        if lim is None or st in TERMINAL_STAGES or lim <= 0:      # sweep.json gives Merged one rung at hour 0 (a check, not a limit)
            unrated += 1
            continue
        ent = r.get("entered")
        if not _int(ent):
            bad.append("NOT CHECKED: ticket %s: stage %s has no whole-number stage-entry time (entered), the hours are not guessed" % (esc(t, 60), st))
            continue
        if ent < MIN_ENTERED_EPOCH:
            bad.append("NOT CHECKED: ticket %s: the stage-entry time (entered %s) is before %d (2020-01-01 UTC), not a real time" % (esc(t, 60), esc(ent, 40), MIN_ENTERED_EPOCH))
            continue
        if ent > now + ENTERED_FUTURE_SLACK:
            bad.append("NOT CHECKED: ticket %s: the stage-entry time (entered %s) is in the future (more than %d s ahead)" % (esc(t, 60), esc(ent, 40), ENTERED_FUTURE_SLACK))
            continue
        if now - ent > lim * HOUR:
            lines.append("ticket %s | stage %s | %d h in stage (rung hour %d)" % (esc(t, 60), st, (now - ent) // HOUR, lim))
    if len(lines) > MAX_ITEMS:
        bad.append("NOT CHECKED: stuck rows: %d over the limit of %d, the rest are not listed" % (len(lines), MAX_ITEMS))
        lines = lines[:MAX_ITEMS]
    return lines, unrated, bad


def read_stuck(kv_open, hours, now):
    """-> (lines or None, unrated, [NOT CHECKED]). The KV is only asked for rows(), failed_lines(), close()."""
    try:
        kvl = kv_open()
    except Exception as e:
        return None, 0, ["NOT CHECKED: KV: cannot be opened (%s)" % type(e).__name__]
    if kvl is None:
        return None, 0, ["NOT CHECKED: KV: not opened"]
    try:
        rows = kvl.rows()
        failed = [esc(x) for x in (kvl.failed_lines() or [])]
    except Exception as e:
        return None, 0, ["NOT CHECKED: KV: cannot be read (%s)" % type(e).__name__]
    finally:
        try:
            kvl.close()
        except Exception:
            pass
    if not isinstance(rows, dict):
        return None, 0, ["NOT CHECKED: KV: rows are not an object"]
    if not rows:
        return None, 0, failed + ["NOT CHECKED: KV has no rows: not a clean read (an empty or wiped KV is not a KV with no stuck rows)"]
    if hours is None:
        return None, 0, failed + ["NOT CHECKED: stuck rows: no rung hours (sweep.json not read)"]
    lines, unrated, bad = stuck_rows(rows, hours, now)
    return lines, unrated, failed + bad


def render(day, esc_lines, stuck_lines, unrated, not_checked):
    out = ["# Daily digest %s (Dubai)" % day, "", "## Escalations of the day"]
    out += ["- " + x for x in esc_lines] if esc_lines else (["- none (outbox checked)"] if esc_lines is not None else ["- not checked (see NOT CHECKED)"])
    out += ["", "## Stuck rows"]
    out += ["- " + x for x in stuck_lines] if stuck_lines else (["- none (KV and sweep.json checked)"] if stuck_lines is not None else ["- not checked (see NOT CHECKED)"])
    if unrated:
        out.append("- info: %d rows at a stage with no rung hour, not rated" % unrated)
    out += ["", "## Count", "count: escalations=%d stuck=%d not_checked=%d" % (len(esc_lines or ()), len(stuck_lines or ()), len(not_checked)), "", "## NOT CHECKED"]
    out += ["- " + x for x in not_checked] if not_checked else ["- none"]
    return "\n".join(out) + "\n"


def write_day_file(out_dir, day, text):
    """Atomic write of OUT/retro-feed/<day>.md. -> (path, None) or (path, why). Nothing is followed through a symlink."""
    try:
        if not stat.S_ISDIR(os.lstat(out_dir).st_mode):
            return out_dir, "--out is not a folder (a symlink or a file is refused)"
    except OSError as e:
        return out_dir, "--out cannot be used (%s)" % type(e).__name__
    folder = os.path.join(out_dir, "retro-feed")
    path = os.path.join(folder, day + ".md")
    tmp = None
    try:
        try:
            os.mkdir(folder)
        except FileExistsError:
            pass
        if not stat.S_ISDIR(os.lstat(folder).st_mode):
            return path, "retro-feed is not a real folder (a symlink or a file is refused)"
        try:
            if not stat.S_ISREG(os.lstat(path).st_mode):
                return path, "the day file is not a regular file"
        except FileNotFoundError:
            pass
        fd, tmp = tempfile.mkstemp(prefix=".%s." % day, suffix=".tmp", dir=folder)
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode("utf-8", "replace"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        tmp = None
        return path, None
    except OSError as e:
        return path, "write failed (%s)" % type(e).__name__
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def main(argv=None, clock=None, kv_open=None):
    ap = argparse.ArgumentParser(description="Row 2228: the daily escalation and stuck-row digest file (read only)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--outbox")
    ap.add_argument("--sweep", default=DEFAULT_SWEEP)
    ap.add_argument("--day")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    now = int(clock()) if clock else int(datetime.datetime.now(DUBAI).timestamp())
    day = a.day or default_day(now)
    if not DAY_RE.match(day):
        print("daily_digest: NOT CHECKED: --day %s is not YYYY-MM-DD" % esc(day, 40))
        return 2
    try:
        day_window(day)
    except ValueError:
        print("daily_digest: NOT CHECKED: --day %s is not a date" % esc(day, 40))
        return 2
    esc_lines, bad1 = read_escalations(a.outbox, day)
    hours, bad2 = load_rung_hours(a.sweep)
    stuck, unrated, bad3 = read_stuck(kv_open or (lambda: kv_ledger.cli_open(KV_BY)), hours, now)
    not_checked = bad1 + bad2 + bad3
    path, why = write_day_file(a.out, day, render(day, esc_lines, stuck, unrated, not_checked))
    if why:
        print("daily_digest: NOT CHECKED: %s: %s" % (esc(path, 300), why))
        return 2
    print("daily_digest %s escalations=%d stuck=%d not_checked=%d file=%s" % (day, len(esc_lines or ()), len(stuck or ()), len(not_checked), esc(path, 300)))
    return 2 if not_checked else 0


if __name__ == "__main__":
    sys.exit(main())
