"""25-11 13:48, the Head (M21119, PROVISIONAL, to ALAN 14:00), N4 of Lang's read (aw): a read with no real reader name does not count, also in a log rebuilt from the old file: an APPROVE by nothing, by a value that is no text, or by signs with no letter or digit stands in the log, and no merge of today rests on it; the row says so. [26-11 11:27 Dubai: STALE label, ruled final: Alan 25-11 14:31 item 3: 'N4: yes, a read with no real reader name does not count.' (alan-answers-14-31-25-11.md:4, :9); Lang stale-labels-6a3ee89]
Another reader reads. An old log in which such a read was merged folds."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import H1, POINTS, XE, XT  # noqa: E402

MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}
NOBODY = ("", " ", 0, 1, False, True, [], {}, ["r9"], "()", "-", "@", "...", "​", "ㅤ", "(­)")
SOMEBODY = ("r9", "0", "Ж", "José", "読", "(r9)")


def ready(actor):
    """A row as an old log left it: all at Ready to merge, the read by `actor`."""
    t, st = XT(6), None
    for by, ev, ts in t.log:
        st = XE.decide(st, by, dict(ev, actor=actor) if ev["kind"] == "READ_APPROVE" else ev, ts, fold=True)
    t._st = st
    return t


class Nobody(unittest.TestCase):
    def test_no_merge_of_today_rests_on_it(self):
        for actor in NOBODY:
            t = ready(actor)
            self.assertIn("nobody", t.s["blocked_by"] or "", actor)
            self.assertIn("nobody", t.refused("Head", dict(MERGE)) or "", actor)
            self.assertIsNone(t.refused("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r8", "points": list(POINTS)}), actor)
            t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})
            self.assertIsNone(t.s["blocked_by"])
            self.assertIsNone(t.refused("Head", dict(MERGE)), actor)

    def test_somebody_s_counts(self):
        for actor in SOMEBODY:
            t = ready(actor)
            self.assertIsNone(t.s["blocked_by"], actor)
            self.assertIsNone(t.refused("Head", dict(MERGE)), actor)

    def test_carried_by_a_pure_push(self):
        for actor in ("", "()"):
            t = ready(actor)
            t.do("CI", {"kind": "NEW_COMMIT", "head": "b" * 40, "size": 9, "pure_merge_of_main": True})
            self.assertIsNotNone(t.refused("Head", dict(MERGE, head="b" * 40)), actor)

    def test_rebuilt_from_an_old_file_and_one_that_merged_folds(self):
        for merged in (False, True):
            t, con = XT(6), db.migrate(db.connect())
            log = [(by, dict(ev, actor="()") if ev["kind"] == "READ_APPROVE" else ev, ts) for by, ev, ts in t.log] + ([("Head", MERGE, t.ts + 60)] if merged else [])
            for n, (by, ev, ts) in enumerate(log):
                con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) VALUES (?,?,?,?,?,?,?,?)", ("T", db.canon(ev), by, f"o{n}", ts, "{}", None, None))
            ledger.rebuild(con, XE)
            s = view(ledger.load_state(con, "T"))
            self.assertEqual((s["stage"], bool(s["merged"])), (6, True) if merged else (5, False))
            if not merged:
                r = ledger.submit(con, {"ticket": "T", "event": MERGE, "signed_by": "Head", "order_ref": "z", "ts": t.ts + 90}, XE)
                self.assertIn("nobody", r["reason"])

    def test_after_a_merge_it_says_nothing(self):
        t = ready("()")
        st = XE.decide(t._st, "Head", dict(MERGE), t.ts + 60, fold=True)
        self.assertNotIn("nobody", view(st)["blocked_by"] or "")


if __name__ == "__main__":
    unittest.main()
