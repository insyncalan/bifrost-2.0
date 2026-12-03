"""Row 1934 AP1 to AP6: read_approve_head after a READ RETRACTED line. Made-up read results only, no GitHub, no live KV."""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bifrost import gh_facts  # noqa: E402
from test_gh_facts import PR, CHECKS, H  # noqa: E402

T0, T1, T2 = "2026-12-01T08:00:00Z", "2026-12-01T08:30:00Z", "2026-12-01T08:40:00Z"


def _facts(lines):
    items = []
    for b, t, u in lines:
        c = {"body": b}
        if t is not None:
            c["created_at"] = t
        if u is not None:
            c["user"] = {"login": u}
        items.append(c)
    comments = {"status": "done", "detail": {"issue": 7, "count": len(items), "pages": 1, "complete": True, "store": "comments.clark.7", "last": items}}
    return gh_facts.facts_of(copy.deepcopy(PR), CHECKS, comments, "2026-12-01T12:00:00Z")


def _ra(lines):
    return _facts(lines)["approvals"]["read_approve_head"]


def _apv(who="reader1", t=T1, login=None, head=H, pr=7):
    return ("READ %s %s APPROVE (%s)" % (pr, head[:8], who), t, login or who)


def _ret(who="reader1", t=T2, login=None, head=H, pr=7):
    return ("READ %s %s RETRACTED (%s, took it back)" % (pr, head[:8], who), t, login or who)


class Retraction(unittest.TestCase):
    def test_a_retracted_approve_is_not_checked(self):
        for rt in (T2, T1):      # later, and the same time
            with self.subTest(rt):
                f = _facts([_apv(), _ret(t=rt)])
                self.assertEqual(f["approvals"]["read_approve_head"], gh_facts.NC)
                self.assertIn("approvals.read_approve_head", f["not_checked"])

    def test_a_relayed_retraction_counts(self):
        for login in ("dume", "insyncalan"):
            with self.subTest(login):
                self.assertEqual(_ra([_apv(), _ret(login=login)]), gh_facts.NC)

    def test_a_retraction_that_does_not_fit_changes_nothing(self):
        cases = {
            "another login": [_apv(), _ret(login="reader9")],
            "another head": [_apv(), _ret(head="d" * 40)],
            "another PR": [_apv(), _ret(pr=8)],
            "older than the APPROVE": [_apv(t=T2), _ret(t=T1)],
        }
        for name, lines in cases.items():
            with self.subTest(name):
                self.assertEqual(_ra(lines), "APPROVE")

    def test_another_or_a_newer_approve_counts(self):
        self.assertEqual(_ra([_apv(), _apv("reader2", T0), _ret()]), "APPROVE")
        self.assertEqual(_ra([_apv(t=T0), _ret(t=T1), _apv(t=T2)]), "APPROVE")

    def test_a_changes_stays_changes(self):
        chg = ("READ 7 %s CHANGES (reader2, fix it)" % H[:8], T1, "reader2")
        self.assertEqual(_ra([_apv(), chg, _ret("reader2", T2)]), "CHANGES")
        self.assertEqual(_ra([_apv(), chg, _ret()]), "CHANGES")

    def test_an_unreadable_retraction_is_not_checked(self):
        no_time = ("READ 7 %s RETRACTED (reader1)" % H[:8], None, "reader1")
        no_login = ("READ 7 %s RETRACTED (reader1)" % H[:8], T2, None)
        for name, r in (("no created_at", no_time), ("no user.login", no_login)):
            with self.subTest(name):
                f = _facts([_apv(), r])
                self.assertEqual(f["approvals"]["read_approve_head"], gh_facts.NC)
                self.assertIn("approvals.read_approve_head", f["not_checked"])
        other = ("READ 7 %s RETRACTED (reader2)" % H[:8], None, "reader2")      # names another reader: reader1's APPROVE stays
        self.assertEqual(_ra([_apv(), other]), "APPROVE")


if __name__ == "__main__":
    unittest.main()
