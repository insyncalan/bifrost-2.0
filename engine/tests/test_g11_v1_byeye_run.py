"""Row 2010 (N7c, G11): bifrost/byeye_run.py and tools/byeye_tick.py, the by-eye runner seam. Fake KV, fake git readers, fake runner, temp folders only:
nothing real is started (no model, no reader, no KV, no GitHub, no wo.py, no crontab, no browser, no real clock)."""
import copy
import fcntl
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import byeye_run, qa_feed, read_record  # noqa: E402
from tests import kvfake_merge as fk  # noqa: E402
import byeye_tick as tool  # noqa: E402

B = "e" * 40
DIR = "/gh"
NOW = 1_800_000_000
CM_AT = "2026-12-01T10:00:00Z"
AT = "2026-11-30T01:00:00+00:00"
BODY = "DoD-1 | x | engine/tests/test_p3_x.py::A::test_one\n\n## Five items\nSize: S\nSplit: one piece\nRisk: none\nTest cases:\n1. a | test: t1\n"
DIFF = {"/web": "6\t4\tweb/page.html\n", "/tools": "6\t4\ttools/x.py\n"}
ROOT = os.path.join(HERE, "..", "..")


def head_of(n):
    return "abcd"[n - 1] * 40


def row(n, **kw):
    r = {"row": n, "stage": 3, "sub_state": "qa", "stage_numbering": 2, "pr": 10 + n, "owner": "Owner-x", "gh_state": {"head_sha": head_of(n)}}
    r.update(kw)
    return r


def lines3(head, ticket):
    return [{"check": c, "ticket": ticket, "head": head, "result": "pass", "run_id": 1, "finished_at": AT} for c in ("test_honesty", "scope", "ci")]


def facts(n, repo="/web"):
    h, t = head_of(n), str(n)
    return {"start": {"repo": repo, "head": h, "base": B, "verdict_heads": [], "facts_verdict": False}, "named": {"body": BODY, "added": ["t"]},
            "order": {"head": h, "need": {}, "lines": lines3(h, t)}, "apply": {"head": h, "need": {}, "lines": lines3(h, t)}}


def cm(body, cid=501):
    return {"id": cid, "user": {"login": "shared"}, "body": body, "created_at": CM_AT}


def okline(n, name="Looker-x"):
    return "BYEYE %d %s OK (%s, widths 1400 900)" % (10 + n, head_of(n)[:8], name)


def ghfile(n, byeyes=None, **kw):
    inner = {"ticket": str(n), "pr": 10 + n, "head_sha": head_of(n), "head8": head_of(n)[:8], "pr_author": "Builder", "byeyes": [] if byeyes is None else byeyes, "not_checked": []}
    inner.update(kw)
    return {str(n): inner}


def gh_path(n, d=DIR):
    return os.path.join(d, "%d-%s.json" % (n, head_of(n)[:8]))


class Env:
    """The injected readers of qa_feed: files = {path: object or Exception}."""
    def __init__(self, files, diffs=None):
        self.files, self.diffs, self.opened = files, diffs or DIFF, []

    def load(self, path):
        self.opened.append(path)
        v = self.files[path]
        if isinstance(v, Exception):
            raise v
        return copy.deepcopy(v)

    def numstat(self, repo, base, head):
        return self.diffs[repo]

    def merge_base(self, repo, head):
        return B


def orders_of(rows, fcts, env):
    return byeye_run.orders(rows, fcts, DIR, env.numstat, env.load, env.merge_base)


def one_env():
    return Env({gh_path(1): ghfile(1)}), {"1": row(1)}, {"1": facts(1)}


