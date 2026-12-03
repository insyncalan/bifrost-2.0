"""G11 V1 rework chain, piece (a): the producer of the --prs json that tools/rework_tick.py reads. Fakes only: no live KV, GitHub, Dum-E or clock."""
import datetime
import json
import os
import fcntl
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

def slurp(p):
    with open(p) as f:
        return f.read()


HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import rework_prs as rp  # noqa: E402
import rework_tick as rt  # noqa: E402
import rework_tick_run as rtr  # noqa: E402

FIXED, OLD = "a" * 40, "b" * 40
GOOD = {"honesty": FIXED, "named_tests": FIXED, "affected_tests": FIXED}


def row(**kw):
    r = {"stage": 4, "stage_numbering": 2, "sub_state": "rework", "builder": "lead-a", "gh_state": {"pr": 7, "head_sha": FIXED},
         "rework_job": {"head": OLD, "lead": "lead-a", "opened_at": "t", "closed_at": None},
         "read_record": {"sha8": FIXED[:8], "head": FIXED, "verdict": "APPROVE", "by": "x", "commenter": "x", "at": 1}}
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
        rows = {"1": row(), "2": row(gh_state={"pr": 8, "head_sha": "c" * 40}, read_record={"sha8": "c" * 8, "head": "c" * 40, "verdict": "APPROVE", "by": "x", "commenter": "x", "at": 1}), "3": row(sub_state="ready_to_merge")}
        rc, lines = self.run_main(rows, {"1": EXTRA, "2": dict(EXTRA, proofs={k: "c" * 40 for k in GOOD})})
        data = json.loads(slurp(self.out))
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
        self.assertEqual((rc2, slurp(self.out), [n for n in os.listdir(self.dir) if n.endswith(".tmp")]), (2, "OLD", []))
        self.assertTrue(any(x.startswith("NOT CHECKED") for x in lines2))

    def test_an_unread_pr_is_not_checked(self):
        rows = {"1": row(), "2": row(), "3": row(read_record=None)}
        rc, lines = self.run_main(rows, {"1": EXTRA}, failed={"9": "TimeoutError"})
        data = json.loads(slurp(self.out))
        for t in ("2", "3", "9"):                                                     # no files and proofs / no read approval / key not read
            self.assertTrue(data[t]["not_checked"], t)
            self.assertFalse({"proofs", "fixed_head", "read_head"} & set(data[t]), t)
        self.assertNotIn("not_checked", data["1"])
        self.assertEqual(rc, 2)
        out = rt.run_kv(type("S", (), {"rows": lambda s: rows, "failed_lines": lambda s: []})(), data)
        self.assertEqual((sorted(q["ticket"] for q in out["queue"]), out["jobs"]), (["1"], []))   # 0 passes for an unread PR
        self.assertEqual(sorted(x["ticket"] for x in out["not_checked"]), ["2", "3"])


