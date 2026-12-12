"""G11 row NEW-N2c (ticket 2016): the sweep reads the Ready to Merge and Rework rungs (merge_queue: left_stage) and the Merged rung (cut: not_left_out_of_a_cut). Read only: ALLOWED stays empty, nothing is written.
Fake KV, fake git and temp files only: no live KV, no GitHub, no real git."""
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))
import sweep_tick  # noqa: E402
from bifrost import sweep_readers  # noqa: E402

NOW = 1000000
H = 3600
SHA = "1" * 40
TAG = "v1.2.3"


class Guard:
    async def write(self, *a, **kw):
        raise AssertionError("the sweep wrote")


class Stub:
    """rows = what the run reads first; fresh = what a second read of one ticket gives (default: the same row)."""
    def __init__(self, rows, fresh=None):
        self.r, self.fresh, self.guard, self.b, self.by, self.log_path = rows, fresh or {}, Guard(), object(), "sweep-tick", None
        self.gets = []

    def rows(self):
        return self.r

    def failed_lines(self):
        return []

    def get(self, t):
        self.gets.append(t)
        src = self.fresh if t in self.fresh else self.r
        return (src[t], 1) if t in src else None

    def _run(self, coro):
        return asyncio.run(coro)

    def close(self):
        pass


class BrokenGet(Stub):
    def __init__(self, rows, exc):
        super().__init__(rows)
        self.exc = exc

    def get(self, t):
        raise self.exc


def row(stage, **kw):
    return {"stage": stage, "stage_numbering": 2, "entered": 1, "title": "t", **kw}


def merged(sha=SHA, **kw):
    return row(5, gh_state={"merge_sha": sha}, **kw)


GOOD_CUT = {"tag": TAG, "ubuntu": "pass", "macos": "pass", "published": True, "actor": "x", "when": 1}


class FakeGit:
    """Stands for the subprocess module: .run(cmd, **kw) answers `code` (an int), or raises it when it is an exception."""
    def __init__(self, code=0):
        self.code, self.calls = code, []

    def run(self, cmd, **kw):
        self.calls.append((list(cmd), kw))
        if isinstance(self.code, BaseException):
            raise self.code
        return SimpleNamespace(returncode=self.code)


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.sd = self.td.name
        open(os.path.join(self.sd, "closed-by-hand.jsonl"), "w").close()      # the feed's list (row 2166): a missing one is NOT CHECKED
        self.addCleanup(self.td.cleanup)
        self.lines = []

    def cut_file(self, obj, name="cut.json"):
        p = os.path.join(self.sd, name)
        with open(p, "w") as f:
            json.dump(obj, f)
        return p

    def go(self, rows, *args, events=None, fresh=None, git=None):
        self.lines.clear()
        self.kv = Stub(rows, fresh)
        with mock.patch.object(sweep_tick, "GIT", git or FakeGit(0)):
            return sweep_tick.main(["--state-dir", self.sd, *args], opener=lambda by: self.kv, out=self.lines.append, now=NOW, env={}, events=events or {})

    def gather(self, rows, kv=None, cut=None, repo="/r", git=None, facts=None):
        return sweep_tick.default_gather(rows, [] if facts is None else facts, None, kv=kv, cut=cut, repo=repo, run=git or FakeGit(0))