class Orders(unittest.TestCase):
    def test_only_a_ticket_that_needs_a_by_eye_and_has_no_ok_gets_an_order(self):
        files = {gh_path(1): ghfile(1), gh_path(2): ghfile(2), gh_path(3): ghfile(3, byeyes=[cm(okline(3))])}      # 4 has no facts file
        env = Env(files)
        rows = {str(n): row(n) for n in (1, 2, 3, 4)}
        fcts = {"1": facts(1), "2": facts(2, repo="/tools"), "3": facts(3), "4": facts(4)}
        orders, nc, notes = orders_of(rows, fcts, env)
        self.assertEqual([o["ticket"] for o in orders], ["1"])          # 2 needs no by-eye, 3 has an ok on this head
        self.assertEqual(len(nc), 1)
        self.assertTrue(nc[0].startswith("NOT CHECKED: ticket 4: "), nc)
        self.assertEqual(env.opened, [gh_path(1), gh_path(3), gh_path(4)])        # the file of 2 is never asked for: no need, no file
        rows["1"]["stage"], rows["1"]["sub_state"] = 2, "building"      # a ticket outside stage 3 has no order
        orders, nc, notes = orders_of(rows, fcts, env)
        self.assertEqual(orders, [])
        self.assertTrue(all(not isinstance(x, dict) for x in orders))
        other = {gh_path(1): ghfile(1, byeyes=[cm("BYEYE 11 %s OK (Looker-x, widths 1400 900)" % ("f" * 8))])}      # an ok on another head does not count
        orders, nc, notes = orders_of({"1": row(1)}, {"1": facts(1)}, Env(other))
        self.assertEqual([o["ticket"] for o in orders], ["1"])
        refused = {gh_path(1): ghfile(1, byeyes=[cm(okline(1, "Builder"))])}      # an ok by the author does not count: still owed
        orders, nc, notes = orders_of({"1": row(1)}, {"1": facts(1)}, Env(refused))
        self.assertEqual(len(orders), 1)
        self.assertTrue(any("REFUSED" in n for n in notes), notes)

    def test_the_order_has_exactly_the_documented_keys(self):
        env, rows, fcts = one_env()
        orders, nc, notes = orders_of(rows, fcts, env)
        o = orders[0]
        want = {"ticket": "1", "pr": 11, "head": head_of(1), "head8": head_of(1)[:8], "widths": [1400, 900], "not_readers": ["Builder", "Owner-x"],
                "line_form": "BYEYE 11 %s OK (<Name>, widths 1400 900)" % head_of(1)[:8]}
        self.assertEqual(o, want)
        self.assertEqual(sorted(o), sorted(["ticket", "pr", "head", "head8", "widths", "not_readers", "line_form"]))
        self.assertEqual(json.loads(json.dumps(o)), o)
        self.assertNotIn("/", json.dumps(o).replace(head_of(1), ""))      # no path of the tower


class Take(unittest.TestCase):
    def test_answer_is_checked_with_the_byeye_rules_before_a_line_is_made(self):
        env, rows, fcts = one_env()
        o = orders_of(rows, fcts, env)[0][0]
        got = byeye_run.take(o, {"reader": "Looker-x", "ok": True, "note": "fine"}, NOW)
        line = "BYEYE 11 %s OK (Looker-x, widths 1400 900)" % head_of(1)[:8]
        self.assertEqual((got["kind"], got["line"]), ("line", line))
        p = read_record.parse_byeye_line(got["line"])
        self.assertEqual((p["pr"], p["sha8"], p["by"]), ("11", head_of(1)[:8], "Looker-x"))
        refused = ["Builder", "Owner-x", "dume", "nobody", "has space", "Lооker-x"]      # author, owner, relay login, word for nobody, not login-shaped, two scripts
        for name in refused:
            r = byeye_run.take(o, {"reader": name, "ok": True, "note": ""}, NOW)
            self.assertEqual((r["kind"], r["line"]), ("refused", None), name)
            self.assertTrue(r["msg"], name)
        r = byeye_run.take(o, {"reader": "Looker-x", "ok": False, "note": "the header is cut"}, NOW)
        self.assertEqual((r["kind"], r["line"]), ("no_ok", None))
        self.assertIn("the header is cut", r["msg"])
        for bad in ({"reader": "Looker-x", "ok": "true"}, {"reader": "Looker-x", "ok": 1}, {"reader": 5, "ok": True}, {"ok": True}, [], "x", None):
            r = byeye_run.take(o, bad, NOW)
            self.assertEqual((r["kind"], r["line"]), ("not_checked", None), bad)


