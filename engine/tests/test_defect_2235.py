"""Defect 2235 (Bifrost 2.0 headless pipeline): the scheduled producer of the per-PR gh facts and the age rule of its readers.
tools/gh_facts_collect.py (lock, timeout, heartbeat, one log line per run, all-or-nothing write, pre-CI authors file), tools/read_tick.py and tools/byeye_tick.py (a facts file older than gh_facts_collect.FACTS_MAX_AGE_HOURS is NOT CHECKED).
Stubs and temp dirs only: the dume client is a stub, the KV is a fake bucket, no GitHub, no ~/wo, no cron. NEW file: no existing test line is touched."""
import contextlib
import copy
import datetime
import fcntl
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, HERE)
import byeye_tick as bt  # noqa: E402
import gh_facts_collect as c  # noqa: E402
import read_tick as rt  # noqa: E402
import kvfake_merge  # noqa: E402
import test_g11_v1_byeye_run as bye  # noqa: E402
from test_gh_facts import PR, CHECKS, COMMENTS  # noqa: E402

BIFROST = "insyncalan/bifrost-2.0"
LOCK, BEAT, LOG = "gh-facts-collect.lock", "gh-facts-collect.heartbeat.json", "gh-facts-collect.log"
WHEN = datetime.datetime(2026, 12, 7, 10, 0, tzinfo=datetime.timezone.utc)
LOGIN = "writer-login"      # a stand-in login for the stub only


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def ago(seconds):
    return iso(datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=seconds))


@contextlib.contextmanager
def deadline(seconds=8):
    """a blocked read (a FIFO opened for reading) fails the test instead of hanging it"""
    def boom(*_):
        raise AssertionError("blocked for %s s (a FIFO was opened for reading?)" % seconds)
    old = signal.signal(signal.SIGALRM, boom)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)


def head_of(n):
    return "abcdef"[n % 6] * 40


def pr_res(n, ticket, **kw):
    r = copy.deepcopy(PR)
    p = r["detail"]["pr"]
    p.update(number=n, title="Row %s: x" % ticket, state="open", merged=False, merged_at=None, merge_commit_sha=None, head_sha=head_of(n))
    p["base"]["repo"]["full_name"] = BIFROST
    p.update(kw)
    return r


def checks_res(sha, runs=None):
    r = copy.deepcopy(CHECKS)
    r["detail"]["sha"] = sha
    if runs is not None:
        r["detail"]["check_runs"] = runs
    return r


def comments_res(n, items=None):
    r = copy.deepcopy(COMMENTS)
    r["detail"].update(issue=n)
    if items is not None:
        r["detail"].update(count=len(items), last=items)
    return r


class Multi:
    """a stub of the dume client: PRs = {n: ticket}; every call is recorded"""
    def __init__(self, prs, sleep=0, checks=None, comments=None, pr=None, listing=None):
        self.prs, self.calls, self.sleep, self.checks_f, self.comments_f, self.pr_f, self.listing = prs, [], sleep, checks, comments, pr, listing
        self.store_get = None

    def open_prs(self):
        self.calls.append(("open",))
        return self.listing if self.listing is not None else {"status": "done", "detail": [{"number": n} for n in self.prs]}

    def pr(self, n):
        self.calls.append(("pr", n))
        if self.sleep:
            time.sleep(self.sleep)
        return self.pr_f(n) if self.pr_f else pr_res(n, self.prs[n])

    def checks(self, sha):
        self.calls.append(("checks", sha))
        return self.checks_f(sha) if self.checks_f else checks_res(sha)

    def comments(self, n):
        self.calls.append(("comments", n))
        return self.comments_f(n) if self.comments_f else comments_res(n)


def rows_of(prs, stage=3):
    return {t: {"stage": stage, "stage_numbering": 2, "pr": n} for n, t in prs.items()}


def collect(argv, client, rows, replace=os.replace):
    """-> (rc, lines, stderr text); SystemExit of argparse is its code"""
    lines, err = [], io.StringIO()
    with contextlib.redirect_stderr(err):
        try:
            rc = c.main(argv, client=client, now=lambda: WHEN, out=lines.append, rows=(lambda: rows) if not callable(rows) else rows, replace=replace)
        except SystemExit as e:
            rc = e.code
    return rc, lines, err.getvalue()


def snapshot(d):
    return {n: open(os.path.join(d, n), "rb").read() for n in sorted(os.listdir(d)) if os.path.isfile(os.path.join(d, n))}


