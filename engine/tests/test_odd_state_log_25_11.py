"""25-11 10:45, ALAN (the other product faults of Lang's read of 4a2ae7b): finding 1 (MED) with 2, E3 (PROVISIONAL). A log of 3cfc043 to d552101 may hold a MERGE_STATE that names a PR in a form that cannot be read (it moved nothing there):
on a row with no open PR the rebuild does not stop on it: it has no effect, as it had, and is listed (E3). A CLEAN one so told (it counted on 0715c9e and older, so the events after it must fold) is listed, and is no proof for a merge of today: MERGED asks for
the merge state again (the door refuses such a clean: Lang 08:48). One not clean on the open row is about this row (08:48); a merge the old code took after it stops as before (M19687, named: finding 3; since R2, ALAN 25-11 12:47, that ticket alone)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import ledger, readapi  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from test_late_old_log_25_11 import old  # noqa: E402
from test_state_pr_25_11 import ODD  # noqa: E402
from test_rebuild_r2_25_11 import rows, stopped  # noqa: E402
from xhelpers import H1, XE, XT  # noqa: E402

TEXT = [x for x in ODD if x is not True and x is not False]
KEEP = ("stage", "merged", "done", "tag", "merge_state", "read", "pr", "blocked_by", "early_merge")
MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}


def state(pr, s="clean", **over):
    return "CI", {"kind": "MERGE_STATE", "state": s, "pr": pr, **over}


def send(con, t, by, ev, n):
    r = ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"z{n}", "ts": t.ts + 9000 + n}, XE)
    return None if r["status"] == "accepted" else r["reason"]


def listed(con):
    return [x["what"] for x in readapi.ticket(con, "T").get("rule_changed") or []]


class NoOpenPr(unittest.TestCase):
    def test_it_has_no_effect_and_is_listed(self):
        closed = ("CI", {"kind": "PR_CLOSED_UNMERGED"})
        for step, before in ((7, ()), (8, ()), (5, (closed,))):
            for s in ("clean", "dirty", "blocked"):
                for pr in (*[x for x in TEXT if x != [2100]], "02100"):                              # ([2100] reads as its own text: refused there)
                    con, t = old(step, *before, state(pr, s))
                    plain, _ = old(step, *before)
                    ledger.rebuild(con, XE)
                    ledger.rebuild(plain, XE)
                    a, b = ({k: view(ledger.load_state(c, "T"))[k] for k in KEEP if k in view(ledger.load_state(c, "T"))} for c in (con, plain))
                    self.assertEqual((a, "event" in listed(con)), (b, True), (step, s, pr))
                    self.assertIn("MERGE_STATE", [x for x in readapi.ticket(con, "T")["rule_changed"] if x["what"] == "event"][0]["text"])
        once = [tuple(r) for r in con.execute("SELECT * FROM tickets")]
        ledger.rebuild(con, XE)
        self.assertEqual([tuple(r) for r in con.execute("SELECT * FROM tickets")], once)

    def test_the_rest_of_the_file_is_folded(self):
        con, t = old(7, state("#41"), ("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40}))
        old(5, ticket="U", con=con)
        ledger.rebuild(con, XE)
        self.assertTrue(view(ledger.load_state(con, "T"))["done"])

    def test_a_readable_other_one_is_not_listed_and_this_row_s_own_still_stops(self):
        con, t = old(7, state(99, "dirty"))
        ledger.rebuild(con, XE)
        self.assertNotIn("event", listed(con))
        for pr in (2100, "2100", None):
            con, t = old(7, state(pr))
            was = rows(con)[0]
            ledger.rebuild(con, XE)
            self.assertIn("no longer folds", stopped(self, con, was)["text"], pr)                    # moved with R2 (ALAN 12:47 FINAL): was RuntimeError

    def test_the_door_is_as_before(self):
        for pr in ("#41", "", 0):
            self.assertIn("no open PR", XT(7).refused(*state(pr, "dirty")) or "")
            self.assertIn("pr cannot be read", XT(7).refused(*state(pr)) or "")


class Clean(unittest.TestCase):
    ODDLY = ("#41", "PR 99", "", {"number": 2100}, "2100 ")

    def five(self, *events):                                                                           # everything but the merge state
        return old(5, ("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1}), *events)

    def test_listed_and_no_proof_for_a_merge_of_today(self):
        for pr in self.ODDLY:
            con, t = self.five(state(pr))
            ledger.rebuild(con, XE)
            s = view(ledger.load_state(con, "T"))
            self.assertEqual((s["stage"], "event" in listed(con)), (5, True), pr)
            self.assertIn("merge state", s["blocked_by"] or "", pr)
            self.assertIn("merge state", send(con, t, "Head", dict(MERGE), 1) or "", pr)
            self.assertIn("pr cannot be read", send(con, t, *state(pr), 2) or "", pr)
            for n, p in enumerate((None, 2100)):
                c, u = self.five(state(pr))
                ledger.rebuild(c, XE)
                self.assertIsNone(send(c, u, *state(p), 3))
                self.assertIsNone(view(ledger.load_state(c, "T"))["blocked_by"])
                self.assertIsNone(send(c, u, "Head", dict(MERGE), 4), (pr, p))
                was = [tuple(r) for r in c.execute("SELECT * FROM tickets")]
                ledger.rebuild(c, XE)
                self.assertEqual([r[:2] for r in was], [tuple(r)[:2] for r in c.execute("SELECT * FROM tickets")])

    def test_a_readable_one_before_it_stays_the_proof(self):
        con, t = self.five(state(2100), state("#41"))
        ledger.rebuild(con, XE)
        self.assertIsNone(send(con, t, "Head", dict(MERGE), 1))

    def test_told_twice_it_is_no_proof_either(self):
        con, t = self.five(state("#41"), state("PR 99"))
        ledger.rebuild(con, XE)
        self.assertIn("merge state", send(con, t, "Head", dict(MERGE), 1) or "")

    def test_not_clean_after_it(self):
        con, t = self.five(state("#41"), state(None, "dirty"), state(2100))
        ledger.rebuild(con, XE)
        s = view(ledger.load_state(con, "T"))
        self.assertNotIn("cannot be read", s["blocked_by"] or "")

    def test_a_log_that_merged_on_it_folds(self):
        con, t = self.five(state("#41"), ("Head", dict(MERGE)))
        ledger.rebuild(con, XE)
        self.assertEqual((view(ledger.load_state(con, "T"))["stage"], "event" in listed(con)), (6, True))

    def test_a_new_head_after_it(self):
        con, t = self.five(state("#41"))
        ledger.rebuild(con, XE)
        send(con, t, "CI", {"kind": "NEW_COMMIT", "head": "b" * 40, "size": 9}, 1)
        self.assertIsNone(view(ledger.load_state(con, "T"))["merge_state"])
        self.assertNotIn("cannot be read", view(ledger.load_state(con, "T"))["blocked_by"] or "")


if __name__ == "__main__":
    unittest.main()