def write(path, text):
    with open(path, "w") as f:
        f.write(text)


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = d.name
        p = mock.patch.dict(os.environ, {"HOME": self.d})
        p.start()
        self.addCleanup(p.stop)
        self.facts_p = os.path.join(self.d, "facts.json")
        self.outbox = os.path.join(self.d, "outbox.jsonl")
        self.live = os.path.join(self.d, "live")
        self.runner_p = os.path.join(self.d, "runner")
        write(self.facts_p, json.dumps({"1": facts(1)}))
        self.out = []

    def go(self, args, runner=None, files=None, rows=None, load=True, fcts=None):
        env = Env(files if files is not None else {gh_path(1): ghfile(1)})
        base = ["--kv", "--facts", self.facts_p, "--gh-facts", DIR, "--outbox", self.outbox]
        rs = {"1": row(1)} if rows is None else rows
        kw = dict(kv_open=lambda: fk.kvl(rs), numstat=env.numstat, merge_base=env.merge_base, now=lambda: NOW, out=self.out.append)
        if load:
            kw["load"] = env.load
        code = tool.main(base + args, runner=runner, **kw)
        return code, env

    def run_args(self, **kw):
        a = ["--run", "--runner-cmd", self.runner_p, "--live-file", self.live]
        for k, v in kw.items():
            a += ["--" + k.replace("_", "-"), str(v)]
        return a

    def summary(self):
        return [x for x in self.out if x.startswith("byeye_tick ")]


class FakeRunner:
    def __init__(self, answers=None, rc=0, exc=None):
        self.calls, self.answers, self.rc, self.exc = [], answers, rc, exc

    def __call__(self, cmd, stdin, timeout):
        self.calls.append((list(cmd), stdin, timeout))
        if self.exc is not None:
            raise self.exc
        a = self.answers
        a = a.pop(0) if isinstance(a, list) else a
        if isinstance(a, bytes):
            return self.rc, a
        return self.rc, (json.dumps(a) + "\n").encode() if a is not None else b""


GOOD = {"reader": "Looker-x", "ok": True, "note": "ok"}


