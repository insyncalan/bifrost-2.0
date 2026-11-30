"""Forward-moves: bifrost/back_move.py --to 2|3|4|5 with --done-check. Only rows of rules/transitions.json that need nothing but the event type are emitted (source forward-move);
a path that needs a result, a head, a pr or a QA verdict is refused with the guard named (file:line) and nothing is written."""
import json
import os
import unittest

from bifrost import back_move as bm
from bifrost import db
from tests.test_back_move import TS, BackMove, count, state_of

DC = "done-check comment 4711 at 29-11 09:10"


class Plan(BackMove):
    def test_plan_to_5_is_one_merged_row_from_1_2_3(self):
        for frm in ("1", "2", "3"):
            with self.subTest(frm=frm):
                got = bm.plan(bm.load_rules(), frm, "5")
                self.assertEqual([(a, e, b) for a, e, b in got], [(frm, "MERGED", "5")])

    def test_plan_to_2_from_3_and_5_uses_the_back_rows(self):
        self.assertEqual([e for _, e, _ in bm.plan(bm.load_rules(), "3", "2")], ["QA_FAILED"])
        self.assertEqual([e for _, e, _ in bm.plan(bm.load_rules(), "5", "2")], ["PR_REVERTED"])

    def test_no_emittable_path_from_1_to_2_3_4(self):
        for to in ("2", "3", "4"):
            self.assertIsNone(bm.plan(bm.load_rules(), "1", to), to)
        self.assertIsNone(bm.plan(bm.load_rules(), "3", "4"))     # QA_PASSED is a QA verdict: never emitted

    def test_backward_plans_are_unchanged(self):
        self.assertEqual([e for _, e, _ in bm.plan(bm.load_rules(), "3", "0")], ["QA_FAILED", "BUILD_STOPPED", "BODY_CHANGED"])
        self.assertIsNone(bm.plan(bm.load_rules(), "0", "1"))

    def test_blockers_name_the_guard_with_file_and_line(self):
        got = bm.blockers(bm.load_rules(), "1", "3")
        text = "\n".join(got)
        self.assertIn("T07 BUILD_ENTRY_CHECKED", text)
        self.assertIn("T13 BUILD_EXIT_CHECKED", text)
        self.assertIn("'result': ['pass']", text)
        self.assertRegex(text, r"rules/transitions\.json:\d+")
        self.assertIn("transitions.mjs:19", text)
        line = int(text.split("rules/transitions.json:")[1].split(")")[0].split(";")[0])
        src = open(bm.RULES, encoding="utf-8").read().split("\n")
        self.assertIn('"when"', src[line - 1])
        self.assertIn("QA verdict", "\n".join(bm.blockers(bm.load_rules(), "3", "4")))


