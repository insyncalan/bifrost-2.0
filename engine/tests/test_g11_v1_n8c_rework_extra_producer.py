"""G11 V1 row N8c: the producer of the --extra file of the rework chain (tools/rework_jobs.py and the --auto-extra steps of tools/rework_tick_run.py). Fakes only."""
import datetime
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import rework_jobs as rj  # noqa: E402
import rework_tick_run as rtr  # noqa: E402
from bifrost import kv_ledger  # noqa: E402

FIXED, OLD = "a" * 40, "b" * 40
NOW = datetime.datetime(2026, 12, 3, 9, 5, tzinfo=datetime.timezone(datetime.timedelta(hours=4)))
TICK_DOC = json.dumps({"queue": [{"ticket": "1"}], "jobs": [], "not_checked": []})


def row(**kw):
    r = {"stage": 4, "stage_numbering": 2, "sub_state": "rework", "builder": "lead-a", "gh_state": {"pr": 7, "head_sha": FIXED},
         "rework_job": {"head": OLD, "lead": "lead-a", "opened_at": "t", "closed_at": None}}
    r.update(kw)
    return r


def slurp(p):
    with open(p) as f:
        return f.read()


class Jobs(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.out = os.path.join(self.dir, "jobs.json")

    def go(self, rows, failed=None):
        lines = []
        rc = rj.main(["--out", self.out], reader=lambda: (rows, failed or {}), out=lines.append)
        return rc, lines

    def test_writes_the_three_facts_of_each_4r_ticket(self):
        rows = {"2": row(gh_state={"pr": 9, "head_sha": "c" * 40}), "1": row(), "3": row(sub_state="ready_to_merge")}
        rc, lines = self.go(rows)
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(slurp(self.out)), {"1": {"pr": 7, "failed_head": OLD, "fixed_head": FIXED}, "2": {"pr": 9, "failed_head": OLD, "fixed_head": "c" * 40}})
        self.assertEqual(lines, ["rework-jobs entries=2 not_checked=0 written=%s" % os.path.abspath(self.out)])
        self.assertEqual([n for n in os.listdir(self.dir) if n != "jobs.json"], [])

    def test_a_ticket_with_an_unreadable_fact_is_left_out_and_listed(self):
        rows = {"1": row(), "2": row(gh_state={"head_sha": FIXED}), "3": row(gh_state={"pr": True, "head_sha": FIXED}),
                "4": row(gh_state={"pr": "7", "head_sha": FIXED}), "5": row(gh_state={"pr": 7.0, "head_sha": FIXED}),
                "6": row(gh_state={"pr": 7, "head_sha": "A" * 40}), "7": row(rework_job={"lead": "x"}), "8": row(rework_job={"head": "b" * 39})}
        rc, lines = self.go(rows)
        self.assertEqual((rc, sorted(json.loads(slurp(self.out)))), (2, ["1"]))
        self.assertEqual(lines[:-1], ["NOT CHECKED: ticket 2: no PR number in gh_state.pr", "NOT CHECKED: ticket 3: no PR number in gh_state.pr",
                                      "NOT CHECKED: ticket 4: no PR number in gh_state.pr", "NOT CHECKED: ticket 5: no PR number in gh_state.pr",
                                      "NOT CHECKED: ticket 6: no fixed head in gh_state.head_sha", "NOT CHECKED: ticket 7: no failed head in rework_job.head",
                                      "NOT CHECKED: ticket 8: no failed head in rework_job.head"])
        self.assertTrue(lines[-1].startswith("rework-jobs entries=1 not_checked=7 written="))
        rc, lines = self.go({"1": row()}, failed={"9": "TimeoutError"})      # a key whose read failed is never a pass
        self.assertEqual((rc, "NOT CHECKED: ticket 9: read of the ticket failed: TimeoutError" in lines), (2, True))
        self.assertEqual(sorted(json.loads(slurp(self.out))), ["1"])

    def test_an_unreadable_kv_is_one_line_exit_2_and_nothing_written(self):
        with open(self.out, "w") as f:
            f.write("OLD")
        for exc in (kv_ledger.NotChecked("down"), RuntimeError("x")):
            lines = []

            def reader(exc=exc):
                raise exc
            rc = rj.main(["--out", self.out], reader=reader, out=lines.append)
            self.assertEqual((rc, lines, slurp(self.out)), (2, ["NOT CHECKED: rework_jobs did not run (%s)" % type(exc).__name__], "OLD"))
        calls = []

        class FakeKV:
            failed = {}

            def rows(self):
                return {"1": row()}

            def close(self):
                calls.append("close")

            def __getattr__(self, name):
                def f(*a, **k):
                    calls.append(name)
                return f
        with mock.patch.object(kv_ledger, "open_live", return_value=FakeKV()):
            rc = rj.main(["--out", self.out], out=lambda s: None)
        self.assertEqual((rc, calls), (0, ["close"]))                      # the default reader only reads rows and closes: 0 write, move or notify calls


