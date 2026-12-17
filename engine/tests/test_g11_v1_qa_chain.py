"""Row 2011 (G11, N7d): the QA chain with no person, end to end, on fakes only: collect (gh_facts_collect with a fake client), the producer (tools/qa_facts_make.py over fake run folders),
the feed (qa_feed through run_kv gh_dir) and qa_tick --apply (run_kv apply=True) in a fake KV (tests/kvfake_merge.py). Every file is in a temp folder, HOME is a temp folder, `now` is given and git is injected:
no real KV, GitHub, Dum-E, QA Server, clock, wo.py, crontab or network. The `scope` line is FAKE (no scope producer exists yet, N17): the PASS case proves the wiring, not that QA can pass on the tower."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
from tests import kvfake_merge as fk  # noqa: E402
import gh_facts_collect  # noqa: E402
import qa_facts_make as qfm  # noqa: E402
import qa_tick  # noqa: E402
from test_gh_facts import H  # noqa: E402  the head of the fake PR 7 (title "Row 1881")
from test_gh_facts_collect import Fake, at  # noqa: E402
from test_g11_v1_qa_facts_make import make_run, GOOD, BAD, CI_OK, STAMP  # noqa: E402

H2, BASE, NOW = "d" * 40, "c" * 40, 1_800_000_000
T, PR = "1881", 7
BODY = "Row 1881\nDoD-1 | the chain | engine/tests/test_g11_v1_qa_chain.py::Chain::test_a\n\n## Five items\nSize: S\nSplit: one piece\nRisk: none\nTest cases:\n1. a | test: t1\n"
CHANGED = ["tests/test_g11_v1_qa_chain.py::test_a"]
NUMSTAT = "3\t1\ttools/x.py\n"


def row(head=H):
    """the READY_FOR_QA entry of a ticket is a TRIGGER with no KV field (feed.py): in the KV it is the row at engine stage 3"""
    return {"row": int(T), "stage": 3, "stage_numbering": 2, "sub_state": "qa", "qa_assignee": "hawkeye", "pr": PR, "owner": "Owner-x", "gh_state": {"head_sha": head}}


class Handle:
    """the producer is given rows() and close() only; the fake KV stays open for qa_tick"""
    def __init__(self, kvl):
        self.kvl = kvl

    def rows(self):
        return self.kvl.rows()

    def close(self):
        pass


class Chain(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = self.tmp.name
        self.runs, self.gh = os.path.join(self.t, "runs"), os.path.join(self.t, "gh")
        for d in (self.runs, self.gh, os.path.join(self.t, "home")):
            os.makedirs(d)
        old = os.environ.get("HOME")
        os.environ["HOME"] = os.path.join(self.t, "home")
        self.addCleanup(lambda: os.environ.__setitem__("HOME", old) if old is not None else os.environ.pop("HOME", None))
        self.state = {"apply_done": []}

    def collect(self):
        """step 1: the PR facts of the fake client, written to the temp folder (the real collector, a fake client, a fake KV rows reader)"""
        fake, lines = Fake(), []
        rc = gh_facts_collect.main(["--prs", str(PR), "--out-dir", self.gh, "--repo", "code", "--write"], client=fake, now=at(10), out=lines.append, rows=lambda: {T: row()}, clock=lambda: NOW)
        self.assertEqual((rc, os.listdir(self.gh)), (0, ["%s-%s.json" % (T, H[:8])]), lines)

    def produce(self, kvl, scope=True):
        """step 2: the producer makes the facts file; a FAKE scope line is added when asked (no producer exists)"""
        out, buf = os.path.join(self.t, "facts.json"), io.StringIO()
        bodies = os.path.join(self.t, "bodies.json")
        with open(bodies, "w") as f:
            json.dump({T: BODY}, f)
        with contextlib.redirect_stdout(buf):
            rc = qfm.main(["--bodies", bodies, "--repo", "/some/checkout", "--runs", self.runs, "--out", out, "--write"], out=print, kv_open=lambda: Handle(kvl),
                          merge_base=lambda repo, head: BASE, changed=lambda repo, base, head: list(CHANGED))
        self.assertEqual(rc, 0, buf.getvalue())
        with open(out) as f:
            facts = json.load(f)
        if scope:
            for step in ("order", "apply"):
                facts[T][step]["lines"].append({"check": "scope", "ticket": T, "head": H, "result": "pass", "run_id": 5, "finished_at": "2026-12-01T10:00:00+00:00"})    # FAKE
        return facts

    def tick(self, kvl, facts):
        """steps 3 and 4: the feed and qa_tick --apply (run_kv), with the same state file object"""
        return qa_tick.run_kv(kvl, facts, apply=True, state=self.state, now=NOW, gh_dir=self.gh, numstat=lambda r, b, h: NUMSTAT, merge_base=lambda r, h: BASE)

    def chain(self, verdict, honesty, scope=True):
        kvl = fk.kvl({T: row()})
        make_run(self.runs, PR, H, verdict, honesty, CI_OK)
        self.collect()
        self.facts = self.produce(kvl, scope)
        code, rep, _ = self.tick(kvl, self.facts)
        return kvl, code, rep

    def test_pass_run_moves_the_row_to_4_with_qa_passed(self):
        kvl, code, rep = self.chain("QA %d %s PASS" % (PR, H[:8]), GOOD)
        new = kvl.bucket.row(T)
        self.assertEqual((code, kvl.bucket.updates), (0, [T]))                       # ONE write
        self.assertEqual(new["stage"], 4)
        self.assertEqual(new["qa_events"][-1]["type"], "QA_PASSED")
        self.assertEqual(sorted(x["check"] for x in new["qa"][H[:8]]), ["ci", "scope", "test_honesty"])
        self.assertEqual([(w["ticket"], w["verdict"], w["moved_to"]) for w in rep["writes"]], [(T, "QA_PASSED", "4")])

    def test_failing_run_moves_the_row_to_2_with_qa_failed(self):
        kvl, code, rep = self.chain("QA %d %s QA_FAILED test_honesty" % (PR, H[:8]), BAD)
        new = kvl.bucket.row(T)
        self.assertEqual((code, kvl.bucket.updates), (0, [T]))
        self.assertEqual(new["stage"], 2)
        self.assertEqual(new["qa_events"][-1]["type"], "QA_FAILED")
        self.assertNotIn("QA_PASSED", json.dumps(new))

    def test_server_fail_is_qa_failed_with_cause_server(self):
        kvl, code, rep = self.chain("QA %d %s QA_FAILED tests:test_x.py" % (PR, H[:8]), GOOD)
        new = kvl.bucket.row(T)
        self.assertEqual((code, kvl.bucket.updates, new["stage"]), (0, [T], 2))
        ev = new["qa_events"][-1]
        self.assertEqual((ev["type"], ev["cause"]), ("QA_FAILED", "server"))
        self.assertEqual(ev["server_run_id"], STAMP)                                 # the run id of the server line (the mtime of verdict.txt)
        self.assertNotIn("server", json.dumps(new["qa"]))                            # a server line is in no stored list

    def test_without_a_scope_line_nothing_passes(self):
        kvl, code, rep = self.chain("QA %d %s PASS" % (PR, H[:8]), GOOD, scope=False)
        new = kvl.bucket.row(T)
        self.assertEqual((code, kvl.bucket.updates, rep["writes"], rep["plan"]["apply"]), (0, [], [], []))     # 0 writes, 0 moves
        self.assertEqual((new["stage"], "qa" in new, "qa_events" in new), (3, False, False))                 # still at 3, 0 events
        order = rep["plan"]["order"][0]["data"]                                                              # the report: scope is needed and no scope line is in it (owed)
        self.assertEqual((order["need"]["scope"], [x["check"] for x in order["lines"] if x["check"] == "scope"]), (True, []))

    def test_a_second_pass_and_a_moved_head_write_nothing(self):
        kvl, code, rep = self.chain("QA %d %s PASS" % (PR, H[:8]), GOOD)
        self.assertEqual(kvl.bucket.updates, [T])
        code, rep, _ = self.tick(kvl, self.facts)                                          # a second pass with the same state: 0 puts
        self.assertEqual((code, kvl.bucket.updates), (0, [T]))
        # a pass after the PR head moved: the row has a new head, the facts and the run folder are for the old head
        k2 = fk.kvl({T: row(H2)})
        old_facts = self.facts
        self.state = {"apply_done": []}
        code, rep, _ = self.tick(k2, old_facts)
        self.assertEqual(k2.bucket.updates, [])                                       # 0 puts
        self.assertEqual(k2.bucket.row(T)["stage"], 3)
        self.assertNotIn("qa_events", k2.bucket.row(T))
        text = json.dumps(rep["not_checked"])
        self.assertIn("NOT CHECKED", text)
        self.assertEqual((code, rep["writes"]), (2, []))


if __name__ == "__main__":
    unittest.main()
