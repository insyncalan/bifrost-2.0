#!/usr/bin/env python3
"""Fix plan N2 (=C1) slice 1: headless_watch, a READ-ONLY monitor of the run log of the headless jobs: dry-age, silent, exit-2 and stage-age, with a manifest.

    python3 tools/headless_watch.py --log RUNS.jsonl [--manifest FILE] [--report-file PATH]

Log line = the line qa_tick_run.py appends ({ts "YYYY-MM-DD HH:MM" Dubai, job, mode, rc}; mode dry|apply|stopped; "live" is read as "apply") plus two optional keys: waiting (int >= 0, the waiting= count of the tick summary, sweep_tick.py) and stage (str).
Manifest (default tools/headless_watch_manifest.json): {"jobs": {JOB: {expect_mode, dry_max_min, silent_max_min, stage_max_min}}}; every job in it is watched; expect_mode "live" or "dry" (dry-age only applies to a job expected live).
Per job, ONE send at most, naming every reason:
  dry-age   expected live, but the trailing run of dry lines with waiting >= 1 began more than dry_max_min minutes ago;
  silent    no line for the job in the last silent_max_min minutes (or none at all);
  exit 2    the job's last line has rc 2;
  stage-age the trailing run of lines with the same stage and waiting >= 1 began more than stage_max_min minutes ago.
Slice 1: NO sender is wired. A send is only printed ("would send ...") or, in tests, handed to an injected sender; nothing is written except stdout and the optional --report-file.
Exit 0 = nothing to send, 1 = a send was raised, 2 = anything NOT CHECKED (an unreadable log, manifest, line or report file; 2 wins over 1). A bad line makes the run NOT CHECKED but the good lines are still judged. Only the last 4 MiB of the log are read; a line over 64 KiB is bad.
LIMIT: not run against the real ~/wo/state, the live KV or the tower page (NOT CHECKED)."""
import argparse
import datetime
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import exit_tick_run  # noqa: E402  (the one copy of open_regular)

DUBAI = exit_tick_run.DUBAI
DEFAULT_MANIFEST = os.path.join(HERE, "headless_watch_manifest.json")
TAIL = 4 * 1024 * 1024
MAX_LINE = 64 * 1024
MAX_MANIFEST = 1024 * 1024
MODES = ("dry", "apply", "live", "stopped")
KEYS = ("expect_mode", "dry_max_min", "silent_max_min", "stage_max_min")
SKEW_MIN = 5
MAX_MIN = 10 ** 7


def _no_const(c):
    raise ValueError("bad json constant " + c)


def _loads(text):
    try:
        return json.loads(text, parse_constant=_no_const)
    except RecursionError:
        raise ValueError("nested too deep")


def _read(path, limit, tail=False):
    """-> (bytes, None) or (None, reason); regular file only, bounded"""
    fd = exit_tick_run.open_regular(path, os.O_RDONLY)
    if fd is None:
        return None, "not a readable regular file"
    try:
        size = os.fstat(fd).st_size
        start = max(0, size - limit) if tail else 0
        if not tail and size > limit:
            return None, "too big"
        os.lseek(fd, start, os.SEEK_SET)
        chunks, got = [], 0
        while got <= limit:
            b = os.read(fd, min(1 << 20, limit + 1 - got))
            if not b:
                break
            chunks.append(b)
            got += len(b)
        data = b"".join(chunks)
        if not tail and len(data) > limit:
            return None, "too big"
        data = data[-limit:] if tail else data
        if tail and start > 0:
            nl = data.find(b"\n")
            data = b"" if nl < 0 else data[nl + 1:]
        return data, None
    except OSError as e:
        return None, type(e).__name__
    finally:
        os.close(fd)


def _int(v, lo, hi):
    return type(v) is int and lo <= v <= hi


def load_manifest(path):
    """-> ({job: {...}}, None) or (None, reason)"""
    data, err = _read(path, MAX_MANIFEST)
    if err:
        return None, "manifest " + err
    try:
        doc = _loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as e:
        return None, "manifest unreadable (%s)" % type(e).__name__
    jobs = doc.get("jobs") if type(doc) is dict else None
    if type(jobs) is not dict or not jobs:
        return None, "manifest has no jobs"
    for name, j in jobs.items():
        if type(j) is not dict or any(k not in j for k in KEYS):
            return None, "manifest job %s needs %s" % (name[:40], ",".join(KEYS))
        if j["expect_mode"] not in ("live", "dry"):
            return None, "manifest job %s: expect_mode must be live or dry" % name[:40]
        if not all(_int(j[k], 1, MAX_MIN) for k in KEYS[1:]):
            return None, "manifest job %s: max minutes must be ints 1..%d" % (name[:40], MAX_MIN)
    return jobs, None


def parse_ts(s):
    if type(s) is not str or len(s) != 16:
        return None
    try:
        return datetime.datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=DUBAI)
    except ValueError:
        return None


