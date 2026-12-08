"""Row 2123 (Bifrost 2.0 defect): when pickup_tick_run moves a row to Build, the claim owner gets one order. Nothing real is sent: the sender, the pickup_path call and the clock are handed in."""
import datetime
import io
import json
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))

NOW = datetime.datetime(2026, 12, 6, 20, 50, tzinfo=datetime.timezone(datetime.timedelta(hours=4)))
HEAD = "ab" * 20
MAIN2 = "cd" * 20
MOVED = {"from": 1, "to": 2, "applied": True, "rev": 7}
TEXT = ("Jarvis (pickup): row 2123 'Bifrost Defect: pickup sends the builder no signal' is yours at stage 2 Build. Branch row-2123 in insyncalan/bifrost-2.0 exists at cdcdcdcd. "
        "Ticket: https://github.com/insyncalan/clark-plan/issues/2123. Build now: commit on the branch, open the PR 'Row 2123: ...' citing the row and Built by: Parker, run ci_scan first, then tell Jarvis the PR number.")


def tool():
    import pickup_tick_run
    return pickup_tick_run


class Sender:
    def __init__(self, fail_for=()):
        self.sent, self.fail_for = [], set(fail_for)

    def __call__(self, to, text, key):
        if to in self.fail_for:
            raise RuntimeError("send returned 1")
        self.sent.append((to, text, key))
        return True      # row 2165 fifth read: only an exact True is a send