class Tool(Base):
    def test_dry_lists_orders_and_calls_no_runner_and_writes_nothing(self):
        r = FakeRunner(GOOD)
        before = sorted(os.listdir(self.d))
        code, env = self.go([], runner=r)
        self.assertEqual((code, r.calls), (0, []))
        self.assertEqual(sorted(os.listdir(self.d)), before)
        self.assertFalse(os.path.lexists(self.outbox))
        self.assertEqual(self.summary(), ["byeye_tick orders=1 ran=0 lines=0 not_checked=0"])
        doc = json.loads(self.out[0])
        self.assertEqual([o["ticket"] for o in doc["orders"]], ["1"])
        self.assertEqual(self.out[-1], self.summary()[0])
        self.assertEqual(os.listdir(self.d).count("outbox.jsonl"), 0)

    def test_run_needs_the_switch_file_a_runner_and_obeys_max_runs(self):
        r = FakeRunner(GOOD)
        code, _ = self.go(["--run", "--runner-cmd", self.runner_p], runner=r)
        self.assertEqual((code, r.calls), (2, []))
        self.assertIn("REFUSED: --run needs --live-file FILE and that file must exist", self.out)
        self.out.clear()
        code, _ = self.go(["--run", "--runner-cmd", self.runner_p, "--live-file", self.live], runner=r)
        self.assertEqual((code, r.calls), (2, []))                       # the file is not there
        self.assertIn("REFUSED: --run needs --live-file FILE and that file must exist", self.out)
        self.out.clear()
        write(self.live, "")
        code, _ = self.go(["--run", "--live-file", self.live], runner=r)
        self.assertEqual((code, r.calls), (2, []))
        self.assertIn("REFUSED: --run needs --runner-cmd PATH", self.out)
        self.out.clear()
        os.mkdir(os.path.join(self.d, "adir"))
        code, _ = self.go(["--run", "--runner-cmd", self.runner_p, "--live-file", os.path.join(self.d, "adir")], runner=r)
        self.assertEqual((code, r.calls), (2, []))                       # a folder is no switch file
        self.out.clear()
        code, _ = self.go(self.run_args(), runner=r)
        self.assertEqual(code, 0)
        cmd, stdin, timeout = r.calls[0]
        self.assertEqual((cmd, timeout), ([self.runner_p], 600))         # an argv list, the default timeout
        order = json.loads(stdin.decode().split("\n")[0])
        self.assertEqual(order["ticket"], "1")
        self.assertEqual(self.summary(), ["byeye_tick orders=1 ran=1 lines=1 not_checked=0"])
        # max-runs: three tickets owe a look, the default runs one, --max-runs 2 runs two
        os.unlink(self.outbox)
        three = {str(n): row(n) for n in (1, 2, 3)}
        write(self.facts_p, json.dumps({str(n): facts(n) for n in (1, 2, 3)}))
        files = {gh_path(n): ghfile(n) for n in (1, 2, 3)}
        for extra, want in (([], 1), (["--max-runs", "2"], 2)):
            r = FakeRunner(GOOD)
            os.path.lexists(self.outbox) and os.unlink(self.outbox)
            self.out.clear()
            code, _ = self.go(self.run_args() + extra, runner=r, files=files, rows=three)
            self.assertEqual((code, len(r.calls)), (0, want))
            self.assertEqual(self.summary(), ["byeye_tick orders=3 ran=%d lines=%d not_checked=0" % (want, want)])
        # a timeout and a bad exit code are NOT CHECKED for that ticket only
        for runner in (FakeRunner(exc=subprocess.TimeoutExpired("x", 1)), FakeRunner(GOOD, rc=3)):
            os.path.lexists(self.outbox) and os.unlink(self.outbox)
            self.out.clear()
            code, _ = self.go(self.run_args(), runner=runner)
            self.assertEqual(code, 2)
            self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1: ") for x in self.out), self.out)
            self.assertFalse(os.path.lexists(self.outbox))

    def test_outbox_line_is_appended_once_and_a_hostile_outbox_is_refused(self):
        write(self.live, "")
        r = FakeRunner(GOOD)
        self.assertEqual(self.go(self.run_args(), runner=r)[0], 0)
        with open(self.outbox) as f:
            lines = f.read().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(json.loads(lines[0]), {"ticket": "1", "pr": 11, "head8": head_of(1)[:8], "body": okline(1)})
        self.out.clear()
        r2 = FakeRunner(GOOD)
        self.assertEqual(self.go(self.run_args(), runner=r2)[0], 0)      # a rerun adds nothing and starts nothing
        self.assertEqual((r2.calls, self.summary()), ([], ["byeye_tick orders=0 ran=0 lines=0 not_checked=0"]))
        with open(self.outbox) as f:
            self.assertEqual(len(f.read().splitlines()), 1)
        # hostile outboxes: a symlink, a FIFO and a folder are REFUSED before anything runs
        for kind in ("symlink", "fifo", "dir"):
            p = os.path.join(self.d, "ob-" + kind)
            if kind == "symlink":
                os.symlink(self.outbox, p)
            elif kind == "fifo":
                os.mkfifo(p)
            else:
                os.mkdir(p)
            self.outbox = p
            r3 = FakeRunner(GOOD)
            self.out.clear()
            code, _ = self.go(self.run_args(), runner=r3)
            self.assertEqual((code, r3.calls), (2, []), kind)
            self.assertTrue(any(x.startswith("REFUSED: --outbox") for x in self.out), (kind, self.out))
        with open(os.path.join(self.d, "outbox.jsonl")) as f:
            self.assertEqual(len(f.read().splitlines()), 1)
        self.assertEqual(os.listdir(os.path.join(self.d, "ob-dir")), [])


