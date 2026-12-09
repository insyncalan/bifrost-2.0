#!/usr/bin/env python3
"""Row 2216 (Bifrost 2.0), SLICE 1 ONLY: headless_watch, a READ-ONLY report on the headless jobs.

    python3 tools/headless_watch.py --manifest FILE --logs DIR [--now "YYYY-MM-DD HH:MM"] [--report FILE]

Reads a manifest file and a logs folder, prints one line per job and one summary line, writes one JSON report (only with --report, for the tower page). It calls no sender, writes no KV, edits no cron; the only file it writes is the --report path. --now is the Dubai clock as an argument (default: the real clock).
MANIFEST: {"jobs": [JOB, ...]}; every JOB has exactly: name (letters, digits, _ -), interval (int minutes >= 1), mode ("live"), log (a file name inside the logs folder), predicate ({"name": KEY, "file": a file name inside the logs folder}), switches (list of file names, listed in the report and NOT read or judged: what they must hold is not ruled), dry_hours (int >= 1, the hours of dry-with-work that flag; a manifest field, not a constant). A missing or extra field, a duplicate name, a non-integer interval, a name or file with a path in it = the manifest is NOT CHECKED, rc 2, no report written.
LOG: one file per job, with two kinds of line, no other key is read. (a) the lines tools/qa_tick_run.py appends: {ts "YYYY-MM-DD HH:MM" Dubai, job, mode dry|apply|stopped, rc}; mode apply is "live". (b) the dry line of tools/sweep_tick.py:718 "sweep tick visits=N waiting=N pass=N fail=N not_checked=N would_write=N shadow=True|False": only would_write, shadow and (if present) writes are read; shadow=True with would_write >= 1 and writes absent or 0 is dry, shadow=True with would_write 0 is idle (not dry), shadow=False or writes >= 1 is live. That line has no ts and no rc: a dry run that began on such a line has an unknown age, so that job is NOT CHECKED when work waits (the age is never guessed). A half-written LAST line (no newline) is skipped and counted (half_written=N). Any other line that does not parse (bad json, key, type, job of another name, ts in the future) makes THAT job NOT CHECKED. Only the last 4 MiB are read; a line over 64 KiB is bad.
PREDICATE: the work-waiting count is read from the file the manifest names: a json object {KEY: int >= 0} (the stand-in for the KV read count of the stage; the log has no such key). A file that cannot be read or holds anything else = that job NOT CHECKED, never "no work" (also when the log is missing: no log + unreadable predicate = NOT CHECKED, not silent). Every JSON read (manifest, predicate, log line) refuses a duplicate key (NOT CHECKED, never last wins).
RULES, per job (all reasons are listed on its one line):
  silent         the log file is missing, or its mtime is older than 2 intervals;
  dry-with-work  the last line is mode dry, the trailing run of dry lines began more than dry_hours hours ago, and the predicate count is 1 or more;
  exit 2         the last 3 lines all have rc 2.
REPLAY (AP8): the tests replay SYNTHETIC qa_tick_run fixtures, not the plan-line-287 *.out logs (not read, NOT CHECKED); the plan's 8 jobs need later rows.
NOT IN SLICE 1: stage age and manifest drift (no stage clock is written by any tool, and what a switch file must hold is not ruled), the alerting slice (a later row), the watcher-dead heartbeat.
Exit 0 = all clear, 1 = a rule fired, 2 = anything NOT CHECKED (2 wins over 1). A report that cannot be written (a folder, a symlink, a folder not writable) is NOT CHECKED, rc 2, and the old report is left as it was (written to a temp file next to it, then renamed).
ALERT SLICE (N2, tick 45), all off unless asked: --crontab FILE (the text of `crontab -l`) adds one rule, "silent: no active cron line" (the job name is not a whole token of an uncommented line: a name inside a longer word such as backup-all or a_b does not count; an unreadable file is NOT CHECKED for every job). --send --state FILE --send-cmd JSON sends ONE note per flagged job per Dubai day to jarvis and wanda: --send-cmd is a JSON argv list, never a shell string; it gets one JSON line {key, text, to} on stdin and exit 0 = sent. Without --send the notes are only printed ("would send"). The day's sent keys live in --state (a state file that cannot be read or written is NOT CHECKED, rc 2, nothing sent). A failed send is NOT CHECKED, rc 2, and is not recorded, so the next run tries again. A NOT CHECKED job is never sent as a flag. The only files written are --report and --state.
LIMIT: not run against the real ~/wo/state, the live KV, the crontab or the tower page (NOT CHECKED)."""
import argparse
import datetime
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import exit_tick_run  # noqa: E402  (the one copy of open_regular: regular files only, no symlink, no FIFO)