class Queue(Base):
    def test_gather_reads_the_row_again_and_a_failed_read_is_not_read(self):
        rows = {"1": row(4)}
        # the fresh row decides, not the row the run started with
        g = self.gather(rows, Stub(rows, {"1": row(4, gh_state={"pr": 9})}))
        self.assertEqual(g("merge_queue", "1"), {"stage": 4, "pr": 9, "queued": None, "queue_reason": "no queue reader"})
        g = self.gather(rows, Stub(rows, {"1": row(5)}))
        self.assertEqual(g("merge_queue", "1"), {"stage": 5, "pr": None, "queued": None, "queue_reason": "no queue reader"})
        g = self.gather(rows, Stub(rows, {"1": row(4, sub_state="rework", pr=3)}))
        self.assertEqual(g("merge_queue", "1"), {"stage": "4R", "pr": 3, "queued": None, "queue_reason": "no queue reader"})
        kv = Stub(rows)
        self.gather(rows, kv)("merge_queue", "1")
        self.assertEqual(kv.gets, ["1"])
        # not read: no ledger, no row, a read that raises, a row outside the stage rules, a row that is not an object
        self.assertIsNone(self.gather(rows, None)("merge_queue", "1"))
        self.assertIsNone(self.gather(rows, Stub(rows, {}))("merge_queue", "2"))
        self.assertIsNone(self.gather(rows, BrokenGet(rows, RuntimeError("down")))("merge_queue", "1"))
        self.assertIsNone(self.gather(rows, Stub(rows, {"1": row(99)}))("merge_queue", "1"))
        self.assertIsNone(self.gather(rows, Stub(rows, {"1": "junk"}))("merge_queue", "1"))
        self.assertEqual(self.gather(rows, Stub(rows, {"1": row(4, pr=1, gh_state={"pr": 2})}))("merge_queue", "1"), {"stage": 4, "pr": None, "queued": None, "queue_reason": "no queue reader"})      # two PR numbers: the PR is not read, the stage is

    def test_left_stage_verdict(self):
        lv = sweep_readers.left_stage
        self.assertIs(lv({"stage": 4, "pr": 1}), False)
        self.assertIs(lv({"stage": "4R", "pr": None}), False)
        for s in (3, 5, 6, 0):
            self.assertIs(lv({"stage": s, "pr": None}), True, s)
        for bad in (None, {}, {"stage": None}, {"stage": "x"}, {"stage": True}, {"stage": 4.0}, {"stage": [4]}):
            self.assertIsNone(lv(bad), repr(bad))
        v = sweep_tick.default_verify
        self.assertIs(v("left_stage", "1", {"stage": 4}), False)
        self.assertIs(v("left_stage", "1", {"stage": 5}), True)
        self.assertIsNone(v("left_stage", "1", None))

    def test_sweep_tick_stage_4_and_4r_rungs(self):
        t = lambda *ev: {"1": [{"event": e, "ts": NOW - h * H, "entered": NOW - h * H, "written": NOW - h * H} for e, h in ev]}
        rows = {"1": row(4)}
        # hour 0: always passes with data
        rc = self.go(rows, events=t(("QA_PASSED", 0)))
        self.assertIn("sweep 1 stage 4 hour 0 rung merge_queue pass", self.lines)
        self.assertIn("pass=1 fail=0 not_checked=0 would_write=0 shadow=True", self.lines[-1])
        self.assertEqual(rc, 0)
        # hours 2, 4, 6: still at the stage = fail, dry
        for h in (2, 4, 6):
            self.go(rows, events=t(("QA_PASSED", h)))
            self.assertIn("sweep 1 stage 4 hour %d rung merge_queue fail" % h, self.lines)
            self.assertIn("fail=1", self.lines[-1])
            self.assertIn("shadow=True", self.lines[-1])
        # hour 1 has no rung
        self.go(rows, events=t(("QA_PASSED", 1)))
        self.assertIn("sweep 1 stage 4 hour 1 waiting", self.lines)
        # rework
        for h, res in ((2, "fail"), (4, "fail")):
            self.go({"1": row(4, sub_state="rework")}, events=t(("MERGE_FAILED", h)))
            self.assertIn("sweep 1 stage 4R hour %d rung merge_queue %s" % (h, res), self.lines)
        # the row moved to 5 between the two reads: pass
        self.go(rows, events=t(("QA_PASSED", 2)), fresh={"1": row(5)})
        self.assertIn("sweep 1 stage 4 hour 2 rung merge_queue pass", self.lines)
        # a failed second read is not read, never a pass
        self.go(rows, events=t(("QA_PASSED", 2)), fresh={"1": row(99)})
        self.assertIn("sweep 1 stage 4 hour 2 rung merge_queue not checked", self.lines)
        self.assertIn("NOT CHECKED: ticket 1: gather merge_queue was not read: reason not known", self.lines)