class Scratch(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix="t2235_")
        self.addCleanup(t.cleanup)
        self.tmp = t.name
        self.out = os.path.join(self.tmp, "gh-facts")
        self.state = os.path.join(self.tmp, "state")
        os.mkdir(self.out)
        os.mkdir(self.state)

    def args(self, *more, state=True):
        return ["--open", "--write", "--repo", BIFROST, "--out-dir", self.out] + (["--state-dir", self.state] if state else []) + list(more)


class Producer(Scratch):
    def test_the_collect_takes_a_lock_and_writes_a_heartbeat(self):      # AP1
        prs = {7: "1881"}
        rc, lines, err = collect(self.args(), Multi(prs), rows_of(prs))
        self.assertEqual(rc, 0, (lines, err))
        self.assertEqual(sorted(os.listdir(self.out)), ["1881-%s.json" % head_of(7)[:8]])
        beat = json.load(open(os.path.join(self.state, BEAT)))
        self.assertEqual(beat["rc"], 0)
        self.assertRegex(beat["run_at"], r"^2026-12-07T10:00:00Z$")      # the run time (the injected clock)
        log = open(os.path.join(self.state, LOG)).read().splitlines()
        self.assertEqual(len(log), 1)      # one line per run
        self.assertIn("rc=0", log[0])
        self.assertFalse([n for n in os.listdir(self.state) if n.startswith(".tmp-")])      # the heartbeat is written atomically
        # a second run while the lock is held: nothing is done, nothing is written, one NOT CHECKED line
        fd = os.open(os.path.join(self.state, LOCK), os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        before = (snapshot(self.out), snapshot(self.state))
        second = Multi(prs)
        rc2, lines2, err2 = collect(self.args(), second, rows_of(prs))
        self.assertNotEqual(rc2, 0)
        self.assertEqual(second.calls, [])
        self.assertEqual(sum("NOT CHECKED: another run holds the lock" in x for x in lines2 + err2.splitlines()), 1, (lines2, err2))
        self.assertEqual((snapshot(self.out), snapshot(self.state)), before)      # 0 writes: no file, no heartbeat, no log line
        fcntl.flock(fd, fcntl.LOCK_UN)
        # a run that takes longer than --timeout is NOT CHECKED, writes nothing new, and still leaves its heartbeat (rc not 0)
        slow = Multi(prs, sleep=4)
        for n in os.listdir(self.out):
            os.unlink(os.path.join(self.out, n))
        t0 = time.monotonic()
        rc3, lines3, err3 = collect(self.args("--timeout", "0.5"), slow, rows_of(prs))
        self.assertLess(time.monotonic() - t0, 3)
        self.assertNotEqual(rc3, 0)
        self.assertIn("NOT CHECKED", " ".join(lines3) + err3)
        self.assertEqual(os.listdir(self.out), [])
        self.assertNotEqual(json.load(open(os.path.join(self.state, BEAT)))["rc"], 0)
        self.assertEqual(len(open(os.path.join(self.state, LOG)).read().splitlines()), 2)

    def test_a_failed_or_partial_collect_keeps_the_old_files(self):      # AP2
        prs = {7: "1881", 8: "1882"}
        old = {"1881-%s.json" % head_of(7)[:8]: b'{"old": 1}\n', "1882-%s.json" % head_of(8)[:8]: b'{"old": 2}\n', "1900-aaaaaaaa.json": b'{"old": 3}\n'}
        for n, b in old.items():
            open(os.path.join(self.out, n), "wb").write(b)
        calls = {"n": 0}

        def replace_fails_second(a, b):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("disk full")
            os.replace(a, b)

        def kv_down():
            raise OSError("kv down")
        cases = {"the PR list is unreadable": (Multi(prs, listing={"status": "queued", "detail": {"error": "rate limit"}}), rows_of(prs), os.replace),
                 "the KV is unreadable": (Multi(prs), kv_down, os.replace),
                 "a write fails half way": (Multi(prs), rows_of(prs), replace_fails_second)}
        for state in (False, True):
            for name, (client, rows, rep) in cases.items():
                calls["n"] = 0
                rc, lines, err = collect(self.args(state=state), client, rows, replace=rep)
                self.assertNotEqual(rc, 0, (name, state))
                self.assertIn("NOT CHECKED", " ".join(lines) + err, (name, state))
                self.assertEqual(snapshot(self.out), old, (name, state))      # every old file as it was, no new, no empty, no partial
                self.assertEqual([n for n in os.listdir(self.out) if n.startswith(".tmp-")], [], (name, state))
                if state:
                    self.assertEqual(json.load(open(os.path.join(self.state, BEAT)))["rc"], rc, name)

    def test_only_open_prs_with_a_kv_row_are_written(self):      # AP3
        prs = {1: "101", 2: "102", 3: "103", 4: "104"}
        rows = {"101": {"stage": 3, "stage_numbering": 2, "pr": 1},
                "102": {"stage": 5, "stage_numbering": 2, "pr": 2},      # merged: not open any more
                "104": {"stage": 3, "stage_numbering": 2, "pr": 4}, "105": {"stage": 3, "stage_numbering": 2, "pr": 4}}      # PR 3 has no row, PR 4 has two
        rc, lines, err = collect(self.args(state=False), Multi(prs), rows)
        self.assertEqual(rc, 1, (lines, err))
        self.assertEqual(os.listdir(self.out), ["101-%s.json" % head_of(1)[:8]])
        self.assertEqual(len([x for x in lines if "NOT CHECKED" in x]), 3, lines)

    def test_a_stale_facts_file_is_not_checked_in_read_tick_and_byeye_tick(self):      # AP4
        self.assertEqual(c.FACTS_MAX_AGE_HOURS, 1)
        ages = {"inside": ago(1800), "just over": ago(3600 + 30), "12-04 old": "2026-12-04T14:05:00Z"}
        # read_tick: three files, the first is read, the other two are NOT CHECKED with their age, and none is deleted
        d = os.path.join(self.tmp, "rt")
        os.mkdir(d)
        for i, (name, at) in enumerate(ages.items()):
            with open(os.path.join(d, "%d-aaaaaaaa.json" % (7 + i)), "w") as fh:
                json.dump({str(7 + i): rt_facts(str(7 + i), at)}, fh)
        out, rc = run_read_tick(["--kv", "--facts-dir", d], {str(7 + i): rt_row() for i in range(3)})
        self.assertEqual(rc, 2, out)
        self.assertEqual(sum(x.startswith("entry ") for x in out.splitlines()), 1, out)
        for n, at in ((8, ages["just over"]), (9, ages["12-04 old"])):
            line = [x for x in out.splitlines() if x.startswith("%d-aaaaaaaa.json: NOT CHECKED" % n)]
            self.assertEqual(len(line), 1, out)
            self.assertIn("%.1f hours old" % age_hours(at), line[0])
        self.assertEqual(sorted(os.listdir(d)), ["7-aaaaaaaa.json", "8-aaaaaaaa.json", "9-aaaaaaaa.json"])      # never deleted
        # byeye_tick: the same three ages through the facts folder
        g = os.path.join(self.tmp, "bye")
        os.mkdir(g)
        for n, at in zip((1, 2, 3), ages.values()):
            with open(os.path.join(g, "%d-%s.json" % (n, bye.head_of(n)[:8])), "w") as fh:
                json.dump(bye.ghfile(n, read_at=at), fh)
        res, rc = run_byeye(g, {n: None for n in (1, 2, 3)})
        self.assertEqual([o["ticket"] for o in res["orders"]], ["1"], res)
        for n, at in ((2, ages["just over"]), (3, ages["12-04 old"])):
            hit = [x for x in res["not_checked"] if x.startswith("NOT CHECKED: ticket %d: " % n) and "hours old" in x]
            self.assertEqual(len(hit), 1, res)
            self.assertIn("%.1f hours old" % age_hours(at), hit[0])
        self.assertEqual(rc, 2)
        self.assertEqual(len(os.listdir(g)), 3)

    def test_hostile_facts_files_are_not_checked_without_a_crash(self):      # AP5
        future = iso(datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1))
        MISSING = object()
        cases = {"read_at missing": ("at", MISSING), "read_at empty": ("at", ""), "read_at in the future": ("at", future), "read_at a number": ("at", int(time.time()) - 60),
                 "read_at a list": ("at", [ago(60)]), "file nested 100000 deep": ("raw", "[" * 100000), "a FIFO": ("fifo", None), "a symlink out of the folder": ("link", None)}

        def body(ticket, make, kind, val):
            f = make(ticket, ago(60))
            if kind == "at":
                f = {k: v for k, v in f.items() if k != "read_at"} if val is MISSING else dict(f, read_at=val)
            return json.dumps({ticket: f})
        for name, (kind, val) in cases.items():
            for tool in ("read_tick", "byeye_tick"):
                with self.subTest(tool=tool, case=name), deadline():
                    d = os.path.join(self.tmp, "%s-%s" % (tool, name.replace(" ", "_")))
                    os.mkdir(d)
                    if tool == "read_tick":
                        fname, tk, make = "7-aaaaaaaa.json", "7", rt_facts
                    else:
                        fname, tk, make = "1-%s.json" % bye.head_of(1)[:8], "1", lambda t, at: bye.ghfile(1, read_at=at)["1"]
                    text = {"raw": val, "fifo": ("fifo", None)}.get(kind) or (("link", body(tk, make, "at", None)) if kind == "link" else body(tk, make, kind, val))
                    put(d, fname, text, self.tmp)
                    if tool == "read_tick":
                        out, rc = run_read_tick(["--kv", "--facts-dir", d], {"7": rt_row()})
                        self.assertEqual(rc, 2, out)
                        self.assertIn("7-aaaaaaaa.json: NOT CHECKED", out)
                        self.assertFalse([x for x in out.splitlines() if x.startswith("entry ")], out)
                    else:
                        res, rc = run_byeye(d, {1: None})
                        self.assertEqual((res["orders"], rc), ([], 2), res)
                        self.assertTrue([x for x in res["not_checked"] if x.startswith("NOT CHECKED: ticket 1: ")], res)
        for name, base in (("a name with a space", "7 x-aaaaaaaa.json"), ("a name with ..", "7-..aaaaaa.json")):      # the 9th and 10th inputs: folder names
            with self.subTest(tool="read_tick", case=name), deadline():
                d = os.path.join(self.tmp, "rt-" + name.replace(" ", "_"))
                os.mkdir(d)
                put(d, base, json.dumps({"7": rt_facts("7", ago(60))}), self.tmp)
                out, rc = run_read_tick(["--kv", "--facts-dir", d], {"7": rt_row()})
                self.assertEqual(rc, 2, out)
                self.assertIn("NOT CHECKED", out)
                self.assertFalse([x for x in out.splitlines() if x.startswith("entry ")], out)

    def test_an_unreadable_bifrost_layout_is_not_checked_never_empty(self):      # AP6
        prs = {7: "1881"}
        # the PR layout cannot be read: NOT CHECKED for that ticket, no file
        rc, lines, err = collect(self.args(state=False), Multi(prs, pr=lambda n: {"status": "done", "detail": {"unexpected": "layout"}}), rows_of(prs))
        self.assertNotEqual(rc, 0)
        self.assertEqual(os.listdir(self.out), [])
        self.assertEqual(len([x for x in lines if "NOT CHECKED" in x]), 1, lines)
        # the checks layout cannot be read: the fact is NOT CHECKED, never a pass
        rc, lines, err = collect(self.args(state=False), Multi(prs, checks=lambda sha: {"status": "done", "detail": {"weird": 1}}), rows_of(prs))
        f = json.load(open(os.path.join(self.out, os.listdir(self.out)[0])))["1881"]
        self.assertEqual((f["approvals"]["tests"], f["approvals"]["scan"]), ("not checked", "not checked"))
        self.assertIn("approvals.tests", f["not_checked"])
        self.assertNotIn("pass", json.dumps(f["approvals"]))
        self.assertNotIn("pass", json.dumps(f["checks"]))

    def test_a_bad_repo_is_refused_before_any_run(self):      # AP7
        prs = {7: "1881"}
        for bad in ("-x", "..", "a b", "a;b", "a" * 101):
            for argv in (["--open", "--write", "--out-dir", self.out, "--state-dir", self.state, "--repo", bad], ["--open", "--out-dir", self.out, "--repo=" + bad]):
                cl = Multi(prs)
                rc, lines, err = collect(argv, cl, rows_of(prs))
                self.assertEqual(rc, 2, (bad, argv))
                self.assertEqual(cl.calls, [], bad)
                self.assertEqual((os.listdir(self.out), os.listdir(self.state)), ([], []), bad)

    def test_the_collect_calls_only_the_existing_dume_client(self):      # AP8
        prs = {7: "1881"}
        seen = []

        def run(cmd, **kw):
            seen.append(list(cmd))
            a = cmd[1:3]
            if a == ["pr", "list"]:
                body = {"status": "done", "detail": [{"number": 7}]}
            elif a == ["pr", "get"]:
                body = pr_res(7, "1881")
            elif a == ["commit", "checks"]:
                body = checks_res(cmd[3])
            else:
                body = comments_res(7)
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(body), stderr="")

        def never(*a, **k):
            raise AssertionError("another subprocess: %r" % (a,))
        client = c.DumeClient(run=run, repo=BIFROST, store_get=None)
        with mock.patch.object(subprocess, "run", never), mock.patch.object(subprocess, "Popen", never), mock.patch.object(os, "system", never), mock.patch.object(os, "popen", never):
            rc, lines, err = collect(self.args(state=False), client, rows_of(prs))
        self.assertEqual(rc, 0, (lines, err))
        self.assertTrue(seen)
        for cmd in seen:
            self.assertEqual(cmd[0], "dume")
            self.assertIn(" ".join(cmd[1:3]), c.READ_OPS)
            self.assertEqual(cmd[cmd.index("--repo") + 1], BIFROST)      # the repo is ONE argv element

    def test_the_existing_refusals_and_asserts_are_unchanged(self):      # AP9
        prs = {7: "1881"}
        newer = os.path.join(self.out, "1881-cccccccc.json")
        body = json.dumps({"1881": {"read_at": "2026-12-07T11:00:00Z"}}).encode()      # another head, read AFTER this run (10:00)
        open(newer, "wb").write(body)
        for state in (False, True):
            rc, lines, err = collect(self.args(state=state), Multi(prs), rows_of(prs))
            self.assertEqual(rc, 1, (state, lines, err))
            self.assertTrue(any("REFUSED" in x and "newer head never overwritten" in x for x in lines), lines)
            self.assertEqual(snapshot(self.out), {"1881-cccccccc.json": body}, state)      # not overwritten, nothing else written

    def test_the_authors_file_is_passed_and_empty_fails_closed(self):      # AP10
        prs = {7: "1881"}
        head8 = head_of(7)[:8]
        item = {"id": 1, "user": {"login": LOGIN}, "body": "PRE-CI %s pass" % head8, "created_at": "2026-12-07T04:00:00Z"}
        no_tests = [{"name": "Scan", "status": "completed", "conclusion": "success", "completed_at": "2026-12-01T08:01:00Z"}]

        def client():
            return Multi(prs, checks=lambda sha: checks_res(sha, no_tests), comments=lambda n: comments_res(n, [item]))
        authors = os.path.join(self.tmp, "authors.txt")
        open(authors, "w").write(LOGIN + "\n")
        states = {"the login is listed": (authors, "pass"),
                  "the file is missing": (os.path.join(self.tmp, "nope.txt"), "not checked"),
                  "the file is empty": (self.empty(), "not checked"),
                  "the file is a folder": (self.tmp, "not checked")}
        for name, (path, want) in states.items():
            for n in os.listdir(self.out):
                os.unlink(os.path.join(self.out, n))
            rc, lines, err = collect(self.args("--pre-ci-authors", path), client(), rows_of(prs))
            files = os.listdir(self.out)
            self.assertEqual(len(files), 1, (name, lines, err))      # the rest of the collect still ran
            f = json.load(open(os.path.join(self.out, files[0])))["1881"]
            self.assertEqual(f["approvals"]["tests"], want, name)
            if want == "not checked":
                self.assertIn("approvals.tests", f["not_checked"], name)
                self.assertEqual(sum("pre-CI" in x and "NOT CHECKED" in x for x in lines + err.splitlines()), 1, (name, lines, err))

    def empty(self):
        p = os.path.join(self.tmp, "empty.txt")
        open(p, "w").close()
        return p


