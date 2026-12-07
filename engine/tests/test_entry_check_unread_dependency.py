"""Row 1899 (follow-up of row 1866): a dependency that was not read is NOT CHECKED, never 'not merged'. A queue row whose only failure is an unread dependency is not skipped (the top is undecided),
in the entry check, in the facts of entry_facts (ledger and KV) and in a `--kv` run with several tickets (tools/pickup_path)."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import entry_check as e, entry_facts as ef  # noqa: E402
import pickup_path  # noqa: E402
from tests import test_entry_facts as tef  # noqa: E402
from tests import test_entry_facts_queue_rows as qr  # noqa: E402
from tests.test_entry_facts_queue_rows import CLEAN, HEAD, data, kvrows  # noqa: E402
from tests.test_w5_1b_entry_check import facts, why  # noqa: E402

UNREAD = {"ticket": "555", "merged": "not checked: ticket 555 is not in the ledger"}
UNREAD_WHY = "not checked: the dependencies were not read: 555"


def row(t, **more):
    return facts(ticket=t, queue_top=None, **more)


class Own(unittest.TestCase):
    def test_an_unread_dependency_is_not_checked_never_not_merged(self):
        got = e.entry_check(facts(depends_on=[{"ticket": "1700", "merged": True}, UNREAD]))
        self.assertEqual((got["result"], got["reason"], why(got, "dependencies")), ("fail", "blocked", [UNREAD_WHY]))

    def test_an_unmerged_and_an_unread_dependency_are_two_entries(self):
        got = e.entry_check(facts(depends_on=[{"ticket": "1701", "merged": False}, UNREAD]))
        self.assertEqual(why(got, "dependencies"), ["not merged: 1701", UNREAD_WHY])


class Queue(unittest.TestCase):
    def test_a_row_with_only_an_unread_dependency_makes_the_top_not_checked(self):
        rows = [row("1418", depends_on=[UNREAD]), row("1420")]
        got = e.entry_check(facts(ticket="1420", queue_rows=rows))
        self.assertEqual((why(got, "queue_order"), got["skipped"]), ([], []))      # row 2200: 1418 is skipped (named in unread_skipped), 1420 is the top
        self.assertEqual([u["ticket"] for u in got["unread_skipped"]], ["1418"])
        self.assertTrue(any(x.startswith(e.NC + "queue row 1418 skipped") for x in got["not_checked_lines"]), got["not_checked_lines"])      # the skipped row is named

    def test_a_row_with_a_real_failure_and_an_unread_dependency_is_skipped(self):
        rows = [row("1418", depends_on=[{"ticket": "1701", "merged": False}, UNREAD]), row("1420")]
        got = e.entry_check(facts(ticket="1420", queue_rows=rows))
        self.assertEqual(why(got, "queue_order"), [])
        self.assertEqual([s["ticket"] for s in got["skipped"]], ["1418"])


class Facts(unittest.TestCase):
    setUp, board, go = qr.QueueRows.setUp, qr.QueueRows.board, qr.QueueRows.go      # the helpers only: the tests of QueueRows are not run again here
    run_, facts = tef.Facts.run_, tef.Facts.facts

    def test_an_unknown_dependency_of_the_top_row_is_not_checked_from_ledger_and_kv_facts(self):
        bodies = json.load(open(self.bodies))
        bodies["1230"] = "Depends on: #555\n" + CLEAN
        json.dump(bodies, open(self.bodies, "w"))
        board = json.load(open(self.board(["1230", "1232"])))
        f = self.go("1232", ["1230", "1232"])      # ledger facts
        self.assert_not_checked_top(f)
        kv = kvrows({"1230": 1, "1232": 1})      # KV facts: 555 is not in the KV
        fk = ef.gather("1232", "ts", self.repo, None, None, bodies, None, board, None, json.load(open(self.stamps)), None, kv=kv)
        self.assert_not_checked_top(fk)

    def assert_not_checked_top(self, f):
        dep = f["queue_rows"][0]["depends_on"][0]
        self.assertEqual(dep["ticket"], "555")
        self.assertTrue(dep["merged"].startswith("not checked: "), dep)
        got = e.entry_check(dict(f, pickup={"by": "Alan"}, claim={"owners": ["cap"]}))
        self.assertEqual((why(got, "queue_order"), got["skipped"]), ([], []))      # row 2200: 1230 is skipped, never picked
        self.assertEqual([u["ticket"] for u in got["unread_skipped"]], ["1230"])
        self.assertTrue(any(x.startswith(e.NC + "queue row 1230 skipped") for x in got["not_checked_lines"]), got["not_checked_lines"])      # the skipped row is named


class Kv(unittest.TestCase):
    def run_kv(self, tickets, r, d, failed=()):
        """kv_run with apply on, the inputs as files and a recording mover -> (result rows, mover calls)."""
        tmp = tempfile.mkdtemp()
        inputs = {}
        for k, v in d.items():
            if v is not None:
                inputs[k] = os.path.join(tmp, k + ".json")
                json.dump(v, open(inputs[k], "w"))
        calls = []

        def mover(t, step, cmd, reason, fields=None):
            calls.append(t)
            return {"frm": 1, "to": 2, "applied": True, "rev": 1}
        out = pickup_path.kv_run(r, [], tickets, HEAD, "go", inputs, apply=True, mover=mover, failed=failed)
        return out["rows"], calls

    def test_a_planned_row_with_an_unread_dependency_stays_in_the_walk(self):
        r = kvrows({"1": 1, "2": 1})
        d = data(["1", "2"], {"1": ["a.py"], "2": ["z.py"]}, deps={"1": [{"ticket": "555", "merged": "not checked: ticket 555 is not in the KV"}], "2": []})
        out, calls = self.run_kv(["1", "2"], r, d)
        w = [x["why"] for x in out[1]["check"]["failing"] if x["check"] == "queue_order"]
        self.assertEqual(w, [])      # row 2200: row 1 (unread dependency) is skipped, row 2 (other files) is picked
        self.assertEqual([u["ticket"] for u in out[1]["check"]["unread_skipped"]], ["1"])
        self.assertEqual((out[1]["queue_skipped"], out[1]["check"]["result"]), ([], "pass"))      # row 2 passes its own entry check; no client is wired here, so no branch order
        self.assertEqual((out[1]["action"], calls), ("skip", []))

    def test_a_planned_row_with_no_inputs_stays_in_the_walk(self):
        r = kvrows({"1": 1, "2": 1})
        out, calls = self.run_kv(["1", "2"], r, data(["1", "2"], {"2": ["z.py"]}))
        self.assertEqual((out[1]["action"], calls), ("skip", []))

    def test_a_planned_row_whose_key_failed_stays_in_the_walk(self):
        r = kvrows({"2": 1})
        out, calls = self.run_kv(["1", "2"], r, data(["1", "2"], {"2": ["z.py"]}), failed=("1",))
        self.assertEqual((out[1]["action"], calls), ("skip", []))
        self.assertIn("NOT CHECKED: queue top: read of ticket 1 failed", out[1]["not_checked"])


if __name__ == "__main__":
    unittest.main()