class Cut(Base):
    def test_cut_data_needs_a_real_cut_a_sha_and_a_git_answer(self):
        rows = {"1": merged()}
        git = FakeGit(0)
        g = self.gather(rows, cut=GOOD_CUT, git=git)
        self.assertEqual(g("cut", "1"), {"tag": TAG, "in_tag": True})
        cmd, kw = git.calls[0]
        self.assertEqual(cmd, ["git", "-C", "/r", "merge-base", "--is-ancestor", SHA, TAG + "^{commit}"])
        self.assertEqual(kw.get("timeout"), 60)
        self.assertEqual(self.gather(rows, cut=GOOD_CUT, git=FakeGit(1))("cut", "1"), {"tag": TAG, "in_tag": False})
        # not read: no cut, no repo, a skipped cut, ubuntu not pass, no sha, git said neither 0 nor 1
        for cut in (None, {**GOOD_CUT, "skipped": True}, {**GOOD_CUT, "ubuntu": "fail"}, {**GOOD_CUT, "ubuntu": None}, {"tag": TAG}, [GOOD_CUT], "x"):
            git = FakeGit(0)
            self.assertIsNone(self.gather(rows, cut=cut, git=git)("cut", "1"), repr(cut))
            self.assertEqual(git.calls, [], repr(cut))
        git = FakeGit(0)
        self.assertIsNone(self.gather(rows, cut=GOOD_CUT, repo=None, git=git)("cut", "1"))
        self.assertEqual(git.calls, [])
        for r in ({"1": row(5)}, {"1": row(5, gh_state={})}, {}):
            self.assertIsNone(self.gather(r, cut=GOOD_CUT)("cut", "1"))
        self.assertIsNone(self.gather(rows, cut=GOOD_CUT, git=FakeGit(128))("cut", "1"))
        # a ticket that is not at stage 5 is not read against the cut
        git = FakeGit(0)
        self.assertIsNone(self.gather({"1": row(4, gh_state={"merge_sha": SHA})}, cut=GOOD_CUT, git=git)("cut", "1"))
        self.assertEqual(git.calls, [])

    def test_not_left_out_of_a_cut_verdict(self):
        v = sweep_readers.not_left_out_of_a_cut
        self.assertIs(v({"tag": TAG, "in_tag": True}), False)
        self.assertIs(v({"tag": TAG, "in_tag": False}), True)
        for bad in (None, {}, {"in_tag": None}, {"in_tag": 1}, {"in_tag": "yes"}, "x"):
            self.assertIsNone(v(bad), repr(bad))
        self.assertIs(sweep_tick.default_verify("not_left_out_of_a_cut", "1", {"in_tag": True}), False)
        self.assertIsNone(sweep_tick.default_verify("not_left_out_of_a_cut", "1", None))
        # in the report, from a cut file and a repo
        p = self.cut_file(GOOD_CUT)
        ev = {t: [{"event": "MERGED", "ts": NOW - H, "entered": NOW - H, "written": NOW - H}] for t in ("1", "2")}
        self.go({"1": merged(), "2": merged()}, "--cut", p, "--repo", self.sd, events=ev, git=FakeGit(0))
        self.assertIn("sweep 1 stage 5 hour 1 rung cut fail", self.lines)
        self.go({"1": merged(), "2": merged()}, "--cut", p, "--repo", self.sd, events=ev, git=FakeGit(1))
        self.assertIn("sweep 1 stage 5 hour 1 rung cut pass", self.lines)
        # no --cut: not read, as before
        self.go({"1": merged()}, events=ev)
        self.assertIn("NOT CHECKED: ticket 1: gather cut was not read: the cut has no tag", self.lines)

    def test_one_git_call_per_ticket_and_linear_cost(self):
        n = 5000
        rows = {str(i): merged() for i in range(1, n + 1)}
        ev = {t: [{"event": "MERGED", "ts": NOW - 3 * H, "entered": NOW - 3 * H, "written": NOW - 3 * H}] for t in rows}
        git = FakeGit(1)
        self.go(rows, "--cut", self.cut_file(GOOD_CUT), "--repo", self.sd, "--verbose", events=ev, git=git)
        self.assertEqual(len(git.calls), n)
        self.assertTrue(all(c[1].get("timeout") == 60 for c in git.calls))
        self.assertIn("pass=%d " % n, self.lines[-1])
        # stage 5 at hour 0 (no gather) and other stages: no git call
        git = FakeGit(1)
        self.go({"1": merged(), "2": row(4)}, "--cut", self.cut_file(GOOD_CUT), "--repo", self.sd, events={"1": [{"event": "MERGED", "ts": NOW, "entered": NOW, "written": NOW}], "2": [{"event": "QA_PASSED", "ts": NOW - 2 * H, "entered": NOW - 2 * H, "written": NOW - 2 * H}]}, git=git)
        self.assertEqual(git.calls, [])
        # the flags are made absolute
        git = FakeGit(1)
        rel = os.path.relpath(self.cut_file(GOOD_CUT))
        relrepo = os.path.relpath(self.sd)
        self.go({"1": merged()}, "--cut", rel, "--repo", relrepo, events={"1": [{"event": "MERGED", "ts": NOW - H, "entered": NOW - H, "written": NOW - H}]}, git=git)
        self.assertEqual(git.calls[0][0][2], os.path.abspath(self.sd))
        self.assertIn("sweep 1 stage 5 hour 1 rung cut pass", self.lines)