class Base(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.state = os.path.join(self._t.name, "state")
        os.makedirs(self.state)
        self.queue = self.write("queue.json", ["2123"])
        self.claims = self.write("claims.json", {"2123": ["Parker"], "2124": ["Wanda"]})
        self.repos = self.write("repos.json", {"2123": "insyncalan/bifrost-2.0", "2124": "code"})
        self.heads = self.write("heads.json", {"insyncalan/bifrost-2.0": MAIN2, "code": HEAD})
        self.titles = self.write("titles.json", {"2123": "Bifrost Defect: pickup sends the builder no signal", "2124": "Other row"})
        self.out = []

    def write(self, name, value):
        p = os.path.join(self._t.name, name)
        with open(p, "w") as f:
            f.write(value if isinstance(value, str) else json.dumps(value))
        return p

    def seed_clean(self):
        with open(os.path.join(self.state, "pickup-tick-runs.jsonl"), "w") as f:
            for _ in range(3):
                f.write(json.dumps({"ts": "2026-12-06 20:00", "mode": "dry", "rc": 0, "clean": True}) + "\n")

    def run_tool(self, rows, apply=False, notify=None, claims=True):
        doc = json.dumps({"head": HEAD, "rows": rows})
        a = ["--state-dir", self.state, "--checkout", "/x/co", "--queue", self.queue, "--quote", "pickup, as relayed", "--repos", self.repos, "--heads", self.heads, "--titles", self.titles, "--builders", self.write("builders-2162.json", ["Parker", "Wanda", "Cap"])]      # row 2162: an order goes only to a name in the tower registry
        if claims:
            a += ["--claims", self.claims]
        if apply:
            self.seed_clean()
            a.append("--apply")
        return tool().main(a, run=lambda argv, timeout, env: (0, doc), now=NOW, out=self.out.append, notify=notify)

    def orders(self):
        return [x for x in self.out if x.startswith(("WOULD SEND", "SENT", "NOT SENT", "NOT CHECKED: builder"))]


def moved_row(t="2123", **kw):
    return dict({"ticket": t, "action": "pick", "branch": "row-%s" % t, "moved": dict(MOVED)}, **kw)


class Signal(Base):
    def test_a_live_move_to_build_sends_one_order_to_the_owner(self):
        s = Sender()
        self.run_tool([moved_row()], apply=True, notify=s)
        self.assertEqual(len(s.sent), 1)
        to, text, key = s.sent[0]
        self.assertEqual(to, "Parker")
        self.assertEqual(text, TEXT)      # the words Jarvis approved on clark-plan #2123: row, title, branch, repo, sha8, ticket link
        self.assertEqual(key, "builder-order:2123:row-2123")
        self.assertEqual(self.orders(), ["SENT builder order for row 2123 to Parker"])

    def test_two_moved_rows_send_one_order_each_to_their_own_owner(self):
        s = Sender()
        self.run_tool([moved_row(), moved_row("2124")], apply=True, notify=s)
        self.assertEqual([x[0] for x in s.sent], ["Parker", "Wanda"])
        self.assertIn("row 2124 'Other row'", s.sent[1][1])
        self.assertIn("in insyncalan/clark exists at " + HEAD[:8], s.sent[1][1])

    def test_a_dry_tick_sends_nothing(self):
        s = Sender()
        self.run_tool([{"ticket": "2123", "action": "pick"}], apply=False, notify=s)
        self.assertEqual(s.sent, [])
        self.assertEqual(self.orders(), ["WOULD SEND to Parker: " + TEXT])      # one printed line per row that would be sent

    def test_a_noop_or_failed_move_sends_nothing(self):
        s = Sender()
        noop = moved_row("2123", moved=dict(MOVED, applied=False))
        skipped = {"ticket": "2124", "action": "skip", "skipped": "REFUSED: the move was not written: x", "branch": "row-2124"}
        self.run_tool([noop, skipped], apply=True, notify=s)
        self.assertEqual(s.sent, [])
        self.assertEqual(self.orders(), [])

    def test_a_failed_send_is_logged_not_checked_and_the_tick_continues(self):
        s = Sender(fail_for=["Parker"])
        rc = self.run_tool([moved_row(), moved_row("2124")], apply=True, notify=s)
        self.assertEqual(self.orders(), ["NOT CHECKED: builder order not sent for row 2123 (RuntimeError)", "SENT builder order for row 2124 to Wanda"])
        self.assertEqual([x[0] for x in s.sent], ["Wanda"])      # the next row is still processed
        self.assertEqual(rc, 2)      # row 2165 (fourth read): a failed live send ends the tick exit 2
        self.assertTrue(any(x.startswith("pickup-tick-run 2026-12-06 20:50 mode=live") for x in self.out))

    def test_a_row_with_no_claim_owner_is_reported_not_sent(self):
        s = Sender()
        self.run_tool([moved_row("2125", branch="row-2125")], apply=True, notify=s)
        self.assertEqual(s.sent, [])
        self.assertEqual(self.orders(), ["NOT SENT: row 2125 has no claim owner in the claims map"])

    def test_two_claim_owners_is_not_one_owner_and_sends_nothing(self):
        s = Sender()
        self.write("claims.json", {"2123": ["Parker", "Stark"]})
        self.run_tool([moved_row()], apply=True, notify=s)
        self.assertEqual(s.sent, [])
        self.assertEqual(self.orders(), ["NOT SENT: row 2123 has no claim owner in the claims map"])

    def test_without_a_claims_input_the_step_is_silent(self):
        s = Sender()
        self.run_tool([moved_row()], apply=True, notify=s, claims=False)
        self.assertEqual(s.sent, [])
        self.assertEqual(self.orders(), [])

    def test_a_claims_file_that_cannot_be_read_is_one_not_checked_line(self):
        s = Sender()
        self.write("claims.json", "{not json")
        self.run_tool([moved_row()], apply=True, notify=s)
        self.assertEqual(s.sent, [])
        self.assertEqual(self.orders(), ["NOT CHECKED: builder order not sent (claims.json not readable: JSONDecodeError)"])

    def test_the_default_sender_is_loaded_only_with_apply(self):
        import builder_order
        old = builder_order.tower_sender
        builder_order.tower_sender = lambda *a: self.fail("the send call was reached by a dry run")
        self.addCleanup(setattr, builder_order, "tower_sender", old)
        self.run_tool([{"ticket": "2123", "action": "pick"}], apply=False)
        self.assertEqual(len(self.orders()), 1)      # printed, not sent

    def test_a_long_title_is_cut_so_the_ticket_link_and_build_line_stay_whole(self):
        import builder_order
        text = builder_order.order_text("2123", "Parker", "long " * 300, "row-2123", "insyncalan/bifrost-2.0", "cdcdcdcd")
        self.assertLessEqual(len(text), 900)
        self.assertIn("Ticket: https://github.com/insyncalan/clark-plan/issues/2123. Build now:", text)
        self.assertTrue(text.endswith("then tell Jarvis the PR number."))
        self.assertIn("...' is yours", text)

    def test_honesty_check_passes_on_the_branch(self):
        """No skip or expected failure in this file, and the 12 tests of it are all still there."""
        with open(__file__) as f:
            src = f.read()
        body = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
        self.assertIsNone(re.search(r"@unittest\.(skip|expectedFailure)|\bskipTest\(|\bxfail\b", body))
        self.assertEqual(len(re.findall(r"(?m)^    def test_", src)), 12)


if __name__ == "__main__":
    unittest.main()
