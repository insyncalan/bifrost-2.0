"""G11 V1 row 1966 (piece 1 of 3): tools/sweep_tick.py runs a REAL gather and verify when none is passed, in shadow report scope (nothing written, nothing sent)."""
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))
import sweep_tick  # noqa: E402
from bifrost import intake_check  # noqa: E402

NOW = 1000000
H = 3600


class Guard:
    def __init__(self):
        self.calls = []

    async def write(self, bucket, key, new, **kw):
        self.calls.append((key, new, kw))
        return 2


class Stub:
    """A stand-in for the opened KVLedger (rows, get, _run, guard, close)."""
    def __init__(self, rows):
        self.r, self.guard, self.b, self.by, self.log_path = rows, Guard(), object(), "sweep-tick", None

    def rows(self):
        return self.r

    def failed_lines(self):
        return []

    def get(self, t):
        return (self.r[t], 1) if t in self.r else None

    def _run(self, coro):
        return asyncio.run(coro)

    def close(self):
        pass


def row(stage, **kw):
    return {"stage": stage, "stage_numbering": 2, "entered": 1, "title": "t", **kw}


class Wiring(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.sd = self.td.name
        self.addCleanup(self.td.cleanup)
        self.lines = []

    def go(self, rows, *args, **kw):
        self.kv = Stub(rows)
        return sweep_tick.main(["--state-dir", self.sd, *args], opener=lambda by: self.kv, out=self.lines.append, now=NOW, env={}, **kw)

    def text(self):
        return "\n".join(self.lines)

    def test_default_gather_and_verify_are_not_the_none_lambdas(self):
        self.go({"1": row(0, entered=NOW)})
        self.assertNotIn("gather intake_check was not read", self.text())
        self.assertIn("NOT CHECKED: ticket 1: no verdict for intake_clean", self.text())      # read, but (a)(b)(c) have no bodies or board here: not a pass
        self.assertNotIn(" pass", self.text().replace("pass=0", ""))

    def test_a_gathered_ticket_has_one_report_line(self):
        self.go({"1": row(0, entered=NOW), "2": row(0, entered=NOW)}, "--verbose")
        mine = [ln for ln in self.lines if ln.startswith("sweep gather 1 ")]
        self.assertEqual(len(mine), 1, self.lines)
        self.assertIn("intake_check", mine[0])
        self.assertEqual(len([ln for ln in self.lines if ln.startswith("sweep gather 2 ")]), 1)

    def test_a_raising_gather_is_not_checked_and_the_run_continues(self):
        real = intake_check.kv_decide

        def boom(rows, bodies=None, board=None, tickets=None):
            if tickets == ["1"]:
                raise RuntimeError("boom")
            return real(rows, bodies, board, tickets)
        with mock.patch.object(intake_check, "kv_decide", boom):
            rc = self.go({"1": row(0, entered=NOW), "2": row(0, entered=NOW)}, "--verbose")
        self.assertEqual(rc, 2)
        self.assertEqual(self.lines.count("NOT CHECKED: ticket 1: gather raised RuntimeError"), 1)
        self.assertEqual(len([ln for ln in self.lines if ln.startswith("sweep gather 2 ")]), 1)
        self.assertEqual(len([ln for ln in self.lines if ln.startswith("sweep gather 1 ")]), 0)

    def test_shadow_scope_writes_nothing(self):
        rc = self.go({"1": row(0, entered=NOW)}, "--verbose")
        self.assertEqual(rc, 2)
        self.assertEqual(self.kv.guard.calls, [])
        self.assertEqual(os.listdir(self.sd), ["sweep-tick.lock"])
        self.assertTrue(any(ln.startswith("sweep gather 1 ") for ln in self.lines))      # the real gather ran
        self.assertIn("would_write=0 shadow=True", self.lines[-1])

    def test_gather_lines_print_only_with_verbose_so_the_output_stays_bounded(self):
        """Wanda 21:33, option B: the gather lines are verbose-only; the run's output keeps its bound (test_g11_sweep_tick L142 stays 120)."""
        self.go({"1": row(0, entered=NOW)})
        self.assertEqual([ln for ln in self.lines if ln.startswith("sweep gather ")], [])
        self.lines.clear()
        self.go({"1": row(0, entered=NOW)}, "--verbose")
        self.assertEqual(len([ln for ln in self.lines if ln.startswith("sweep gather ")]), 1)

    def test_honesty_check_passes_on_the_branch(self):
        env = dict(os.environ, GIT_CONFIG_COUNT="0")
        mb = subprocess.run(["git", "merge-base", "origin/main", "HEAD"], cwd=ROOT, env=env, capture_output=True, text=True)
        if mb.returncode != 0:      # no origin/main ref here (CI checkout): nothing to compare
            self.assertNotEqual(mb.returncode, 0)
            return
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "honesty_check.py"), "--repo", str(ROOT), "--base", mb.stdout.strip(), "--head", "HEAD"], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    # the facts the rungs read, and the ones no code can gather here
    def write_refs(self, obj):
        with open(os.path.join(self.sd, "branch-refs.json"), "w") as f:
            json.dump(obj, f)

    def test_branch_exists_is_read_from_the_pr_in_the_row_and_absence_is_not_read(self):      # name kept (test honesty); row 2129: the source is the refs copy; a branch in it = pass, absence = not read
        ev = {"1": [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW - H, "entered": NOW - H, "written": NOW - H}], "2": [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW - H, "entered": NOW - H, "written": NOW - H}]}
        self.go({"1": row(2, gh_state={"pr": 77}), "2": row(2)}, events=ev)      # no copy: both not read
        self.assertIn("sweep 1 stage 2 hour 1 rung branch_exists not checked", self.lines)
        self.assertIn("sweep 2 stage 2 hour 1 rung branch_exists not checked", self.lines)
        self.write_refs({"row-1": "a"})      # ticket 2 has no branch in the copy: absence is not read
        self.go({"1": row(2, gh_state={"pr": 77}), "2": row(2)}, events=ev)
        self.assertIn("sweep 1 stage 2 hour 1 rung branch_exists pass", self.lines)
        self.assertIn("sweep 2 stage 2 hour 1 rung branch_exists not checked", self.lines)
        self.assertNotIn("sweep 2 stage 2 hour 1 rung branch_exists fail", self.lines)
        self.assertIn("NOT CHECKED: ticket 2: gather branch_exists was not read: reason not known", self.lines)

    def test_a_rung_whose_fact_no_code_can_gather_is_not_read_never_a_pass(self):
        ev = {"1": [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW, "entered": NOW, "written": NOW}], "2": [{"event": "BUILD_EXIT_CHECKED", "ts": NOW, "entered": NOW, "written": NOW}], "3": [{"event": "QA_PASSED", "ts": NOW, "entered": NOW, "written": NOW}], "4": [{"event": "MERGED", "ts": NOW - H, "entered": NOW - H, "written": NOW - H}]}
        rc = self.go({"1": row(2), "2": row(3), "3": row(4), "4": row(5)}, events=ev)
        self.assertEqual(rc, 2)
        for t, g in (("1", "build_progress"), ("2", "checks"), ("4", "cut")):
            self.assertIn("NOT CHECKED: ticket %s: gather %s was not read: %s" % (t, g, "the cut has no tag" if g == "cut" else "reason not known"), self.lines)
        self.assertIn("pass=1 ", self.lines[-1])

    def branch_line(self, rw):
        ev = {"1": [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW - H, "entered": NOW - H, "written": NOW - H}]}
        self.write_refs({"row-1": "a"})
        self.lines.clear()
        self.go({"1": rw}, events=ev)
        return [x for x in self.lines if "rung branch_exists" in x]

    def test_the_top_level_pr_of_the_row_is_read_and_only_a_whole_number_above_0(self):      # reader finding 21:47; the branch is in the copy
        P = ["sweep 1 stage 2 hour 1 rung branch_exists pass"]
        N = ["sweep 1 stage 2 hour 1 rung branch_exists not checked"]
        self.assertEqual(self.branch_line(row(2, pr=88)), P)
        self.assertEqual(self.branch_line(row(2, pr=88, gh_state={"pr": 88}, live_gates={"pr": 88})), P)
        for bad in (True, False, 0, -3, 88.0, "88", [88]):
            self.assertEqual(self.branch_line(row(2, pr=bad)), N, repr(bad))      # malformed PR value: not read
        self.assertEqual(self.branch_line(row(2, pr=None)), P)      # only change: None = no PR in the row, and the branch is in the copy (before, no PR = not read)

    def test_a_pr_the_row_names_twice_with_two_numbers_is_not_read(self):      # Hawkeye 21:47: {pr: 88, gh_state: {pr: 77}} was a false pass on 77
        off = ["sweep 1 stage 2 hour 1 rung branch_exists not checked"]
        self.assertEqual(self.branch_line(row(2, pr=88, gh_state={"pr": 77})), off)
        self.assertEqual(self.branch_line(row(2, pr=88, live_gates={"pr": 77})), off)
        self.assertEqual(self.branch_line(row(2, gh_state={"pr": 77}, live_gates={"pr": 78})), off)
        self.assertEqual(self.branch_line(row(2, pr=88, gh_state={"pr": 88}, live_gates={"pr": 77})), off)

if __name__ == "__main__":
    unittest.main()