class Hostile(Base):
    def test_a_bad_cut_file_is_rc_2_even_with_no_ticket_that_needs_the_cut(self):
        for p in (self.sd, os.path.join(self.sd, "absent.json")):
            rc = self.go({}, "--cut", p, "--repo", self.sd)
            self.assertEqual(rc, 2, p)
            self.assertTrue(any(ln.startswith("NOT CHECKED: --cut") for ln in self.lines), p)

    def test_bad_cut_files_and_git_failures_are_not_read_and_interrupts_propagate(self):
        ev = {"1": [{"event": "MERGED", "ts": NOW - H, "entered": NOW - H, "written": NOW - H}]}
        rows = {"1": merged()}
        fifo = os.path.join(self.sd, "fifo")
        os.mkfifo(fifo)
        link = os.path.join(self.sd, "link.json")
        os.symlink(self.cut_file(GOOD_CUT, "real.json"), link)
        big = os.path.join(self.sd, "big.json")
        with open(big, "wb") as f:
            f.truncate(70 * 1024 * 1024)
        badutf = os.path.join(self.sd, "bad.json")
        with open(badutf, "wb") as f:
            f.write(b'{"tag": "\xff\xfe"}')
        nested = os.path.join(self.sd, "nested.json")
        with open(nested, "w") as f:
            f.write("[" * 200000)
        for p in (fifo, link, self.sd, big, badutf, nested, os.path.join(self.sd, "absent.json")):
            git = FakeGit(0)
            rc = self.go(rows, "--cut", p, "--repo", self.sd, events=ev, git=git)
            self.assertEqual(rc, 2, p)
            self.assertIn("sweep 1 stage 5 hour 1 rung cut not checked", self.lines, p)
            self.assertTrue(any(ln.startswith("NOT CHECKED: --cut") for ln in self.lines), p)
            self.assertEqual(git.calls, [], p)
        # bad values inside a readable cut
        for cut in ({**GOOD_CUT, "ubuntu": ["pass"]}, {**GOOD_CUT, "ubuntu": {"a": 1}}, {**GOOD_CUT, "ubuntu": 1}, {**GOOD_CUT, "tag": TAG + "\n"}, {**GOOD_CUT, "tag": "-" + TAG}, {**GOOD_CUT, "tag": "v1.2.3\x00"}, {**GOOD_CUT, "tag": "v1.2"}, {**GOOD_CUT, "tag": "v١.2.3"}, {**GOOD_CUT, "tag": ["v1.2.3"]}, {**GOOD_CUT, "tag": "--upload-pack=x"}, {"a": [[[[[[1]]]]]]}):
            git = FakeGit(0)
            self.assertIsNone(self.gather(rows, cut=cut, git=git)("cut", "1"), repr(cut))
            self.assertEqual(git.calls, [], repr(cut))
        for r in ({"1": merged("g" * 40)}, {"1": merged("1" * 39)}, {"1": merged("A" * 40)}, {"1": merged(["x"])}, {"1": merged(None)}, {"1": row(5, gh_state="x")}, {"1": row(5, gh_state=[SHA])}, {"1": row(5, gh_state=None)}):
            git = FakeGit(0)
            self.assertIsNone(self.gather(r, cut=GOOD_CUT, git=git)("cut", "1"), repr(r))
            self.assertEqual(git.calls, [])
        # git failures: not read
        for code in (OSError("no git"), subprocess.TimeoutExpired("git", 60), FileNotFoundError("x"), 2, 128, -9, None):
            self.assertIsNone(self.gather(rows, cut=GOOD_CUT, git=FakeGit(code))("cut", "1"), repr(code))
        rc = self.go(rows, "--cut", self.cut_file(GOOD_CUT), "--repo", self.sd, events=ev, git=FakeGit(OSError("x")))
        self.assertEqual(rc, 2)
        self.assertIn("sweep 1 stage 5 hour 1 rung cut not checked", self.lines)
        # interrupts are not swallowed
        for exc in (KeyboardInterrupt(), SystemExit(3)):
            with self.assertRaises(type(exc)):
                self.gather(rows, cut=GOOD_CUT, git=FakeGit(exc))("cut", "1")
            with self.assertRaises(type(exc)):
                self.gather(rows, BrokenGet(rows, exc))("merge_queue", "1")


