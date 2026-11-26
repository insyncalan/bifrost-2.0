"""25-11: a second import. C1: what an earlier import said of the merge and the tag goes with it. C2: what only the import set goes when the copy no longer has it; what a signed event of our own set stays.
C3: an import that stopped, of words seen before, is completed (D6). C5: the reason of an old 7 or 8 without a PR. 7.2: verify lists pin, hold, disposition, verdict and the rows never imported, field by field.
Q20 (ruled): an imported Merged row is released by the tag check. LIMIT: a row that was imported by the code before this day has no record of what the import set: nothing of it is taken away until a rebuild."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, importer, ledger  # noqa: E402
from xhelpers import H1, XE, XT  # noqa: E402

TS = 1_700_000_000
BASE = {"row": 9, "title": "t", "owner": "cap", "release": "1.3.3", "src": "x"}
R8 = dict(BASE, stage=8, pr=5, tagged=True)
R7 = dict(BASE, stage=7, pr=5)
R2 = dict(BASE, stage=2)
PIN = {"by": "w", "reason": "k", "stage": 2, "ts": 1_600_000_000}
DISP = {"kind": "duplicate", "ref": "12", "reason": "same", "by": "w", "ts": 1_600_000_000}
VERD = {"value": "PARTIAL", "by": "w", "ref": "f.md", "ts": 1_600_000_000}


class Case(unittest.TestCase):
    def setUp(self):
        self.con, self.n = db.migrate(db.connect()), 0

    def imp(self, *rows, engine=XE):
        out = None
        for row in rows:
            self.n += 1
            out = importer.import_rows(self.con, [row], "c.json", TS + self.n, engine, append=True)
            self.assertEqual(out["rejected"], [])
        return out

    def send(self, by, kind, **data):
        self.n += 1
        return ledger.submit(self.con, {"ticket": "9", "event": dict(data, kind=kind), "signed_by": by, "order_ref": f"n{self.n}", "ts": TS + self.n}, XE)

    def ok(self, by, kind, **data):
        r = self.send(by, kind, **data)
        self.assertEqual(r["status"], "accepted", r)

    @property
    def s(self):
        return json.loads(self.con.execute("SELECT snapshot FROM tickets WHERE ticket='9'").fetchone()[0])["context"]

    def kinds(self):
        return [json.loads(r[0])["kind"] for r in self.con.execute("SELECT event FROM events ORDER BY seq")]

    def same_after_rebuild(self, *rows):
        v = importer.verify(self.con, list(rows), XE)
        self.assertTrue(v["rebuilt_equal"])
        return v["mismatches"]


class TakenBack(Case):                                                                       # C1
    def test_released_then_merged_with_the_same_pr_is_merged(self):
        self.imp(R8, R7)
        s = self.s
        self.assertEqual((s["stage"], s["done"], s["tag"], s["merged"]["pr"], s["legacy"]), (6, None, None, 5, None))
        self.assertEqual(self.same_after_rebuild(R7), [])

    def test_released_then_building_then_a_gate_event_is_not_released(self):
        self.imp(R8, R2)
        self.assertEqual([self.s[k] for k in ("merged", "pr", "done", "tag")], [None] * 4)
        self.ok("FDE", "REVIEW_APPROVE", hash="legacy", actor="fde-2", lint_ok=True)                  # (was BUILDER_ASSIGNED: refused on an imported row with no stamp of its own, the Head 25-11 05:59)
        self.assertEqual((self.s["stage"], self.s["legacy"]), (0, None))
        self.same_after_rebuild()

    def test_merged_then_in_reads_then_an_edit_is_not_merged(self):
        self.imp(R7, dict(BASE, stage=4))
        self.ok("FDE", "BODY_EDITED", hash="v2", points=["AP1"])
        self.assertEqual((self.s["stage"], self.s["merged"], self.s["pr"]), (0, None, None))

    def test_an_import_stopped_between_its_two_facts_is_taken_back_too(self):
        self.imp(R8)
        self.imp(R2)
        self.ok("Head", "MIGRATED", row=9, legacy={"stage": 8, "src": "x"}, source={"file": "f", "row_sha": "z"})
        self.ok("Head", "MERGE_FACT_IMPORTED", pr=5, source={"x": 1})
        self.imp(dict(R2, title="other"))
        self.assertEqual((self.s["stage"], self.s["merged"], self.s["pr"]), (2, None, None))

    def test_up_and_down_and_up_again_reads_as_the_last_copy_each_time(self):
        for row, stage in ((R2, 2), (R8, 7), (R7, 6), (R8, 7), (R2, 2), (R7, 6), (R2, 2), (R8, 7)):
            self.imp(row)
            self.assertEqual(self.s["stage"], stage)
            self.assertEqual(self.same_after_rebuild(row), [])

    def test_a_tag_and_a_tag_check_of_our_own_survive_a_second_import(self):
        self.imp(R8)
        self.ok("Head", "TAG_CHECK", passed=True)
        self.imp(dict(R8, title="other"))
        s = self.s
        self.assertEqual((s["stage"], s["blocked_by"], s["tag"]["name"], s["tag"]["verified"]), (7, None, "v1.3.3", True))
        self.imp(dict(R7, title="third"))                                                  # the copy says Merged: the check stays on record, of a tag only the import named, so it does not release the row
        self.assertEqual((self.s["stage"], self.s["tag"]["verified"]), (6, True))
        self.assertEqual(self.same_after_rebuild(dict(R7, title="third")), [])

    def test_a_failed_tag_check_and_a_wrong_tag_of_our_own_survive_it_too(self):
        for by, kind, data, field, value in (("Head", "TAG_CHECK", {"passed": False, "missed": ["AP1"]}, "verified", False), ("CI", "WRONG_TAG", {}, "wrong", True), ("CI", "TAG_OBSERVED", {"name": "v1.3.9"}, "name", "v1.3.9")):
            self.setUp()
            self.imp(R8)
            self.ok(by, kind, **data)
            self.imp(dict(R8, title="other"))
            self.assertEqual((self.s["tag"][field], self.s["stage"]), (value, 7), kind)
            self.imp(R2)
            self.assertEqual((self.s["tag"][field], self.s["stage"], self.s["merged"]), (value, 2, None), kind)

    def test_the_same_copy_twice_adds_nothing(self):
        for row in (R8, R7, R2):
            self.setUp()
            self.imp(row)
            before = [tuple(r) for r in self.con.execute("SELECT * FROM tickets")] + self.kinds()
            out = self.imp(row)
            self.assertEqual((out["duplicate"], out["imported"], out["evidence"]), (1, 0, {}))
            self.assertEqual([tuple(r) for r in self.con.execute("SELECT * FROM tickets")] + self.kinds(), before)

    def test_an_old_log_of_two_imports_still_rebuilds_and_the_difference_is_listed(self):
        self.imp(R8, R7)
        self.assertEqual([r[0] for r in self.con.execute("SELECT to_state FROM events ORDER BY seq")], ["S0", "S7", "S7", "S7", "S6", "S6"])
        con = db.migrate(db.connect())
        for r in self.con.execute("SELECT ticket, event, signed_by, order_ref, ts, rulesets, from_state, to_state FROM events ORDER BY seq"):
            con.execute("INSERT INTO events (ticket, event, signed_by, order_ref, ts, rulesets, from_state, to_state) VALUES (?,?,?,?,?,?,?,?)", (*tuple(r)[:7], "S7" if r["to_state"] == "S6" else r["to_state"]))
        ledger.rebuild(con, XE)
        s = json.loads(con.execute("SELECT snapshot FROM tickets").fetchone()[0])["context"]
        self.assertEqual((s["stage"], s["rule_changed"][0]["was"], s["rule_changed"][0]["now"]), (6, 7, 6))


class OnlyTheImportSetIt(Case):                                                              # C2
    FULL = dict(R2, pin=PIN, hold="waits", disposition=DISP, verdict=VERD, size_reason="one change", pr=77)
    FIELDS = ("pinned", "held", "disposition", "verdict", "size_reason", "ledger_pr", "owner")

    def test_what_the_second_copy_no_longer_has_is_gone(self):
        self.imp(self.FULL)
        self.assertNotIn(None, [self.s[k] for k in self.FIELDS])
        bare = {"row": 9, "stage": 2, "release": "1.3.3", "src": "x"}
        self.imp(bare)
        self.assertEqual([self.s[k] for k in self.FIELDS], [None] * 7)
        self.assertEqual((self.s["work_state"], self.same_after_rebuild(bare)), ("queued", []))
        self.imp(self.FULL)
        self.assertNotIn(None, [self.s[k] for k in self.FIELDS])
        self.assertEqual(self.same_after_rebuild(self.FULL), [])

    def test_the_time_under_a_hold_the_copy_ends_stays_out_of_the_clocks(self):
        self.imp(dict(R2, hold="waits"))                                                    # held at +1
        self.n = 100
        self.imp(dict(R2, hold="another"))                                                  # +101
        self.assertEqual((self.s["flags"]["paused_in_stage"], self.s["held"]["since"]), (100, TS + 101))
        self.n = 150
        self.imp(dict(R2, hold="another", title="same hold"))
        self.assertEqual((self.s["flags"]["paused_in_stage"], self.s["held"]["since"]), (100, TS + 101))
        self.n = 200
        self.imp(R2)                                                                        # +201
        self.assertEqual((self.s["flags"]["paused_in_stage"], self.s["held"]), (200, None))

    def test_an_empty_word_in_the_copy_is_not_a_value(self):
        self.imp(self.FULL, dict(self.FULL, owner="", hold="", pr="", size_reason="", pin=None, disposition=None, verdict=None))
        self.assertEqual([self.s[k] for k in self.FIELDS], [None] * 7)

    NATIVE = {"owner": [("OWNER_SET", {"owner": "wanda"})], "ledger_pr": [("UNPIN", {}), ("PR_SET", {"pr": 88})], "size_reason": [("SIZE_REASON", {"reason": "ours"})],
              "disposition": [("DISPOSED", {"disposition": "shipped", "ref": "f", "reason": "r"})], "verdict": [("VERDICT", {"value": "DONE", "ref": "f"})],
              "pinned": [("UNPIN", {}), ("PIN", {"reason": "ours", "expires": 4_000_000_000})], "held": [("CLEAR_HOLD", {"reason": "over"}), ("SET_HOLD", {"why": "ours", "release_condition": "c"})]}

    def test_what_a_signed_event_of_our_own_set_is_not_taken_away_by_a_copy_without_it(self):
        for field, events in self.NATIVE.items():
            for nxt in ({"row": 9, "stage": 2, "release": "1.3.3", "src": "x"}, {"row": 9, "stage": 3, "release": "1.3.3", "src": "y"}):      # copies without the field; one that HAS a value is written as before (IMP on native rows: ALAN)
                self.setUp()
                self.imp(self.FULL)
                for kind, data in events:
                    self.ok("Head", kind, **data)
                was = self.s[field]
                self.imp(nxt)
                self.assertEqual(self.s[field], was, (field, nxt))
                self.imp(dict(nxt, title="third"))
                self.assertEqual(self.s[field], was, (field, nxt))
                self.same_after_rebuild()

    def test_set_by_us_set_back_by_us_is_ours_though_the_value_is_the_copys(self):
        self.imp(R2)
        self.ok("Head", "OWNER_SET", owner="wanda")
        self.ok("Head", "OWNER_SET", owner="cap")
        self.imp({"row": 9, "stage": 2, "release": "1.3.3", "src": "x"})
        self.assertEqual(self.s["owner"], "cap")

    def test_a_copy_that_has_a_value_is_written_as_before(self):
        """IMP (what a second import does to a row with native events) is ALAN's: the behaviour of 8465178 is kept, a value in the copy replaces ours (Lang's 4.3 pack asks it: own after a changed row was imported)."""
        self.imp(R2)
        self.ok("Head", "OWNER_SET", owner="wanda")
        self.imp(dict(R2, owner="stark"))
        self.assertEqual(self.s["owner"], "stark")
        self.same_after_rebuild()

    def test_an_event_sent_by_hand_without_the_list_takes_nothing_of_ours(self):
        self.imp(self.FULL)
        self.ok("Head", "OWNER_SET", owner="wanda")
        self.ok("Head", "UNPIN")
        self.ok("Head", "MIGRATED", row=9, legacy={"stage": 3, "src": "x"}, source={"file": "f", "row_sha": "z"})
        s = self.s
        self.assertEqual((s["stage"], s["owner"], s["pinned"], s["held"], s["disposition"]), (3, "wanda", None, None, None))      # (a copy that HAS a value is written as before: IMP, ALAN)

    def test_a_state_stored_before_this_day_loses_nothing(self):
        t = XT.__new__(XT)
        t.E, t._st, t.ts, t.log = XE, None, TS, []
        t.do("Head", {"kind": "CREATED", "hash": "legacy", "points": [], "author_actor": None})
        t.do("Head", {"kind": "MIGRATED", "row": 9, "legacy": {"stage": 2, "owner": "cap", "hold": "h"}, "source": "s"})
        del t._st["context"]["imported"]["set"]
        t.do("Head", {"kind": "MIGRATED", "row": 9, "legacy": {"stage": 3, "size_reason": "z"}, "source": "s"})
        self.assertEqual((t.s["owner"], t.s["held"]["reason"], t.s["size_reason"], t.stage), ("cap", "h", "z", 3))


class Stopped(Case):                                                                        # C3
    class Dies:
        versions = XE.versions

        def __init__(self, kind):
            self.kind = kind

        def decide(self, s, by, ev, ts, **k):
            if ev["kind"] == self.kind:
                raise RuntimeError("the box went down")
            return XE.decide(s, by, ev, ts, **k)

    def test_words_seen_before_then_a_stop_then_the_retry_completes_the_row_once(self):
        for row, kind, stage in ((R7, "MERGE_FACT_IMPORTED", 6), (R8, "MERGE_FACT_IMPORTED", 7), (R8, "RELEASE_FACT_IMPORTED", 7)):
            self.setUp()
            self.imp(row, R2)
            with self.assertRaises(RuntimeError):
                self.imp(row, engine=self.Dies(kind))
            self.assertIsNotNone(self.s["legacy"])
            out = self.imp(row)
            sent = {"MERGE_FACT_IMPORTED": 1} if row is R7 else {"MERGE_FACT_IMPORTED": 1, "RELEASE_FACT_IMPORTED": 1} if kind[0] == "M" else {"RELEASE_FACT_IMPORTED": 1}
            self.assertEqual((self.s["legacy"], self.s["stage"], self.s["merged"]["pr"], out["evidence"], out["duplicate"]), (None, stage, 5, sent, 1), (row["stage"], kind))
            n = len(self.kinds())
            self.assertEqual((self.imp(row)["evidence"], len(self.kinds())), ({}, n))
            self.assertEqual(self.same_after_rebuild(row), [])


class Words(Case):                                                                          # C5
    def test_the_missing_read_is_said_of_old_5_and_6_only(self):
        for row, text in ((dict(BASE, stage=7, pr=""), "stage 6 (old stage 7) (x)"), (dict(BASE, stage=8, pr=""), "stage 7 (old stage 8) (x)"), (dict(BASE, stage=6, read_green_head=True), "stage 5 (old stage 6) (x)"),
                          (dict(BASE, stage=5), "stage 4 (old stage 5: no green read on the head on record) (x)"), (dict(BASE, stage=6), "stage 4 (old stage 6: no green read on the head on record) (x)"),
                          (dict(BASE, stage=5, read_green_head=True), "stage 5 (x)"), (dict(BASE, stage=3), "stage 3 (x)")):
            self.setUp()
            self.imp(row)
            self.assertEqual(self.s["blocked_by"], f"imported from the old ledger at {text}: no gate evidence yet", row)


class Verify(Case):                                                                         # 7.2
    FULL = dict(OnlyTheImportSetIt.FULL)

    def listed(self, row):
        return self.same_after_rebuild(row)

    def test_a_row_as_imported_is_clean(self):
        for row in (self.FULL, R2, dict(R8, pin=dict(PIN, stage=8)), dict(R7, pin=dict(PIN, stage=7)), dict(BASE, stage=6, pin=dict(PIN, stage=6)), dict(R2, pin=dict(PIN, stage=6)), dict(R2, pin={"reason": "r"}), dict(R2, hold=True), dict(R2, hold=5)):
            self.setUp()
            self.imp(row)
            self.assertEqual(self.listed(row), [], row)

    def test_each_field_that_differs_is_listed_by_its_name(self):
        self.imp(self.FULL)
        for change, want in (({"pr": 78}, [("pr", 78, 77)]), ({"size_reason": "z"}, [("size_reason", "z", "one change")]),      # Romanoff 26-11 12:37 (7.2 tick read): the pr and size_reason compares had no case
                             ({"pin": dict(PIN, reason="z")}, [("pin.reason", "z", "k")]), ({"pin": dict(PIN, by="j")}, [("pin.by", "j", "w")]), ({"pin": dict(PIN, stage=8)}, [("pin.stage", 7, 2)]),
                             ({"pin": dict(PIN, ts=1)}, [("pin.ts", 1, PIN["ts"])]), ({"pin": dict(PIN, expires=5)}, [("pin.expires", 5, None)]), ({"hold": "z"}, [("hold", "z", "waits")]),
                             ({"disposition": dict(DISP, ref="z")}, [("disposition", dict(DISP, ref="z"), DISP)]), ({"verdict": dict(VERD, value="DONE")}, [("verdict", dict(VERD, value="DONE"), VERD)]),
                             ({"pin": None, "hold": None, "disposition": None, "verdict": None}, [("pin", None, dict(PIN, owner=None, expires=None)), ("hold", None, "waits"), ("disposition", None, DISP), ("verdict", None, VERD)])):
            self.assertEqual(self.listed(dict(self.FULL, **change)), [("9", *w) for w in want], change)

    def test_the_tag_is_compared(self):
        self.imp(R8)
        self.ok("CI", "TAG_OBSERVED", name="v1.3.9")
        self.assertEqual(self.listed(R8), [("9", "tag", "v1.3.3", "v1.3.9")])

    def test_a_row_that_was_never_imported_is_listed_and_a_skipped_one_is_not(self):
        self.imp(R2)
        rows = [R2, dict(R2, row=10), dict(R2, row=11, release="none"), {"row": "x", "stage": 2, "release": "1.3"}, dict(R2, row=12, stage=9), "not an object"]
        self.assertCountEqual(self.same_after_rebuild(*rows), [("10", "row", "in the copy", "never imported"), ("x", "row", "row id 'x' is not a number", "never imported"),
                                                               (12, "row", "stage 9 is not a whole number from 0 to 8", "never imported"), (None, "row", "the row is not an object", "never imported")])


class ReleasedByTheTagCheck(Case):                                                           # Q20
    def merged(self):
        self.setUp()
        self.imp(R7)

    def test_the_tag_check_releases_an_imported_merged_row_and_nothing_less_does(self):
        self.merged()
        self.ok("CI", "TAG_OBSERVED", name="v1.3.9")
        self.assertEqual((self.s["stage"], self.s["work_state"]), (6, "done_pending_check"))
        self.ok("Head", "TAG_CHECK", passed=True)
        self.assertEqual((self.s["stage"], self.s["blocked_by"]), (7, None))
        self.same_after_rebuild()

    def test_a_failed_check_and_a_tag_that_is_not_exact_do_not(self):
        for name, data in (("v1.3.9", {"passed": False}), ("v1.3", {"passed": True}), ("v1.3.9-rc1", {"passed": True})):
            self.merged()
            self.ok("CI", "TAG_OBSERVED", name=name)
            self.ok("Head", "TAG_CHECK", **data)
            self.assertEqual(self.s["stage"], 6, name)
            self.same_after_rebuild()

    def test_a_check_of_a_wrong_tag_does_not(self):
        self.merged()
        self.ok("CI", "TAG_OBSERVED", name="v1.3.9")
        self.ok("CI", "WRONG_TAG")
        self.ok("Head", "TAG_CHECK", passed=True)
        self.assertEqual(self.s["stage"], 6)

    def test_a_done_check_of_the_empty_head_counts_for_nothing(self):
        self.merged()
        self.ok("Product Manager", "DONE_CHECK", head8="", acceptance_verified_sha="m" * 40)
        self.assertEqual(self.s["stage"], 6)
        self.ok("CI", "TAG_OBSERVED", name="v1.3.9")
        self.assertEqual(self.s["stage"], 6)
        self.same_after_rebuild()
        self.ok("Head", "TAG_CHECK", passed=True)
        self.assertEqual(self.s["stage"], 7)
        for own_tag in (False, True):                                                       # nor does it take the imported release away
            self.setUp()
            self.imp(R8)
            if own_tag:
                self.ok("CI", "TAG_OBSERVED", name="v1.3.9")
            # moved with 2.8 door rule (Wanda 26-11 07:37): was DONE_CHECK with no acceptance_verified_sha
            self.ok("Product Manager", "DONE_CHECK", head8="", acceptance_verified_sha="m" * 40)
            self.assertEqual(self.s["stage"], 7, own_tag)
            self.imp(R7)
            self.assertEqual(self.s["stage"], 6, own_tag)

    def test_the_row_is_released_only_while_the_check_stands(self):
        """LIMIT, said: TAG.json keeps a row of our own at 7 (label withheld) after a miss, a wrong tag or a new tag; an imported Merged row has no done-check to stand on and is at 6 until a check passes."""
        for by, kind, data, why in (("Head", "TAG_CHECK", {"passed": False, "missed": ["AP1"]}, "tag check miss: AP1"), ("CI", "WRONG_TAG", {}, "tag does not match the release version"),
                                    ("CI", "TAG_OBSERVED", {"name": "v1.3.10"}, None), ("Product Manager", "DONE_APPROVAL_WITHDRAWN", {}, "done-check withdrawn")):
            self.merged()
            self.ok("CI", "TAG_OBSERVED", name="v1.3.9")
            self.ok("Head", "TAG_CHECK", passed=True)
            self.ok(by, kind, **data)
            self.assertEqual(self.s["stage"], 6, kind)
            self.assertIn(why or "merged (imported", self.s["blocked_by"])
            self.same_after_rebuild()

    def test_a_withdrawn_imported_release_is_not_given_back_by_the_check_of_the_imported_tag(self):
        self.imp(R8)
        self.ok("Head", "TAG_CHECK", passed=True)
        self.ok("Product Manager", "DONE_APPROVAL_WITHDRAWN")
        self.ok("Head", "TAG_CHECK", passed=True)
        self.assertEqual(self.s["stage"], 6)

    def test_a_second_import_of_the_same_merged_row_keeps_the_release(self):
        self.merged()
        self.ok("CI", "TAG_OBSERVED", name="v1.3.9")
        self.ok("Head", "TAG_CHECK", passed=True)
        self.imp(dict(R7, title="other"))
        self.assertEqual((self.s["stage"], self.s["blocked_by"]), (7, None))
        self.imp(R8)
        self.assertEqual((self.s["stage"], self.s["blocked_by"], self.s["tag"]["name"]), (7, None, "v1.3.9"))

    def test_a_row_of_our_own_is_not_released_by_the_tag_check_alone(self):
        t = XT(7)
        t.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"})
        t.do("Head", {"kind": "TAG_CHECK", "passed": True})
        self.assertEqual((t.stage, t.s["done"]), (6, None))
        # moved with 2.8 door rule (Wanda 26-11 07:37): was DONE_CHECK with no acceptance_verified_sha
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": H1})
        self.assertEqual((t.stage, t.s["done"]["head8"]), (7, H1[:8]))


if __name__ == "__main__":
    unittest.main()