class ProducerEdges(unittest.TestCase):
    """the review points of piece (a): --extra values and file, the did-not-run line, the lead and the read record"""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.out = os.path.join(self.dir, "prs.json")

    def run_args(self, rows, extra_path=None, failed=None):
        args = ["--out", self.out] + (["--extra", extra_path] if extra_path else [])
        lines = []
        rc = rp.main(args, reader=lambda: (rows, failed or {}), out=lines.append)
        return rc, lines

    def extra_file(self, text):
        p = os.path.join(self.dir, "extra.json")
        with open(p, "w") as f:
            f.write(text)
        return p

    def test_extra_values_must_have_the_right_shape(self):
        bad = {"1": dict(EXTRA, pr_files="a.py"), "2": dict(EXTRA, fix_files=[1]), "3": dict(EXTRA, proofs=["x"]), "4": "text", "5": dict(EXTRA, pr_files=[None])}
        rows = {t: row() for t in bad}
        rc, lines = self.run_args(rows, self.extra_file(json.dumps(bad)))
        data = json.loads(slurp(self.out))
        self.assertEqual(rc, 2)
        for t in bad:
            self.assertTrue(data[t]["not_checked"], t)
            self.assertFalse({"pr_files", "fix_files", "proofs", "fixed_head"} & set(data[t]), t)
        self.assertEqual(rp.entry(row(), EXTRA)["proofs"], GOOD)                      # the good shape still passes

    def test_a_bad_extra_file_is_the_did_not_run_line_and_writes_nothing(self):
        fifo = os.path.join(self.dir, "fifo")
        os.mkfifo(fifo)
        cases = {"missing": os.path.join(self.dir, "none.json"), "not an object": self.extra_file("[1]"), "not json": self.extra_file("{"),
                 "too deep": self.extra_file("[" * 100000), "fifo": fifo}
        for name, path in cases.items():
            rc, lines = self.run_args({"1": row()}, path)
            self.assertEqual((rc, os.path.exists(self.out)), (2, False), name)
            self.assertEqual(len(lines), 1, name)
            self.assertTrue(lines[0].startswith("NOT CHECKED: rework_prs did not run ("), (name, lines))

    def test_the_kv_that_cannot_be_read_is_the_did_not_run_line(self):
        def boom():
            raise rp.kv_ledger.NotChecked("no KV")
        lines = []
        self.assertEqual(rp.main(["--out", self.out], reader=boom, out=lines.append), 2)
        self.assertEqual(lines, ["NOT CHECKED: rework_prs did not run (NotChecked)"])
        self.assertFalse(os.path.exists(self.out))

    def test_the_lead_is_the_job_lead_else_the_builder(self):
        self.assertEqual(rp.entry(row(), EXTRA)["lead"], "lead-a")
        self.assertEqual(rp.entry(row(builder="lead-b", rework_job={"head": OLD, "lead": "lead-c"}), EXTRA)["lead"], "lead-c")      # the job lead wins
        self.assertEqual(rp.entry(row(builder="lead-b", rework_job={"head": OLD}), EXTRA)["lead"], "lead-b")                       # no job lead: the builder
        self.assertIsNone(rp.entry(row(builder=None, rework_job={"head": OLD}), EXTRA)["lead"])

    def test_only_an_approve_of_the_fixed_head_is_a_read(self):
        for name, rr in {"other sha8": {"sha8": OLD[:8], "verdict": "APPROVE"}, "changes": {"sha8": FIXED[:8], "verdict": "CHANGES"}, "no verdict": {"sha8": FIXED[:8]}}.items():
            e = rp.entry(row(read_record=rr), EXTRA)
            self.assertEqual(e["not_checked"], ["no read approval of the head in read_record"], name)
            self.assertNotIn("read_head", e, name)
        self.assertEqual(rp.entry(row(), EXTRA)["read_head"], FIXED)

    def test_a_read_that_the_live_gate_refuses_is_no_read_head(self):
        """the same rule as live_gates._read: a relay, a bot, a None or a bidi-letter, confusable or control-char signer, the row owner and the author never give a read head"""
        def rec(by):
            return {"sha8": FIXED[:8], "head": FIXED, "verdict": "APPROVE", "by": by, "commenter": by, "at": 1}
        cases = {"dume": rec("dume"), "bot": rec("insyncalan[bot]"), "relay": rec("insyncalan"), "none": rec(None), "bidi letters": rec("\u05d0bc"), "confusable": rec("al\u0430ce"), "control": rec("al\nce"), "zwsp only": rec("\u200b"),
                 "owner": rec("own-er"), "author": rec("lead-a"), "commenter bidi": dict(rec("reader"), commenter="re\u05d0der")}
        for name, rr in cases.items():
            e = rp.entry(row(read_record=rr, owner="own-er"), EXTRA)
            self.assertEqual(e.get("not_checked"), ["no read approval of the head in read_record"], name)
            self.assertNotIn("read_head", e, name)
        good = rp.entry(row(read_record=rec("reader"), owner="own-er"), EXTRA)           # a genuine non-author reader still counts
        self.assertEqual(good["read_head"], FIXED)

    def test_the_read_rule_is_live_gates_own(self):
        rr = {"sha8": FIXED[:8], "verdict": "APPROVE", "by": "reader", "commenter": "reader", "at": 1}
        with mock.patch.object(rp.live_gates, "_read", return_value=("not checked", "x")) as m:
            self.assertEqual(rp.entry(row(read_record=rr), EXTRA)["not_checked"], ["no read approval of the head in read_record"])
        self.assertTrue(m.called)

    def test_an_unexpected_error_is_the_did_not_run_line(self):
        for exc in (KeyError("k"), RuntimeError("r"), MemoryError()):
            lines = []
            with mock.patch.object(rp, "build", side_effect=exc):
                rc = rp.main(["--out", self.out], reader=lambda: ({}, {}), out=lines.append)
            self.assertEqual((rc, lines, os.path.exists(self.out)), (2, ["NOT CHECKED: rework_prs did not run (%s)" % type(exc).__name__], False))
        lines = []
        rc = rp.main(["--out", self.out], reader=lambda: (_ for _ in ()).throw(KeyError("k")), out=lines.append)
        self.assertEqual((rc, lines), (2, ["NOT CHECKED: rework_prs did not run (KeyError)"]))

    def test_the_written_path_is_one_safe_line(self):
        lines = []
        out = os.path.join(self.dir, "a\nNOT CHECKED forged\x1b.json")
        rc = rp.main(["--out", out], reader=lambda: ({}, {}), out=lines.append)
        self.assertEqual(rc, 0)
        self.assertEqual(len(lines), 1)
        self.assertEqual(len(lines[0].splitlines()), 1)
        self.assertNotIn("\x1b", lines[0])

    def test_nan_and_infinity_in_proofs_are_not_checked(self):
        for bad in (float("nan"), float("inf"), float("-inf")):
            e = rp.entry(row(), dict(EXTRA, proofs=dict(GOOD, x=bad)))
            self.assertTrue(e.get("not_checked"), bad)
            self.assertNotIn("proofs", e)
        rc, lines = self.run_args({"1": row()}, self.extra_file('{"1": {"pr_files": [], "fix_files": [], "proofs": {"x": NaN}}}'))
        self.assertEqual(rc, 2)
        self.assertNotIn("NaN", slurp(self.out) if os.path.exists(self.out) else "")


