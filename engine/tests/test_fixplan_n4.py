"""Fix plan N4 (=C3): the stage-0 lint FAIL names the lead from the KV owner and sends 'make it compliant'.
A failing row with owner X -> exactly one job to X (the name trimmed, a plain lead name). No owner, or an owner that is not a readable lead name -> NOT CHECKED with the reason, no job sent.
Tool: tools/ready_fix_tick.py. Every handle is a stub; sender stubbed; no network, no real KV, nothing sent."""
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "tools"))
import ready_fix_tick as tick  # noqa: E402

BAD = "this body is not a ticket"      # fails the ready lint
PASS = {"pass": True, "codes": [], "stamp": "current"}
NOW = 1000


class Items:
    def __init__(self, rows):
        self.r = rows

    def rows(self):
        return self.r

    def failed_lines(self):
        return []


class Hist:
    def get(self, t):
        return ({"body": BAD},)


class Args:
    apply = False


def row(owner, missing=False):
    r = {"stage": 0, "stage_numbering": 2}
    if not missing:
        r["owner"] = owner
    return r


def dry(owner, missing=False):
    return tick.sweep(Items({"7": row(owner, missing)}), Hist(), None, Args(), lambda: NOW, {}, None, lambda d: PASS)


def applied(owner, missing=False):
    """gather + drive live with the real job_sender over a tmp outbox and a stub sender. -> (rep, [(to, text)])."""
    why = {}
    tk, nc = tick.gather({"7": row(owner, missing)}, lambda t: {"body": BAD}, lambda d: PASS, None, why)
    sent = []
    d = tempfile.mkdtemp()
    send = tick.job_sender(os.path.join(d, "o.db"), lambda to, text, key: sent.append((to, text)), lambda: NOW)
    rep = tick.ready_driver.drive(tk, NOW, live=True, send=send, move=lambda t: None, open_jobs=())
    tick.why_owner(rep, why)
    return rep, sent, nc


def deep(n):
    x = "Cap"
    for _ in range(n):
        x = [x]
    return x


NOT_A_LEAD = [
    ("padded-newline", "Cap\nStark"),
    ("option-like", "--no-gh"),
    ("two-names", "Cap, Stark"),
    ("slash", "../Cap"),
    ("space-inside", "Cap Stark"),
    ("placeholder-none", "none"),
    ("placeholder-null", "null"),
    ("placeholder-unknown", "Unknown"),
    ("placeholder-tbd", "TBD"),
    ("dash", "-"),
    ("huge", "x" * 100000),
    ("nul", "Cap\x00"),
    ("unicode-ws-only", "​"),
    ("bytes", b"Cap"),
    ("float-nan", float("nan")),
    ("int", 5),
    ("bool-true", True),
    ("bool-false", False),
    ("list", ["Cap"]),
    ("dict", {"a": 1}),
    ("deep-list", deep(5000)),
]
NO_OWNER = [("none", None), ("empty", ""), ("blank", "   ")]


class FailRowOwnerNamed(unittest.TestCase):
    def test_owner_gets_exactly_one_job(self):
        rep, sent, nc = applied("Cap")
        self.assertEqual([j["lead"] for j in rep["jobs"]], ["Cap"])
        self.assertEqual([s[0] for s in sent], ["Cap"])
        self.assertIn("make it compliant", sent[0][1])
        self.assertEqual(rep["not_checked"], [])

    def test_owner_is_trimmed_to_the_name(self):
        rep, sent, _ = applied("  Cap \t")
        self.assertEqual([j["lead"] for j in rep["jobs"]], ["Cap"])
        self.assertEqual([s[0] for s in sent], ["Cap"])

    def test_dry_run_names_the_trimmed_owner(self):
        rep, nc, _ = dry(" Banner ")
        self.assertEqual([j["lead"] for j in rep["jobs"]], ["Banner"])

    def test_second_send_same_day_is_not_a_second_job(self):
        tk, _ = tick.gather({"7": row("Cap")}, lambda t: {"body": BAD}, lambda d: PASS)
        sent = []
        d = tempfile.mkdtemp()
        send = tick.job_sender(os.path.join(d, "o.db"), lambda to, text, key: sent.append(to), lambda: NOW)
        for _ in range(2):
            tick.ready_driver.drive(tk, NOW, live=True, send=send, move=lambda t: None, open_jobs=())
        self.assertEqual(sent, ["Cap"])


class NoOwnerNotChecked(unittest.TestCase):
    def check(self, owner, missing=False):
        rep, sent, nc = applied(owner, missing)
        self.assertEqual(sent, [], "a job went out for owner %r" % (str(owner)[:30],))
        self.assertEqual(rep["jobs"], [])
        self.assertEqual(len(rep["not_checked"]), 1)
        return rep["not_checked"][0]["why"]

    def test_missing_owner_key(self):
        why = self.check(None, missing=True)
        self.assertIn("owner", why)

    def test_no_owner_values(self):
        for name, o in NO_OWNER:
            with self.subTest(name):
                self.assertIn("owner", self.check(o))

    def test_unreadable_owner_values_say_unreadable_owner(self):
        for name, o in NOT_A_LEAD:
            with self.subTest(name):
                why = self.check(o)
                self.assertIn("owner", why)
                self.assertIn("not a lead name", why)

    def test_dry_run_lists_no_job_for_them(self):
        for name, o in NOT_A_LEAD + NO_OWNER:
            with self.subTest(name):
                rep, nc, _ = dry(o)
                self.assertEqual(rep["jobs"], [])
                self.assertEqual(len(rep["not_checked"]), 1)
                self.assertIn("owner", rep["not_checked"][0]["why"])

    def test_the_reason_does_not_echo_a_huge_owner(self):
        rep, _, _ = dry("x" * 100000)
        self.assertLess(len(rep["not_checked"][0]["why"]), 400)

    def test_job_sender_refuses_a_lead_that_is_not_a_name(self):
        sent = []
        send = tick.job_sender(os.path.join(tempfile.mkdtemp(), "o.db"), lambda to, text, key: sent.append(to), lambda: NOW)
        for bad in ("--no-gh", "a\nb", "Cap, Stark", "none", 5, None, True):
            with self.subTest(repr(bad)):
                with self.assertRaises(Exception):
                    send({"ticket": "7", "lead": bad, "reasons": ["READY_LINT"]})
        self.assertEqual(sent, [])


class PassingRowNeedsNoOwner(unittest.TestCase):
    def test_a_row_that_passes_is_not_flagged_for_its_owner(self):
        tk, nc = tick.gather({"7": row(None, missing=True)}, lambda t: {"body": BAD}, lambda d: PASS)
        self.assertIsNone(tk["7"]["lead"])
        self.assertEqual(nc, [])


if __name__ == "__main__":
    unittest.main()
