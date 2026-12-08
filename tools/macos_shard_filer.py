#!/usr/bin/env python3
"""Row 2227: the macOS shard filer. After a cut, each macOS shard (job "macos ... i/N") is read as pass, fail or not run; one Tech Debt DRAFT per failed or not-run shard is written as a file for Dum-E (board Release "Tech Debt - Priority", ledger release none). Alan 23-11 and 26-11: a macOS failure or not-run shard never blocks the cut or the release.

    python3 tools/macos_shard_filer.py --tag vX.Y.Z --run-id DIGITS --out-dir DIR [--log FILE] [--wait 5400] [--poll 60] [--apply]

Dry by default: without --apply the drafts are only printed and nothing is written. The filer makes no gh call, installs no workflow and no cron, and never touches cut_run's gates. A draft is keyed by tag and shard (DIR/keys.json): a second run writes nothing new. Exit 0 when the drafts were filed or already filed (or nothing failed); 2 when the filing itself failed (NOT DONE) or a failed or not-run shard could not be filed because the tag is not vN.N.N (NOT CHECKED); the caller ignores the rc, so the cut is never blocked. No macOS job read, an empty or unreadable or hung read, or an unreadable macOS job name is FILED as not run."""
import argparse
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import threading
import time

BOARD_RELEASE = "Tech Debt - Priority"
LEDGER_RELEASE = "none"
WAIT = 5400                  # the bound of the wait for the macOS jobs (seconds); then still pending = not run
POLL = 60
MAX_LOG = 1 << 20            # bytes of a log read; more is cut off (and said)
MAX_TESTS = 50
MAX_SHARDS = 64
READ_TIMEOUT = 120           # seconds one jobs read may take; longer = unreadable = not run
MAC_RE = re.compile(r"macos", re.I)
JOB_RE = re.compile(r"macos[^\n\r]*?(\d{1,3})\s*/\s*(\d{1,3})", re.I)
TEST_RE = re.compile(r"^(?:FAIL|ERROR): (test\w*) \(([\w.]+)\)\s*$", re.M)
PENDING = "pending"


def _final(job):
    """one job -> pass | fail | not run | pending (anything unknown is never pass)"""
    st, co = job.get("status"), job.get("conclusion")
    if st == "completed":
        if co == "success":
            return "pass"
        if co == "failure":
            return "fail"
        return "not run"                 # cancelled, timed_out, skipped, neutral, anything else or unreadable
    if st in ("queued", "in_progress", "waiting", "pending", "requested"):
        return PENDING
    return "not run"


def shard_of(name):
    """'macos (shard 2/4)' -> (2, 4); a name with a newline, i above N, i below 1 or N above 64: None (not read)"""
    if not isinstance(name, str) or "\n" in name or "\r" in name:
        return None
    m = JOB_RE.search(name)
    if not m:
        return None
    i, n = int(m.group(1)), int(m.group(2))
    return (i, n) if 1 <= i <= n <= MAX_SHARDS else None


def shard_states(jobs):
    """jobs (a list as run.jobs gives it, or None = not read) -> [{i, n, state, name}] sorted by shard; state pass | fail | not run | pending.
    Fail closed: None, [], an unreadable list or no macOS job (no Mac) gives ONE entry i=n=0 state "not run" (filed); a job named macOS whose shard cannot be read gives one i=n=0 "not run"; a shard i/N of a read N that is absent is "not run" (never inferred pass)"""
    out = {}
    bad = False
    for j in jobs if isinstance(jobs, list) else ():
        if not isinstance(j, dict):
            continue
        s = shard_of(j.get("name"))
        if s is None:
            if isinstance(j.get("name"), str) and MAC_RE.search(j["name"]):
                bad = True
            continue
        st = _final(j)
        old = out.get(s)
        if old is None or (old["state"] == "pass" and st != "pass"):   # a duplicate never turns a failure into a pass
            out[s] = {"i": s[0], "n": s[1], "state": st, "name": j["name"]}
    for n in {k[1] for k in out}:
        for i in range(1, n + 1):
            if (i, n) not in out:
                out[(i, n)] = {"i": i, "n": n, "state": "not run", "name": "(missing)", "note": "shard %d/%d absent from the read" % (i, n)}
    res = [out[k] for k in sorted(out)]
    if not out:
        res.append({"i": 0, "n": 0, "state": "not run", "name": "(none)", "note": "no macOS job read: no Mac, an empty or an unreadable read"})
    elif bad:
        res.append({"i": 0, "n": 0, "state": "not run", "name": "(unreadable)", "note": "a macOS job whose shard i/N could not be read"})
    return res


