"""G11 V1 rework chain, piece (a): the producer of the --prs json that tools/rework_tick.py reads. Fakes only: no live KV, GitHub, Dum-E or clock."""
import json
import os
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
        rows = {"1": row(), "2": row(gh_state={"pr": 8, "head_sha": "c" * 40}, read_record={"sha8": "c" * 8, "verdict": "APPROVE", "by": "x", "commenter": "x", "at": 1}), "3": row(sub_state="ready_to_merge")}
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
            return {"sha8": FIXED[:8], "verdict": "APPROVE", "by": by, "commenter": by, "at": 1}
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


if __name__ == "__main__":
    unittest.main()
