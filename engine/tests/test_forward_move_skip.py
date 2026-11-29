"""Forward-move --skip-ready-lint: opt-in, for a ticket already merged under the old ledger. The T03 step is built from the stored body, the lint verdict is not required,
but body_hash is the real five-item hash of that body (ready.five_items_hash) and the evidence lists the lint codes skipped. A body with no five-item section gets body_hash = sha256 of the whole stored body, evidence hash_basis 'no five-item section; whole-body hash'."""
import hashlib
import json
import os
import unittest
from pathlib import Path

from bifrost import back_move as bm
from bifrost import db, ready
from tests import test_forward_move_bodies as fb
from tests.test_back_move import TS, BackMove, state_of

BAD, DC, GOOD = fb.BAD, fb.DC, fb.GOOD

NOSEC = "# Old ticket\n\nSome prose, no five-item section.\n"


class Skip(BackMove):
    at_zero = fb.Bodies.at_zero
    bodies_file = fb.Bodies.bodies_file

    def go(self, bodies, apply=True, ticket="T1", to="5", skip=True):
        return bm.run(self.path, TS, ticket, to, apply=apply, done_check=DC, bodies=bodies, skip_lint=skip)

    def events(self):
        con = db.connect(self.path)
        rows = con.execute("SELECT kind, stage, body FROM event_log WHERE source = 'forward-move' ORDER BY seq").fetchall()
        con.close()
        return [(r["kind"], r["stage"], json.loads(r["body"])) for r in rows]

    def test_failing_body_with_a_section_goes_0_1_5_with_its_real_hash_and_skipped_codes(self):
        self.at_zero("T1")
        code, lines = self.go({"T1": BAD})
        self.assertEqual(code, 0, lines)
        self.assertEqual(state_of(self.path), "5")
        ev = self.events()
        self.assertEqual([(k, s) for k, s, _ in ev], [("READY_CHECK_PASSED", 1), ("MERGED", 5)])
        self.assertEqual(ev[0][2]["body_hash"], ready.five_items_hash(BAD))
        self.assertNotIn("hash_basis", ev[0][2]["evidence"])
        self.assertIsNotNone(ev[0][2]["body_hash"])
        self.assertEqual(ev[0][2]["evidence"]["ready_lint_skipped"], ready.ready_lint(BAD)[2])
        self.assertEqual(ev[0][2]["evidence"]["ready_lint_skipped"], ["CASES_COUNT"])
        self.assertEqual(ev[0][2]["evidence"]["done_check"], DC)
        self.assertNotIn("ready_lint_skipped", ev[1][2]["evidence"])

    def test_same_body_without_the_flag_is_still_refused(self):
        self.at_zero("T1")
        raw = self.raw()
        code, lines = self.go({"T1": BAD}, skip=False)
        self.assertEqual(code, 1, lines)
        self.assertIn("fails the ready lint", "\n".join(lines))
        self.assertEqual(self.raw(), raw)

    def test_no_section_body_with_the_flag_goes_0_1_5_with_the_whole_body_hash(self):
        self.at_zero("T1")
        self.assertIsNone(ready.five_items_hash(NOSEC))
        code, lines = self.go({"T1": NOSEC})
        self.assertEqual(code, 0, lines)
        self.assertEqual(state_of(self.path), "5")
        ev = self.events()
        self.assertEqual([(k, s) for k, s, _ in ev], [("READY_CHECK_PASSED", 1), ("MERGED", 5)])
        self.assertEqual(ev[0][2]["body_hash"], hashlib.sha256(NOSEC.encode("utf-8")).hexdigest())
        self.assertEqual(ev[0][2]["evidence"]["ready_lint_skipped"], ["NO_SECTION"])
        self.assertEqual(ev[0][2]["evidence"]["hash_basis"], "no five-item section; whole-body hash")
        self.assertEqual(ev[0][2]["evidence"]["done_check"], DC)
        self.assertNotIn("hash_basis", ev[1][2]["evidence"])

    def test_no_section_body_same_hash_on_two_runs(self):
        hs = []
        for _ in range(2):
            self.setUp()
            self.at_zero("T1")
            self.assertEqual(self.go({"T1": NOSEC})[0], 0)
            hs.append(self.events()[0][2]["body_hash"])
        self.assertEqual(hs[0], hs[1])

    def test_no_section_body_without_the_flag_is_still_refused(self):
        self.at_zero("T1")
        raw = self.raw()
        code, lines = self.go({"T1": NOSEC}, skip=False)
        self.assertEqual(code, 1, lines)
        self.assertIn("NO_SECTION", "\n".join(lines))
        self.assertEqual(self.raw(), raw)

    def test_no_section_body_missing_from_bodies_is_refused_with_the_flag(self):
        self.at_zero("T1")
        raw = self.raw()
        code, lines = self.go({"T9": NOSEC})
        self.assertEqual(code, 1, lines)
        self.assertEqual(self.raw(), raw)

    def test_no_section_dry_run_leaves_db_bytes_unchanged_and_second_apply_is_nothing_to_do(self):
        self.at_zero("T1")
        raw = self.raw()
        self.assertEqual(self.go({"T1": NOSEC}, apply=False)[0], 0)
        self.assertEqual(self.raw(), raw)
        self.assertEqual(self.go({"T1": NOSEC})[0], 0)
        code, lines = self.go({"T1": NOSEC})
        self.assertEqual(code, 0, lines)
        self.assertIn("nothing to do", "\n".join(lines))

    def test_passing_body_with_the_flag_carries_no_skipped_codes(self):
        self.at_zero("T1")
        code, lines = self.go({"T1": GOOD})
        self.assertEqual(code, 0, lines)
        ev = self.events()[0][2]
        self.assertEqual(ev["body_hash"], ready.five_items_hash(GOOD))
        self.assertNotIn("ready_lint_skipped", ev["evidence"])
        self.assertNotIn("hash_basis", ev["evidence"])

    def test_no_body_in_the_file_is_refused_with_the_flag(self):
        self.at_zero("T1")
        raw = self.raw()
        code, lines = self.go({"T9": BAD})
        self.assertEqual(code, 1, lines)
        self.assertIn("no stored body for T1", "\n".join(lines))
        self.assertEqual(self.raw(), raw)

    def test_flag_without_bodies_or_done_check_exits_2(self):
        self.at_zero("T1")
        raw = self.raw()
        code, _, err = self.cli("--db", self.path, "--ts", str(TS), "--ticket", "T1", "--to", "5", "--done-check", DC, "--skip-ready-lint")
        self.assertEqual(code, 2)
        self.assertIn("--bodies", err)
        p = self.bodies_file({"T1": BAD})
        code, _, err = self.cli("--db", self.path, "--ts", str(TS), "--ticket", "T1", "--to", "5", "--bodies", p, "--skip-ready-lint")
        self.assertEqual(code, 2)
        self.assertIn("--done-check", err)
        self.assertEqual(self.raw(), raw)

    def test_dry_run_leaves_db_bytes_unchanged(self):
        self.at_zero("T1")
        raw = self.raw()
        code, lines = self.go({"T1": BAD}, apply=False)
        self.assertEqual(code, 0, lines)
        self.assertEqual(self.raw(), raw)

    def test_second_apply_is_nothing_to_do(self):
        self.at_zero("T1")
        self.assertEqual(self.go({"T1": BAD})[0], 0)
        code, lines = self.go({"T1": BAD})
        self.assertEqual(code, 0, lines)
        self.assertIn("nothing to do", "\n".join(lines))


if __name__ == "__main__":
    unittest.main()
