#!/usr/bin/env python3
"""Row 2227: the macOS shard filer. After a cut, each macOS shard (job "macos ... i/N") is read as pass, fail or not run; one Tech Debt DRAFT per failed or not-run shard is written as a file for Dum-E (board Release "Tech Debt - Priority", ledger release none). Alan 23-11 and 26-11: a macOS failure or not-run shard never blocks the cut or the release.

    python3 tools/macos_shard_filer.py --tag vX.Y.Z --run-id DIGITS --out-dir DIR [--log FILE] [--wait 5400] [--poll 60] [--apply]

Dry by default: without --apply the drafts are only printed and nothing is written. The filer makes no gh call, installs no workflow and no cron, and never touches cut_run's gates. A draft is keyed by tag and shard (DIR/keys.json): a second run writes nothing new. Exit 0 always for a read that went through (never blocks), 2 for a bad argument or a failed write."""
import argparse
import json
import os
import re
import sys
import time

BOARD_RELEASE = "Tech Debt - Priority"
LEDGER_RELEASE = "none"
WAIT = 5400                  # the bound of the wait for the macOS jobs (seconds); then still pending = not run
POLL = 60
MAX_LOG = 1 << 20            # bytes of a log read; more is cut off (and said)
MAX_TESTS = 50
MAX_SHARDS = 64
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
    if not m or JOB_RE.fullmatch(name) is None and not name.lower().startswith("macos"):
        return None
    i, n = int(m.group(1)), int(m.group(2))
    return (i, n) if 1 <= i <= n <= MAX_SHARDS else None


def shard_states(jobs):
    """jobs (a list as run.jobs gives it, or None = not read) -> [{i, n, state, name}] sorted by shard; state pass | fail | not run | pending. None, [] or no readable macOS job: []"""
    out = {}
    for j in jobs if isinstance(jobs, list) else ():
        if not isinstance(j, dict):
            continue
        s = shard_of(j.get("name"))
        if s is None:
            continue
        st = _final(j)
        old = out.get(s)
        if old is None or (old["state"] == "pass" and st != "pass"):   # a duplicate never turns a failure into a pass
            out[s] = {"i": s[0], "n": s[1], "state": st, "name": j["name"]}
    return [out[k] for k in sorted(out)]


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


def wait_shards(read, poll=POLL, wait=WAIT, sleep=time.sleep, clock=time.monotonic):
    """read() -> jobs list or None; reads until no shard is pending or `wait` seconds are used up (one bound, no retry beyond it) -> (shards, waited seconds). Pending at the end = not run"""
    start = clock()
    while True:
        try:
            shards = shard_states(read())
        except Exception:  # noqa: BLE001  (an unreadable read is never a pass)
            shards = []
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
    rid = run_id if isinstance(run_id, str) and run_id.isdigit() and len(run_id) <= 20 else None
    names, note = failing_tests(log) if shard["state"] == "fail" else ([], "NOT CHECKED: the shard did not run to a result, no log to read")
    nc = []
    if rid is None:
        nc.append("run id")
    if shard["state"] == "fail" and not names:
        nc.append("failing test names")
    title = "Tech Debt: macOS shard %d/%d failed or not run in cut %s" % (shard["i"], shard["n"], tag)
    lines = [title, "", "BOARD: Release = %s; ledger release = %s" % (BOARD_RELEASE, LEDGER_RELEASE), "",
             "Shard %d of %d: %s%s." % (shard["i"], shard["n"], shard["state"], " (%s)" % shard["note"] if shard.get("note") else ""),
             "Run id: %s" % (rid or "NOT CHECKED"),
             "Failing tests: %s" % (", ".join(names) if names else "NOT CHECKED")]
    if note:
        lines.append("Log: " + note)
    if nc:
        lines.append("NOT CHECKED: " + ", ".join(nc))
    lines += ["", "A macOS failure or not-run shard never blocks the cut or the release (Alan 23-11, 26-11)."]
    return {"key": "%s|%d/%d" % (tag, shard["i"], shard["n"]), "tag": tag, "shard": "%d/%d" % (shard["i"], shard["n"]),
            "state": shard["state"], "title": title, "run_id": rid, "board_release": BOARD_RELEASE,
            "ledger_release": LEDGER_RELEASE, "body": "\n".join(lines)}


def check_draft(d):
    """True only for a draft whose release values are exactly the two fixed ones"""
    return isinstance(d, dict) and d.get("board_release") == BOARD_RELEASE and d.get("ledger_release") == LEDGER_RELEASE and isinstance(d.get("key"), str)


def drafts_for(shards, tag, run_id, log=None):
    """one draft per failed or not-run shard; none for a pass"""
    if not isinstance(tag, str) or not re.fullmatch(r"v?\d+\.\d+\.\d+[\w.-]*", tag):
        return []
    return [build_draft(s, tag, run_id, log) for s in shards if s["state"] in ("fail", "not run")]


def _fname(key):
    return "techdebt-macos-" + re.sub(r"[^A-Za-z0-9.]+", "-", key).strip("-") + ".json"


def write_drafts(drafts, out_dir):
    """write the drafts not yet keyed -> list of written keys. All files are staged first and moved in at the end; a failure removes what was staged or moved and leaves the earlier drafts and keys.json as they were (raises)"""
    for d in drafts:
        if not check_draft(d):
            raise ValueError("draft refused: release is not %r / %r" % (BOARD_RELEASE, LEDGER_RELEASE))
    os.makedirs(out_dir, exist_ok=True)
    kp = os.path.join(out_dir, "keys.json")
    try:
        with open(kp) as f:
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
            with open(p + ".tmp", "w") as f:
                json.dump(d, f, indent=1)
            staged.append((p + ".tmp", p))
        nk = dict(keys, **{d["key"]: _fname(d["key"]) for d in new})
        with open(kp + ".tmp", "w") as f:
            json.dump(nk, f, indent=1)
        staged.append((kp + ".tmp", kp))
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
    out("MACOS SHARDS: %s (waited %s s)" % (", ".join("%d/%d %s" % (s["i"], s["n"], s["state"]) for s in shards) or "none read: NOT CHECKED", waited))
    for d in drafts:
        out(d["body"])
    if not a.apply:
        out("DRY: %d drafts, nothing written" % len(drafts))
        return 0
    try:
        keys = write_drafts(drafts, a.out_dir)
    except Exception as e:  # noqa: BLE001
        out("NOT DONE: write failed (%s): earlier drafts kept" % type(e).__name__)
        return 2
    out("FILED: %d new drafts in %s" % (len(keys), a.out_dir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