class Hostile(Base):
    def test_bad_runner_output_and_files_are_not_checked_never_a_traceback(self):
        write(self.live, "")
        deep = b"[" * 100_000
        cases = {
            "not json": b"hello\n", "an array": b"[1]\n", "deep": deep + b"\n", "NaN": b'{"reader": "Looker-x", "ok": NaN}\n', "bad utf-8": b"\xff\xfe\n",
            "70 MB": b"x" * 70_000_000, "long reader": json.dumps({"reader": "a" * 10_000, "ok": True}).encode() + b"\n", "empty": b"",
        }
        for name, out in cases.items():
            self.out.clear()
            code, _ = self.go(self.run_args(), runner=FakeRunner(out))
            self.assertEqual(code, 2, name)
            self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1: ") for x in self.out), (name, self.out))
            self.assertFalse(os.path.lexists(self.outbox), name)
            self.assertTrue(all("Traceback" not in x for x in self.out))
        self.out.clear()
        code, _ = self.go(self.run_args(), runner=FakeRunner(exc=RuntimeError("boom")))
        self.assertEqual(code, 2)
        for exc in (KeyboardInterrupt, SystemExit):
            with self.assertRaises(exc):
                self.go(self.run_args(), runner=FakeRunner(exc=exc()))
        self.out.clear()
        code, _ = self.go(self.run_args(), runner=FakeRunner({"reader": "Builder", "ok": True}))      # a REFUSED reader alone is exit 1
        self.assertEqual(code, 1)
        self.assertTrue(any(x.startswith("REFUSED: ticket 1: reader Builder: ") for x in self.out), self.out)
        self.out.clear()
        code, _ = self.go(self.run_args(), runner=FakeRunner({"reader": "Looker-x", "ok": False, "note": "cut"}))
        self.assertEqual(code, 0)
        self.assertIn("no by-eye ok: cut", self.out)
        # hostile files read for real: the PR facts file and the facts file as a FIFO, a symlink and a folder
        gh = os.path.join(self.d, "gh")
        os.mkdir(gh)
        target = os.path.join(self.d, "real.json")
        write(target, json.dumps(ghfile(1)))
        for kind in ("fifo", "symlink", "dir"):
            p = gh_path(1, gh)
            os.path.lexists(p) and (os.rmdir(p) if os.path.isdir(p) and not os.path.islink(p) else os.unlink(p))
            {"fifo": lambda: os.mkfifo(p), "symlink": lambda: os.symlink(target, p), "dir": lambda: os.mkdir(p)}[kind]()
            self.out.clear()
            env = Env({})
            code = tool.main(["--kv", "--facts", self.facts_p, "--gh-facts", gh, "--outbox", self.outbox], kv_open=lambda: fk.kvl({"1": row(1)}),
                             numstat=env.numstat, merge_base=env.merge_base, now=lambda: NOW, out=self.out.append)
            self.assertEqual(code, 2, kind)
            self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1: ") for x in self.out), (kind, self.out))
        for kind in ("fifo", "symlink", "dir"):
            p = os.path.join(self.d, "f-" + kind)
            {"fifo": lambda: os.mkfifo(p), "symlink": lambda: os.symlink(self.facts_p, p), "dir": lambda: os.mkdir(p)}[kind]()
            self.out.clear()
            code = tool.main(["--kv", "--facts", p, "--gh-facts", gh, "--outbox", self.outbox], kv_open=lambda: fk.kvl({"1": row(1)}), out=self.out.append)
            self.assertEqual(code, 2, kind)
            self.assertTrue(any(x.startswith("NOT CHECKED: ") for x in self.out), (kind, self.out))


class Chain(Base):
    def test_the_outbox_line_becomes_a_by_eye_pass_line_through_qa_feed(self):
        write(self.live, "")
        self.assertEqual(self.go(self.run_args(), runner=FakeRunner(GOOD))[0], 0)
        with open(self.outbox) as f:
            body = json.loads(f.read().splitlines()[0])["body"]
        r = row(1, read_record={"sha8": head_of(1)[:8], "verdict": "APPROVE", "by": "Reader-x", "commenter": "shared", "at": 1_799_990_000})
        env = Env({gh_path(1): ghfile(1, byeyes=[cm(body)])})
        f, nc, refused, notes = qa_feed.feed_one("1", r, facts(1), DIR, env.numstat, env.load, env.merge_base)
        want = {"check": "by_eye", "ticket": "1", "head": head_of(1), "result": "pass", "run_id": 501, "finished_at": int(read_record.at_value(CM_AT))}
        self.assertEqual((nc, refused), ([], []))
        self.assertIn(want, f["apply"]["lines"])
        env2 = Env({gh_path(1): ghfile(1)})                       # without the comment the by-eye is still owed
        f2 = qa_feed.feed_one("1", r, facts(1), DIR, env2.numstat, env2.load, env2.merge_base)[0]
        self.assertFalse([x for x in f2["apply"]["lines"] if x["check"] == "by_eye" and x["result"] == "pass"])


