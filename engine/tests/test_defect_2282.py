"""Row 2282 gap tests on top of merged #1136 (queue_tick accepts a relay login as the COMMENTER of the read_record).
DoD-2: the relay-login case is red under the rule of main before #1136 and green now. DoD-4: a relay-login record is refused when it names the PR author or the row owner. DoD-5: the same when it names an older head.
Reading of DoD-4/5 (the ticket says "as live_gates does", and live_gates reads the record's reader and head, not its commenter): the record the relay login posted must name a reader who is not the owner or the PR author, and the PR's current head. A READ APPROVE comment is never a read for the label (queue_tick AP2), so the comment route is not a label source and is not tested here.
Fake send only: no network, no tower."""
import inspect
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import queue_tick as qt  # noqa: E402
from bifrost import read_record  # noqa: E402
from tests.test_g11_queue_tick import HEAD, NEW, Fake, rec, row  # noqa: E402

RELAY = "insyncalan"


def tick(rows, fake=None, **kw):
    fake = fake or Fake()
    kw.setdefault("check_name", "engine")
    rep = qt.run(rows, fake, live=True, **kw)
    return rep, fake


def old_rule_refuses(rr):
    """The rule of main before #1136, copied from its diff: the commenter must equal the reader."""
    commenter = read_record.norm_name(rr.get("commenter"))
    by = read_record.clean_name(rr.get("by"))
    return commenter != by.casefold()


class RelayRecord(unittest.TestCase):
    def test_relay_login_case_is_red_under_the_old_rule_and_green_now(self):      # DoD-2
        r = rec(commenter=RELAY)
        self.assertTrue(old_rule_refuses(r))
        got, why = qt.reads_of({"read_record": r})
        self.assertIsNone(why)
        self.assertEqual(got[0]["reader"], "reader-b")
        src = inspect.getsource(qt.reads_of)
        self.assertIn("commenter not in read_record.RELAY_LOGINS", src)
        self.assertNotIn("if commenter != by.casefold():", src)

    def test_the_relay_record_labels_the_pr_end_to_end_and_a_reader_commenter_still_does(self):
        for c in (RELAY, "reader-b"):
            rep, fake = tick({"1": row(read_record=rec(commenter=c))})
            self.assertEqual((rep["labelled"], len(fake.labels())), (1, 1), c)
        rep, fake = tick({"1": row(read_record=rec(commenter="someone-else"))})
        self.assertEqual((rep["labelled"], fake.labels()), (0, []))

    def test_relay_record_refused_when_reader_differs(self):      # DoD-4: the named reader is the PR author or the row owner
        for rr, kw, fk in ((rec(by="author-x", commenter=RELAY), {}, {}), (rec(by="owner-q", commenter=RELAY), {"owner": "owner-q"}, {})):
            rep, fake = tick({"1": row(read_record=rr, **kw)}, Fake(**fk))
            self.assertEqual((rep["labelled"], fake.labels()), (0, []), rr)
            self.assertIn("not_ready", rep["lines"][0])

    def test_relay_record_refused_when_head_differs(self):      # DoD-5: the record names an older head
        rep, fake = tick({"1": row(read_record=rec(sha8=NEW[:8], commenter=RELAY))})      # record on NEW, PR head is HEAD
        self.assertEqual((rep["labelled"], fake.labels()), (0, []))
        self.assertIn("stale", rep["lines"][0])
        # a relay record of the current head is counted
        rep, fake = tick({"1": row(read_record=rec(sha8=HEAD[:8], commenter=RELAY), owner="owner-a")})
        self.assertEqual(rep["labelled"], 1)


if __name__ == "__main__":
    unittest.main()
