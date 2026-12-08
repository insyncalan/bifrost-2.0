"""Row 2211: the acceptance judge (engine/bifrost/v3_acceptance.py) sees every person message of a number ticket and never passes on a ticket it cannot decide."""
import hashlib
import os
import unittest

from bifrost import board_queue, v3_acceptance as v

T = "12"
FORMS_FOR_12 = [" 12", "012", "#12", 12.0, [12], "\t#0012 \n", [" 12"], 12]


def led(path=(0, 1, 2, 3, 4, 5, 6), over=None):
    over = over or {}
    out = []
    for i, st in enumerate(path):
        e = {"ticket": T, "seq": i + 1, "kind": "X", "stage": st, "source": "gh", "role": "Builder", "result": "pass"}
        out.append(dict(e, **over[i]) if i in over else e)
    return out


def brd(path=(0, 1, 2, 3, 4, 5, 6)):
    return [{"ticket": T, "kind": "BOARD_SET", "idem_key": "BOARD_SET:%s:status:seq%d" % (T, i + 1),
             "payload": {"field": "status", "value": board_queue.status_text(st, None)}} for i, st in enumerate(path)]


def judge(msgs=(), l=None, b=None, n=(), ticket=T):
    return v.check(ticket, led() if l is None else l, brd() if b is None else b, list(n), list(msgs), read_at=1)


def deep(n):
    x = []
    for _ in range(n):
        x = [x]
    return x