class RealRunner(Base):
    """The DEFAULT runner (subprocess, no shell) against real scripts written in a temp folder: no network, no real tool."""
    HEAD = "#!%s\nimport json, os, signal, sys, time\nsignal.signal(signal.SIGPIPE, signal.SIG_DFL)\norder = json.loads(sys.stdin.readline())\n" % sys.executable

    def script(self, body, name="run.py"):
        p = os.path.join(self.d, name)
        write(p, self.HEAD + body)
        os.chmod(p, 0o755)
        return p

    def test_a_good_line_and_the_order_reaches_the_script_stdin(self):
        p = self.script("print(json.dumps({'reader': 'Looker-x', 'ok': True, 'note': order['ticket'] + ':' + order['head8']}))\n")
        code, data = tool.default_runner([p], b'{"ticket": "7", "head8": "abcdabcd"}\n', 20)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(data.split(b"\n")[0])["note"], "7:abcdabcd")
        write(self.live, "")
        self.runner_p = p
        code, _ = self.go(self.run_args())          # runner=None: the default runner end to end
        self.assertEqual((code, self.summary()), (0, ["byeye_tick orders=1 ran=1 lines=1 not_checked=0"]))
        with open(self.outbox) as f:
            self.assertEqual(json.loads(f.read())["body"], okline(1))

    def test_a_chatty_runner_with_a_valid_first_line_is_accepted(self):
        for extra in (100, 300000):      # a little more, and more than the pipe buffer
            p = self.script("print(json.dumps({'reader': 'Looker-x', 'ok': True, 'note': 'n'}), flush=True)\nsys.stdout.write('y' * %d + '\\n')\nsys.stdout.flush()\n" % extra)
            code, data = tool.default_runner([p], b"{}\n", 20)
            self.assertEqual(code, 0, extra)
            self.assertLessEqual(len(data), tool.ANSWER_MAX)
            self.assertEqual(json.loads(data.split(b"\n")[0])["reader"], "Looker-x")
        write(self.live, "")
        self.runner_p = p
        self.out.clear()
        code, _ = self.go(self.run_args())
        self.assertEqual((code, self.summary()), (0, ["byeye_tick orders=1 ran=1 lines=1 not_checked=0"]), self.out)

    def test_a_runner_that_exits_non_zero_for_another_reason_stays_not_checked(self):
        write(self.live, "")
        for name, body in (("none", "sys.exit(3)\n"), ("after", "print(json.dumps({'reader': 'Looker-x', 'ok': True, 'note': 'n'}), flush=True)\nsys.exit(3)\n"),
                           ("nolinepipe", "sys.stdout.write('z' * 300000)\n")):
            self.runner_p = self.script(body, name)
            self.out.clear()
            code, _ = self.go(self.run_args())
            self.assertEqual(code, 2, name)
            self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1: ") for x in self.out), (name, self.out))
            self.assertFalse(os.path.lexists(self.outbox), name)

    def test_a_runner_past_the_timeout_is_not_checked_and_the_child_is_killed(self):
        pidf = os.path.join(self.d, "pid")
        p = self.script("open(%r, 'w').write(str(os.getpid()))\ntime.sleep(60)\n" % pidf)
        t0 = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            tool.default_runner([p], b"{}\n", 1)
        self.assertLess(time.monotonic() - t0, 15)
        with open(pidf) as f:
            pid = int(f.read())
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        write(self.live, "")
        self.runner_p = p
        code, _ = self.go(self.run_args(timeout=1))
        self.assertEqual(code, 2)
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1: the runner did not finish") for x in self.out), self.out)
        self.assertFalse(os.path.lexists(self.outbox))

    def test_1_mb_after_the_first_line_from_bash_and_from_python_is_accepted(self):
        write(self.live, "")
        line = '{"reader": "Looker-x", "ok": true, "note": "n"}'
        sh = os.path.join(self.d, "run.sh")
        write(sh, "#!/bin/bash\nread -r order\nprintf '%%s\\n' '%s'\nhead -c 1048576 /dev/zero | tr '\\0' y\n" % line)
        py = os.path.join(self.d, "run_default.py")
        write(py, "#!%s\nimport sys\nsys.stdin.readline()\nprint(%r, flush=True)\nsys.stdout.write('y' * 1048576 + '\\n')\nsys.stdout.flush()\n" % (sys.executable, line))
        for p in (sh, py):
            os.chmod(p, 0o755)
            code, data = tool.default_runner([p], b"{}\n", 30)
            self.assertEqual(code, 0, p)
            self.assertLessEqual(len(data), tool.ANSWER_MAX)
            self.assertEqual(json.loads(data.split(b"\n")[0])["reader"], "Looker-x")
            self.runner_p = p
            self.out.clear()
            rc, _ = self.go(self.run_args(timeout=30))
            self.assertEqual((rc, self.summary()), (0, ["byeye_tick orders=1 ran=1 lines=1 not_checked=0"]), (p, self.out))
            os.unlink(self.outbox)

    def test_a_background_child_of_the_runner_is_killed_with_it(self):
        pidf = os.path.join(self.d, "bgpid")
        p = self.script("import subprocess\nc = subprocess.Popen(['sleep', '60'])\nopen(%r, 'w').write(str(c.pid))\ntime.sleep(60)\n" % pidf)
        with self.assertRaises(subprocess.TimeoutExpired):
            tool.default_runner([p], b"{}\n", 2)
        with open(pidf) as f:
            pid = int(f.read())
        for _ in range(50):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.1)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_70_mb_of_stdout_is_cut_at_the_cap_and_not_checked(self):
        p = self.script("chunk = b'x' * (1 << 20)\nfor _ in range(70):\n    sys.stdout.buffer.write(chunk)\n    sys.stdout.buffer.flush()\n")
        code, data = tool.default_runner([p], b"{}\n", 30)
        self.assertLessEqual(len(data), tool.ANSWER_MAX)
        write(self.live, "")
        self.runner_p = p
        code, _ = self.go(self.run_args(timeout=30))
        self.assertEqual(code, 2)
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1: ") for x in self.out), self.out)
        self.assertFalse(os.path.lexists(self.outbox))