def age_hours(at):
    return (time.time() - datetime.datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).timestamp()) / 3600


def put(d, name, content, root):
    p = os.path.join(d, name)
    if isinstance(content, tuple) and content[0] == "fifo":
        os.mkfifo(p)
    elif isinstance(content, tuple):
        target = os.path.join(root, "outside-%s.json" % name)
        open(target, "w").write(content[1])
        os.symlink(target, p)
    else:
        open(p, "w").write(content)


def rt_facts(ticket, read_at):
    import test_g11_read_tick as b
    f = b.facts(ticket)
    f["read_at"] = read_at
    return f


def rt_row():
    import test_g11_read_tick as b
    return b.row()


class Hardening(Scratch):
    """Hawkeye's 2 open points on cd43dc26: an out file that is not a regular file, and an orphan of the dume child."""

    def _two(self):
        prs = {7: "1881", 8: "1882"}
        old = {"1881-%s.json" % head_of(7)[:8]: b'{"1881": {"read_at": "2000-01-01T00:00:00Z"}}\n'}      # row 2176: a readable older same-head file (an unreadable one is refused)
        for n, b in old.items():
            open(os.path.join(self.out, n), "wb").write(b)
        return prs, old

    def _irregular_case(self, kind, state):
        for n in os.listdir(self.out):      # a fresh folder for every case
            q = os.path.join(self.out, n)
            os.rmdir(q) if os.path.isdir(q) and not os.path.islink(q) else os.unlink(q)
        prs, old = self._two()
        bad = os.path.join(self.out, "1882-%s.json" % head_of(8)[:8])
        outside = os.path.join(self.tmp, "outside.txt")
        open(outside, "w").write("keep")
        if kind == "fifo":
            os.mkfifo(bad)
        elif kind == "symlink":
            os.symlink(outside, bad)
        elif kind == "dir":
            os.mkdir(bad)
        elif kind == "socket":
            import socket
            s = socket.socket(socket.AF_UNIX)
            self.addCleanup(s.close)
            s.bind(bad)
        before = snapshot(self.out)
        t0 = time.monotonic()
        with deadline(5):
            rc, lines, err = collect(self.args("--timeout", "3", state=state), Multi(prs), rows_of(prs))
        self.assertLess(time.monotonic() - t0, 5)
        self.assertEqual(rc, 2, (kind, state, lines, err))
        self.assertIn("NOT CHECKED", " ".join(lines) + err)
        self.assertIn("not a regular file", " ".join(lines) + err)      # refused up front by lstat, not by running into the timeout
        self.assertEqual(snapshot(self.out), before, (kind, state))      # the old file as it was, the other one not replaced
        self.assertEqual([n for n in os.listdir(self.out) if n.startswith(".tmp-")], [], (kind, state))
        self.assertEqual(open(outside).read(), "keep")
        self.assertEqual(os.path.islink(bad), kind == "symlink")
        self.assertEqual(os.path.isdir(bad) and not os.path.islink(bad), kind == "dir")

    def test_a_fifo_at_an_out_name_is_refused_with_and_without_a_state_dir(self):
        for state in (False, True):
            with self.subTest(state=state):
                self._irregular_case("fifo", state)

    def test_a_symlink_at_an_out_name_is_refused_with_and_without_a_state_dir(self):
        for state in (False, True):
            with self.subTest(state=state):
                self._irregular_case("symlink", state)

    def test_a_directory_at_an_out_name_is_refused_with_and_without_a_state_dir(self):
        for state in (False, True):
            with self.subTest(state=state):
                self._irregular_case("dir", state)

    def test_a_socket_at_an_out_name_is_refused(self):
        self._irregular_case("socket", False)

    def test_the_timeout_also_covers_a_run_without_a_state_dir(self):
        prs = {7: "1881"}
        t0 = time.monotonic()
        with deadline(6):
            rc, lines, err = collect(self.args("--timeout", "0.5", state=False), Multi(prs, sleep=4), rows_of(prs))
        self.assertLess(time.monotonic() - t0, 3)
        self.assertEqual(rc, 2, (lines, err))
        self.assertIn("NOT CHECKED", " ".join(lines) + err)
        self.assertEqual(os.listdir(self.out), [])

    def test_a_timeout_in_the_commit_puts_the_replaced_files_back_and_leaves_no_temp_file(self):
        prs = {7: "1881", 8: "1882"}
        old = {"1881-%s.json" % head_of(7)[:8]: b'{"1881": {"read_at": "2000-01-01T00:00:00Z"}}\n', "1882-%s.json" % head_of(8)[:8]: b'{"1882": {"read_at": "2000-01-01T00:00:00Z"}}\n'}      # row 2176: readable older same-head files (an unreadable one is refused)
        for n, b in old.items():
            open(os.path.join(self.out, n), "wb").write(b)
        calls = {"n": 0}

        def slow_second(a, b):
            calls["n"] += 1
            if calls["n"] == 2:
                time.sleep(4)      # the alarm must break this and the rollback must still finish
            os.replace(a, b)
        for state in (False, True):
            calls["n"] = 0
            t0 = time.monotonic()
            with deadline(8):
                rc, lines, err = collect(self.args("--timeout", "0.5", state=state), Multi(prs), rows_of(prs), replace=slow_second)
            self.assertLess(time.monotonic() - t0, 4, state)
            self.assertEqual(rc, 2, (state, lines, err))
            self.assertEqual(snapshot(self.out), old, state)
            self.assertEqual([n for n in os.listdir(self.out) if n.startswith(".tmp-")], [], state)

    def _orphan_run(self, state):
        stubs = os.path.join(self.tmp, "bin")
        os.makedirs(stubs, exist_ok=True)
        mark = os.path.join(self.tmp, "pids")
        with open(os.path.join(stubs, "dume"), "w") as fh:
            fh.write("#!/bin/sh\nsleep 25 &\necho \"$$ $!\" > '%s'\nsleep 25\n" % mark)
        os.chmod(os.path.join(stubs, "dume"), 0o755)
        prs = {7: "1881"}
        env = dict(os.environ, PATH=stubs + os.pathsep + os.environ["PATH"])
        args = ["--prs", "7", "--write", "--repo", BIFROST, "--out-dir", self.out, "--timeout", "1.5"] + (["--state-dir", self.state] if state else [])
        t0 = time.monotonic()
        err = io.StringIO()
        lines = []
        with mock.patch.dict(os.environ, env), contextlib.redirect_stderr(err), deadline(12):
            rc = c.main(args, now=lambda: WHEN, out=lines.append, rows=lambda: rows_of(prs))
        took = time.monotonic() - t0
        self.addCleanup(self._reap, mark)
        pgid, child = [int(x) for x in open(mark).read().split()]
        return rc, took, pgid, child, lines, err.getvalue()

    @staticmethod
    def _reap(mark):
        try:
            for x in open(mark).read().split():
                try:
                    os.kill(int(x), 9)
                except OSError:
                    pass
        except OSError:
            pass

    @staticmethod
    def _alive(pid):
        try:
            with open("/proc/%d/stat" % pid) as fh:
                return fh.read().rsplit(")", 1)[1].split()[0] != "Z"      # a zombie is dead, only not yet reaped by its parent
        except OSError:
            return False

    def test_a_timeout_leaves_no_process_of_the_dume_group_alive(self):
        for state in (False, True):
            with self.subTest(state=state):
                rc, took, pgid, child, lines, err = self._orphan_run(state)
                self.assertEqual(rc, 2, (lines, err))
                self.assertLess(took, 6)
                self.assertEqual(os.listdir(self.out), [])
                time.sleep(0.3)
                self.assertFalse(self._alive(child), "the backgrounded sleep of the dume stub is still alive")
                self.assertFalse(self._alive(pgid))
                for pid in os.listdir("/proc"):
                    if pid.isdigit():
                        try:
                            self.assertNotEqual(os.getpgid(int(pid)), pgid) if self._alive(int(pid)) else None
                        except ProcessLookupError:
                            pass