class Defect2211(unittest.TestCase):
    def test_the_ticket_is_normalised_once_and_a_person_message_is_seen(self):
        self.assertEqual(judge()["verdict"], "PASS")        # the stub run is clean without a message
        for f in FORMS_FOR_12:
            r = judge([{"ticket": f}])
            self.assertEqual(r["verdict"], "FAIL", (f, r["why"]))
            self.assertEqual(len(r["person_messages"]), 1, f)
        self.assertEqual(judge([{"ticket": "12"}])["verdict"], "FAIL")      # the exact string still counts

    def test_an_undecidable_ticket_is_not_checked_never_unseen(self):
        for f in (None, True, False, float("nan"), [[12]], [12, 13], "1a2", "", " ", "#", "##12", "# 12", "١٢", [], {}):
            r = judge([{"ticket": f}])
            self.assertEqual(r["verdict"], v.NC, (f, r))
            self.assertTrue(any(w.startswith(v.NC) for w in r["why"]), f)
        r = judge([{"note": "no ticket field at all"}])
        self.assertEqual(r["verdict"], v.NC)
        r = judge([{"ticket": None}, {"ticket": " 12"}])                  # a seen message still fails the run
        self.assertEqual(r["verdict"], "FAIL")

    def test_stage_0_entered_twice_fails(self):
        r = judge(l=led((0, 0, 1, 2, 3, 4, 5, 6)), b=brd((0, 0, 1, 2, 3, 4, 5, 6)))
        self.assertEqual(r["verdict"], "FAIL", r["why"])
        self.assertTrue(any("stage 0 is entered twice" in w for w in r["why"]), r["why"])

    def test_an_exact_repeat_fails(self):
        r = judge(l=led((0, 1, 2, 3, 3, 4, 5, 6)), b=brd((0, 1, 2, 3, 3, 4, 5, 6)))
        self.assertEqual(r["verdict"], "FAIL", r["why"])
        self.assertTrue(any("move 2 -> 3 is repeated" in w for w in r["why"]), r["why"])
        self.assertEqual(judge()["verdict"], "PASS")

    def test_a_message_for_another_ticket_is_not_counted(self):
        for f in ("13", " 013", "#13", 13.0, [13]):
            r = judge([{"ticket": f}])
            self.assertEqual(r["person_messages"], [], f)
            self.assertEqual(r["verdict"], "PASS", (f, r["why"]))

    def test_hostile_ticket_values_are_not_checked_without_a_crash(self):
        for f in (10 ** 5000, float("nan"), True, [[[12]]], deep(100000), "9" * 100000, float("inf"), -12, 10 ** 30):
            try:
                r = judge([{"ticket": f}])
            except BaseException as e:      # a crash is the failure this test is for
                self.fail("%s for a hostile ticket" % type(e).__name__)
            self.assertEqual(r["verdict"], v.NC, r["why"])
        for t in (10 ** 5000, deep(100000)):          # the judge's own ticket and a ledger row hostile too
            try:
                v.check(T, [{"ticket": t, "seq": 1, "stage": 0}] + led(), brd(), [], [{"ticket": t}])
            except BaseException as e:
                self.fail("%s for a hostile row ticket" % type(e).__name__)

    def test_an_event_result_missing_or_unknown_is_not_checked_and_fail_without_notifier_fails(self):
        r = judge(l=led(over={2: {"result": None}}))        # ruling A: None is the default word of an unread-by-runner event, kept as PASS
        self.assertEqual(r["verdict"], "PASS", r["why"])
        miss = led()
        del miss[2]["result"]
        for l in (miss, led(over={2: {"result": "weird"}}), led(over={2: {"result": "not checked"}}), led(over={2: {"result": 5}})):
            r = judge(l=l)
            self.assertEqual(r["verdict"], v.NC, r["why"])
            self.assertTrue(any(w.startswith(v.NC) for w in r["why"]), r["why"])
        r = judge(l=led(over={2: {"result": "fail"}}))      # no notifier event: the run fails
        self.assertEqual(r["verdict"], "FAIL")

    def test_the_same_stage_twice_fails_whatever_the_event_but_not_stage_4(self):
        base = (0, 1, 2, 3, 3, 4, 5, 6)
        for over in ({4: {"kind": "Y"}}, {4: {"source": "other"}}, {4: {"role": "Dum-E"}}, {4: {"result": "pass"}}):
            r = judge(l=led(base, over), b=brd(base))
            self.assertTrue(any("move 2 -> 3 is repeated" in w for w in r["why"]), (over, r["why"]))
            self.assertEqual(r["verdict"], "FAIL", over)
        p44 = (0, 1, 2, 3, 4, 4, 5, 6)
        self.assertEqual(judge(l=led(p44, {5: {"kind": "Z", "result": "pass"}}), b=brd(p44))["verdict"], "PASS")

    def test_plain_never_stringifies_a_list_dict_or_huge_int(self):
        class Boom(int):
            def __str__(self):
                raise AssertionError("str() called")
        self.assertIsNone(v._plain(10 ** 5000))
        self.assertIsNone(v._plain(deep(100000)))
        self.assertIsNone(v._plain({"a": 1}))
        self.assertIsNone(v._plain(Boom(10 ** 30)))
        self.assertEqual(v._plain(12), "12")
        self.assertEqual(v._plain("x"), "x")
        self.assertEqual(v._plain(None), "None")
        self.assertEqual(v._plain(True), "True")
        self.assertEqual(v._plain(1.5), "1.5")
        self.assertEqual(v._norm("x", deep(100000), [])[1], True)      # an item that is not a dict: a type test, no str()
        self.assertEqual(v._norm("x", [deep(100000)], [])[1], True)

    def test_a_19_digit_ticket_is_not_decidable_and_an_18_digit_ticket_is(self):
        """AP3 digit limit: 18 digits are a ticket id (every normalised form counts), 19 are not (NOT CHECKED, never counted)."""
        n18, n19 = "1" * 18, "1" * 19

        def run(judge_ticket, msg):
            r = v.check(judge_ticket, [], [], [], [{"ticket": msg}], read_at=1)
            return len(r["person_messages"]), any("cannot be decided" in w for w in r["why"]), r["verdict"]
        for form in ("#" + n18, "0" + n18, " " + n18 + " ", n18):
            self.assertEqual(run(n18, form)[0], 1, form)
        self.assertEqual(run("12", "0" * 19 + "12")[0], 1)      # leading zeros are not digits of the id
        for judge_ticket in ("12", n18):
            count, undecided, verdict = run(judge_ticket, n19)
            self.assertEqual((count, undecided), (0, True), judge_ticket)
            self.assertNotEqual(verdict, "PASS")
        for as_int in (int(n19), [int(n19)], float(10 ** 18)):      # READ (own review): the digit limit holds for an int, a one-element list of it and a float too
            count, undecided, _ = run("12", as_int)
            self.assertEqual((count, undecided), (0, True), as_int)
        self.assertEqual(run(n18, int(n18))[0], 1)      # 18 digits as an int are a ticket id
        count, _, verdict = run(n19, "#" + n19)      # a 19-digit judge ticket is not numeric for the judge: the form is not matched, never a pass
        self.assertEqual(count, 0)
        self.assertNotEqual(verdict, "PASS")

    def test_the_existing_judge_asserts_are_unchanged(self):
        """AP7: engine/tests/test_v3_acceptance.py keeps every assert; a change to it needs the PM R4 and a new pin here (the PR body says none changed)."""
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_v3_acceptance.py")
        with open(path, "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), "65e4f8e658f3ce5bc983e7dc8467620da1b6513c5f8af842d98ef0c1052fea07")

    def test_the_existing_judge_tests_load_and_pass_and_the_kept_rulings_hold(self):
        from tests import test_v3_acceptance as mod
        res = unittest.TestResult()
        unittest.defaultTestLoader.loadTestsFromModule(mod).run(res)
        self.assertGreaterEqual(res.testsRun, 40)
        self.assertEqual([str(x[0]) for x in res.failures + res.errors], [])
        note = {"ticket": T, "kind": "NOTIFY", "status": "sent", "payload": {"lead": "LeadA", "reason": "r", "deadline": "d"}}
        failing = led(over={2: {"result": "fail"}})
        self.assertEqual(judge(l=led(over={i: {"result": None} for i in range(7)}))["verdict"], "PASS")      # A
        self.assertEqual(judge(l=failing, n=[note])["verdict"], "PASS")                                     # B
        self.assertEqual(judge(l=failing)["verdict"], "FAIL")                                               # B
        p44 = (0, 1, 2, 3, 4, 4, 5, 6)
        self.assertEqual(judge(l=led(p44), b=brd(p44))["verdict"], "PASS")                                  # AP3
        r = v.check("T9", [], [], [], [{"ticket": "T9"}, {"ticket": "9"}], read_at=1)                       # C
        self.assertEqual([m["ticket"] for m in r["person_messages"]], ["T9"])


if __name__ == "__main__":
    unittest.main()