DUBAI = exit_tick_run.DUBAI
TAIL = 4 * 1024 * 1024
MAX_LINE = 64 * 1024
MAX_SMALL = 1024 * 1024
MODES = ("dry", "apply", "stopped")
FIELDS = ("name", "interval", "mode", "log", "predicate", "switches", "dry_hours")
NAME_OK = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")
FILE_OK = NAME_OK | {"."}
SKEW_MIN = 5
BIG = 10 ** 7


class NotChecked(Exception):
    pass


def _no_const(c):
    raise ValueError("bad json constant " + c)


def _no_dup(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError("duplicate json key " + k)
        d[k] = v
    return d


def _loads(text):
    try:
        return json.loads(text, parse_constant=_no_const, object_pairs_hook=_no_dup)
    except RecursionError:
        raise ValueError("nested too deep")


def _int(v, lo, hi=BIG):
    return type(v) is int and lo <= v <= hi


def _fname(s):
    return type(s) is str and 0 < len(s) <= 128 and set(s) <= FILE_OK and not s.startswith(".")


def _read(path, limit, tail=False):
    """-> (bytes, mtime) or raises NotChecked; a regular file only (no symlink, folder, FIFO), bounded"""
    fd = exit_tick_run.open_regular(path, os.O_RDONLY)
    if fd is None:
        raise NotChecked("not a readable regular file")
    try:
        st = os.fstat(fd)
        start = max(0, st.st_size - limit) if tail else 0
        if not tail and st.st_size > limit:
            raise NotChecked("too big")
        os.lseek(fd, start, os.SEEK_SET)
        chunks, got = [], 0
        while got < limit:
            b = os.read(fd, min(1 << 20, limit - got))
            if not b:
                break
            chunks.append(b)
            got += len(b)
        data = b"".join(chunks)
        if tail and start > 0:                       # the cut may fall inside a line: drop the first partial one
            nl = data.find(b"\n")
            data = b"" if nl < 0 else data[nl + 1:]
        return data, st.st_mtime
    except OSError as e:
        raise NotChecked(type(e).__name__)
    finally:
        os.close(fd)


def load_manifest(path):
    """-> list of job dicts, or raises NotChecked"""
    try:
        data, _ = _read(path, MAX_SMALL)
        doc = _loads(data.decode("utf-8"))
    except NotChecked as e:
        raise NotChecked("manifest " + str(e))
    except (ValueError, UnicodeDecodeError) as e:
        raise NotChecked("manifest unreadable (%s)" % type(e).__name__)
    jobs = doc.get("jobs") if type(doc) is dict else None
    if type(jobs) is not list or not jobs:
        raise NotChecked("manifest needs {\"jobs\": [one or more]}")
    seen = set()
    for i, j in enumerate(jobs):
        if type(j) is not dict or set(j) != set(FIELDS):
            raise NotChecked("manifest job %d needs exactly %s" % (i + 1, ",".join(FIELDS)))
        n = j["name"]
        if type(n) is not str or not 0 < len(n) <= 64 or not set(n) <= NAME_OK:
            raise NotChecked("manifest job %d: name must be 1-64 letters, digits, _ or -" % (i + 1))
        if n in seen:
            raise NotChecked("manifest: duplicate job name %s" % n)
        seen.add(n)
        if not _int(j["interval"], 1):
            raise NotChecked("manifest job %s: interval must be a whole number of minutes" % n)
        if j["mode"] != "live":
            raise NotChecked("manifest job %s: mode must be live" % n)
        if not _fname(j["log"]):
            raise NotChecked("manifest job %s: log must be a file name inside the logs folder" % n)
        p = j["predicate"]
        if type(p) is not dict or set(p) != {"name", "file"} or type(p["name"]) is not str or not p["name"] or len(p["name"]) > 64 \
                or not set(p["name"]) <= NAME_OK or not _fname(p["file"]):
            raise NotChecked("manifest job %s: predicate must be {name, file} with a file name inside the logs folder" % n)
        s = j["switches"]
        if type(s) is not list or not all(_fname(x) for x in s):
            raise NotChecked("manifest job %s: switches must be a list of file names" % n)
        if not _int(j["dry_hours"], 1, 24 * 365):
            raise NotChecked("manifest job %s: dry_hours must be a whole number of hours" % n)
    return jobs


def parse_clock(now, text):
    if now is not None:
        if type(now) is not datetime.datetime or now.tzinfo is None:
            raise NotChecked("clock is not a datetime with a zone")
        return now
    if text is None:
        return datetime.datetime.now(DUBAI)
    try:
        if len(text) != 16:
            raise ValueError
        return datetime.datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=DUBAI)
    except ValueError:
        raise NotChecked("--now must be YYYY-MM-DD HH:MM (Dubai)")


