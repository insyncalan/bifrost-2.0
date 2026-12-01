"""Row 1884, piece a: the pure Ready fix loop (fix_ticket) with fake adapters. The fixer is never trusted: the lint decides."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import ready, ready_driver, ready_fix, ready_fix_live  # noqa: E402

FX = Path(__file__).resolve().parent / "fixtures" / "ready"
GOOD = (FX / "pass_ten.md").read_text()
BAD = (FX / "fail_four.md").read_text()          # 4 cases: CASES_COUNT
BAD_SIZE = GOOD.replace("Size: M\n", "")          # SIZE
AP_BODY = BAD + "\n| AP1 | a point | tests |\nDoD-1 | done | x\n"
FIXED = GOOD + "\n| AP1 | a point | tests |\nDoD-1 | done | x\n"


class Rig:
    """Fake adapters that record every call. fixes: bodies handed out in turn (an Exception instance is raised)."""

    def __init__(self, fixes=(), stored=None, write_result=True, escalate_exc=None, restamp_exc=None):
        self.fixes, self.calls, self.stored = list(fixes), [], stored
        self.write_result, self.escalate_exc, self.restamp_exc = write_result, escalate_exc, restamp_exc

    def fixer(self, ticket, body, reasons):
        self.calls.append(("fixer", reasons))
        f = self.fixes.pop(0) if self.fixes else body
        if isinstance(f, Exception):
            raise f
        return f

    def lint(self, body):
        self.calls.append(("lint",))
        return ready.ready_lint(body)

    def write_body(self, ticket, new, expected_sha):
        self.calls.append(("write", expected_sha, new))
        if isinstance(self.write_result, Exception):
            raise self.write_result
        return self.write_result

    def keep(self, ticket, old, sha, new_sha=None, try_no=None):
        self.calls.append(("keep", sha, old) if try_no is None else ("keep", sha, old, new_sha, try_no))

    def restamp(self, ticket, h):
        self.calls.append(("restamp", h))
        if self.restamp_exc:
            raise self.restamp_exc

    def escalate(self, ticket, reasons, tries, sha):
        self.calls.append(("escalate", reasons, tries, sha))
        if self.escalate_exc:
            raise self.escalate_exc

    def n(self, kind):
        return sum(1 for c in self.calls if c[0] == kind)

    def run(self, body, ticket="1884", **kw):
        kw.setdefault("stage", 0)
        return ready_fix.fix_ticket(ticket, body, fixer=self.fixer, lint=self.lint, write_body=self.write_body, keep=self.keep, restamp=self.restamp, escalate=self.escalate, **kw)


class Fix(unittest.TestCase):
    def test_compliant_body_untouched(self):
        r = Rig()
        out = r.run(GOOD, stamp_state="current")
        self.assertEqual(out["state"], "untouched")
        self.assertEqual([c[0] for c in r.calls], ["lint"])

    def test_no_call_to_write_when_lint_clean(self):
        for stamp in (None, "current", "stale", "none"):
            r = Rig()
            r.run(GOOD, stamp_state=stamp)
            self.assertEqual((r.n("write"), r.n("fixer"), r.n("keep")), (0, 0, 0), stamp)

    def test_noncompliant_body_is_fixed_to_template(self):
        r = Rig([FIXED])
        out = r.run(AP_BODY, stamp_state="stale")
        self.assertEqual((out["state"], out["wrote"], out["restamped"], out["tries"]), ("fixed", True, True, 1))
        self.assertTrue(ready.ready_lint(r.calls[[c[0] for c in r.calls].index("write")][2])[0])
        self.assertEqual(r.calls[-1], ("restamp", ready.five_items_hash(FIXED)))

    def test_relint_after_every_fix(self):
        keep_ap = "\n| AP1 | a point | tests |\nDoD-1 | done | x\n"
        r = Rig([BAD + keep_ap + "note one\n", BAD_SIZE + keep_ap, FIXED])
        r.run(AP_BODY, stamp_state="stale")
        # one lint of the old body, then one per fixer return (the third passes)
        self.assertEqual(r.n("lint"), 1 + r.n("fixer"))
        self.assertEqual(r.n("fixer"), 3)

    def test_restamp_only_on_clean_lint(self):
        r = Rig([BAD + "note 1\n", BAD + "note 2\n", BAD + "note 3\n"])      # each differs, so each reaches the lint and fails it
        out = r.run(BAD, stamp_state="stale")
        self.assertEqual(r.n("lint"), 4)
        self.assertEqual(r.n("restamp"), 0)
        self.assertFalse(out["restamped"])
        r2 = Rig([FIXED.replace("Size: M", "Size: S")])
        r2.run(BAD, stamp_state="stale")
        self.assertEqual(r2.n("restamp"), 1)


class Retry(unittest.TestCase):
    def test_two_retries_then_escalate(self):
        r = Rig([BAD, BAD, BAD, GOOD])
        out = r.run(BAD, stamp_state="stale")
        self.assertEqual((r.n("fixer"), out["tries"], r.n("escalate"), out["state"]), (3, 3, 1, "escalated"))
        self.assertEqual(r.n("write"), 0)
        self.assertEqual(r.calls[-1][2:], (3, ready_fix.sha_of(BAD)))

    def test_fixer_claim_ignored_lint_decides(self):
        claim = BAD + "\n<!-- fixer: FIXED, lint clean, ok=True -->\n"
        r = Rig([claim, claim, claim])
        out = r.run(BAD, stamp_state="stale")
        self.assertEqual((out["state"], r.n("write"), r.n("restamp")), ("escalated", 0, 0))

    def test_fixer_that_drops_a_point_is_a_failed_try(self):
        no_ap = GOOD                                    # lint clean, but the AP and DoD lines are gone
        no_case = FIXED.replace("1. case 1 is true | test: tests/test_x.py::test_case_1\n", "")   # a numbered case lost
        r = Rig([no_ap, no_case, no_ap])
        out = r.run(_with_ten_cases_and_ap(), stamp_state="stale")
        self.assertEqual((out["state"], r.n("write")), ("escalated", 0))
        self.assertTrue(any("dropped" in n for n in out["notes"]))

    def test_fixer_raising_is_a_failed_try_not_a_crash(self):
        r = Rig([RuntimeError("boom"), TimeoutError("slow"), FIXED])
        out = r.run(AP_BODY, stamp_state="stale")
        self.assertEqual((out["state"], out["tries"], out["wrote"]), ("fixed", 3, True))
        r2 = Rig([None, 5, BAD])
        out2 = r2.run(BAD, stamp_state="stale")
        self.assertEqual((out2["state"], out2["tries"]), ("escalated", 3))

    def test_same_body_back_is_a_failed_try(self):
        r = Rig([BAD, BAD, BAD])
        self.assertEqual(r.run(BAD)["state"], "escalated")


def _with_ten_cases_and_ap():
    return BAD_SIZE + "\n| AP1 | a point | tests |\nDoD-1 | done | x\n"


class Cas(unittest.TestCase):
    def test_stale_sha_write_is_refused(self):
        for res in (False, ready_fix.StaleBody("moved")):
            r = Rig([FIXED], write_result=res)
            out = r.run(AP_BODY, stamp_state="stale")
            self.assertEqual((out["state"], out["wrote"], out["restamped"], out["escalated"]), ("refused", False, False, False))
            self.assertEqual((r.n("restamp"), r.n("escalate"), r.n("fixer")), (0, 0, 1))
            w = [c for c in r.calls if c[0] == "write"][0]
            self.assertEqual(w[1], ready_fix.sha_of(AP_BODY))


class Crash(unittest.TestCase):
    def test_crash_between_rewrite_and_restamp_resumes_with_restamp_only(self):
        r = Rig([FIXED], restamp_exc=RuntimeError("down"))
        first = r.run(AP_BODY, stamp_state="stale")
        self.assertEqual((first["state"], first["wrote"], first["restamped"]), ("not_checked", True, False))
        r2 = Rig()                                         # next sweep: the stored body is the new one, the stamp stale
        second = r2.run(FIXED, stamp_state="stale")
        self.assertEqual(second["state"], "restamped")
        self.assertEqual([c[0] for c in r2.calls], ["lint", "restamp"])
        self.assertFalse(second["wrote"])


class Idem(unittest.TestCase):
    def test_second_run_writes_nothing(self):
        r = Rig([FIXED])
        r.run(AP_BODY, stamp_state="stale")
        r2 = Rig()
        out = r2.run(FIXED, stamp_state="current")
        self.assertEqual((out["state"], r2.n("write"), r2.n("restamp"), r2.n("fixer")), ("untouched", 0, 0, 0))

    def test_escalation_happens_once(self):
        r = Rig([BAD, BAD, BAD])
        first = r.run(BAD, stamp_state="stale")
        self.assertTrue(first["escalated"])
        r2 = Rig([GOOD])
        again = r2.run(BAD, stamp_state="stale", state=first["store"])
        self.assertEqual((again["state"], again["escalated"], r2.n("escalate"), r2.n("fixer"), r2.n("keep")), ("escalated", False, 0, 0, 0))
        changed = r2.run(BAD_SIZE, stamp_state="stale", state=first["store"])    # a new body sha is tried again
        self.assertEqual(r2.n("fixer"), 1)
        self.assertNotEqual(changed["state"], "not_checked")

    def test_failed_escalation_is_tried_again(self):
        r = Rig([BAD, BAD, BAD], escalate_exc=OSError("mail down"))
        first = r.run(BAD)
        self.assertEqual((first["state"], first["escalated"], first["store"]), ("not_checked", False, {}))


class History(unittest.TestCase):
    def test_original_kept_before_write(self):
        r = Rig([FIXED])
        r.run(AP_BODY, stamp_state="stale")
        kinds = [c[0] for c in r.calls]
        self.assertEqual(r.calls[kinds.index("keep")], ("keep", ready_fix.sha_of(AP_BODY), AP_BODY))
        self.assertLess(kinds.index("keep"), kinds.index("write"))
        self.assertLess(kinds.index("keep"), kinds.index("fixer"))

    def test_the_try_number_is_stored(self):
        for fixes, want in (([FIXED], 1), ([BAD, FIXED], 2), ([BAD, BAD, FIXED], 3)):
            r = Rig(fixes)
            out = r.run(AP_BODY, stamp_state="stale")
            self.assertEqual((out["state"], out["tries"]), ("fixed", want))
            kinds = [c[0] for c in r.calls]
            rows = [c for c in r.calls if c[0] == "keep" and len(c) == 5]
            self.assertEqual(rows, [("keep", ready_fix.sha_of(AP_BODY), AP_BODY, ready_fix.sha_of(FIXED), want)], want)
            self.assertLess(kinds.index("keep", kinds.index("fixer")), kinds.index("write"))     # the row of the write comes before the write

    def test_failed_tries_store_no_try_row_and_a_failing_row_blocks_the_write(self):
        r = Rig([BAD, BAD, BAD])
        r.run(AP_BODY)
        self.assertEqual([c for c in r.calls if c[0] == "keep" and len(c) == 5], [])
        r = Rig([FIXED])
        r.keep = lambda *a, **k: False if len(a) > 3 else None
        out = r.run(AP_BODY)
        self.assertEqual((out["state"], r.n("write")), ("not_checked", 0))

    def test_keep_failing_means_no_fixer_no_write(self):
        r = Rig([FIXED])
        r.keep = lambda *a: (_ for _ in ()).throw(OSError("disk"))
        out = r.run(AP_BODY)
        self.assertEqual((out["state"], r.n("fixer"), r.n("write")), ("not_checked", 0, 0))


class Drive(unittest.TestCase):
    """AP12: drive hands a failing ticket to the fix loop only for the codes the template can repair; the 9 driver tests of test_p1_ready_driver.py stay as they are."""

    def run_drive(self, tickets, **kw):
        asked, sent = [], []
        def fix(ticket, t, job, send):
            asked.append((ticket, job["reasons"]))
            return {"outcome": "fixed", "state": "fixed", "tries": 1}
        with mock.patch.dict("os.environ", {}, clear=False):
            os.environ.pop(ready_fix_live.ENV, None)
            rep = ready_driver.drive(tickets, now=0, live=True, send=sent.append, move=lambda t: None, fix=fix, **kw)
        return rep, asked, sent

    @staticmethod
    def tk(body, stamp="current", board=True, who="owner-a"):
        return {"stage": 0, "body": body, "lead": who, "lint": {"pass": board, "codes": [], "stamp": stamp}, "stored_hash": ready.five_items_hash(body), "created": 0}

    def test_drive_routes_fixable_codes(self):
        rep, asked, sent = self.run_drive({
            "1": self.tk(BAD),                                            # READY_LINT: fixable
            "2": self.tk(GOOD, stamp="stale"),                            # STAMP_STALE: fixable
            "3": self.tk(GOOD, stamp="none"),                             # STAMP_NONE: fixable
            "4": self.tk(GOOD, board=False),                              # BOARD_LINT only: not fixable, the job goes out
            "5": dict(self.tk(BAD), body=None),                           # no body: NOT CHECKED
            "6": self.tk(BAD, who=None),                                   # no owner named: stays NOT CHECKED, never fixed
        })
        self.assertEqual(sorted(a[0] for a in asked), ["1", "2", "3"])
        self.assertEqual([j["ticket"] for j in rep["jobs"]], ["4"])      # only the BOARD_LINT ticket still gets its job
        self.assertEqual([j["ticket"] for j in sent], ["4"])
        self.assertEqual(sorted(x["ticket"] for x in rep["not_checked"]), ["5", "6"])
        self.assertEqual([f["outcome"] for f in rep["fixes"]], ["fixed"] * 3)

    def test_drive_in_shadow_never_calls_the_fix_loop(self):
        asked = []
        ready_driver.drive({"1": self.tk(BAD)}, now=0, live=False, fix=lambda *a: asked.append(a))
        self.assertEqual(asked, [])


class Stage(unittest.TestCase):
    def test_stage_0_and_1_are_fixed(self):
        for st in (0, 1):
            r = Rig([FIXED])
            self.assertEqual(r.run(AP_BODY, stage=st, stamp_state="stale")["state"], "fixed", st)

    def test_other_stages_are_not_touched(self):
        for st in (2, 7, 8, -1, None, True, False, "0", 1.0):
            r = Rig([FIXED])
            out = r.run(AP_BODY, stage=st, stamp_state="stale")
            self.assertEqual(out["state"], "not_checked", st)
            self.assertIn("the fixer works at stage 0-1 only", out["notes"])
            self.assertEqual(r.calls, [], st)

    def test_keep_called_before_write_with_the_old_sha(self):
        r = Rig([FIXED])
        r.run(AP_BODY, stamp_state="stale")
        kinds = [c[0] for c in r.calls]
        self.assertLess(kinds.index("keep"), kinds.index("write"))
        self.assertEqual(r.calls[kinds.index("keep")][1], ready_fix.sha_of(AP_BODY))
        self.assertNotEqual(r.calls[kinds.index("keep")][1], ready_fix.sha_of(FIXED))


class Gaps(unittest.TestCase):
    def test_keep_returning_false_is_not_checked_no_fixer_no_write(self):
        r = Rig([FIXED])
        r.keep = lambda *a: False
        out = r.run(AP_BODY, stamp_state="stale")
        self.assertEqual((out["state"], r.n("fixer"), r.n("write"), r.n("restamp"), out["wrote"]), ("not_checked", 0, 0, 0, False))

    def test_generic_write_error_is_not_checked_not_success(self):
        r = Rig([FIXED], write_result=OSError("disk"))
        out = r.run(AP_BODY, stamp_state="stale")
        self.assertEqual((out["state"], out["wrote"], out["restamped"], r.n("restamp"), r.n("escalate")), ("not_checked", False, False, 0, 0))

    def test_write_result_that_is_not_true_is_refused(self):
        for res in (1, "ok", None, 0, ""):
            r = Rig([FIXED], write_result=res)
            out = r.run(AP_BODY, stamp_state="stale")
            self.assertEqual((out["state"], out["wrote"], r.n("restamp")), ("refused", False, 0), repr(res))

    def test_escalate_returning_false_is_not_sent(self):
        r = Rig([BAD, BAD, BAD])
        r.escalate = lambda *a: False
        first = r.run(BAD)
        self.assertEqual((first["state"], first["escalated"], first["store"]), ("not_checked", False, {}))
        r2 = Rig([BAD, BAD, BAD])
        second = r2.run(BAD, state=first["store"])
        self.assertEqual((second["escalated"], r2.n("escalate")), (True, 1))


class Types(unittest.TestCase):
    def test_wrong_types_are_not_checked_never_raise(self):
        cases = [dict(ticket=None, body=BAD), dict(ticket=[1], body=BAD), dict(ticket=True, body=BAD), dict(ticket="", body=BAD),
                 dict(ticket="1", body=None), dict(ticket="1", body=b"x"), dict(ticket="1", body=BAD, stamp_state="old"),
                 dict(ticket="1", body=BAD, state="x"), dict(ticket="1", body=BAD, max_retries=-1), dict(ticket="1", body=BAD, max_retries="2")]
        for kw in cases:
            r = Rig([FIXED])
            out = r.run(kw.pop("body"), **kw)
            self.assertEqual(out["state"], "not_checked", kw)
            self.assertEqual((r.n("fixer"), r.n("write"), r.n("keep")), (0, 0, 0), kw)
        out = ready_fix.fix_ticket("1", BAD, fixer=None, lint=ready.ready_lint, write_body=None, keep=None, restamp=None, escalate=None)
        self.assertEqual(out["state"], "not_checked")
        bad_lint = ready_fix.fix_ticket("1", BAD, fixer=lambda *a: GOOD, lint=lambda b: "yes", write_body=lambda *a, **k: True, keep=lambda *a: None, restamp=lambda *a: None, escalate=lambda *a: None)
        self.assertEqual(bad_lint["state"], "not_checked")

    def test_int_ticket_is_fine(self):
        self.assertEqual(Rig().run(GOOD, ticket=1884)["state"], "untouched")


if __name__ == "__main__":
    unittest.main()