class Run(BackMove):
    def fwd(self, to, **kw):
        return bm.run(self.path, TS, "T1", to, done_check=DC, **kw)

    def test_forward_target_without_done_check_is_exit_2(self):
        self.ticket_at("1")
        raw = self.raw()
        self.assertEqual(bm.run(self.path, TS, "T1", "5", apply=True)[0], 2)
        self.assertEqual(bm.run(self.path, TS, "T1", "5", done_check="  ")[0], 2)
        self.assertEqual(self.cli("--db", self.path, "--ts", str(TS), "--ticket", "T1", "--to", "5", "--apply")[0], 2)
        self.assertEqual(self.raw(), raw)

    def test_dry_run_leaves_the_db_bytes_unchanged(self):
        self.ticket_at("1")
        raw = self.raw()
        code, lines = self.fwd("5")
        self.assertEqual(code, 0, lines)
        self.assertEqual(self.raw(), raw)
        self.assertIn("MERGED", lines[0])
        self.assertIn("dry run", lines[-1])
        self.assertEqual(state_of(self.path), "1")

    def test_apply_writes_forward_move_events_with_the_done_check(self):
        self.ticket_at("1")
        n = count(self.path)
        code, lines = self.fwd("5", apply=True)
        self.assertEqual(code, 0, lines)
        self.assertEqual((state_of(self.path), count(self.path)), ("5", n + 1))
        con = db.connect(self.path)
        r = con.execute("SELECT source, source_id, event_id, kind, stage, outside_pipeline, body FROM event_log WHERE source = 'forward-move'").fetchall()
        con.close()
        self.assertEqual(len(r), 1)
        sid = "T1:MERGED:%d" % TS
        self.assertEqual(tuple(r[0])[:6], ("forward-move", sid, "forward-move:" + sid, "MERGED", 5, 1))
        body = json.loads(r[0]["body"])
        self.assertEqual(body, {"type": "MERGED", "evidence": {"forward_move": sid, "done_check": DC}})      # no pr, no head, no result invented

    def test_second_apply_writes_nothing(self):
        self.ticket_at("2")
        self.fwd("5", apply=True)
        n, raw = count(self.path), self.raw()
        code, lines = self.fwd("5", apply=True)
        self.assertEqual((code, count(self.path), self.raw()), (0, n, raw))
        self.assertIn("nothing to do", lines[0])

    def test_same_step_id_again_is_a_duplicate_and_refused(self):
        self.ticket_at("1")
        self.fwd("5", apply=True)
        # the ticket is sent back to 2 later with the same ts, then forward again: the id was used, nothing is written
        from bifrost import ledger
        con = db.connect(self.path)
        self.assertEqual(ledger.submit(con, {"ticket": "T1", "source": "gh", "source_id": "rv", "event": {"type": "PR_REVERTED"}, "actor": "dume", "role": "Dum-E", "ts": TS + 1})["status"], "accepted")
        con.close()
        n = count(self.path)
        code, lines = self.fwd("5", apply=True)
        self.assertEqual(code, 1)
        self.assertIn("duplicate", "\n".join(lines))
        self.assertEqual((count(self.path), state_of(self.path)), (n, "2"))

    def test_blocked_path_is_refused_with_the_guard_and_writes_nothing(self):
        for to in ("2", "3"):
            with self.subTest(to=to):
                os.path.exists(self.path) and os.remove(self.path)
                self.ticket_at("1")
                raw = self.raw()
                code, lines = self.fwd(to, apply=True)
                self.assertEqual(code, 1)
                text = "\n".join(lines)
                self.assertIn("refused", text)
                self.assertIn("T07 BUILD_ENTRY_CHECKED", text)
                self.assertRegex(text, r"transitions\.json:\d+")
                self.assertEqual(self.raw(), raw)

    def test_backward_step_inside_a_forward_target_keeps_source_back_move(self):
        self.ticket_at("3")
        self.assertEqual(self.fwd("2", apply=True)[0], 0)
        con = db.connect(self.path)
        row = con.execute("SELECT source FROM event_log WHERE kind = 'QA_FAILED'").fetchone()
        con.close()
        self.assertEqual((row[0], state_of(self.path)), ("back-move", "2"))

    def test_cli(self):
        self.ticket_at("1")
        code, out, _ = self.cli("--db", self.path, "--ts", str(TS), "--ticket", "T1", "--to", "5", "--done-check", DC)
        self.assertEqual((code, state_of(self.path)), (0, "1"))
        code, out, _ = self.cli("--db", self.path, "--ts", str(TS), "--ticket", "T1", "--to", "5", "--done-check", DC, "--apply")
        self.assertEqual((code, state_of(self.path)), (0, "5"))
        self.assertIn("applied", out.splitlines()[-1])
        self.assertEqual(self.cli("--db", self.path, "--ts", str(TS), "--ticket", "T1", "--to", "9", "--done-check", DC)[0], 2)


