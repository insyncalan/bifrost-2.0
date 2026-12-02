"""Row 1897: a stopped ticket keeps the lead of its claim file; re-entry never hands it to another lead."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import reentry_tick  # noqa: E402
from bifrost import pickup  # noqa: E402

OK = lambda t, lead: {"result": "pass", "failing": []}  # noqa: E731


def names(plan):
    return {t: " ".join(c) for t, c in plan["skipped"]}


class Lead(unittest.TestCase):
    def test_a_stopped_ticket_is_entered_for_its_claim_lead(self):
        p = pickup.pickup_plan({"A": 0, "B": 0}, ["A", "B"], ["7"], 10, OK, {"7": "B"})
        self.assertEqual(p["entries"], [("B", "7")])
        self.assertEqual(p["skipped"], [])

    def test_another_lead_with_a_free_slot_is_not_offered_it(self):
        p = pickup.pickup_plan({"A": 0, "B": 0}, ["A", "B"], ["7"], 10, OK, {"7": "B"})
        self.assertEqual([e for e in p["entries"] if e[0] == "A"], [])
        p = pickup.pickup_plan({"A": 0}, ["A"], ["7"], 10, OK, {"7": "B"})
        self.assertEqual(p["entries"], [])
        self.assertIn("B", names(p)["7"])

    def test_a_full_lead_does_not_pass_its_stopped_ticket_on(self):
        p = pickup.pickup_plan({"A": 0, "B": 10}, ["B", "A"], ["7"], 10, OK, {"7": "B"})
        self.assertEqual(p["entries"], [])
        self.assertEqual([t for t, _ in p["skipped"]], ["7"])
        self.assertIn("B", names(p)["7"])

    def test_an_unread_claim_lead_is_not_checked_and_not_offered(self):
        p = pickup.pickup_plan({"A": 0}, ["A"], ["7"], 10, OK, {"7": None})
        self.assertEqual(p["entries"], [])
        self.assertTrue(names(p)["7"].startswith("not checked"))

    def test_a_ticket_that_is_not_stopped_goes_to_any_lead(self):
        p = pickup.pickup_plan({"A": 0, "B": 0}, ["A", "B"], ["7", "8"], 10, OK, {"8": "B"})
        self.assertEqual(p["entries"], [("A", "7"), ("B", "8")])

    def test_the_check_names_stay_first_and_the_lead_follows(self):
        bad = lambda t, lead: {"result": "fail", "failing": [{"check": "hash_matches"}]}  # noqa: E731
        p = pickup.pickup_plan({"A": 0}, ["A"], ["7"], 10, bad, {"7": "B"})
        self.assertEqual(p["skipped"][0][1][0], "hash_matches")
        self.assertIn("B", p["skipped"][0][1][1])

    def test_the_listing_does_not_depend_on_the_order_of_the_leads(self):
        bad = lambda t, lead: {"result": "fail", "failing": [{"check": "hash_matches"}]}  # noqa: E731
        got = [pickup.pickup_plan({"A": 0, "B": 0, "C": 0}, ls, ["7"], 10, bad, {"7": "B"})["skipped"]
               for ls in (["A", "B", "C"], ["B", "A", "C"], ["C", "B", "A"])]
        self.assertEqual(got[0], got[1])
        self.assertEqual(got[0], got[2])
        self.assertEqual(got[0][0][1][0], "hash_matches")
        self.assertIn("B", got[0][0][1][1])


class Order(unittest.TestCase):
    def test_the_order_and_the_limit_are_unchanged(self):
        st = [("9", 300, "A"), ("5", 100, "B"), ("7", 200, None)]
        self.assertEqual(pickup.reentry_queue(st, ["1", "5", "2"]), ["5", "7", "9", "1", "2"])
        self.assertEqual(pickup.reentry_queue([(t, a) for t, a, _ in st], ["1"]), ["5", "7", "9", "1"])
        q = [str(i) for i in range(20)]
        self.assertEqual(len(pickup.pickup_plan({"A": 0}, ["A"], q, 10, OK)["entries"]), 10)


def old_pickup_plan(ledger_state, leads, queue, limit=10, entry_ok=None):
    """The body of pickup_plan before the claim map existed (copied, not imported)."""
    entries, shortfall, skipped, used = [], [], [], set()
    seen_skip = set()
    state = ledger_state if isinstance(ledger_state, dict) else {}
    for lead in leads:
        have = state.get(lead)
        if not isinstance(have, int) or isinstance(have, bool):
            shortfall.append((lead, None, None, pickup.NC + ": the Build count of this lead was not read"))
            continue
        need = limit - have
        if need <= 0:
            continue
        got = 0
        for t in queue:
            if got >= need:
                break
            if t in used:
                continue
            try:
                r = entry_ok(t, lead)
                passed = r is True or (isinstance(r, dict) and r.get("result") == "pass")
                codes = [] if passed else [str(f.get("check")) for f in (r.get("failing") or []) if isinstance(f, dict)] if isinstance(r, dict) else []
            except Exception as e:
                passed, codes = False, [pickup.NC + ": " + type(e).__name__]
            if not passed:
                if t not in seen_skip:
                    seen_skip.add(t)
                    skipped.append((t, codes))
                continue
            used.add(t)
            entries.append((lead, t))
            got += 1
        if got < need:
            shortfall.append((lead, have, need - got, "no enterable ticket in the queue" if queue else "the queue is empty"))
    return {"entries": entries, "shortfall": shortfall, "skipped": skipped}


class WithoutMap(unittest.TestCase):
    def check_same(self, state, leads, queue, limit, ok, **kw):
        self.assertEqual(pickup.pickup_plan(state, leads, queue, limit, ok, **kw), old_pickup_plan(state, leads, queue, limit, ok))

    def test_a_ticket_skipped_for_one_lead_and_entered_for_the_next_keeps_both_lists(self):
        ok = lambda t, lead: {"result": "pass" if lead == "B" else "fail", "failing": [{"check": "c"}]}  # noqa: E731
        self.check_same({"A": 0, "B": 0}, ["A", "B"], ["7"], 10, ok)
        self.check_same({"A": 0, "B": 0}, ["A", "B"], ["7"], 10, ok, stopped_leads=None)
        self.check_same({"A": 0, "B": 0}, ["A", "B"], ["7"], 10, ok, stopped_leads={})

    def test_seeded_random_cases_match_the_old_function(self):
        import random
        rnd = random.Random(1897)
        for _ in range(2000):
            leads = rnd.sample(["A", "B", "C", "D"], rnd.randint(1, 4))
            state = {l: rnd.choice([0, 3, 9, 10, 12, None, "x"]) for l in leads if rnd.random() < 0.9}
            queue = [str(i) for i in rnd.sample(range(8), rnd.randint(0, 8))]
            verdict = {(t, l): rnd.choice(["pass", "fail", "raise", "true"]) for t in queue for l in leads}

            def ok(t, lead, verdict=verdict):
                v = verdict[(t, lead)]
                if v == "raise":
                    raise ValueError("x")
                if v == "true":
                    return True
                return {"result": v, "failing": [{"check": "c" + t}, "junk"]}
            kw = rnd.choice([{}, {"stopped_leads": None}, {"stopped_leads": {}}, {"stopped_leads": []}])
            self.check_same(state, leads, queue, rnd.choice([1, 2, 5, 10]), ok, **kw)


class Tick(unittest.TestCase):
    ROWS = {"7": {"row": 7, "stage": 1, "stage_numbering": 2, "stopped": {"at": 1, "reason": "r", "by": "x"}}}

    def run_for(self, lead, owners):
        facts = {"7": {"claim": {"owners": owners}}}
        with mock.patch.object(reentry_tick.entry_check, "entry_check", return_value={"result": "pass", "failing": []}):
            return reentry_tick.plan(self.ROWS, [], facts, lead, 0, 10)

    def test_the_dry_tick_enters_a_stopped_ticket_for_its_claim_lead(self):
        own = self.run_for("B", ["B"])
        self.assertEqual([(e["lead"], e["ticket"]) for e in own["enter"]], [("B", "7")])
        other = self.run_for("A", ["B"])
        self.assertEqual(other["enter"], [])
        self.assertIn("B", " ".join(other["skipped"][0]["why"]))
        self.assertEqual(self.run_for("B", ["B", "C"])["enter"], [])

    BAD = {"no at": {"reason": "r", "by": "x"}, "at yesterday": {"at": "yesterday", "reason": "r", "by": "x"},
           "at None": {"at": None, "reason": "r", "by": "x"}, "at empty": {"at": "", "reason": "r", "by": "x"},
           "at ISO string": {"at": "2026-11-28T10:00:00Z", "reason": "r", "by": "x"}, "a str": "stopped",
           "a list": [1, "r", "x"], "no by": {"at": 1, "reason": "r"}, "at a list": {"at": [1], "reason": "r", "by": "x"}}

    def test_a_malformed_stop_is_entered_for_no_lead(self):
        for name, bad in self.BAD.items():
            rows = {"7": {"row": 7, "stage": 1, "stage_numbering": 2, "stopped": bad}}
            facts = {"7": {"claim": {"owners": ["B"]}}}
            for lead in ("A", "B"):
                with mock.patch.object(reentry_tick.entry_check, "entry_check", return_value={"result": "pass", "failing": []}):
                    got = reentry_tick.plan(rows, ["7"], facts, lead, 0, 10)
                self.assertEqual(got["enter"], [], (name, lead))
                self.assertTrue(got["not_checked"], (name, lead))


if __name__ == "__main__":
    unittest.main()