SHADOW_PREFIX = "sweep tick "
PENDING = "work pending: job %s, %d waiting, dry age unknown"
SHADOW_KEYS = ("would_write", "shadow", "writes")


def parse_shadow(text):
    """the dry line tools/sweep_tick.py:718 prints: 'sweep tick visits=N waiting=N pass=N fail=N not_checked=N would_write=N shadow=True|False'. Only would_write, shadow and (when present) writes are read; the line has no ts and no rc.
    -> {"t": None, "mode", "rc": None}: dry = shadow=True with would_write >= 1 and writes absent or 0; idle = shadow=True, would_write 0; apply = shadow=False or writes >= 1."""
    kv = {}
    for tok in text.split()[2:]:
        k, eq, v = tok.partition("=")
        if eq and k in SHADOW_KEYS:
            if k in kv:
                raise ValueError("shadow line repeats " + k)
            kv[k] = v
    if kv.get("shadow") not in ("True", "False") or not kv.get("would_write", "x").isdigit() or not kv.get("writes", "0").isdigit():
        raise ValueError("bad shadow line")
    ww, wr = int(kv["would_write"]), int(kv.get("writes", "0"))
    if kv["shadow"] == "False" or wr > 0:
        mode = "apply"
    else:
        mode = "dry" if ww > 0 else "idle"
    return {"t": None, "mode": mode, "rc": None}


def parse_line(text, name, now):
    if len(text) > MAX_LINE:
        raise ValueError("line too long")
    if text.startswith(SHADOW_PREFIX):
        return parse_shadow(text)
    d = _loads(text)
    if type(d) is not dict:
        raise ValueError("not an object")
    ts = d.get("ts")
    if type(ts) is not str or len(ts) != 16:
        raise ValueError("bad ts")
    t = datetime.datetime.strptime(ts, "%Y-%m-%d %H:%M").replace(tzinfo=DUBAI)
    if t > now + datetime.timedelta(minutes=SKEW_MIN):
        raise ValueError("ts in the future")
    if d.get("job") != name:
        raise ValueError("job is not " + name)
    if d.get("mode") not in MODES:
        raise ValueError("bad mode")
    if not _int(d.get("rc"), 0, 255):
        raise ValueError("bad rc")
    return {"t": t, "mode": d["mode"], "rc": d["rc"]}


def read_log(path, name, now):
    """-> (entries, mtime, half_written) or raises NotChecked"""
    data, mtime = _read(path, TAIL, tail=True)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise NotChecked("log is not UTF-8")
    parts = text.split("\n")
    last = parts.pop()                               # "" after a final newline, else a half-written line
    half = 1 if last.strip() else 0
    entries = []
    for i, x in enumerate(p for p in parts if p.strip()):
        try:
            entries.append(parse_line(x, name, now))
        except ValueError as e:                      # includes json and strptime errors
            raise NotChecked("log line %d of the tail: %s" % (i + 1, e))
    if not entries:
        raise NotChecked("log has no complete line")
    return entries, mtime, half


def read_count(path, key):
    data, _ = _read(path, MAX_SMALL)
    try:
        d = _loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise NotChecked("predicate file is not json")
    if type(d) is not dict or not _int(d.get(key), 0):
        raise NotChecked("predicate file has no whole count under %s" % key)
    return d[key]