TICK_DOC = json.dumps({"queue": [{"ticket": "1"}, {"ticket": "2"}], "jobs": [{"ticket": "2"}], "not_checked": []})
NOW = datetime.datetime(2026, 12, 2, 21, 5, tzinfo=datetime.timezone(datetime.timedelta(hours=4)))
ROOT = os.path.join(HERE, "..", "..")
THIS = os.path.join(HERE, "test_g11_v1_rework_chain.py")
REQUIRED_TESTS = {
    "test_the_prs_file_is_written_atomically_one_entry_per_pr", "test_an_unread_pr_is_not_checked",
    "test_extra_values_must_have_the_right_shape", "test_a_bad_extra_file_is_the_did_not_run_line_and_writes_nothing",
    "test_the_kv_that_cannot_be_read_is_the_did_not_run_line", "test_the_lead_is_the_job_lead_else_the_builder", "test_only_an_approve_of_the_fixed_head_is_a_read",
    "test_wrapper_runs_producer_then_tick_and_prints_one_summary", "test_honesty_check_passes_on_the_branch", "test_dry_default_and_one_cron_line",
    "test_a_stale_prs_file_is_removed_before_the_producer_runs", "test_a_prs_file_that_cannot_be_removed_is_not_checked", "test_a_busy_lock_starts_nothing",
    "test_a_lock_that_is_not_usable_is_not_checked", "test_a_run_log_that_cannot_be_written_is_not_checked", "test_a_timeout_or_a_raise_in_a_step_is_not_checked",
    "test_the_tick_exit_codes_and_unreadable_counts", "test_a_state_dir_that_is_not_a_folder_is_refused", "test_apply_is_never_passed_to_the_tick",
    "test_the_output_of_a_step_is_capped_to_out_max", "test_counts_reads_the_summary_among_other_lines", "test_relative_paths_are_made_absolute_for_the_cron_line",
}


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
        """Only the new and changed files: no skip or expected failure marker, and the named tests of this file are still there."""
        pat = "@unittest\\.(sk" + "ip|expectedFailure)|\\bsk" + "ipTest\\(|\\bxf" + "ail\\b"
        for path in (THIS, os.path.join(ROOT, "tools", "rework_tick_run.py")):
            with open(path) as f:
                body = "\n".join(l for l in f.read().splitlines() if not l.lstrip().startswith("#"))
            self.assertIsNone(re.search(pat, body.replace(pat, "")), path)
        # not a count of the file: another piece (#776) adds tests to ITS OWN file and a count of all the methods here would break; the names this file must keep are a subset
        with open(THIS) as f:
            names = set(re.findall(r"(?m)^    def (test_\w+)", f.read()))
        self.assertLessEqual(REQUIRED_TESTS, names)

    def test_a_stale_prs_file_is_removed_before_the_producer_runs(self):
        prs = os.path.join(self.dir, "rework-prs.json")
        with open(prs, "w") as f:
            f.write("STALE")
        rc, lines = self.go(self.fake(prod=(2, "none written")))           # the producer exits 2 and writes nothing: the stale file must not stand in
        self.assertEqual((rc, os.path.exists(prs), len(self.calls)), (2, False, 1))
        self.assertIn("rework_prs.py exit 2, no prs file", lines[0])

    def test_a_prs_file_that_cannot_be_removed_is_not_checked(self):
        os.mkdir(os.path.join(self.dir, "rework-prs.json"))                # a folder cannot be unlinked
        rc, lines = self.go(self.fake())
        self.assertEqual((rc, self.calls), (2, []))
        self.assertTrue(lines[0].startswith("NOT CHECKED: rework run did not complete (old prs file not removable: "), lines)
        self.assertIn("tickets=- jobs=- not_checked=- exit=2", lines[1])

    def test_a_busy_lock_starts_nothing(self):
        with open(os.path.join(self.dir, "rework-tick.lock"), "w") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            rc, lines = self.go(self.fake())
        self.assertEqual((rc, self.calls, lines), (0, [], ["rework-tick-run busy: another run holds the lock, nothing done"]))
        self.assertFalse(os.path.exists(os.path.join(self.dir, "rework-tick-runs.jsonl")))

    def test_a_lock_that_is_not_usable_is_not_checked(self):
        os.mkdir(os.path.join(self.dir, "rework-tick.lock"))
        rc, lines = self.go(self.fake())
        self.assertEqual((rc, self.calls), (2, []))
        self.assertTrue(lines[0].startswith("NOT CHECKED: rework run did not complete (lock file not usable: "), lines)
        self.assertEqual(self.log()[-1]["clean"], False)

    def test_a_run_log_that_cannot_be_written_is_not_checked(self):
        log = os.path.join(self.dir, "rework-tick-runs.jsonl")
        os.mkdir(log)
        rc, lines = self.go(self.fake())
        self.assertEqual(rc, 2)                                            # the tick said 0, the run is still NOT CHECKED
        self.assertEqual(lines[-1], "NOT CHECKED: run log %s not written" % log)
        open(os.path.join(self.dir, "rework-tick.stop"), "w").close()
        rc, lines = self.go(self.fake())                                   # the stop file path too
        self.assertEqual((rc, lines[-1]), (2, "NOT CHECKED: run log %s not written" % log))

    def test_a_timeout_or_a_raise_in_a_step_is_not_checked(self):
        def tmo(cmd, timeout, env):
            self.calls.append(cmd)
            raise subprocess.TimeoutExpired(cmd, timeout)

        def boom(cmd, timeout, env):
            self.calls.append(cmd)
            raise OSError("no python")
        rc, lines = self.go(tmo)
        self.assertEqual((rc, len(self.calls)), (2, 1))
        self.assertEqual(lines[0], "NOT CHECKED: rework run did not complete (rework_prs.py timeout after 280 s)")
        self.calls.clear()
        rc, lines = self.go(boom)
        self.assertEqual((rc, len(self.calls)), (2, 1))
        self.assertEqual(lines[0], "NOT CHECKED: rework run did not complete (rework_prs.py raised OSError)")
        self.calls.clear()

        def tick_tmo(cmd, timeout, env):                                  # the producer is fine, the tick raises
            self.calls.append(cmd)
            if "rework_prs.py" in cmd[1]:
                return 0, "wrote"
            raise RuntimeError("x")
        rc, lines = self.go(tick_tmo)
        self.assertEqual((rc, len(self.calls), lines[0]), (2, 2, "NOT CHECKED: rework run did not complete (rework_tick.py raised RuntimeError)"))
        self.assertEqual(self.log()[-1]["clean"], False)

    def test_the_tick_exit_codes_and_unreadable_counts(self):
        rc, lines = self.go(self.fake(tick=(2, TICK_DOC)))                # exit 2 = some ticket NOT CHECKED: counts shown, exit 2, no failure line
        self.assertEqual((rc, lines), (2, ["rework-tick-run 2026-12-02 21:05 mode=dry tickets=2 jobs=1 not_checked=0 exit=2"]))
        self.assertEqual(self.log()[-1]["clean"], False)
        rc, lines = self.go(self.fake(tick=(1, TICK_DOC)))                # any other exit is NOT CHECKED and the counts are not read
        self.assertEqual(rc, 2)
        self.assertEqual(lines[0], "NOT CHECKED: rework run did not complete (rework_tick.py exit 1)")
        self.assertIn("tickets=- jobs=- not_checked=- exit=2", lines[1])
        rc, lines = self.go(self.fake(tick=(0, "no json here")))
        self.assertEqual(lines[0], "NOT CHECKED: rework run did not complete (rework_tick.py output not readable)")
        self.assertIn("tickets=- jobs=- not_checked=- exit=2", lines[1])
        self.assertEqual(rtr.counts(json.dumps({"queue": [], "jobs": "x", "not_checked": []})), ("-", "-", "-"))

    def test_a_state_dir_that_is_not_a_folder_is_refused(self):
        gone = os.path.join(self.dir, "none")
        lines = []
        rc = rtr.main(["--state-dir", gone, "--checkout", "/co"], run=self.fake(), now=NOW, out=lines.append)
        self.assertEqual((rc, lines, self.calls), (2, ["REFUSED: --state-dir %s is not a folder" % gone], []))

    def test_apply_is_never_passed_to_the_tick(self):
        self.go(self.fake())
        self.assertTrue(self.calls)
        self.assertNotIn("--apply", " ".join(" ".join(c) for c in self.calls))
        with mock.patch("sys.stderr"):                                    # the wrapper has no --apply flag: argparse refuses it, nothing runs
            rc, lines = self.go(self.fake(), "--apply")
        self.assertEqual((rc, len(self.calls)), (2, 2))

    def test_the_output_of_a_step_is_capped_to_out_max(self):
        seen = []

        def run(cmd, timeout, env):
            return 0, "x" * 50
        with mock.patch.object(rtr, "OUT_MAX", 10):
            rc, text, why = rtr.step(run, ["py", "/co/tools/rework_tick.py"])
            seen.append(len(text.encode()))
            rc, lines = self.go(self.fake())                              # a tick document longer than the cap is cut and so not readable: NOT CHECKED, never a wrong count
        self.assertEqual((seen, rc), ([10], 2))
        self.assertEqual(lines[0], "NOT CHECKED: rework run did not complete (rework_tick.py output not readable)")
        with mock.patch.object(rtr, "OUT_MAX", 10):                        # multi byte text is cut on a character, never raises
            self.assertEqual(rtr.step(lambda c, t, e: (0, "\u00e9" * 9), ["py", "x.py"])[1], "\u00e9" * 5)

    def test_counts_reads_the_summary_among_other_lines(self):
        doc = json.dumps({"queue": [1, 2], "jobs": [1], "not_checked": []}, indent=1, sort_keys=True)     # the tick prints indent=1, many lines
        want = ("2", "1", "0")
        self.assertEqual(rtr.counts(doc), want)
        self.assertEqual(rtr.counts("not checked: a warning\n" + doc), want)                # a stderr line before the json
        self.assertEqual(rtr.counts(doc + "\nwarning: late line\n"), want)                 # a stderr line after it
        self.assertEqual(rtr.counts("{ not json\n" + doc + "\n{\"queue\": 1}"), want)       # junk that is not the summary is skipped; the last real summary counts
        self.assertEqual(rtr.counts("a line\n{\"queue\": 1}"), ("-", "-", "-"))
        self.assertEqual(rtr.counts(""), ("-", "-", "-"))
        rc, lines = self.go(self.fake(tick=(0, "warning: slow\n" + doc)))
        self.assertEqual((rc, lines), (0, ["rework-tick-run 2026-12-02 21:05 mode=dry tickets=2 jobs=1 not_checked=0 exit=0"]))

    def test_relative_paths_are_made_absolute_for_the_cron_line(self):
        lines = []
        self.assertEqual(rtr.main(["--print-cron", "--state-dir", "st", "--checkout", "co", "--extra", "ex.json", "--logs-dir", "lg"], out=lines.append), 0)
        ab = os.path.abspath
        text = "\n".join(lines)
        self.assertIn("mkdir -p " + ab("lg"), text)
        cron = [x for x in lines if not x.startswith("#")][0]
        for want in (ab("st") + "/rework-tick.cron.lock", ab("co") + "/tools/rework_tick_run.py", "--state-dir " + ab("st"), "--checkout " + ab("co"), "--extra " + ab("ex.json"), ab("lg") + "/rework-tick.out"):
            self.assertIn(want, cron + "\n" + text)
        self.assertNotIn(" st ", cron)
        self.assertNotIn("--apply", text)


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