class Wrapper(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.calls = []
        self.jobs, self.extra = os.path.join(self.dir, "rework-jobs.json"), os.path.join(self.dir, "rework-extra.json")

    def fake(self, jobs=(0, "ok\n"), extra=(0, "ok\n"), write=True):
        def run(cmd, timeout, env):
            self.calls.append(cmd)
            name = os.path.basename(cmd[1])
            if name == "rework_prs.py":
                return 0, "wrote\n"
            if name == "rework_tick.py":
                return 0, TICK_DOC
            rc, text = jobs if name == "rework_jobs.py" else extra
            if (write or name == "rework_jobs.py") and rc in (0, 2):
                with open(self.jobs if name == "rework_jobs.py" else self.extra, "w") as f:
                    f.write("{}")
            return rc, text
        return run

    def go(self, run, *args):
        lines = []
        rc = rtr.main(["--state-dir", self.dir, "--checkout", "/co"] + list(args), run=run, now=NOW, out=lines.append)
        return rc, lines

    def test_auto_extra_runs_jobs_extra_prs_tick_in_order(self):
        for p in (self.jobs, self.extra):
            with open(p, "w") as f:
                f.write("STALE")
        seen = []

        def run(cmd, timeout, env):
            seen.append((os.path.basename(cmd[1]), timeout, os.path.exists(self.jobs) and slurp(self.jobs), os.path.exists(self.extra) and slurp(self.extra)))
            return self.fake()(cmd, timeout, env)
        rc, lines = self.go(run, "--auto-extra")
        prs = os.path.join(self.dir, "rework-prs.json")
        self.assertEqual((rc, lines), (0, ["rework-tick-run 2026-12-03 09:05 mode=dry tickets=1 jobs=0 not_checked=0 exit=0"]))
        self.assertEqual(self.calls, [["python3", "/co/tools/rework_jobs.py", "--out", self.jobs],
                                      ["python3", "/co/tools/rework_extra.py", "--jobs", self.jobs, "--out", self.extra],
                                      ["python3", "/co/tools/rework_prs.py", "--out", prs, "--extra", self.extra],
                                      ["python3", "/co/tools/rework_tick.py", "--kv", "--prs", prs]])
        self.assertEqual([s[1] for s in seen], [280] * 4)
        self.assertEqual((seen[0][2], seen[0][3]), (False, False))        # the old files were removed before the first step

    def test_without_the_flag_nothing_changes_and_both_sources_are_refused(self):
        rc, lines = self.go(self.fake())
        prs = os.path.join(self.dir, "rework-prs.json")
        self.assertEqual(rc, 0)
        self.assertEqual(self.calls, [["python3", "/co/tools/rework_prs.py", "--out", prs], ["python3", "/co/tools/rework_tick.py", "--kv", "--prs", prs]])
        self.assertEqual(lines, ["rework-tick-run 2026-12-03 09:05 mode=dry tickets=1 jobs=0 not_checked=0 exit=0"])
        self.calls.clear()
        rc, lines = self.go(self.fake(), "--auto-extra", "--extra", "/x/e.json")
        self.assertEqual((rc, lines, self.calls), (2, ["REFUSED: --auto-extra and --extra are two sources, give one"], []))

    def test_a_failed_extra_step_removes_the_file_and_the_tick_still_lists_not_checked(self):
        prs = os.path.join(self.dir, "rework-prs.json")
        # exit 2 with the file written: not fatal, the next step runs, the producer gets the file
        rc, lines = self.go(self.fake(jobs=(2, "x"), extra=(2, "y")), "--auto-extra")
        self.assertEqual((rc, len(self.calls), self.calls[2][-2:]), (0, 4, ["--extra", self.extra]))
        # extra step: another exit, no file, a raise, a timeout
        cases = [("exit 3", self.fake(extra=(3, "boom"))), ("no file", self.fake(extra=(0, "ok"), write=False))]

        def raiser(cmd, timeout, env):
            if os.path.basename(cmd[1]) == "rework_extra.py":
                self.calls.append(cmd)
                raise OSError("x")
            return self.fake()(cmd, timeout, env)
        cases.append(("raised", raiser))
        for label, run in cases:
            self.calls.clear()
            with open(self.extra, "w") as f:
                f.write("STALE")
            rc, lines = self.go(run, "--auto-extra")
            self.assertEqual(rc, 2, label)
            self.assertTrue(lines[0].startswith("NOT CHECKED: rework extra did not complete ("), (label, lines))
            self.assertFalse(os.path.exists(self.extra), label)
            self.assertEqual(self.calls[2], ["python3", "/co/tools/rework_prs.py", "--out", prs], label)      # no --extra
            self.assertEqual(os.path.basename(self.calls[3][1]), "rework_tick.py", label)                    # the tick still starts
            self.assertTrue(lines[-1].endswith("exit=2"), label)
        # the jobs step failed: the extra step does not run
        self.calls.clear()
        rc, lines = self.go(self.fake(jobs=(1, "boom")), "--auto-extra")
        self.assertEqual((rc, [os.path.basename(c[1]) for c in self.calls]), (2, ["rework_jobs.py", "rework_prs.py", "rework_tick.py"]))
        self.assertTrue(lines[0].startswith("NOT CHECKED: rework extra did not complete ("))


class Cron(unittest.TestCase):
    def test_print_cron_carries_auto_extra_only_when_given(self):
        def cron(*more):
            lines = []
            self.assertEqual(rtr.main(["--print-cron", "--state-dir", "/s", "--checkout", "/co", "--python", "/py"] + list(more), out=lines.append), 0)
            return [x for x in lines if not x.startswith("#")]
        plain, auto = cron(), cron("--auto-extra")
        self.assertEqual((len(plain), len(auto)), (1, 1))
        self.assertNotIn("--auto-extra", plain[0])
        self.assertIn("--checkout /co --auto-extra", auto[0])
        self.assertEqual(auto[0].replace(" --auto-extra", "", 1), plain[0])
        self.assertNotIn("--extra", auto[0].replace("--auto-extra", ""))
        self.assertNotIn("--apply", auto[0])
        self.assertIn("--extra /e.json", cron("--extra", "/e.json")[0])      # the old flag line is unchanged


class Hostile(unittest.TestCase):
    def test_bad_rows_and_output_are_not_checked_lines_and_interrupts_propagate(self):
        d = tempfile.mkdtemp()
        deep = cur = {}
        for _ in range(100):
            cur["n"] = {}
            cur = cur["n"]
        rows = {"1": row(gh_state="x"), "2": row(rework_job=[1]), "3": row(gh_state={"pr": float("nan"), "head_sha": FIXED}),
                "4": row(gh_state={"pr": 10 ** 400, "head_sha": FIXED}), "5": row(gh_state={"pr": 7, "head_sha": "\udcff" * 40}),
                "6": row(gh_state=deep), "7": "not a row", "8": row(), "9": row(gh_state={"pr": -3, "head_sha": FIXED})}
        lines = []
        out = os.path.join(d, "j.json")
        rc = rj.main(["--out", out], reader=lambda: (rows, {}), out=lines.append)
        self.assertEqual(rc, 2)
        self.assertEqual(sorted(json.loads(slurp(out))), ["8"])
        self.assertEqual(len([x for x in lines if x.startswith("NOT CHECKED: ticket ")]), 7)
        self.assertTrue(all("\n" not in x and "Traceback" not in x for x in lines))
        for exc in (KeyboardInterrupt, SystemExit):
            def reader(exc=exc):
                raise exc()
            with self.assertRaises(exc):
                rj.main(["--out", out], reader=reader, out=lambda s: None)
        # a step with 70 MB of output: capped, no crash
        sd = tempfile.mkdtemp()
        big = "x" * (70 * 1024 * 1024)
        calls = []

        def run(cmd, timeout, env):
            calls.append(os.path.basename(cmd[1]))
            if os.path.basename(cmd[1]) == "rework_tick.py":
                return 0, TICK_DOC
            if os.path.basename(cmd[1]) in ("rework_jobs.py", "rework_extra.py"):
                with open(os.path.join(sd, "rework-jobs.json" if "jobs" in cmd[1] else "rework-extra.json"), "w") as f:
                    f.write("{}")
            return 0, big
        out_lines = []
        rc = rtr.main(["--state-dir", sd, "--checkout", "/co", "--auto-extra"], run=run, now=NOW, out=out_lines.append)
        self.assertEqual((rc, calls[-1], len(out_lines)), (0, "rework_tick.py", 1))
        _, text, why = rtr.step(lambda c, t, e: (0, big), ["p", "q"])
        self.assertEqual((len(text), why), (rtr.OUT_MAX, None))
        for exc in (KeyboardInterrupt, SystemExit):
            def boom(cmd, timeout, env, exc=exc):
                raise exc()
            with self.assertRaises(exc):
                rtr.main(["--state-dir", tempfile.mkdtemp(), "--checkout", "/co", "--auto-extra"], run=boom, now=NOW, out=lambda s: None)


class Doc(unittest.TestCase):
    def test_install_doc_names_auto_extra_and_the_not_checked_readers(self):
        doc = slurp(os.path.join(ROOT, "docs", "rework-tick-install.md"))
        self.assertRegex(doc, r"(?m)^## The extra file")
        sec = doc.split("## The extra file", 1)[1].split("\n## ", 1)[0]
        self.assertIn("--auto-extra", sec)
        self.assertRegex(sec, r"(?s)body reader.*mirror.*NOT CHECKED")
        self.assertRegex(sec, r"(?s)every ticket stays NOT CHECKED")
        self.assertNotRegex(doc, r"Who makes the `--extra` file[^\n]*another row")
        self.assertRegex(doc, r"(?s)--extra.*NOT CHECKED")
        self.assertRegex(doc, r"--apply[^\n]*person[^\n]*3 clean dry runs")
        self.assertIsNone(re.search(r"\b(Alan|Wanda|Jarvis|Romanoff|Hawkeye|Cap|Parker|Stark)\b", doc))


if __name__ == "__main__":
    unittest.main()