class Widened(BackMove):
    """Any target from any stage: allowed or refused with the guard named, never a fabricated fact."""
    ALLOWED = {("1", "0"): ["BODY_CHANGED"], ("1", "5"): ["MERGED"], ("2", "5"): ["MERGED"], ("3", "5"): ["MERGED"], ("3", "2"): ["QA_FAILED"], ("5", "2"): ["PR_REVERTED"],
               ("5", "1"): ["PR_REVERTED", "BUILD_STOPPED"], ("2", "1"): ["BUILD_STOPPED"]}
    REFUSED = {("0", "1"): "T03 READY_CHECK_PASSED", ("0", "5"): "T42 MERGED_EXTERNAL", ("0", "2"): "T03", ("1", "2"): "T07 BUILD_ENTRY_CHECKED", ("2", "3"): "T13 BUILD_EXIT_CHECKED",
               ("5", "3"): "T13 BUILD_EXIT_CHECKED", ("3", "4"): "T17 QA_PASSED", ("1", "4"): "T07", ("5", "6"): "T31 RELEASE_CHECK_PASSED"}

    def test_every_allowed_pair_ends_at_the_target(self):
        for (frm, to), events in self.ALLOWED.items():
            with self.subTest(frm=frm, to=to):
                os.path.exists(self.path) and os.remove(self.path)
                self.ticket_at(frm)
                code, lines = bm.run(self.path, TS, "T1", to, apply=True, done_check=DC)
                self.assertEqual(code, 0, lines)
                self.assertEqual(state_of(self.path), to)
                self.assertEqual([e for _, e, _ in bm.plan(bm.load_rules(), frm, to)], events)

    def test_zero_to_five_is_refused_at_the_external_merge_row(self):
        self.ticket_at("0")
        raw = self.raw()
        code, lines = bm.run(self.path, TS, "T1", "5", apply=True, done_check=DC)
        self.assertEqual(code, 1)
        self.assertIn("T42 MERGED_EXTERNAL", "\n".join(lines))
        self.assertEqual(self.raw(), raw)

    # name kept from the old test (honesty_check): since T42 the refusal names the external row, not T03
    def test_zero_to_five_is_refused_at_the_ready_check_row(self):
        self.ticket_at("0")
        raw = self.raw()
        code, lines = bm.run(self.path, TS, "T1", "5", apply=True, done_check=DC)
        self.assertEqual(code, 1)
        text = "\n".join(lines)
        self.assertIn("T42 MERGED_EXTERNAL", text)      # T42 makes 0 -> 5 one row; this tool does not emit that event (was: refused at T03, which needs body_hash)
        self.assertIn("does not emit MERGED_EXTERNAL", text)
        self.assertRegex(text, r"transitions\.json:\d+")
        self.assertEqual(self.raw(), raw)

    def test_five_to_three_is_refused_at_the_exit_check_row(self):
        self.ticket_at("5")
        raw = self.raw()
        code, lines = bm.run(self.path, TS, "T1", "3", apply=True, done_check=DC)
        self.assertEqual(code, 1)
        self.assertIn("T13 BUILD_EXIT_CHECKED", "\n".join(lines))
        self.assertEqual(self.raw(), raw)

    def test_one_to_zero_needs_no_done_check(self):
        self.ticket_at("1")
        self.assertEqual(bm.run(self.path, TS, "T1", "0", apply=True)[0], 0)
        self.assertEqual(state_of(self.path), "0")

    def test_refused_pairs_name_their_row_and_write_nothing(self):
        for (frm, to), row in self.REFUSED.items():
            with self.subTest(frm=frm, to=to):
                os.path.exists(self.path) and os.remove(self.path)
                self.ticket_at(frm)
                raw = self.raw()
                code, lines = bm.run(self.path, TS, "T1", to, apply=True, done_check=DC)
                self.assertEqual(code, 1, lines)
                self.assertIn(row, "\n".join(lines))
                self.assertEqual(self.raw(), raw)

    def test_ids_are_per_step_and_never_a_seed_stage_id(self):
        """seed_stage uses source seed-stage, source_id <ticket>:<STEP> (no ts): a ticket seeded, moved back, then seeded again meets its own old id (duplicate or other content). These ids carry the ts and another source."""
        self.ticket_at("3")
        bm.run(self.path, TS, "T1", "0", apply=True)
        con = db.connect(self.path)
        ids = [r[0] for r in con.execute("SELECT event_id FROM event_log WHERE source = 'back-move' ORDER BY seq")]
        con.close()
        self.assertEqual(len(set(ids)), len(ids))
        self.assertTrue(all(i.startswith("back-move:T1:") and i.endswith(":%d" % TS) for i in ids))


class Many(BackMove):
    def test_ticket_list_moves_each_and_reports_the_worst_exit(self):
        from bifrost import ledger
        con = db.migrate(db.connect(self.path))
        for t in ("A1", "A2"):
            for i, e in enumerate(({"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": "h0"}), 1):
                self.assertEqual(ledger.submit(con, {"ticket": t, "source": "gh", "source_id": "%s-%d" % (t, i), "event": e, "actor": "dume", "role": "Dum-E", "ts": i})["status"], "accepted")
        con.close()
        code, out, _ = self.cli("--db", self.path, "--ts", str(TS), "--ticket", "A1,A2", "--to", "5", "--done-check", DC, "--apply")
        self.assertEqual((code, state_of(self.path, "A1"), state_of(self.path, "A2")), (0, "5", "5"))
        self.assertEqual(out.count("applied"), 2)

    def test_list_with_a_backlog_ticket_exits_1_and_moves_the_others(self):
        from bifrost import ledger
        from tests.test_back_move import make
        make(self.path, "1", ticket="A1").close()
        con = db.connect(self.path)
        self.assertEqual(ledger.submit(con, {"ticket": "B0", "source": "gh", "source_id": "c", "event": {"type": "TICKET_CREATED"}, "actor": "dume", "role": "Dum-E", "ts": 5})["status"], "accepted")
        con.close()
        code, out, _ = self.cli("--db", self.path, "--ts", str(TS), "--ticket", "B0,A1", "--to", "5", "--done-check", DC, "--apply")
        self.assertEqual((code, state_of(self.path, "B0"), state_of(self.path, "A1")), (1, "0", "5"))
        self.assertIn("T42 MERGED_EXTERNAL", out)


if __name__ == "__main__":
    unittest.main()
