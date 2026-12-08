"""Row 2260: ready_fix_tick skips a stage 0-1 row whose GitHub issue is CLOSED (one named line, counted as skipped_closed), still NOT CHECKs an open row with no lead, and never skips on a guess.
SOURCE OF THE STATE (AP3, named before the code; Romanoff 23:41): the summary row of the Dum-E issue.get reply, detail.rows[0].state (the real consumer pops _data, so there is no _data). The dry run reads the stored copy of the issue, whose state key is the same state.
The two sample replies are REAL ones captured from the live Dum-E queue 07-12 23:40 (Jarvis): closed #2240 and open #2257. body_sha of the sample is replaced where a test needs the stored copy to match its own body. Fake KV and fake Dum-E only: no network."""
import copy
import hashlib
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "tools"))
import ready_fix_tick as tick  # noqa: E402
from bifrost import ready_driver  # noqa: E402
from test_g11_ready_fix_tick import CURRENT, Rig, clean_env  # noqa: E402
from test_ready_fix_live import BROKEN  # noqa: E402

CLOSED_2240 = {"key": "3100915305c450b090a3143e", "op": "issue.get", "repo": "insyncalan/clark-plan", "status": "done", "mode": "live",
               "detail": {"rows": [{"row": 2240, "state": "closed", "body_len": 74, "comments": 2, "body_sha": "c2102809970b"}]}}
OPEN_2257 = {"key": "3100915305c450b090a3143f", "op": "issue.get", "repo": "insyncalan/clark-plan", "status": "done", "mode": "live",
             "detail": {"rows": [{"row": 2257, "state": "open", "body_len": 9986, "comments": 1, "body_sha": "d50bdb75b481"}]}}


def rig(state, owner=None, stage=0):
    r = Rig(BROKEN, stage=stage, owner=owner, verdict=CURRENT)
    doc, ver = r.hist.b.d["7"]
    if state == "absent":
        doc = {k: v for k, v in doc.items() if k != "state"}
    else:
        doc = dict(doc, state=state)
    r.hist.b.d["7"] = (doc, ver)
    return r


def dry(r):
    with clean_env():
        return r.run(["--kv"])


def tk(state, lead="lead-a", lint=None, stage=1):
    return {"stage": stage, "body": BROKEN, "lead": lead, "lint": lint or {"pass": False, "codes": [], "stamp": "none"}, "stored_hash": None, "created": None, "issue_state": state}


class ClosedRows(unittest.TestCase):
    def test_a_closed_issue_row_with_no_lead_is_skipped_not_checked(self):
        rc, out = dry(rig("closed"))
        self.assertEqual(rc, 0, out)
        self.assertEqual([x for x in out if x.startswith("skipped:")], ["skipped: ticket 7, issue closed on GitHub"], out)
        self.assertIn("skipped_closed=1", out[-1])
        self.assertIn("not_checked=0", out[-1])
        self.assertIn("jobs=0 moves=0", out[-1])
        self.assertFalse(any("NOT CHECKED" in x for x in out), out)

    def test_an_open_issue_row_with_no_lead_is_still_not_checked(self):
        rc, out = dry(rig("open"))
        self.assertEqual(rc, 1, out)
        self.assertTrue(any("no lead named, the job has nobody to go to" in x for x in out) or "not_checked=1" in out[-1], out)
        self.assertIn("skipped_closed=0", out[-1])

    def test_the_driver_judges_three_rows_apart(self):
        rep = ready_driver.drive({"1": tk("open", lead=None), "2": tk("open"), "3": tk("closed")}, 1000)
        self.assertEqual(len(rep["not_checked"]), 1, rep)
        self.assertEqual([j["ticket"] for j in rep["jobs"]], ["2"])
        self.assertEqual((rep["skipped_closed"], rep["moves"], rep["fixes"]), (["3"], [], []))
        rep = ready_driver.drive({"3": tk("closed")}, 1000)
        self.assertEqual((rep["jobs"], rep["fixes"], rep["not_checked"], rep["skipped_closed"]), ([], [], [], ["3"]))

    def test_a_closed_stage_0_row_is_never_a_move_either(self):
        rep = ready_driver.drive({"3": dict(tk("closed"), stage=0, lint={"pass": True, "codes": [], "stamp": "current"})}, 1000)
        self.assertEqual((rep["moves"], rep["jobs"], rep["skipped_closed"]), ([], [], ["3"]))

    def test_a_row_without_issue_state_is_judged_as_before(self):
        t = tk("open")
        del t["issue_state"]
        rep = ready_driver.drive({"1": t}, 1000)
        self.assertEqual(([j["ticket"] for j in rep["jobs"]], rep["skipped_closed"]), (["1"], []))


class LiveReply(unittest.TestCase):
    """The captured replies, read through the same Reader the cron uses (apply path)."""

    def reader(self, reply):
        calls = []

        def send(op, repo, target, payload, requester, key, reason="", wait=90):
            calls.append(op)
            return copy.deepcopy(reply)
        return tick.Reader(send, {}, "x", clock=lambda: 1000), calls

    def test_the_closed_sample_gives_closed_and_the_open_sample_gives_open(self):
        for reply, tk_, want in ((CLOSED_2240, "2240", "closed"), (OPEN_2257, "2257", "open")):
            rd, calls = self.reader(reply)
            rd.doc(tk_)
            self.assertEqual((rd.state_of(tk_, None), calls), (want, ["issue.get"]), tk_)

    def test_a_reply_with_no_state_is_not_checked_never_skipped(self):
        bad = copy.deepcopy(CLOSED_2240)
        del bad["detail"]["rows"][0]["state"]
        rd, calls = self.reader(bad)
        doc = {"body": BROKEN, "comments": [], "fetched_at": 2000}
        tickets, nc = tick.gather({"2240": {"stage": 0, "stage_numbering": 2, "owner": None}}, lambda t: (rd.doc(t), doc)[1], None, [], rd.state_of)
        self.assertEqual(tickets, {})
        self.assertEqual(len(nc), 1, nc)
        self.assertIn("the issue state was not read", nc[0])
        self.assertEqual(calls, ["issue.get"])          # no new read to find the state

    def test_an_absent_state_in_the_stored_copy_is_not_checked_dry(self):
        rc, out = dry(rig("absent"))
        self.assertEqual(rc, 1, out)
        self.assertTrue(any("the issue state was not read" in x for x in out), out)
        self.assertNotIn("skipped_closed=1", out[-1])


class HostileState(unittest.TestCase):
    def test_hostile_issue_state_values_are_not_checked_row_by_row(self):
        hostile = [None, 5, ["closed"], "CLOSED ", "closed\n", "x" * 100000, {"a": 1}, True]
        rows = {str(i): {"stage": 1, "stage_numbering": 2, "owner": "a", "ready_hash": "h"} for i in range(1, len(hostile) + 2)}
        docs = {str(i + 1): {"body": BROKEN, "comments": [], "state": v} for i, v in enumerate(hostile)}
        docs[str(len(hostile) + 1)] = {"body": BROKEN, "comments": [], "state": "open"}
        tickets, nc = tick.gather(rows, lambda t: docs[t], None)
        self.assertEqual(sorted(tickets), [str(len(hostile) + 1)])
        self.assertEqual(len(nc), len(hostile), nc)
        self.assertTrue(all(len(x) < 300 and "the issue state was not read" in x for x in nc), [len(x) for x in nc])


if __name__ == "__main__":
    unittest.main()
