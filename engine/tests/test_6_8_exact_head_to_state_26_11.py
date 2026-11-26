"""26-11, Hawkeye's helper (job f-g68): box 6.8 (Wanda 12:02, plan docs/bifrost-2.0-build-plan-24-11.md:134): "A row enters stage 5 only when compliant: READ APPROVE by a
non-author reader on the exact head ... every other path that could set or show 5 (import, CLI correct/setpr, replay of an old log, Dum-E/board sync) is refused or held below 5
with blocked_by naming each missing piece."
Two builds, beside Lang's tests/test_6_8_ready_gate_26_11.py:
1. core.mjs read(): a READ APPROVE must name the PR head or its first letters (the sha8 of rulesets/READ.json:7 still counts); ANOTHER head whose first 8 letters are the PR
   head's is refused at the live door (not in a fold: R2). Whether a read by 8 letters only is "on the exact head" is Lang's QUESTION (test_6_8_ready_gate_26_11.py:130), not built.
2. replay.apply_to_row (the scaffold door envelope.submit -> db.append_event, and replay.rebuild): a to_state S5, S6 or S7 never sets the stage; the row stays where it was,
   blocked_by names the missing pieces. S0 to S4 move it as before."""
import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
from bifrost import db, envelope, readapi, replay  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import H1, POINTS, XE, XT  # noqa: E402


def read_ev(head, actor="reader-1"):
    return {"kind": "READ_APPROVE", "head": head, "actor": actor, "points": list(POINTS)}


def stored(con, t):
    r = con.execute("SELECT stage, blocked_by, state_since FROM tickets WHERE ticket=?", (t,)).fetchone()
    return r["stage"], r["blocked_by"], r["state_since"]


class ExactHead(unittest.TestCase):
    def test_read_naming_the_head_or_its_first_letters_is_accepted(self):
        """The whole head, and the documented form READ <PR> <sha8> (rulesets/READ.json:7; test_f14a_25_11.py:29 reads by H1[:8]): the first letters of THIS head."""
        for head in (H1, "a" * 8, "a" * 12, "a" * 39):
            with self.subTest(head=head):
                t = XT(4)
                self.assertIsNone(t.refused("FDE", read_ev(head)))
                self.assertEqual(t.stage, 5)

    def test_read_of_another_head_with_the_same_first_8_letters_is_refused_live(self):
        for head, words in (("a" * 8 + "1" * 32, "(6.8: the exact head)"), ("a" * 8 + "1", "(6.8: the exact head)"), (H1 + "0", "(6.8: the exact head)"),
                            ("A" * 40, "read for AAAAAAAA but the PR head is aaaaaaaa")):      # (capitals: refused already by the 8-letter check before it)
            with self.subTest(head=head):
                t = XT(4)
                why = t.refused("FDE", read_ev(head))
                self.assertIn(words, why or "")
                if "6.8" in words:
                    self.assertIn(f"a read APPROVE names the PR head or its first letters (6.8: the exact head): {head} is another head than {H1}", why)
                self.assertEqual(t.stage, 4)
                self.assertIsNone(t.s["read"])

    def test_read_changes_by_8_letters_is_not_touched(self):
        """R11: READ_CHANGES compares as it did (core.mjs read(): `same`), the new check is for APPROVE only."""
        t = XT(4)
        self.assertIsNone(t.refused("FDE", {"kind": "READ_CHANGES", "head": "a" * 8, "actor": "reader-1", "points": ["AP1"]}))
        self.assertEqual(t.s["read"]["verdict"], "CHANGES")
        self.assertEqual(t.stage, 4)

    def test_an_old_log_read_of_another_head_with_the_same_8_letters_still_folds(self):
        """R2 (Alan): the refusal is at the live door only; a fold takes the read an older code accepted."""
        t = XT(4)
        st = XE.decide(t._st, "FDE", read_ev("a" * 8 + "1" * 32), t.ts + 60, fold=True)
        self.assertEqual(view(st)["stage"], 5)
        self.assertEqual(view(st)["read"]["verdict"], "APPROVE")


class ToStateIsNoProof(unittest.TestCase):
    ENV = {"ticket": "77", "event": {"kind": "CREATED"}, "signed_by": "Head", "order_ref": "e1", "ts": 5}

    def sub(self, con, n, to_state, ts):
        return envelope.submit(con, dict(self.ENV, order_ref=f"e{n}", ts=ts, to_state=to_state))

    def test_to_state_s5_s6_s7_is_accepted_but_sets_no_stage(self):
        for to in ("S5", "S6", "S7"):
            with self.subTest(to_state=to):
                con = db.migrate(db.connect())
                self.assertEqual(self.sub(con, 1, "S3", 5)[0], "accepted")
                self.assertEqual(self.sub(con, 2, to, 9)[0], "accepted")
                stage, blocked, since = stored(con, "77")
                self.assertEqual((stage, since), (3, 5))
                for word in (f"to_state {to} is no proof", "read APPROVE", "exact head", "Tests passed", "gate 0-4 evidence"):
                    self.assertIn(word, blocked)
                api = readapi.ticket(con, "77")
                self.assertEqual(api["stage"], 3)
                self.assertFalse(api["gates"]["READ"])
                self.assertEqual(readapi.tickets(con, stage=int(to[1]))["total"], 0)

    def test_a_to_state_below_5_still_moves_and_clears_the_hold_text(self):
        con = db.migrate(db.connect())
        self.sub(con, 1, "S5", 5)
        self.assertEqual(stored(con, "77")[0], 0)
        self.sub(con, 2, None, 6)
        self.assertIn("no proof", stored(con, "77")[1])               # an event without a to_state keeps what the row says
        self.sub(con, 3, "S4", 7)
        self.assertEqual(stored(con, "77"), (4, None, 7))

    def test_rebuild_makes_the_same_held_row(self):
        con = db.migrate(db.connect())
        self.sub(con, 1, "S2", 5)
        self.sub(con, 2, "S5", 9)
        live = con.execute("SELECT * FROM tickets").fetchall()
        replay.rebuild(con)
        again = con.execute("SELECT * FROM tickets").fetchall()
        self.assertEqual([dict(r) for r in again], [dict(r) for r in live])
        self.assertEqual(stored(con, "77")[0], 2)
        self.assertIn("no proof", stored(con, "77")[1])
        self.assertEqual(con.execute("SELECT to_state FROM events WHERE order_ref='e2'").fetchone()[0], "S5")    # the log keeps what was sent


if __name__ == "__main__":
    unittest.main()