class Lock(Base):
    def test_a_second_run_while_the_lock_is_held_does_nothing(self):
        write(self.live, "")
        fd = os.open(self.outbox + ".lock", os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(lambda: os.close(fd) if fd is not None else None)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        r = FakeRunner(GOOD)
        code, _ = self.go(self.run_args(), runner=r)
        self.assertEqual((code, r.calls), (2, []))
        self.assertTrue(any(x.startswith("NOT CHECKED: another run holds the lock") for x in self.out), self.out)
        self.assertFalse(os.path.lexists(self.outbox))
        fcntl.flock(fd, fcntl.LOCK_UN)
        self.out.clear()
        code, _ = self.go(self.run_args(), runner=r)
        self.assertEqual((code, len(r.calls)), (0, 1))
        with open(self.outbox) as f:
            self.assertEqual(len(f.read().splitlines()), 1)


class WordsOfRow2010(Base):
    """Wanda READ on #832: the REFUSED and NOT CHECKED lines are the row 2010 Words 7 to 11, word for word"""
    def test_bad_values_use_the_words_of_row_2010(self):
        write(self.live, "")
        for kw, want in (({"timeout": 0}, "REFUSED: --timeout 0: must be at least 1"), ({"max_runs": -1}, "REFUSED: --max-runs -1: must be at least 0")):
            self.out.clear()
            code, _ = self.go(self.run_args(**kw))
            self.assertEqual((code, self.out), (2, [want]))

    def test_the_lock_and_outbox_and_facts_lines(self):
        write(self.live, "")
        fd = os.open(self.outbox + ".lock", os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        code, _ = self.go(self.run_args(), runner=FakeRunner(GOOD))
        self.assertEqual((code, self.out), (2, ["NOT CHECKED: another run holds the lock, nothing done"]))
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.mkdir(self.outbox)
        self.out.clear()
        code, _ = self.go([])
        self.assertEqual((code, self.out), (2, ["REFUSED: --outbox %s is not a regular file" % self.outbox]))
        os.rmdir(self.outbox)


class Doc(unittest.TestCase):
    def test_doc_says_what_the_owner_must_provide(self):
        with open(os.path.join(ROOT, "docs", "byeye-tick-install.md"), encoding="utf-8") as f:
            t = f.read()
        for word in ("--live-file", "--runner-cmd", "--max-runs", "--timeout", "--outbox", "fresh Sonnet", "1400", "900", "READ", "STDIN", "\"reader\"", "\"ok\"", "FIRST line", "preview", "poster",
                     "not the builder", "PR author", "row owner", "NOT CHECKED", "Words", "--timeout <v>: <why>", "--max-runs <v>: <why>", "is not a regular file", "NOT CHECKED: facts file <path>: <why>", "another run holds the lock", "EOF", "FULL environment"):
            self.assertIn(word, t, word)
        for head in ("What the owner or relay must provide", "(a)", "(b)", "(c)"):
            self.assertIn(head, t, head)


if __name__ == "__main__":
    unittest.main()
