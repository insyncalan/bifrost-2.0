"""25-11 12:47, ALAN (R11, M20967/M20971; FINAL): "at the three doors only; a name list later". At the door of READ_APPROVE, REVIEW_APPROVE and AMENDMENT_APPROVED an actor with no letter or digit is refused, and where names are compared there, they are
compared without brackets round the whole ("(bob)" is bob), without zero-width characters and in compatibility form (NFKC: full-width letters). READ_CHANGES, BUILDER_ASSIGNED, CREATED and fixed_by take what they took; MERGED asks what it asked. An old log folds.
READINGS (the safe side): what is refused today stays refused (the forms are asked beside the names as told). Brackets round the whole: every "(" or "<" pair, nested or side by side, when no word stands outside of them ("(bob)(x)" is bob and x; "r9 (for bob)" is r9, as before).
Zero width: the characters of format, the default ignorable and the control characters that are no space. Letter or digit: a letter or a decimal digit of any script, after those are taken away and in NFKC. AMENDMENT_APPROVED compares no name today, so there it is the refusal only.
The builder put in place is asked in these forms too (a row stored by older code has no list of builders)."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import ledger  # noqa: E402
from test_f18_25_11 import L  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XE, XT  # noqa: E402

NOBODY = ("()", "-", "@", "...", "\u200b", "\u200d\ufeff", "(\u2060)", "\u3164", "\U0001f600", "@@", "\u2800", "_", "<>", "\u0301", "\x07", "\uff08\uff09", "\U00010107")
SOMEBODY = ("x", "0", "\u0663", "\u674e", "\u041c\u0430\u0440\u0438\u044f", "(r9)", "\uff52\uff19", "@r9", "\u2461")      # a letter or a decimal digit of any script
NO_NAME = "no letter or digit"
# forms of "bob" as the one who reads or stamps
FORMS = ("(bob)", "<bob>", "((Bob))", "<(bob)>", "( bob )", "(bob).", "@(bob)", "(bob)(x)", "\uff08bob\uff09", "\u207dbob\u207e", "\ufe64bob\ufe65",
         "b\u200bob", "\u200bbob", "bo\u00adb", "b\u2060o\ufeffb", "b\ufe0fob", "b\u034fob", "bo\x07b", "b\ufff9ob", "b\u202eob", "b\u3164ob", "\U000e0062bob",
         "\uff42\uff4f\uff42", "\uff22\uff2f\uff22", "\U0001d41bob", "\u24d1ob", "(\uff42\u200bo\u00adb)", "(bob (x))", "(\u200b) (bob)")
# forms of "bob" as the one who is said to have done it, the reader is bob
SAID = ("\uff42\uff4f\uff42", "b\u200bob", "x, \uff22ob", "(b\u2060ob)", "@\uff42ob", "x\nb\u00adob", "bo\x07b", "x\n\uff42ob")
OTHER = (("bob", "(bobby)"), ("bob", "r9 (for bob)"), ("bob", "r9 <bob@b.c>"), ("bob", "(x (bob))"), ("bob", "(x) r9 (bob)"), ("bob", "\uff42\uff4f\uff42\uff42\uff59"), ("(bob)", "(ann)"), ("bob", "bo\u0301b"), ("\uff42ob", "ann"), ("bob", "(r9)"), ("bob", "b ob"))


def row(author, step):
    t = XT.__new__(XT)
    t.E, t._st, t.ts, t.log = XE, None, 1_700_000_000, []
    t.do("Head", {"kind": "CREATED", "hash": "v1", "points": list(POINTS), "author_actor": author})
    return t.reach(step)


def read(actor, head=H1, kind="READ_APPROVE"):
    return {"kind": kind, "head": head, "actor": actor, "points": list(POINTS)}


def stamp(actor):
    return {"kind": "REVIEW_APPROVE", "hash": "v1", "actor": actor, "lint_ok": True}


def amend(actor, h="v2"):
    return {"kind": "AMENDMENT_APPROVED", "hash": h, "actor": actor}


def build(t, *who):
    for n in who:
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": n, "points_hash": "v1"})


def at(door, said):
    """A row where `said` wrote, builds, built (in this PR; in an earlier one of it) or fixed the change, and the event that asks a name there."""
    if door == "stamp":
        return row(said, 0), stamp
    if door == "author":
        return row(said, 4), read
    t = XT(4)
    if door == "current":
        build(t, said)
        t._st["context"]["pr"].pop("builders")                                                        # a row stored by older code
    elif door == "builder":
        build(t, said, "fde-7")
    elif door == "fixer":
        t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 9, "fixed_by": said})
    else:
        t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 9, "fixed_by": said})
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        t.do("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H1, "size": 9})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
        t.green(H1)
    return t, read


DOORS = ("stamp", "author", "current", "builder", "fixer", "earlier")


class Nobody(unittest.TestCase):
    def test_a_name_with_no_letter_or_digit_is_refused_at_the_three_doors(self):
        for actor in NOBODY:
            for t, by, ev in ((XT(0), "FDE", stamp(actor)), (XT(4), "FDE", read(actor)), (XT(4), "Product Manager", read(actor)), (XT(1), "FDE", amend(actor)), (XT(4), "FDE", amend(actor)), (XT(7), "FDE", amend(actor))):
                self.assertIn(NO_NAME, t.refused(by, ev) or "", (ev["kind"], t.stage, actor))

    def test_one_of_any_script_is_taken(self):
        for actor in SOMEBODY:
            for t, ev in ((XT(0), stamp(actor)), (XT(4), read(actor)), (XT(4), amend(actor))):
                self.assertIsNone(t.refused("FDE", ev), (ev["kind"], actor))

    def test_the_name_is_kept_as_it_was_told(self):
        t = XT(4)
        self.assertEqual(t.do("FDE", read("(\uff52\u200b9)"))["read"]["actor"], "(\uff52\u200b9)")

    def test_the_other_doors_take_what_they_took(self):
        for name in NOBODY + FORMS:
            t = row(name, 2)
            self.assertIsNone(t.refused("Head", {"kind": "BUILDER_ASSIGNED", "builder": name, "points_hash": "v1"}), name)
            t = XT(4)
            self.assertIsNone(t.refused("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 9, "fixed_by": name}), name)
            self.assertIsNone(XT(4).refused("FDE", read(name, kind="READ_CHANGES")), name)
        for door in ("current", "builder", "author"):                                                 # and compare as they did: a CHANGES gives nothing
            t, _ = at(door, "bob")
            for name in ("(bob)", "\uff42ob", "b\u200bob"):
                self.assertIsNone(t.refused("FDE", read(name, kind="READ_CHANGES")), (door, name))
                t, _ = at(door, "bob")


class Forms(unittest.TestCase):
    def test_the_same_person_in_every_form_at_every_door(self):
        for said, actor in [("bob", f) for f in FORMS] + [("Bob", f) for f in FORMS[:3]] + [(f, "bob") for f in SAID] + [("(bob)", "(\uff42ob)"), ("x, Anna\u200b B", "(anna b)")]:
            for door in DOORS:
                t, ev = at(door, said)
                r = t.refused("FDE", ev(actor))
                self.assertIsNotNone(r, (door, said, actor))
                self.assertNotIn(NO_NAME, r)

    def test_another_person_at_every_door(self):
        for said, actor in OTHER:
            for door in DOORS:
                t, ev = at(door, said)
                self.assertIsNone(t.refused("FDE", ev(actor)), (door, said, actor))

    def test_no_author_is_nobody_s_name(self):
        for actor in ("null", "(null)", "undefined"):
            self.assertIsNone(row(None, 0).refused("FDE", stamp(actor)), actor)
            self.assertIsNone(row(None, 4).refused("FDE", read(actor)), actor)

    def test_what_was_refused_stays_refused(self):
        for said, actor in (("x\u200bbob", "bob"), ("jose", "jose\u0301"), ("bob", "x\u200bbob"), ("x\u00b2", "X\u00b2"), ("@bob", "bob (x)"), ("bob", "bob\u200b")):
            for door in DOORS:
                t, ev = at(door, said)
                self.assertIsNotNone(t.refused("FDE", ev(actor)), (door, said, actor))

    def test_each_comparison_says_its_own_reason(self):
        for door, words in (("stamp", "cannot approve their own ticket"), ("author", "cannot read their own ticket"), ("current", "the builder cannot read their own work"), ("builder", "also after another builder took over"), ("earlier", "also after another builder took over"), ("fixer", "a change they made")):
            t, ev = at(door, "bob")
            self.assertIn(words, t.refused("FDE", ev("(\uff42ob)")) or "", door)


class Amendment(unittest.TestCase):
    def test_no_name_is_compared_at_an_amendment(self):
        for actor in ("pm-1", "fde-9", "(pm-1)"):                                                     # the author, the builder: as before
            self.assertIsNone(XT(4).refused("FDE", amend(actor)), actor)

    def test_one_by_nobody_told_while_closed_is_not_waited_for(self):
        for actor, held in (("@", False), ("r9", True)):                                              # the open row would not take it: it is not asked again
            t = L(6)
            self.assertIsNone(t.do("Head", {"kind": "CLOSE", "close_kind": "withdrawn", "ref": "r", "reason": "r"}))
            self.assertIn("closed", t.do("FDE", amend(actor)) or "", actor)
            self.assertIsNone(t.do("Head", {"kind": "REOPEN"}))
            self.assertEqual("amendment" in (t.s["blocked_by"] or ""), held, actor)
            self.assertTrue(t.rebuilt_equal())


class Log(unittest.TestCase):
    def test_the_live_row_is_the_rebuilt_row(self):
        t = L(0)
        self.assertIsNotNone(t.do("FDE", stamp("(PM-1)")))
        self.assertIsNotNone(t.do("FDE", stamp("-")))
        self.assertIsNone(t.do("FDE", stamp("(fde-2)")))
        self.assertTrue(t.rebuilt_equal())
        t = L(4)
        for a in ("(fde-9)", "()", "\uff50m-1"):
            self.assertIsNotNone(t.do("FDE", read(a)), a)
        self.assertIsNone(t.do("FDE", read("-", kind="READ_CHANGES")))
        self.assertIsNone(t.do("FDE", read("(r9)")))
        self.assertTrue(t.rebuilt_equal())
        self.assertEqual(t.s["stage"], 5)

    def rebuilt(self, step, ev, *before):
        t = L(step)
        for by, e in before:
            self.assertIsNone(t.do(by, e))
        self.assertIsNotNone(t.do("FDE", dict(ev)), ev)                                               # at the door of today: refused
        r = t.con.execute("SELECT * FROM events ORDER BY seq DESC LIMIT 1").fetchone()
        t.con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) VALUES (?,?,?,?,?,?,?,?)", ("T", json.dumps(ev), "FDE", "old", t.ts + 60, r["rulesets"], r["to_state"], r["to_state"]))
        ledger.rebuild(t.con, XE)
        return t.s

    def test_what_was_taken_folds(self):
        fixed = ("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 9, "fixed_by": "bob"})
        for actor in ("()", "-", "\u200b", "(pm-1)", "\uff50m-1", "pm\u200b-1"):
            self.assertEqual(self.rebuilt(0, stamp(actor))["lint"]["review_actor"], actor)
            self.assertEqual(self.rebuilt(4, read(actor))["read"]["actor"], actor)
        for actor in ("()", "@"):
            self.assertEqual(self.rebuilt(4, amend(actor))["body_hash"], "v2")
        for actor in ("(fde-9)", "\uff46de-9", "fde\u200b-9", "@fde-9"):
            self.assertEqual(self.rebuilt(4, read(actor))["read"]["actor"], actor)
        for actor in ("(bob)", "\uff42ob"):
            self.assertEqual(self.rebuilt(4, read(actor), fixed)["read"]["actor"], actor)

    def test_a_read_by_nobody_stored_before(self):
        t = XT(6)
        t._st["context"]["read"]["actor"] = "@@"
        build(t, "fde-7")
        u = XT(6)
        u._st["context"]["read"]["actor"] = "@@"
        u.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "@@", "points_hash": "v1"})
        self.assertIn("by nobody", t.refused("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}) or "")      # N4 (the Head 25-11 13:48, PROVISIONAL): a read by nobody carries no merge of today (it did)  [26-11 11:27 Dubai: STALE label, ruled final: Alan 25-11 14:31 item 3: 'N4: yes, a read with no real reader name does not count.' (alan-answers-14-31-25-11.md:4, :9); Lang stale-labels-6a3ee89]
        self.assertIsNotNone(u.refused("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}))


if __name__ == "__main__":
    unittest.main()
