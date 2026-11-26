"""25-11 10:28, ALAN ("the two-amendments fix, tests with them"; MED-HIGH, Lang's read of 4a2ae7b); E1 (Lang, the Head M20599/M20601/M20603, PROVISIONAL): each amendment refused while the row was closed is asked again or said not wanted. Asked again, it settles itself and
what was told before it, not a newer one; another hash (a new one, or the old text) settles nothing. A REVIEW_APPROVE of the text that stands says all of them are not wanted (OUR READING of Alan's 37). One of an earlier close stays until it is answered."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import ledger  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from test_f18_25_11 import CLOSE, L, OBS  # noqa: E402
from test_refused_amendment_25_11 import AMEND, MERGE, SAYS, read  # noqa: E402


def amend(t, h):
    return t.do("FDE", dict(AMEND, hash=h))


def closed(*hashes, opened="REOPEN", t=None):
    t = t or L(6)
    t.do("Head", dict(CLOSE)) if opened == "REOPEN" else t.do("CI", OBS(t, "closed"))
    for h in hashes:
        assert amend(t, h) is not None
    assert (t.do("Head", {"kind": "REOPEN"}) if opened == "REOPEN" else t.do("CI", OBS(t, "open"))) is None
    return t


def merges(t):
    read(t)
    r = t.do("Head", dict(MERGE))
    assert r is None or SAYS in r, r
    return r is None


class Two(unittest.TestCase):
    def test_only_the_older_asked_again(self):
        for told in (("h2", "h3"), ("h3", "h2"), ("b", "a")):
            t = closed(*told)
            self.assertIsNone(amend(t, told[0]))
            self.assertFalse(merges(t), told)
            self.assertIsNone(amend(t, told[1]))
            self.assertTrue(merges(t), told)
            self.assertTrue(t.rebuilt_equal())

    def test_the_newer_settles_the_older(self):
        for told in (("h2", "h3"), ("h3", "h2"), ("h9", "h3", "h5")):
            t = closed(*told)
            self.assertIsNone(amend(t, told[-1]))
            self.assertTrue(merges(t), told)
            self.assertEqual(t.s["body_hash"], told[-1])

    def test_the_middle_of_three(self):
        t = closed("c", "a", "b")
        self.assertIsNone(amend(t, "a"))
        self.assertFalse(merges(t))
        self.assertEqual(t.s["flags"]["amendment_refused"], ["b"])
        self.assertIsNone(amend(t, "b"))
        self.assertTrue(merges(t))

    def test_another_hash_settles_nothing(self):
        for other in ("h9", "v1"):
            for told in (("h2",), ("h2", "h3")):
                t = closed(*told)
                self.assertIsNone(amend(t, other))
                self.assertFalse(merges(t), (other, told))
                self.assertIsNone(amend(t, told[-1]))
                self.assertTrue(merges(t))

    def test_told_twice_its_last_place_counts(self):
        t = closed("h2", "h3", "h2")
        self.assertIsNone(amend(t, "h3"))
        self.assertFalse(merges(t))
        self.assertIsNone(amend(t, "h2"))
        self.assertTrue(merges(t))

    def test_not_wanted_says_it_of_all(self):
        t = closed("h2", "h3")
        self.assertIsNone(t.do("FDE", {"kind": "REVIEW_APPROVE", "hash": "v1", "actor": "fde-2", "lint_ok": True}))
        self.assertNotIn("amendment_refused", t.s["flags"])

    def test_one_of_an_earlier_close_stays(self):
        t = closed("h2")
        closed("h3", t=t)
        self.assertEqual(t.s["flags"]["amendment_refused"], ["h2", "h3"])
        self.assertIsNone(amend(t, "h2"))
        self.assertFalse(merges(t))
        t = closed("h2")
        closed(t=t)                                                                                    # a close with nothing told
        self.assertFalse(merges(t))
        t = closed("h2", "h3")
        closed("h2", t=t)                                                                              # told again: the newest now
        self.assertEqual(t.s["flags"]["amendment_refused"], ["h3", "h2"])
        self.assertTrue(t.rebuilt_equal())

    def test_at_a_look_and_on_a_merged_row(self):
        for step, opened in ((7, "REOPEN"), (8, "REOPEN"), (8, "look")):
            t = closed("h2", "h3", opened=opened, t=L(step))
            self.assertIsNone(amend(t, "h2"))
            t.do("CI", {"kind": "PR_REVERTED"})
            self.assertFalse(merges(t), (step, opened))
            self.assertIsNone(amend(t, "h3"))
            self.assertTrue(merges(t), (step, opened))

    def test_only_the_flag_of_the_text_goes(self):
        t = closed("h2", "h3")
        self.assertIsNone(amend(t, "h2"))
        self.assertEqual((t.s["body_hash"], t.s["flags"]["amendment_refused"]), ("h2", ["h3"]))
        self.assertEqual([json.loads(r[0]).get("refused_amendments") for r in t.con.execute("SELECT event FROM events") if "refused_amendments" in r[0]], [["h2", "h3"]])
        self.assertEqual(view(ledger.load_state(t.con, "T"))["lint"]["hash"], "h2")


if __name__ == "__main__":
    unittest.main()