class Lines(Base):
    def test_verbose_lines_dry_and_cron(self):
        ev = {"1": [{"event": "QA_PASSED", "ts": NOW - 2 * H, "entered": NOW - 2 * H, "written": NOW - 2 * H}], "2": [{"event": "QA_PASSED", "ts": NOW - 2 * H, "entered": NOW - 2 * H, "written": NOW - 2 * H}], "3": [{"event": "MERGED", "ts": NOW - H, "entered": NOW - H, "written": NOW - H}], "4": [{"event": "MERGED", "ts": NOW - H, "entered": NOW - H, "written": NOW - H}]}
        rows = {"1": row(4, gh_state={"pr": 12}), "2": row(4), "3": merged(), "4": merged()}
        p = self.cut_file(GOOD_CUT)
        self.go(rows, "--verbose", "--cut", p, "--repo", self.sd, events=ev, git=FakeGit(0))
        self.assertIn("sweep gather 1 merge_queue stage=4 pr=12 queue: queue state not read: no queue reader", self.lines)
        self.assertIn("sweep gather 2 merge_queue stage=4 pr=- queue: queue state not read: no queue reader", self.lines)
        self.assertIn("sweep gather 3 cut tag=v1.2.3 in_tag=yes", self.lines)
        self.go(rows, "--verbose", "--cut", p, "--repo", self.sd, events=ev, git=FakeGit(1))
        self.assertIn("sweep gather 3 cut tag=v1.2.3 in_tag=no", self.lines)
        # without --verbose the gather lines are not printed
        self.go(rows, "--cut", p, "--repo", self.sd, events=ev)
        self.assertEqual([x for x in self.lines if x.startswith("sweep gather ")], [])
        # dry: nothing but the lock in the state dir except the cut file; the Guard raises on any write
        self.assertEqual(sorted(os.listdir(self.sd)), ["closed-by-hand.jsonl", "cut.json", "sweep-tick.lock"])
        self.assertIn("shadow=True", self.lines[-1])
        self.go({"1": row(4)}, events={"1": [{"event": "QA_PASSED", "ts": NOW, "entered": NOW, "written": NOW}]})
        self.assertIn("would_write=0 shadow=True", self.lines[-1])
        self.assertEqual(sweep_tick.ALLOWED, frozenset())
        # the cron line: unchanged without the flags, with them added
        out = []
        base = ["--print-cron", "--state-dir", "/s", "--checkout", "/c"]
        sweep_tick.main(base, out=out.append)
        plain = out[1]
        self.assertNotIn("--cut", plain)
        self.assertNotIn("--repo", plain)
        out.clear()
        sweep_tick.main(base + ["--cut", "/s/cut.json", "--repo", "/g r"], out=out.append)
        self.assertTrue(out[1].startswith(plain.split(" >> ")[0]))
        self.assertIn("--cut /s/cut.json --repo '/g r'", out[1])


if __name__ == "__main__":
    unittest.main()