def judge(job, logs, now):
    """-> (status flag|clear|not_checked, reasons, half_written)"""
    name, why, half = job["name"], [], 0
    log_p = os.path.join(logs, job["log"])
    if not os.path.lexists(log_p):
        try:                                         # a job whose predicate cannot be read is never judged flagged or clear
            read_count(os.path.join(logs, job["predicate"]["file"]), job["predicate"]["name"])
        except NotChecked as e:
            return "not_checked", ["no log file %s and the predicate is not readable: %s" % (job["log"], e)], 0
        return "flag", ["silent: no log file %s" % job["log"]], 0
    try:
        entries, mtime, half = read_log(log_p, name, now)
        age = (now.timestamp() - mtime) / 60
        if age < -SKEW_MIN:
            raise NotChecked("log mtime is in the future")
        if age > 2 * job["interval"]:
            why.append("silent: log %d min old (limit %d)" % (age, 2 * job["interval"]))
        last_t = entries[-1]["t"]                    # a shadow line has no ts: then only the mtime counts
        if last_t is not None:
            tage = (now - last_t).total_seconds() / 60
            if tage > 2 * job["interval"]:
                why.append("silent: last line ts %d min old (limit %d)" % (tage, 2 * job["interval"]))
        count = read_count(os.path.join(logs, job["predicate"]["file"]), job["predicate"]["name"])
    except NotChecked as e:
        return "not_checked", [str(e)], half
    if len(entries) >= 3 and all(e["rc"] == 2 for e in entries[-3:]):
        why.append("exit 2: the last 3 runs")
    if entries[-1]["mode"] == "dry":
        start = None
        for e in reversed(entries):
            if e["mode"] != "dry":
                break
            start = e["t"]
        if start is None and count >= 1:
            return "not_checked", ["dry run began on a shadow line with no ts: its age is not known", PENDING % (name, count)], half
        mins = int((now - start).total_seconds() // 60) if start else 0
        if count >= 1 and mins > job["dry_hours"] * 60:
            why.append("dry with %d waiting for %d min (limit %d)" % (count, mins, job["dry_hours"] * 60))
    return ("flag" if why else "clear"), why, half


def write_report(path, text):
    """temp file next to the report, then rename: the old report stays whole if anything fails. -> None or a reason"""
    try:
        os.lstat(path)
        exists = True
    except FileNotFoundError:
        exists = False
    except OSError as e:
        return type(e).__name__
    if exists and not os.path.isfile(path) or os.path.islink(path):
        return "the path is not a regular file"
    tmp = "%s.tmp%d" % (path, os.getpid())
    fd = None
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644)
        f = os.fdopen(fd, "wb")
        fd = None                                    # f owns the descriptor now
        with f:
            f.write(text.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        return None
    except OSError as e:
        if fd is not None:
            os.close(fd)
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return type(e).__name__


def _has_token(line, name):
    """the job name as a WHOLE token of the line: the character before and after it is not a name character (letters, digits, _ or -), so 'a' is not found in 'backup-all' or 'a_b'"""
    i = line.find(name)
    while i != -1:
        before = line[i - 1] if i else ""
        after = line[i + len(name):i + len(name) + 1]
        if before not in NAME_OK and after not in NAME_OK:
            return True
        i = line.find(name, i + 1)
    return False


def cron_missing(text, name):
    return not any(_has_token(ln, name) for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#"))


def load_sent(path, day):
    """-> the keys already sent today, or raises NotChecked"""
    if not os.path.lexists(path):
        return {}
    data, _ = _read(path, MAX_SMALL)
    try:
        d = _loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise NotChecked("state file is not json")
    if type(d) is not dict or type(d.get("sent")) is not dict:
        raise NotChecked("state file needs {\"sent\": {...}}")
    return {k: v for k, v in d["sent"].items() if type(k) is str and k.endswith(":" + day)}


def cmd_sender(argv):
    def send(to, text, key):
        try:
            r = subprocess.run(argv, input=json.dumps({"key": key, "text": text, "to": to}) + "\n", text=True, capture_output=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            return False
        return r.returncode == 0
    return send


def alert(rows, now, state_path, sender, out):
    """one note per flagged job per Dubai day. -> (sent, not_checked lines)"""
    day = now.strftime("%Y-%m-%d")
    sent_keys, bad, sent = {}, [], 0
    if state_path:
        try:
            sent_keys = load_sent(state_path, day)
        except NotChecked as e:
            return 0, ["NOT CHECKED: %s, nothing sent" % e]
    for r in rows:
        if r["status"] != "flag":
            continue
        key = "headless_watch:%s:%s" % (r["name"], day)
        text = "headless_watch: job %s: %s" % (r["name"], "; ".join(r["reasons"]))
        if key in sent_keys:
            continue
        if sender is None:
            out.append("would send to jarvis,wanda: %s" % text)
        elif sender("jarvis,wanda", text, key):
            sent_keys[key] = now.timestamp()
            sent += 1
        else:
            bad.append("NOT CHECKED: the note for job %s was not sent" % r["name"])
    if sender is not None and sent:
        tmp = "%s.tmp%d" % (state_path, os.getpid())
        try:
            with open(tmp, "w") as f:
                json.dump({"sent": sent_keys}, f, sort_keys=True)
            os.replace(tmp, state_path)
        except OSError:
            bad.append("NOT CHECKED: the state file cannot be written, the notes sent today may repeat")
    return sent, bad


def main(argv=None, now=None, sender=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--logs", required=True)
    ap.add_argument("--now")
    ap.add_argument("--report")
    ap.add_argument("--crontab")
    ap.add_argument("--state")
    ap.add_argument("--send", action="store_true")
    ap.add_argument("--send-cmd")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    try:
        now = parse_clock(now, a.now)
        if not os.path.isdir(a.logs):
            raise NotChecked("--logs is not a folder")
        jobs = load_manifest(a.manifest)
        if a.send and sender is None:
            try:
                cmd = _loads(a.send_cmd or "")
            except ValueError:
                cmd = None
            if not a.state or type(cmd) is not list or not cmd or not all(type(c) is str for c in cmd):
                raise NotChecked("REFUSED: --send needs --state and --send-cmd as a JSON list of strings")
            sender = cmd_sender(cmd)
        if not a.send:
            sender = None
        cron = None
        if a.crontab:
            try:
                cron = _read(a.crontab, MAX_SMALL)[0].decode("utf-8")
            except (NotChecked, UnicodeDecodeError):
                raise NotChecked("the crontab text cannot be read")
    except NotChecked as e:
        print("NOT CHECKED: %s" % e)
        return 2
    logs = os.path.abspath(a.logs)
    rows, half_total = [], 0
    for j in jobs:
        status, reasons, half = judge(j, logs, now)
        half_total += half
        if cron is not None and status != "not_checked" and cron_missing(cron, j["name"]):
            status, reasons = "flag", reasons + ["silent: no active cron line"]
        rows.append({"name": j["name"], "status": "flag" if status == "flag" else status, "reasons": reasons, "switches": j["switches"]})
    word = {"flag": "FLAG", "clear": "clear", "not_checked": "NOT CHECKED"}
    out = []
    for r in rows:
        shown = [x for x in r["reasons"] if not x.startswith("work pending: ")]
        out.append("job %s %s%s" % (r["name"], word[r["status"]], ": " + "; ".join(shown) if shown else ""))
        out.extend(x for x in r["reasons"] if x.startswith("work pending: "))
    cnt = {s: sum(1 for r in rows if r["status"] == s) for s in word}
    summary = {"jobs": len(rows), "flagged": cnt["flag"], "not_checked": cnt["not_checked"], "clear": cnt["clear"]}
    out.append("headless_watch %s jobs=%d flagged=%d not_checked=%d clear=%d half_written=%d" % (
        now.strftime("%Y-%m-%d %H:%M"), summary["jobs"], summary["flagged"], summary["not_checked"], summary["clear"], half_total))
    sent, bad = alert(rows, now, a.state, sender, out)
    out.extend(bad)
    rc = 2 if summary["not_checked"] or bad else (1 if summary["flagged"] else 0)
    if a.report:
        doc = {"now": now.strftime("%Y-%m-%d %H:%M"), "summary": summary, "half_written": half_total, "jobs": rows}
        err = write_report(a.report, json.dumps(doc, indent=1) + "\n")
        if err:
            out.append("NOT CHECKED: report %s not written (%s)" % (a.report, err))
            rc = 2
    if sent:
        out.append("sent=%d" % sent)
    print("\n".join(out))
    return rc


if __name__ == "__main__":
    sys.exit(main())