def settle(shards, waited=None):
    """end of the wait: a shard still pending is not run (with the seconds waited when known)"""
    res = []
    for s in shards:
        s = dict(s)
        if s["state"] == PENDING:
            s["state"] = "not run"
            s["note"] = "timeout: still queued or running after %s s" % waited if waited is not None else "still queued or running"
        res.append(s)
    return res


def _bounded(read, timeout):
    """read() with a time bound; a hang or a raise = an exception (the caller turns it into not run)"""
    box = []

    def run():
        try:
            box.append((True, read()))
        except Exception as e:  # noqa: BLE001
            box.append((False, e))
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(timeout)
    if not box:
        raise TimeoutError("jobs read took over %s s" % timeout)
    if not box[0][0]:
        raise box[0][1]
    return box[0][1]


def wait_shards(read, poll=POLL, wait=WAIT, sleep=time.sleep, clock=time.monotonic, read_timeout=READ_TIMEOUT):
    """read() -> jobs list or None; reads until no shard is pending or `wait` seconds are used up (one bound, no retry beyond it) -> (shards, waited seconds). Pending at the end = not run"""
    start = clock()
    while True:
        try:
            shards = shard_states(_bounded(read, read_timeout))
        except Exception:  # noqa: BLE001  (an unreadable or hung read is never a pass: it is filed as not run)
            shards = shard_states(None)
        waited = int(clock() - start)
        if not any(s["state"] == PENDING for s in shards) or waited + poll > wait:
            return settle(shards, waited), waited
        sleep(poll)


def failing_tests(log):
    """test names from a unittest log text; (names, note). None or empty log: ([], 'NOT CHECKED: log not read')"""
    if not isinstance(log, str) or not log:
        return [], "NOT CHECKED: the log was not read"
    note = ""
    if len(log) > MAX_LOG:
        log = log[:MAX_LOG]
        note = "log cut at %d bytes" % MAX_LOG
    names = []
    for m in TEST_RE.finditer(log):
        n = "%s.%s" % (m.group(2), m.group(1))
        if n not in names:
            names.append(n)
        if len(names) >= MAX_TESTS:
            note = (note + "; " if note else "") + "first %d names only" % MAX_TESTS
            break
    return names, note


def build_draft(shard, tag, run_id, log=None):
    """one draft dict for a failed or not-run shard"""
    rid = run_id if isinstance(run_id, str) and re.fullmatch(r"[0-9]{1,20}", run_id) else None
    names, note = failing_tests(log) if shard["state"] == "fail" else ([], "NOT CHECKED: the shard did not run to a result, no log to read")
    nc = []
    if rid is None:
        nc.append("run id")
    if shard["state"] == "fail" and not names:
        nc.append("failing test names")
    nshard = "%d/%d" % (shard["i"], shard["n"]) if shard["n"] else "none"
    title = ("Tech Debt: macOS shard %s failed or not run in cut %s" % (nshard, tag)) if shard["n"] else ("Tech Debt: macOS shards not run (no job read) in cut %s" % tag)
    lines = [title, "", "BOARD: Release = %s; ledger release = %s" % (BOARD_RELEASE, LEDGER_RELEASE), "",
             "Shard %s: %s%s." % (("%d of %d" % (shard["i"], shard["n"])) if shard["n"] else "none read", shard["state"], " (%s)" % shard["note"] if shard.get("note") else ""),
             "Run id: %s" % (rid or "NOT CHECKED"),
             "Failing tests: %s" % (", ".join(names) if names else "NOT CHECKED")]
    if note:
        lines.append("Log: " + note)
    if nc:
        lines.append("NOT CHECKED: " + ", ".join(nc))
    lines += ["", "A macOS failure or not-run shard never blocks the cut or the release (Alan 23-11, 26-11)."]
    ntag = tag[1:] if tag.startswith("v") else tag      # v1.0.0 and 1.0.0 are one key
    return {"key": "%s|%s" % (ntag, nshard if shard["n"] else "none-%s" % ("unreadable" if shard["name"] == "(unreadable)" else "read")), "tag": tag, "shard": nshard,
            "state": shard["state"], "title": title, "run_id": rid, "board_release": BOARD_RELEASE,
            "ledger_release": LEDGER_RELEASE, "body": "\n".join(lines)}


def check_draft(d):
    """True only for a draft whose release values are exactly the two fixed ones"""
    return isinstance(d, dict) and d.get("board_release") == BOARD_RELEASE and d.get("ledger_release") == LEDGER_RELEASE and isinstance(d.get("key"), str)


def tag_ok(tag):
    return isinstance(tag, str) and re.fullmatch(r"v?\d+\.\d+\.\d+[\w.-]*", tag) is not None


