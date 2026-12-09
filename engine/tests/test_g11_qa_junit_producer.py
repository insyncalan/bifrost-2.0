"""Row 2290 (AP1-AP6): tools/junit_producer_cron.py, the producer of FACTS/<ref>-<head8>/junit.xml for stage 2 heads.
No network, no gh, no crontab: the dume and gate calls are a recording fake; the clone test uses a real local git repo as the mirror."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import junit_producer_cron as q  # noqa: E402

H1, H2, H3 = "a" * 40, "b" * 40, "c" * 40
BASE = "d" * 40
BODY = "Definition of done\nDoD-1 | AP1: x | engine/tests/test_x.py::test_one\nDoD-2 | AP2: y | engine/tests/test_x.py::test_two\nDoD-3 | AP3: z | engine/tests/test_x.py::test_one\n"
SECRETS = ("TOKEN", "SECRET", "KEY", "PASSWORD", "GH_", "GITHUB")


def row(pr, head, **kw):
    r = {"stage_numbering": 2, "stage": 2, "pr": pr, "gh_state": {"head_sha": head}}
    r.update(kw)
    return r


class Args:
    def __init__(self, runs, mirror, apply=True, bodies_map=None):
        self.runs, self.mirror, self.apply = runs, mirror, apply
        self.bodies_map = bodies_map if bodies_map is not None else {}


class Fake:
    """records every call; answers like dume, git rev-parse and the gate; `gate` decides what the gate call does."""
    def __init__(self, runs, gate=None, fetch_rc=0, have_head=True):
        self.runs, self.gate, self.fetch_rc, self.have_head = runs, gate, fetch_rc, have_head
        self.calls, self.env = [], None

    def __call__(self, argv, timeout, env=None):
        self.calls.append((list(argv), timeout, env))
        if argv[0] == "dume":
            return self.fetch_rc, ""
        if argv[0] == "bash":
            self.env = env
            return self.gate(argv) if self.gate else 0, ""
        if "cat-file" in argv:
            return (0 if self.have_head else 1), ""
        if "rev-parse" in argv:
            return 0, BASE + "\n"
        return 0, ""

    def names(self):
        return [c[0][0] if c[0][0] != "git" else "git" for c in self.calls]


def writes_junit(runs, ref, head, half=False):
    def gate(argv):
        d = Path(runs) / "facts" / ("%s-%s" % (ref, head[:8]))
        d.mkdir(parents=True, exist_ok=True)
        (d / ("junit.xml.tmp" if half else "junit.xml")).write_text("<testsuite/>")
        return 0
    return gate


class Producer(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.runs = os.path.join(t.name, "qa-runs")
        self.mirror = os.path.join(t.name, "mirror")
        self.out = []
        self.tmp = t.name

    def tick(self, rows, fake, bodies=None, apply=True):
        a = Args(self.runs, self.mirror, apply, {k: BODY for k in rows} if bodies is None else bodies)
        os.makedirs(os.path.join(self.mirror, q.MIRROR_REPO), exist_ok=True)
        return q.tick(a, rows, self.out.append, fake)

    def leftovers(self):
        w = Path(self.runs) / "work"
        return sorted(p.name for p in w.iterdir()) if w.exists() else []

    def test_the_cron_line_is_printed_and_nothing_runs_without_apply(self):
        class A:
            state_dir, python, checkout, logs_dir, bodies, runs, mirror = "/s", "python3", "/c", None, "/s/bodies.json", None, None
        lines = q.cron_line(A)
        cron = [x for x in lines if not x.startswith("#")]
        self.assertEqual(len(cron), 1)
        self.assertTrue(cron[0].startswith("17,47 * * * * flock -n /s/junit-producer-cron.lock timeout "), cron[0])
        self.assertNotIn("--apply", cron[0])
        # the printing path touches no crontab and runs nothing
        calls = []
        out = []
        rc = q.main(["--print-cron", "--state-dir", "/s"], out=out.append, run=lambda *a, **k: calls.append(a) or (0, ""))
        self.assertEqual((rc, calls), (0, []))
        self.assertEqual(len([x for x in out if not x.startswith("#")]), 1)
        # a dry tick says what it would run and runs nothing at all
        fake = Fake(self.runs)
        rc = self.tick({"1": row(5, H1)}, fake, apply=False)
        self.assertEqual((rc, fake.calls), (0, []))
        self.assertTrue(any(x.startswith("dry: would fetch pull/5/head") for x in self.out), self.out)
        self.assertFalse(os.path.exists(os.path.join(self.runs, "named")))

    def test_every_run_goes_through_loadgate_70_and_stops_over_it(self):
        fake = Fake(self.runs, gate=writes_junit(self.runs, "5", H1))
        self.assertEqual(self.tick({"1": row(5, H1)}, fake), 0)
        gates = [c[0] for c in fake.calls if c[0][0] == "bash"]
        self.assertEqual(len(gates), 1)
        g = gates[0]
        self.assertTrue(g[1].endswith("loadgate.sh"))
        self.assertEqual(g[2:4], ["-p", "70"])
        self.assertTrue(g.index("timeout") < g.index(next(x for x in g if x.endswith("qa_run.sh"))), "qa_run.sh runs behind the gate")
        self.out.clear()
        over = Fake(self.runs, gate=lambda argv: 75)
        self.assertEqual(self.tick({"2": row(6, H2)}, over), 0)
        self.assertEqual(len([x for x in self.out if x.startswith("NOT STARTED")]), 1, self.out)
        self.assertFalse(os.path.exists(os.path.join(self.runs, "facts", "6-" + H2[:8], "junit.xml")))

    def test_one_row_per_tick_and_a_finished_head_is_skipped(self):
        done = Path(self.runs) / "facts" / ("5-" + H1[:8])
        done.mkdir(parents=True)
        (done / "junit.xml").write_text("<testsuite/>")
        rows = {"10": row(5, H1), "11": row(6, H2), "12": row(7, H3)}
        fake = Fake(self.runs, gate=writes_junit(self.runs, "6", H2))
        self.assertEqual(self.tick(rows, fake), 0)
        self.assertEqual(len([c for c in fake.calls if c[0][0] == "bash"]), 1)
        self.assertEqual([c[0][3] for c in fake.calls if c[0][0] == "dume"], ["pull/6/head"])
        self.assertIn("candidates=2 run=1 left=1", self.out)
        # three unfinished candidates: 1 run, 2 left
        self.out.clear()
        fake2 = Fake(self.runs, gate=lambda argv: 75)
        shutil_rm = Path(self.runs) / "facts"
        for p in shutil_rm.glob("*/junit.xml"):
            p.unlink()
        self.tick(rows, fake2)
        self.assertIn("candidates=3 run=1 left=2", self.out)
        self.assertEqual(len([c for c in fake2.calls if c[0][0] == "bash"]), 1)

    def test_the_clone_comes_from_the_mirror_and_is_always_removed(self):
        mir = os.path.join(self.mirror, q.MIRROR_REPO)
        src = os.path.join(self.tmp, "src")
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@e.x", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@e.x")

        def git(*a, cwd=None):
            return subprocess.run(["git"] + list(a), cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout.strip()
        os.makedirs(src)
        git("init", "-q", "-b", "main", cwd=src)
        for i in range(3):
            Path(src, "f.txt").write_text(str(i))
            git("add", ".", cwd=src)
            git("commit", "-qm", "c%d" % i, cwd=src)
        head = git("rev-parse", "HEAD~1", cwd=src)
        main = git("rev-parse", "HEAD", cwd=src)
        os.makedirs(self.mirror)
        git("init", "-q", "--bare", mir)
        git("fetch", "-q", src, "+main:refs/mirror/heads/main", "+%s:refs/mirror/pull/9" % head, cwd=mir)
        seen = {}

        def real(argv, timeout, env=None):
            if argv[0] == "dume":
                seen["fetch"] = list(argv)
                return 0, ""
            if argv[0] == "bash":
                work = argv[argv.index("--repo") + 1]
                seen["depth1"] = git("rev-list", "--count", "HEAD", cwd=work)
                seen["head"] = git("rev-parse", "HEAD", cwd=work)
                seen["order"] = [c for c in order]
                return seen["rc"], ""
            order.append(argv[0])
            return q.real_run(argv, timeout, env)
        order = []
        for name, rc in (("pass", 0), ("fail", 1), ("timeout", 124)):
            seen["rc"] = rc
            self.out.clear()
            self.assertIn(self.tick({"1": row(9, head)}, real), (0, 2), name)
            self.assertEqual(seen["fetch"], ["dume", "git", "fetch", "pull/9/head", "--sha", head], name)
            self.assertEqual(seen["head"], head, name)
            self.assertEqual(seen["depth1"], "1", name)
            self.assertEqual(self.leftovers(), [], name)
        self.assertNotIn("gh", [c[0] for c in order])
        # a failed fetch: head not in the mirror, nothing runs, no clone
        bad = Fake(self.runs, fetch_rc=1)
        self.out.clear()
        self.assertEqual(self.tick({"1": row(9, head)}, bad), 2)
        self.assertEqual(len([x for x in self.out if x.startswith(q.NOT_IN_MIRROR)]), 1, self.out)
        self.assertFalse([c for c in bad.calls if c[0][0] == "bash"])
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(main, git("rev-parse", "refs/mirror/heads/main", cwd=mir))

    def test_the_output_is_named_like_build_results_reads_it_and_never_half(self):
        fake = Fake(self.runs, gate=writes_junit(self.runs, "5", H1))
        self.assertEqual(self.tick({"1": row(5, H1)}, fake), 0)
        self.assertTrue(os.path.isfile(os.path.join(self.runs, "facts", "5-" + H1[:8], "junit.xml")))
        self.assertEqual(Path(self.runs, "named", "5.txt").read_text().splitlines(), ["tests/test_x.py::test_one", "tests/test_x.py::test_two"])
        a = [c[0] for c in fake.calls if c[0][0] == "bash"][0]
        self.assertEqual((a[a.index("--head") + 1], a[a.index("--base") + 1]), (H1, BASE))
        # a branch-only row is named row-<N>
        self.assertEqual(q.ref_of("77", {"gh_state": {"head_sha": H2}, "branch": "row-77"}), ("row-77", None, H2))
        # a half file and a timed out run leave no junit.xml and say NOT CHECKED with the reason
        for ticket, gate, why in (("2", writes_junit(self.runs, "6", H2, half=True), "no junit.xml"), ("3", lambda argv: 124, "timed out")):
            pr, head = (6, H2) if ticket == "2" else (7, H3)
            self.out.clear()
            self.assertEqual(self.tick({ticket: row(pr, head)}, Fake(self.runs, gate=gate)), 2)
            self.assertTrue(any(x.startswith("NOT CHECKED") and why in x for x in self.out), self.out)
            d = Path(self.runs, "facts", "%d-%s" % (pr, head[:8]))
            self.assertEqual(sorted(p.name for p in d.iterdir()) if d.exists() else [], [])

    def test_the_test_code_runs_with_a_clean_environment_and_a_bad_row_is_refused(self):
        saved = dict(os.environ)
        os.environ.update({"GITHUB_TOKEN": "x", "GH_TOKEN": "y", "MY_SECRET": "z", "AWS_SECRET_ACCESS_KEY": "k"})
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(saved)))
        fake = Fake(self.runs, gate=writes_junit(self.runs, "5", H1))
        self.tick({"1": row(5, H1)}, fake)
        env = fake.env
        self.assertTrue(set(env) <= {"PATH", "HOME", "QA_RUNS"}, sorted(env))
        self.assertFalse([k for k in env if any(s in k.upper() for s in SECRETS)])
        g = [c for c in fake.calls if c[0][0] == "bash"][0]
        self.assertEqual(g[1], q.RUN_TIMEOUT + 60)
        self.assertEqual(q.RUN_TIMEOUT, 900)
        self.assertIn("900", g[0])
        # two refusals: a branch that is not row-<N>, a head that is not 40 hex
        with self.assertRaises(q.Refused):
            q.ref_of("1", row(5, H1, branch="row-2"))
        with self.assertRaises(q.Refused):
            q.ref_of("1", row(5, "abc"))
        fake2 = Fake(self.runs)
        self.out.clear()
        self.assertEqual(self.tick({"1": row(5, "abc"), "2": row(6, H2, branch="other")}, fake2), 0)
        self.assertEqual(len([x for x in self.out if x.startswith("REFUSED")]), 2, self.out)
        self.assertFalse([c for c in fake2.calls if c[0][0] in ("bash", "dume")])


if __name__ == "__main__":
    unittest.main()