def run_read_tick(argv, rows):
    k = kvfake_merge.kvl(rows)
    out = io.StringIO()
    with mock.patch.object(rt.kv_ledger, "cli_open", return_value=k), contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        rc = rt.main(argv)
    k.loop.close()
    return out.getvalue(), rc


def run_byeye(gh_dir, rows_n):
    """-> (the json document of the dry run, rc); the facts folder is read by the DEFAULT loader of the tool (no injected load)"""
    env = bye.Env({})
    fd, facts_p = tempfile.mkstemp(prefix="bye-facts-", suffix=".json")
    os.close(fd)
    outbox = facts_p + ".outbox"
    with open(facts_p, "w") as fh:
        json.dump({str(n): bye.facts(n) for n in rows_n}, fh)
    lines = []
    try:
        rc = bt.main(["--kv", "--facts", facts_p, "--gh-facts", gh_dir, "--outbox", outbox], kv_open=lambda: kvfake_merge.kvl({str(n): bye.row(n) for n in rows_n}),
                     numstat=env.numstat, merge_base=env.merge_base, out=lines.append)
    finally:
        os.unlink(facts_p)
    docs = [x for x in lines if x.startswith("{")]
    return (json.loads(docs[0]) if docs else {"orders": [], "not_checked": [], "lines": lines}), rc


if __name__ == "__main__":
    unittest.main()
