"""P3 (row 1815, plan C7c): the QA start decision. For each ticket at stage 3 (QA) one `qa_run.sh --repo DIR --head SHA --base SHA` is due per head, and the stale facts folder of that head is listed to clear first.
Shadow first (plan O8): nothing is started unless live is exactly True. Facts that were not gathered are not checked, never a start and never a pass."""
import unittest

from bifrost import qa_start as s

H1, H2, B = "a" * 40, "b" * 40, "c" * 40
TK = {"T1": {"stage": 3}}


def facts(**kw):
    f = {"repo": "/srv/clark", "head": H1, "base": B, "verdict_heads": [], "facts_verdict": False}
    f.update(kw)
    return f


class Start(unittest.TestCase):
    def test_a_ticket_in_qa_with_no_verdict_gets_one_start(self):
        got = []
        out = s.drive_start(TK, lambda t: facts(), live=True, start=got.append)
        self.assertEqual(out["starts"], 1)
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]["ticket"], got[0]["repo"], got[0]["head"], got[0]["base"]), ("T1", "/srv/clark", H1, B))
        self.assertEqual(got[0]["command"], ["qa_run.sh", "--repo", "/srv/clark", "--head", H1, "--base", B])

    def test_other_stages_are_not_looked_at(self):
        seen = []
        tk = {"T1": {"stage": 2}, "T2": {"stage": 4}, "T3": {"stage": None}, "T4": "x"}
        out = s.drive_start(tk, lambda t: seen.append(t) or facts())
        self.assertEqual((out["items"], out["starts"], seen), ([], 0, []))

    def test_the_same_head_is_started_once_and_a_new_head_again(self):
        got = []
        out1 = s.drive_start(TK, lambda t: facts(), live=True, start=got.append)
        out2 = s.drive_start(TK, lambda t: facts(), live=True, start=got.append, done=out1["started"])
        self.assertEqual((out1["starts"], out2["starts"], len(got)), (1, 0, 1))
        out3 = s.drive_start(TK, lambda t: facts(head=H2), live=True, start=got.append, done=out1["started"])
        self.assertEqual((out3["starts"], len(got)), (1, 2))

    def test_a_head_with_a_verdict_is_not_started(self):
        got = []
        out = s.drive_start(TK, lambda t: facts(verdict_heads=[H1]), live=True, start=got.append)
        self.assertEqual((out["starts"], got, out["items"]), (0, [], []))
        out = s.drive_start(TK, lambda t: facts(head=H2, verdict_heads=[H1]), live=True, start=got.append)
        self.assertEqual(out["starts"], 1)                               # a verdict on another head does not count

    def test_a_bad_sha_or_no_repo_is_not_checked(self):
        for bad in (facts(head="abc123"), facts(base="main"), facts(head=None), facts(base=H1.upper()), facts(repo=""), facts(repo=None), facts(repo="  ")):
            got = []
            out = s.drive_start(TK, lambda t: bad, live=True, start=got.append)
            self.assertEqual((out["starts"], got, len(out["not_checked"])), (0, [], 1), bad)
            self.assertEqual(out["not_checked"][0]["ticket"], "T1")


class Clear(unittest.TestCase):
    def test_a_stale_verdict_folder_is_listed_to_clear_first(self):
        out = s.drive_start(TK, lambda t: facts(facts_verdict=True))
        self.assertEqual(out["items"][0]["clear"], ["facts/local-" + H1[:8]])
        out = s.drive_start(TK, lambda t: facts())
        self.assertEqual(out["items"][0]["clear"], [])


class Shadow(unittest.TestCase):
    def test_shadow_starts_nothing_and_live_needs_a_start(self):
        got = []
        out = s.drive_start(TK, lambda t: facts(), start=got.append)
        self.assertEqual((out["shadow"], out["starts"], got, len(out["items"]), out["started"]), (True, 0, [], 1, []))
        self.assertTrue(s.drive_start(TK, lambda t: facts(), live="yes")["shadow"])
        with self.assertRaises(s.DriverError):
            s.drive_start(TK, lambda t: facts(), live=True)
        tk = {"T1": {"stage": 3}, "T2": {"stage": 3}}

        def boom(item):
            if item["ticket"] == "T1":
                raise OSError("no box")
            got.append(item["ticket"])
        out = s.drive_start(tk, lambda t: facts(), live=True, start=boom)
        self.assertEqual((got, out["starts"], [n["ticket"] for n in out["not_checked"]]), (["T2"], 1, ["T1"]))
        self.assertEqual(out["started"], [("T2", H1)])

    def test_unread_facts_are_not_checked(self):
        def raises(t):
            raise OSError("x")
        for fo in (lambda t: None, lambda t: "x", raises):
            got = []
            out = s.drive_start(TK, fo, live=True, start=got.append)
            self.assertEqual((out["starts"], got, len(out["not_checked"])), (0, [], 1))

    def test_a_missing_verdict_heads_is_not_checked_never_a_default(self):
        for bad in (None, "x", 0, {"a": 1}):
            f = facts(verdict_heads=bad)
            out = s.drive_start(TK, lambda t, f=f: f)
            self.assertEqual((len(out["items"]), len(out["not_checked"])), (0, 1), bad)
        f = facts()
        del f["verdict_heads"]
        out = s.drive_start(TK, lambda t: f)
        self.assertEqual((len(out["items"]), len(out["not_checked"])), (0, 1))
        for ok in ([], (), {H2}, frozenset()):
            self.assertEqual(len(s.drive_start(TK, lambda t, ok=ok: facts(verdict_heads=ok))["items"]), 1, ok)

    def test_a_missing_facts_verdict_is_not_checked_never_a_default(self):
        for bad in (None, "yes", 1, 0, []):
            f = facts(facts_verdict=bad)
            out = s.drive_start(TK, lambda t, f=f: f)
            self.assertEqual((len(out["items"]), len(out["not_checked"])), (0, 1), bad)
        f = facts()
        del f["facts_verdict"]
        out = s.drive_start(TK, lambda t: f)
        self.assertEqual((len(out["items"]), len(out["not_checked"])), (0, 1))
        self.assertEqual(s.drive_start(TK, lambda t: facts(facts_verdict=True))["items"][0]["clear"], ["facts/local-" + H1[:8]])


if __name__ == "__main__":
    unittest.main()
