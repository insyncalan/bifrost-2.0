"""Defect 2139 part 4: tools/exit_facts.py and tools/exit_facts_run.py take --kv (the ledger is the KV, there is no ledger.sqlite on the tower).
Fakes only: kvfake_merge bucket under the real KVLedger, temp files, an injected runner. No real KV, network, Dum-E or mirror."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from tests import kvfake_merge as fk  # noqa: E402
import exit_facts  # noqa: E402
import exit_facts_run  # noqa: E402

BIFROST = "insyncalan/bifrost-2.0"
H = "a" * 40
BODY = "Row 2139\nDoD-1 | the kv mode | engine/tests/test_defect_2139_kv.py::Kv::test_a"
URL = "https://github.com/insyncalan/bifrost-2.0/pull/7"
ROWS = {"2139": {"stage": 2, "stage_numbering": 2, "gh_state": {"head_sha": H}, "builder": "parker"},
        "2140": {"stage": 2, "stage_numbering": 2, "gh_state": {"head_sha": H}, "builder": "parker"},
        "2141": {"stage": 3, "stage_numbering": 2, "gh_state": {"head_sha": H}}}


def gh(ticket):
    return {ticket: {"ticket": ticket, "pr": 7, "head_sha": H, "head8": H[:8], "read_at": "2026-12-06T21:00:00+04:00", "repo": BIFROST,
                     "approvals": {"pr": 7, "sha": H, "tests": "pass", "scan": "pass", "read_approve_head": "not checked"}}}


def trig(ticket):
    return {"name": "READY_FOR_QA", "ticket": ticket, "head_sha": H, "actor": "builder-login", "time": "2026-12-06T21:00:00+04:00",
            "evidence": URL, "event_id": "github:pr:7:ready:%s:t" % H}


class Kv(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.gh = os.path.join(self.d, "gh")
        os.mkdir(self.gh)
        for t in ("2139", "2140"):
            with open(os.path.join(self.gh, "%s-%s.json" % (t, H[:8])), "w") as fh:
                json.dump(gh(t), fh)
        self.bodies = os.path.join(self.d, "bodies.json")
        with open(self.bodies, "w") as fh:
            json.dump({"2139": BODY, "2140": BODY}, fh)
        self.runlog = os.path.join(self.d, "runlog.jsonl")
        self.out = os.path.join(self.d, "exit-facts.json")
        self.kv = fk.kvl(ROWS)
        self.opened = []

    def opener(self, by):
        self.opened.append(by)
        return self.kv

    def write_runlog(self, tickets):
        with open(self.runlog, "w") as fh:
            fh.write(json.dumps({"trigger_log": [trig(t) for t in tickets]}) + "\n")

    def facts(self, *extra, opener=None, tickets=("2139",)):
        self.write_runlog(tickets)
        lines = []
        rc = exit_facts.main(["--gh-facts", self.gh, "--bodies", self.bodies, "--runlog", self.runlog, "--out", self.out, *extra],
                             out=lines.append, changed_reader=lambda head: ["tests/test_defect_2139_kv.py::test_a"], kv_opener=opener or self.opener)
        return rc, "\n".join(lines)

    def test_kv_reads_the_stage_2_rows_from_the_kv_and_needs_no_db(self):
        rc, text = self.facts("--kv", "--write")
        with open(self.out) as fh:
            got = json.load(fh)
        self.assertEqual(sorted(got), ["2139"], text)
        self.assertEqual((got["2139"]["head"], got["2139"]["pre_ci"]), (H, {"head": H, "result": "pass"}))
        self.assertEqual(self.opened, ["exit-facts"])
        self.assertIn("NOT CHECKED: 2140", text)      # a stage 2 row with no READY_FOR_QA event: said, left out
        self.assertEqual(rc, 2)

    def test_kv_is_dry_by_default_and_never_writes_the_ledger(self):
        rc, text = self.facts("--kv")
        self.assertFalse(os.path.exists(self.out))
        self.assertEqual(self.kv.bucket.updates, [])
        self.assertIn("written=-", text)

    def test_kv_write_changes_no_ledger_row(self):
        self.facts("--kv", "--write")
        self.assertEqual(self.kv.bucket.updates, [])

    def test_a_stage_3_row_is_not_a_ticket(self):
        rc, text = self.facts("--kv", tickets=("2139", "2141"))
        self.assertNotIn("2141", text)

    def test_kv_with_db_is_refused_and_nothing_is_opened(self):
        rc, text = self.facts("--kv", "--db", os.path.join(self.d, "x.db"), "--write")
        self.assertEqual((rc, self.opened, os.path.exists(self.out)), (2, [], False))

    def test_neither_kv_nor_db_is_refused(self):
        rc, text = self.facts()
        self.assertEqual((rc, self.opened, os.path.exists(self.out)), (2, [], False))

    def test_a_kv_that_cannot_be_opened_is_not_checked_and_writes_nothing(self):
        rc, text = self.facts("--kv", "--write", opener=lambda by: None)
        self.assertEqual((rc, os.path.exists(self.out)), (2, False))
        self.assertIn("NOT CHECKED", text)

    def test_a_kv_that_raises_is_one_line_not_a_traceback(self):
        def boom(by):
            raise OSError("down")
        rc, text = self.facts("--kv", "--write", opener=boom)
        self.assertEqual((rc, os.path.exists(self.out)), (2, False))
        self.assertIn("NOT CHECKED", text)

    def test_the_kv_is_closed_after_the_run(self):
        closed = []
        orig = self.kv.close
        self.kv.close = lambda: (closed.append(1), orig())[1]
        self.facts("--kv")
        self.assertEqual(closed, [1])

    def test_a_missing_runlog_is_not_checked_with_kv(self):
        rc, text = self.facts("--kv", "--write")
        os.unlink(self.runlog)
        lines = []
        rc = exit_facts.main(["--kv", "--gh-facts", self.gh, "--bodies", self.bodies, "--runlog", self.runlog, "--out", self.out + "2", "--write"],
                             out=lines.append, kv_opener=self.opener)
        self.assertEqual((rc, os.path.exists(self.out + "2")), (2, False))
        self.assertIn("NOT CHECKED", "\n".join(lines))


class Run(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.bodies = os.path.join(self.d, "bodies.json")
        with open(self.bodies, "w") as fh:
            json.dump({}, fh)
        self.calls = []
        os.mkdir(os.path.join(self.d, "gh-facts"))

    def runner(self, argv, timeout, env):
        self.calls.append(argv)
        if os.path.basename(argv[1]) == "gh_facts_collect.py":
            return 0, "collected"
        lines = []
        rc = exit_facts.main(argv[2:], out=lines.append, kv_opener=lambda by: fk.kvl({"9": {"stage": 3, "stage_numbering": 2}}))      # the REAL exit_facts flag parser: a flag the producer passes that exit_facts refuses is rc 2 here
        return rc, "\n".join(lines)

    def go(self, *extra):
        lines = []
        rc = exit_facts_run.main(["--state-dir", self.d, "--runlog", os.path.join(self.d, "rl.jsonl"), "--bodies", self.bodies, *extra], run=self.runner, out=lines.append)
        return rc, "\n".join(lines)

    def test_kv_passes_kv_to_exit_facts_and_no_db(self):
        with open(os.path.join(self.d, "rl.jsonl"), "w") as fh:
            fh.write("")
        rc, text = self.go("--kv")
        call = self.calls[-1]
        self.assertEqual(os.path.basename(call[1]), "exit_facts.py")
        self.assertIn("--kv", call)
        self.assertNotIn("--db", call)
        self.assertNotIn("--write", call)      # dry by default
        self.assertEqual(rc, 0, text)

    def test_apply_with_kv_is_the_same_as_before_write_on_both_calls(self):
        with open(os.path.join(self.d, "rl.jsonl"), "w") as fh:
            fh.write("")
        self.go("--kv", "--apply")
        self.assertTrue(all("--write" in c for c in self.calls))
        self.assertIn("--kv", self.calls[-1])

    def test_kv_with_db_is_refused_and_runs_nothing(self):
        rc, text = self.go("--kv", "--db", os.path.join(self.d, "l.db"))
        self.assertEqual((rc, self.calls), (2, []))

    def test_neither_db_nor_kv_is_refused_and_runs_nothing(self):
        rc, text = self.go()
        self.assertEqual((rc, self.calls), (2, []))

    def test_db_mode_is_refused_and_runs_nothing(self):      # row 2336: it was test_db_mode_is_unchanged (the --db command), --db is retired
        rc, text = self.go("--db", os.path.join(self.d, "l.db"))
        self.assertEqual((rc, self.calls), (2, []))
        self.assertIn("--db is retired", text)


if __name__ == "__main__":
    unittest.main()