def drafts_for(shards, tag, run_id, log=None):
    """one draft per failed or not-run shard; none for a pass"""
    if not tag_ok(tag):
        return []
    return [build_draft(s, tag, run_id, log) for s in shards if s["state"] in ("fail", "not run")]


def _fname(key):
    return "techdebt-macos-" + re.sub(r"[^A-Za-z0-9.]+", "-", key).strip("-") + "-" + hashlib.sha256(key.encode()).hexdigest()[:8] + ".json"


def _stage(obj, out_dir):
    # O_EXCL random name in the out dir: a planted symlink is never followed
    fd, tmp = tempfile.mkstemp(prefix=".stage-", suffix=".tmp", dir=out_dir)
    with os.fdopen(fd, "w") as f:
        json.dump(obj, f, indent=1)
    return tmp


def write_drafts(drafts, out_dir):
    """write the drafts not yet keyed -> list of written keys. All files are staged first and moved in at the end; a failure removes what was staged or moved and leaves the earlier drafts and keys.json as they were (raises)"""
    for d in drafts:
        if not check_draft(d):
            raise ValueError("draft refused: release is not %r / %r" % (BOARD_RELEASE, LEDGER_RELEASE))
    os.makedirs(out_dir, exist_ok=True)
    kp = os.path.join(out_dir, "keys.json")
    try:
        fd = os.open(kp, os.O_RDONLY | os.O_NONBLOCK)     # a FIFO never blocks the open
        with os.fdopen(fd) as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                raise ValueError("keys.json is not a regular file")
            keys = json.load(f)
        if not isinstance(keys, dict):
            raise ValueError("keys.json is not an object")
    except FileNotFoundError:
        keys = {}
    new = [d for d in drafts if d["key"] not in keys]
    staged, moved = [], []
    try:
        for d in new:
            p = os.path.join(out_dir, _fname(d["key"]))
            staged.append((_stage(d, out_dir), p))
        nk = dict(keys, **{d["key"]: _fname(d["key"]) for d in new})
        staged.append((_stage(nk, out_dir), kp))
        for tmp, dst in staged:
            os.replace(tmp, dst)
            moved.append(dst)
    except Exception:
        for tmp, _ in staged:
            if os.path.exists(tmp):
                os.remove(tmp)
        for dst in moved:
            if dst != kp and os.path.exists(dst):
                os.remove(dst)
        raise
    return [d["key"] for d in new]


def _read_log(path):
    if not path:
        return None
    try:
        if not os.path.isfile(path) or os.path.islink(path):
            return None
        with open(path, "r", errors="replace") as f:
            return f.read(MAX_LOG + 1)
    except OSError:
        return None


def main(argv=None, reader=None, out=print, sleep=time.sleep, clock=time.monotonic):
    ap = argparse.ArgumentParser(description="file macOS shard failures as Tech Debt drafts (dry by default)")
    ap.add_argument("--tag", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--log")
    ap.add_argument("--wait", type=int, default=WAIT)
    ap.add_argument("--poll", type=int, default=POLL)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    if reader is None:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import cut_run
        import daily_cut
        reader = daily_cut.DumeReader()

        def read():
            return cut_run.jobs_of(reader, a.run_id)[0]
    else:
        def read():
            return reader.read("run.jobs", str(a.run_id), {}).get("jobs")
    shards, waited = wait_shards(read, max(1, a.poll), max(0, a.wait), sleep, clock)
    drafts = drafts_for(shards, a.tag, a.run_id, _read_log(a.log))
    out("MACOS SHARDS: %s (waited %s s)" % (", ".join("%d/%d %s" % (s["i"], s["n"], s["state"]) for s in shards) or "none", waited))
    if not tag_ok(a.tag) and any(s["state"] in ("fail", "not run") for s in shards):
        out("NOT CHECKED: tag is not vN.N.N: %d failed or not-run shards are NOT filed; give a tag like v1.3.5 (the cut is not blocked)" % sum(s["state"] in ("fail", "not run") for s in shards))
        return 2
    for d in drafts:
        out(d["body"])
    if not a.apply:
        out("DRY: %d drafts, nothing written" % len(drafts))
        return 0
    try:
        keys = write_drafts(drafts, a.out_dir)
    except Exception as e:  # noqa: BLE001
        out("NOT DONE: write failed (%s): earlier drafts kept; the cut is not blocked" % type(e).__name__)
        return 2                 # rc 2 = the filing itself failed (PM ruling); the caller ignores the rc, so the cut is never blocked
    out("FILED: %d new drafts in %s" % (len(keys), a.out_dir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
