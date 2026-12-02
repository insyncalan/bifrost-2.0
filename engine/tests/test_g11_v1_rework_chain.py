"""G11 V1 rework chain, piece (a): the producer of the --prs json that tools/rework_tick.py reads. Fakes only: no live KV, GitHub, Dum-E or clock."""
import datetime
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger  # noqa: E402
import rework_prs as rp  # noqa: E402
import rework_tick as rt  # noqa: E402
import rework_tick_run as rtr  # noqa: E402

FIXED, OLD = "a" * 40, "b" * 40
GOOD = {"honesty": FIXED, "named_tests": FIXED, "affected_tests": FIXED}


def row(**kw):
    r = {"stage": 4, "stage_numbering": 2, "sub_state": "rework", "builder": "lead-a", "gh_state": {"pr": 7, "head_sha": FIXED},
         "rework_job": {"head": OLD, "lead": "lead-a", "opened_at": "t", "closed_at": None},
         "read_record": {"sha8": FIXED[:8], "verdict": "APPROVE", "by": "x", "commenter": "x", "at": 1}}
    r.update(kw)
    return r


EXTRA = {"pr_files": ["a.py"], "fix_files": ["a.py"], "proofs": GOOD}


class Producer(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.out = os.path.join(self.dir, "prs.json")

    def run_main(self, rows, extra=None, failed=None):
        args = ["--out", self.out]
        if extra is not None:
            ef = os.path.join(self.dir, "extra.json")
            with open(ef, "w") as f:
                json.dump(extra, f)
            args += ["--extra", ef]
        lines = []
        rc = rp.main(args, reader=lambda: (rows, failed or {}), out=lines.append)
        return rc, lines

    def test_the_prs_file_is_written_atomically_one_entry_per_pr(self):
        with open(self.out, "w") as f:
            f.write("OLD")
        rows = {"1": row(), "2": row(gh_state={"pr": 8, "head_sha": "c" * 40}, read_record={"sha8": "c" * 8, "verdict": "APPROVE"}), "3": row(sub_state="ready_to_merge")}
        rc, lines = self.run_main(rows, {"1": EXTRA, "2": dict(EXTRA, proofs={k: "c" * 40 for k in GOOD})})
        data = json.load(open(self.out))
        self.assertEqual((rc, sorted(data)), (0, ["1", "2"]))                        # one entry per PR at 4R, the row at 4 is no entry
        self.assertEqual(data["1"], dict(EXTRA, lead="lead-a", failed_head=OLD, fixed_head=FIXED, read_head=FIXED))
        self.assertEqual(os.listdir(self.dir).count("prs.json"), 1)
        self.assertEqual([n for n in os.listdir(self.dir) if n.endswith(".tmp")], [])
        out = rt.run_kv(type("S", (), {"rows": lambda s: rows, "failed_lines": lambda s: []})(), data)
        self.assertEqual(sorted(q["ticket"] for q in out["queue"]), ["1", "2"])   # the file is what rework_tick reads
        # the file is replaced in ONE rename: a rename that fails leaves the old file byte for byte and no temp file
        with open(self.out, "w") as f:
            f.write("OLD")
        with mock.patch("os.replace", side_effect=OSError("boom")):
            rc2, lines2 = self.run_main(rows, {"1": EXTRA})
        self.assertEqual((rc2, open(self.out).read(), [n for n in os.listdir(self.dir) if n.endswith(".tmp")]), (2, "OLD", []))
        self.assertTrue(any(x.startswith("NOT CHECKED") for x in lines2))

    def test_an_unread_pr_is_not_checked(self):
        rows = {"1": row(), "2": row(), "3": row(read_record=None)}
        rc, lines = self.run_main(rows, {"1": EXTRA}, failed={"9": "TimeoutError"})
        data = json.load(open(self.out))
        for t in ("2", "3", "9"):                                                     # no files and proofs / no read approval / key not read
            self.assertTrue(data[t]["not_checked"], t)
            self.assertFalse({"proofs", "fixed_head", "read_head"} & set(data[t]), t)
        self.assertNotIn("not_checked", data["1"])
        self.assertEqual(rc, 2)
        out = rt.run_kv(type("S", (), {"rows": lambda s: rows, "failed_lines": lambda s: []})(), data)
        self.assertEqual((sorted(q["ticket"] for q in out["queue"]), out["jobs"]), (["1"], []))   # 0 passes for an unread PR
        self.assertEqual(sorted(x["ticket"] for x in out["not_checked"]), ["2", "3"])


TICK_DOC = json.dumps({"queue": [{"ticket": "1"}, {"ticket": "2"}], "jobs": [{"ticket": "2"}], "not_checked": []})
NOW = datetime.datetime(2026, 12, 2, 21, 5, tzinfo=datetime.timezone(datetime.timedelta(hours=4)))
ROOT = os.path.join(HERE, "..", "..")
THIS = os.path.join(HERE, "test_g11_v1_rework_chain.py")


class Wrapper(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.calls = []

    def fake(self, prod=(0, "wrote\n"), tick=(0, TICK_DOC)):
        def run(cmd, timeout, env):
            self.calls.append(cmd)
            return prod if "rework_prs.py" in cmd[1] else tick
        return run

    def go(self, run, *extra):
        lines = []
        rc = rtr.main(["--state-dir", self.dir, "--checkout", "/co"] + list(extra), run=run, now=NOW, out=lines.append)
        return rc, lines

    def log(self):
        with open(os.path.join(self.dir, "rework-tick-runs.jsonl")) as f:
            return [json.loads(x) for x in f]

    def test_wrapper_runs_producer_then_tick_and_prints_one_summary(self):
        prs = os.path.join(self.dir, "rework-prs.json")
        rc, lines = self.go(self.fake(), "--extra", "/x/extra.json")
        self.assertEqual(rc, 0)
        self.assertEqual(lines, ["rework-tick-run 2026-12-02 21:05 mode=dry tickets=2 jobs=1 not_checked=0 exit=0"])
        self.assertEqual(self.calls, [["python3", "/co/tools/rework_prs.py", "--out", prs, "--extra", "/x/extra.json"],
                                      ["python3", "/co/tools/rework_tick.py", "--kv", "--prs", prs]])      # producer first, then the tick, dry
        self.assertEqual(self.log(), [{"ts": "2026-12-02 21:05", "mode": "dry", "rc": 0, "clean": True, "tickets": "2", "jobs": "1", "not_checked": "0"}])
        # a producer that did not run, or a tick with no output, is NOT CHECKED, exit 2, and the tick never ran after a dead producer
        self.calls.clear()
        rc, lines = self.go(self.fake(prod=(9, "boom")))
        self.assertEqual((rc, len(self.calls), lines[0].startswith("NOT CHECKED: rework run did not complete")), (2, 1, True))
        rc, lines = self.go(self.fake(tick=(0, "")))
        self.assertEqual((rc, lines[0].startswith("NOT CHECKED")), (2, True))
        self.assertEqual(self.log()[-1]["clean"], False)
        # the stop file: nothing runs, exit 0
        open(os.path.join(self.dir, "rework-tick.stop"), "w").close()
        self.calls.clear()
        rc, lines = self.go(self.fake())
        self.assertEqual((rc, self.calls, len(lines)), (0, [], 1))
        self.assertEqual(self.log()[-1]["mode"], "stopped")

    def test_honesty_check_passes_on_the_branch(self):
        """Only the new and changed files: no skip or expected failure marker, and the exact count of tests in this file."""
        pat = "@unittest\\.(sk" + "ip|expectedFailure)|\\bsk" + "ipTest\\(|\\bxf" + "ail\\b"
        for path in (THIS, os.path.join(ROOT, "tools", "rework_tick_run.py")):
            with open(path) as f:
                body = "\n".join(l for l in f.read().splitlines() if not l.lstrip().startswith("#"))
            self.assertIsNone(re.search(pat, body.replace(pat, "")), path)
        with open(THIS) as f:
            self.assertEqual(len(re.findall(r"(?m)^    def test_", f.read())), 5)


class Doc(unittest.TestCase):
    def test_dry_default_and_one_cron_line(self):
        lines = []
        self.assertEqual(rtr.main(["--print-cron", "--state-dir", "/s", "--checkout", "/co", "--python", "/py"], out=lines.append), 0)
        cron = [x for x in lines if not x.startswith("#")]
        self.assertEqual(len(cron), 1)
        self.assertTrue(cron[0].startswith("*/5 * * * * flock -n /s/rework-tick.cron.lock timeout -k 10 600 /py /co/tools/rework_tick_run.py"), cron[0])
        self.assertNotIn("--apply", " ".join(lines))
        with open(os.path.join(ROOT, "docs", "rework-tick-install.md")) as f:
            doc = f.read()
        self.assertIn("*/5 * * * *", doc)
        self.assertRegex(doc, r"--apply[^\n]*person[^\n]*3 clean dry runs")
        self.assertRegex(doc, r"(?s)--extra.*NOT CHECKED")
        self.assertIsNone(re.search(r"\b(Alan|Wanda|Jarvis|Romanoff|Hawkeye|Cap|Parker|Stark)\b", doc))


if __name__ == "__main__":
    unittest.main()