def parse_line(text, now):
    """-> (entry, None) or (None, reason)"""
    if len(text) > MAX_LINE:
        return None, "line too long"
    try:
        d = _loads(text)
    except ValueError:
        return None, "not json"
    if type(d) is not dict:
        return None, "not an object"
    t = parse_ts(d.get("ts"))
    if t is None:
        return None, "bad ts"
    if t > now + datetime.timedelta(minutes=SKEW_MIN):
        return None, "ts in the future"
    if type(d.get("job")) is not str or not d["job"]:
        return None, "bad job"
    if d.get("mode") not in MODES:
        return None, "bad mode"
    if not _int(d.get("rc"), 0, 255):
        return None, "bad rc"
    w = d.get("waiting", 0)
    if not _int(w, 0, 10 ** 9):
        return None, "bad waiting"
    st = d.get("stage")
    if st is not None and (type(st) is not str or not st or len(st) > 100):
        return None, "bad stage"
    mode = "apply" if d["mode"] == "live" else d["mode"]
    return {"t": t, "job": d["job"], "mode": mode, "rc": d["rc"], "waiting": w, "stage": st}, None


def _mins(now, t):
    return int((now - t).total_seconds() // 60)


def _run_start(lines, pred):
    """start time of the trailing run of lines that all satisfy pred (None when the last line does not)"""
    start = None
    for e in reversed(lines):
        if not pred(e):
            break
        start = e["t"]
    return start


def judge(entries, jobs, now):
    """-> [{job, reasons, text}] one per job at most"""
    acts = []
    for job in sorted(jobs):
        m = jobs[job]
        ls = sorted((e for e in entries if e["job"] == job), key=lambda e: e["t"])
        why = []
        if not ls:
            why.append("silent: no line in the log")
        else:
            last = ls[-1]
            if _mins(now, last["t"]) > m["silent_max_min"]:
                why.append("silent: last line %d min ago (limit %d)" % (_mins(now, last["t"]), m["silent_max_min"]))
            if last["rc"] == 2:
                why.append("exit 2 on the last line")
            if m["expect_mode"] == "live":
                s = _run_start(ls, lambda e: e["mode"] == "dry" and e["waiting"] >= 1)
                if s is not None and _mins(now, s) > m["dry_max_min"]:
                    why.append("dry-age: mode dry with rows waiting for %d min (limit %d)" % (_mins(now, s), m["dry_max_min"]))
            if last["stage"] is not None:
                s = _run_start(ls, lambda e: e["stage"] == last["stage"] and e["waiting"] >= 1)
                if s is not None and _mins(now, s) > m["stage_max_min"]:
                    why.append("stage-age: stage %s waiting for %d min (limit %d)" % (last["stage"], _mins(now, s), m["stage_max_min"]))
        if why:
            acts.append({"job": job, "reasons": why, "text": "headless_watch %s: %s" % (job, "; ".join(why))})
    return acts


def read_log(path, now):
    """-> (entries, not_checked reasons)"""
    data, err = _read(path, TAIL, tail=True)
    if err:
        return [], ["log " + err]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return [], ["log is not UTF-8"]
    raw = [x for x in text.split("\n") if x.strip()]
    if not raw:
        return [], ["log has no complete line"]
    entries, bad = [], []
    for i, x in enumerate(raw):
        e, why = parse_line(x, now)
        if e is None:
            bad.append("log line %d of the tail: %s" % (i + 1, why))
        else:
            entries.append(e)
    return entries, bad


def write_report(path, text):
    fd = exit_tick_run.open_regular(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
    if fd is None:
        return False
    try:
        data = text.encode("utf-8")
        while data:
            n = os.write(fd, data)
            if n <= 0:
                return False
            data = data[n:]
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


def main(argv=None, now=None, sender=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--log", required=True)
    ap.add_argument("--manifest", default=DEFAULT_MANIFEST)
    ap.add_argument("--report-file")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    now = now or datetime.datetime.now(DUBAI)
    lines, nc = [], []
    jobs, err = load_manifest(a.manifest)
    if err:
        nc.append(err)
        acts = []
    else:
        entries, bad = read_log(a.log, now)
        nc += bad
        acts = judge(entries, jobs, now) if entries else []
    lines.append("headless_watch %s sends=%d not_checked=%d" % (now.strftime("%Y-%m-%d %H:%M"), len(acts), len(nc)))
    for x in acts:
        if sender is None:
            lines.append("would send: " + x["text"])
        else:
            try:
                sender(x)
                lines.append("sent: " + x["text"])
            except Exception as e:      # noqa: BLE001  (a failed send is NOT CHECKED, never a pass)
                nc.append("send for %s failed (%s)" % (x["job"], type(e).__name__))
    lines += ["NOT CHECKED: " + r for r in nc]
    text = "\n".join(lines)
    print(text)
    if a.report_file and not write_report(a.report_file, text + "\n"):
        print("NOT CHECKED: report file %s not written" % a.report_file)
        return 2
    return 2 if nc else (1 if acts else 0)


if __name__ == "__main__":
    sys.exit(main())
