"""Intake integrity check (bifrost/intake_check.py), read-only: (a) a ready event without body_hash, (b) the live five-item hash differs from the ledger's last ready hash (the 1252 shape: stage 2, edited after the entry check),
(c) the ledger stage differs from the board Status (or the issue is closed while the ledger says stage 0-4). Inputs --db (mode=ro), --bodies, --board-json; a missing input says 'not checked: reason'. Exit 0 none, 1 flags, 2 usage."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from bifrost import db, intake_check, ledger, ready
from tests.test_ready_hash_guard import hashless_at_one

FIX = Path(__file__).resolve().parent / "fixtures" / "ready"
GOOD = (FIX / "pass_five_ui.md").read_text()
EDITED = GOOD.replace("Size: ", "Size: ", 1) + "\n"      # replaced below by a real five-item edit
for _ln in GOOD.splitlines():
    if _ln.strip().lower().startswith(("size", "- size", "* size", "**size")):
        EDITED = GOOD.replace(_ln, _ln + " (edited)", 1)
        break
H = ready.five_items_hash(GOOD)


def env(t, sid, ev, ts):
    return {"ticket": t, "source": "gh", "source_id": sid, "event": ev, "actor": "dume", "role": "Dum-E", "ts": ts}


def to_stage(con, t, n, body=GOOD):
    """TICKET_CREATED, READY_CHECK_PASSED (real hash), then BUILD_ENTRY_CHECKED for stage 2."""
    ledger.submit(con, env(t, "c" + t, {"type": "TICKET_CREATED"}, 1))
    ledger.submit(con, env(t, "r" + t, ready.ready_passed_event(body), 2))
    if n >= 2:
        assert ledger.submit(con, env(t, "e" + t, {"type": "BUILD_ENTRY_CHECKED", "result": "pass"}, 3))["status"] == "accepted"


def board(**t):
    return {"tickets": {k: {"project_fields": {"Status": {"raw": v[0]}}, "issue_state": v[1]} for k, v in t.items()}}


class Intake(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.path = os.path.join(self.d, "l.sqlite")
        self.con = db.migrate(db.connect(self.path))

    def files(self, bodies=None, brd=None):
        a = ["--db", self.path]
        for n, data in (("bodies", bodies), ("board-json", brd)):
            if data is not None:
                p = os.path.join(self.d, n + ".json")
                json.dump(data, open(p, "w")) if False else Path(p).write_text(json.dumps(data))
                a += ["--" + n, p]
        return a

    def run_cli(self, args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = intake_check.main(args + ["--json"])
            except SystemExit as e:
                code = e.code
        return code, (json.loads(out.getvalue()) if out.getvalue().strip() else None)

    def test_the_edit_changes_the_hash(self):
        self.assertNotEqual(ready.five_items_hash(EDITED), H)

    def test_all_clean_exit_zero(self):
        to_stage(self.con, "1252", 2)
        code, rep = self.run_cli(self.files({"1252": GOOD}, board(**{"1252": ("2 Build", "open")})))
        self.assertEqual((code, rep["flags"]), (0, []))

    def test_a_ready_event_without_hash(self):
        hashless_at_one(self.path, "7").close()
        code, rep = self.run_cli(self.files({}, board(**{"7": ("1 Ready for Build", "open")})))
        self.assertEqual(code, 1)
        self.assertEqual([(f["ticket"], f["flag"]) for f in rep["flags"]], [("7", "a")])

    def test_1252_shape_live_hash_differs_from_the_ready_hash_at_stage_two(self):
        to_stage(self.con, "1252", 2)
        code, rep = self.run_cli(self.files({"1252": EDITED}, board(**{"1252": ("2 Build", "open")})))
        self.assertEqual(code, 1)
        (f,) = rep["flags"]
        self.assertEqual((f["ticket"], f["flag"], f["stage"]), ("1252", "b", 2))
        self.assertEqual((f["ledger_ready_hash"], f["live_hash"]), (H, ready.five_items_hash(EDITED)))

    def test_live_body_without_a_five_item_section_is_flagged_b(self):
        to_stage(self.con, "1", 2)
        code, rep = self.run_cli(self.files({"1": "no section"}, board(**{"1": ("2 Build", "open")})))
        self.assertEqual([(f["flag"], f["live_hash"]) for f in rep["flags"]], [("b", None)])

    def test_stage_mismatch_with_the_board_and_a_closed_issue(self):
        to_stage(self.con, "5", 2)
        to_stage(self.con, "6", 1)
        code, rep = self.run_cli(self.files({"5": GOOD, "6": GOOD}, board(**{"5": ("3 QA", "open"), "6": ("1 Ready for Build", "closed")})))
        got = sorted((f["ticket"], f["flag"]) for f in rep["flags"])
        self.assertEqual(got, [("5", "c"), ("6", "c")])
        five = [f for f in rep["flags"] if f["ticket"] == "5"][0]
        self.assertEqual((five["ledger_stage"], five["board_stage"]), (2, 3))

    def test_old_board_names_and_rework_map_to_the_ledger_stages(self):
        for raw, st in (("1 Not started", 1), ("1 Ready for Build", 1), ("2 Build", 2), ("3 QA", 3), ("4 Ready to Merge", 4), ("4 Rework", 4), ("5 Merged", 5), ("6 Released", 6), ("0 Backlog", 0), ("6 Merge ready", 4), ("7 Merged", 5), ("8 Released", 6), ("0 Ticket review", 0)):
            self.assertEqual(intake_check.board_stage(raw), st, raw)
        self.assertIsNone(intake_check.board_stage("3 PR open"))      # draft or not decides 2 or 3: not comparable
        self.assertIsNone(intake_check.board_stage("nonsense"))

    def test_missing_inputs_say_not_checked_and_never_clean(self):
        to_stage(self.con, "1252", 2)
        code, rep = self.run_cli(["--db", self.path])
        self.assertEqual(code, 0)
        text = json.dumps(rep["not_checked"])
        self.assertIn("not checked: no --bodies", text)
        self.assertIn("not checked: no --board-json", text)

    def test_a_ticket_missing_from_bodies_or_board_is_not_checked(self):
        to_stage(self.con, "1252", 2)
        code, rep = self.run_cli(self.files({"9": GOOD}, board(**{"9": ("2 Build", "open")})))
        self.assertEqual(rep["flags"], [])
        self.assertEqual(len(rep["not_checked"]), 2)
        self.assertTrue(all(x.startswith("not checked: 1252") for x in rep["not_checked"]))

    def test_read_only_not_one_byte_changes(self):
        hashless_at_one(self.path, "7").close()
        before = open(self.path, "rb").read()
        self.run_cli(self.files({"7": GOOD}, board(**{"7": ("2 Build", "open")})))
        self.assertEqual(open(self.path, "rb").read(), before)

    def test_usage(self):
        self.assertEqual(self.run_cli([])[0], 2)
        self.assertEqual(self.run_cli(["--db", os.path.join(self.d, "none")])[0], 2)
        self.assertEqual(self.run_cli(["--db", self.path, "--bodies", os.path.join(self.d, "nope.json")])[0], 2)


if __name__ == "__main__":
    unittest.main()
