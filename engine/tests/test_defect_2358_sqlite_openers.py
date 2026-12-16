"""Row 2358 (retire the SQLite openers and --db args), slice 1: a guard test with the classification, and --db refused for the 4 ledger readers that already have a --kv twin
(audit_ready, entry_facts, intake_check, shadow_daily). OPENERS and DB_ARG_TOOLS are SHRINKING lists: they must match what the code has EXACTLY, so a new opener, a new --db tool or a
stale entry fails here. Classes: ledger-reader-kv-twin:<tool> (the tool that is its twin), ledger-reader-no-twin, ledger-writer, outbox, kv-only-arg.
Fakes only: no network, no live KV, no SQLite file is opened."""
import ast
import contextlib
import io
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
from bifrost import audit_ready, entry_facts, intake_check, kv_ledger  # noqa: E402
import shadow_daily  # noqa: E402

CLASSES = ("ledger-reader-kv-twin", "ledger-reader-no-twin", "ledger-writer", "outbox", "kv-only-arg")
DEFINERS = {"engine/bifrost/db.py"}      # where connect and migrate are defined (not an opener)
SUBS = ("engine/bifrost", "tools")
OPENERS = {      # every module outside engine/tests that calls db.connect( or sqlite3.connect(; only ever shrinks
    "engine/bifrost/audit_ready.py": "ledger-reader-kv-twin:audit_ready",
    "engine/bifrost/back_move.py": "ledger-writer",
    "engine/bifrost/cutover.py": "ledger-writer",
    "engine/bifrost/notifier.py": "outbox",
    "engine/bifrost/panel.py": "ledger-reader-no-twin",
    "engine/bifrost/rederive.py": "ledger-writer",
    "engine/bifrost/seed_stage.py": "ledger-writer",
    "tools/board_apply.py": "ledger-writer",
    "tools/build_progress_tick.py": "ledger-writer",
    "tools/daily_digest.py": "outbox",
    "tools/drift_daily.py": "ledger-writer",
    "tools/drift_hourly.py": "ledger-writer",
    "tools/feed_events.py": "ledger-writer",
    "tools/pickup_path.py": "ledger-writer",
    "tools/release_tick.py": "ledger-writer",
    "tools/rework_notify.py": "outbox",
    "tools/rework_tick.py": "outbox",
    "tools/shadow_daily.py": "ledger-reader-kv-twin:shadow_daily",
    "tools/sweep_tick.py": "outbox",
}
DB_ARG_TOOLS = {      # every module with a --db (or --ledger) argument and no retired text; only ever shrinks
    "engine/bifrost/back_move.py": "ledger-writer",
    "engine/bifrost/cutover.py": "ledger-writer",
    "engine/bifrost/rederive.py": "ledger-writer",
    "engine/bifrost/seed_stage.py": "ledger-writer",
    "tools/backfill_gates.py": "kv-only-arg",
    "tools/board_apply.py": "ledger-writer",
    "tools/board_tick.py": "kv-only-arg",
    "tools/build_progress_tick.py": "ledger-writer",
    "tools/drift_daily.py": "ledger-writer",
    "tools/drift_hourly.py": "ledger-writer",
    "tools/event_writers_tick.py": "ledger-reader-kv-twin:event_writers_tick",
    "tools/gh_state_write.py": "kv-only-arg",
    "tools/keeper_off.py": "ledger-writer",
    "tools/live_gates_write.py": "kv-only-arg",
    "tools/merge_failed_tick.py": "kv-only-arg",
    "tools/merge_queued_tick.py": "kv-only-arg",
    "tools/merge_tick.py": "kv-only-arg",
    "tools/merged_gh_state.py": "kv-only-arg",
    "tools/merged_to_5.py": "kv-only-arg",
    "tools/pickup_path.py": "ledger-writer",
    "tools/queue_tick.py": "kv-only-arg",
    "tools/read_record_write.py": "kv-only-arg",
    "tools/read_tick.py": "kv-only-arg",
    "tools/reader_launch.py": "kv-only-arg",
    "tools/ready_fix_tick.py": "kv-only-arg",
    "tools/release_tick.py": "ledger-writer",
}
TWIN_REFUSERS = {      # AP5: tool -> (module, the SQLite flag it refuses, argv that is complete apart from that flag)
    "audit_ready": (audit_ready, "--db", []),
    "intake_check": (intake_check, "--db", []),
    "entry_facts": (entry_facts, "--ledger", ["--repo", "/nonexistent/r", "--ticket", "1", "--out", "/nonexistent/o", "--ts", "t"]),
    "shadow_daily": (shadow_daily, "--db", []),
}
WHY = {      # the reason per file (every removed test of the file shares it)
    "test_defect_2193": "SQLite-only: runs shadow_daily --db on a SQLite ledger; the --kv day has tests/test_kv_shadow_daily.py, no KV twin mapped one to one (NOT CHECKED)",
    "test_entry_check_unread_dependency": "SQLite-only: reads the dependency from a SQLite ledger through entry_facts --ledger; KV twin for the KV dependency read: kv_merged in test_kv_stage_numbering (NOT CHECKED one to one)",
    "test_entry_facts": "SQLite-only: builds a SQLite ledger and runs entry_facts --ledger; no KV twin mapped one to one (NOT CHECKED); the shared board/bodies/git reads keep their helper tests",
    "test_entry_facts_queue_rows": "SQLite-only: builds a SQLite ledger and runs entry_facts --ledger for the queue rows; no KV twin mapped one to one (NOT CHECKED)",
    "test_g11_ascii_digits": "SQLite-only: runs entry_facts --ledger on a SQLite ledger; the digit check itself stays in test_g11_ascii_digits; no KV twin mapped one to one (NOT CHECKED)",
    "test_g11_ascii_digits_2089_ap1": "SQLite-only: builds a SQLite ledger and runs entry_facts --ledger (it re-runs the test_entry_facts cases); no KV twin mapped one to one (NOT CHECKED)",
    "test_g11_fifo_reads_engine": "SQLite-only: runs entry_facts --ledger or intake_check --db with a FIFO or oversized file; the regfile helper tests stay; no KV twin mapped one to one (NOT CHECKED)",
    "test_g11_fifo_reads_engine_3": "SQLite-only: runs audit_ready --db on a FIFO or symlink; the regfile helper tests stay; no KV twin mapped one to one (NOT CHECKED)",
    "test_g11_fifo_reads_tools_2": "SQLite-only: runs shadow_daily --db or --board-json on a FIFO; no KV twin mapped one to one (NOT CHECKED)",
    "test_g11_ledger_no_ticket_state": "SQLite-only: runs entry_facts --ledger or intake_check --db on a SQLite file with no ticket_state table; the KV has no such table, no KV twin",
    "test_intake_check": "SQLite-only: builds a SQLite ledger and runs intake_check --db; KV twin: tests/test_kv_intake_check.py (not mapped one to one, NOT CHECKED)",
    "test_p1_entry_check": "SQLite-only: builds a SQLite ledger and runs entry_facts --ledger to feed entry_check; no KV twin mapped one to one (NOT CHECKED)",
    "test_ready_hash_guard": "SQLite-only: builds a SQLite ledger and runs audit_ready --db; KV twin: tests/test_kv_audit_ready.py (not mapped one to one, NOT CHECKED)",
    "test_w9_2c_shadow_daily": "SQLite-only: runs shadow_daily --db on a SQLite ledger and counts its day files; the --kv day has tests/test_kv_shadow_daily.py, no KV twin mapped one to one (NOT CHECKED)",
    "test_w9_5_audit_replaced": "SQLite-only: runs audit_ready --db on a SQLite ledger and counts its gaps; KV twin: tests/test_kv_audit_ready.py (not mapped one to one, NOT CHECKED)",
}
REMOVED_TEST_FILES = {      # R4: a deleted test file (every test it ran was SQLite-only (test_g11_ascii_digits_2089_ap1 also re-ran the 14 Facts tests it imports) and it held nothing else), its reason
    "engine/tests/test_p1_entry_check.py": WHY["test_p1_entry_check"],
    "engine/tests/test_g11_ascii_digits_2089_ap1.py": WHY["test_g11_ascii_digits_2089_ap1"],
}
REMOVED_TEST_NAMES = {      # R4 (AP6): a removed SQLite-only test (the file stays), its reason and its KV twin; the PR body lists the same
    "engine/tests/test_defect_2193.py": {
        "test_a_real_clean_day_still_counts_2193": WHY["test_defect_2193"],
        "test_an_empty_input_or_truncated_day_is_not_clean": WHY["test_defect_2193"],
        "test_copy_files_do_not_count_for_the_streak": WHY["test_defect_2193"],
        "test_shadow_daily_rows_output_and_temp_name": WHY["test_defect_2193"],
    },
    "engine/tests/test_entry_check_unread_dependency.py": {
        "test_an_unknown_dependency_of_the_top_row_is_not_checked_from_ledger_and_kv_facts": WHY["test_entry_check_unread_dependency"],
    },
    "engine/tests/test_entry_facts.py": {
        "test_all_read_exits_0_some_not_checked_exits_1": WHY["test_entry_facts"],
        "test_board_file_is_copied_exact": WHY["test_entry_facts"],
        "test_board_file_without_the_ticket_is_not_checked": WHY["test_entry_facts"],
        "test_busy_ticket_without_a_body_makes_busy_not_checked": WHY["test_entry_facts"],
        "test_depends_and_busy_come_from_body_and_ledger": WHY["test_entry_facts"],
        "test_file_named_by_body_but_missing_on_main_is_not_checked": WHY["test_entry_facts"],
        "test_git_error_is_not_checked_not_empty": WHY["test_entry_facts"],
        "test_ledger_state_and_events_are_read": WHY["test_entry_facts"],
        "test_missing_ledger_file_is_not_checked_not_created": WHY["test_entry_facts"],
        "test_no_board_file_board_fields_are_not_checked": WHY["test_entry_facts"],
        "test_no_bodies_file_means_body_facts_not_checked": WHY["test_entry_facts"],
        "test_not_checked_summary_counts_match": WHY["test_entry_facts"],
        "test_output_is_deterministic_and_idempotent": WHY["test_entry_facts"],
        "test_ticket_not_in_ledger_is_not_checked": WHY["test_entry_facts"],
    },
    "engine/tests/test_entry_facts_queue_rows.py": {
        "test_a_row_past_stage_1_is_not_a_queue_row": WHY["test_entry_facts_queue_rows"],
        "test_an_unreadable_row_is_not_checked_and_stops_the_walk": WHY["test_entry_facts_queue_rows"],
        "test_end_to_end_the_top_row_fails_the_clash_gate_and_the_next_ticket_passes_queue_order": WHY["test_entry_facts_queue_rows"],
        "test_no_queue_in_the_board_or_the_ticket_not_in_it_keeps_queue_top_alone": WHY["test_entry_facts_queue_rows"],
        "test_queue_rows_are_the_rows_ahead_in_order_up_to_the_ticket": WHY["test_entry_facts_queue_rows"],
        "test_rows_use_the_tickets_own_pickup_and_head_and_no_nested_summary": WHY["test_entry_facts_queue_rows"],
        "test_the_cost_is_local_only_no_github_and_one_git_pair_per_file_of_a_built_row": WHY["test_entry_facts_queue_rows"],
        "test_the_walk_stops_at_the_first_passing_row": WHY["test_entry_facts_queue_rows"],
    },
    "engine/tests/test_g11_ascii_digits.py": {
        "test_ap1_entry_facts_refuses_unicode_digits": WHY["test_g11_ascii_digits"],
    },
    "engine/tests/test_g11_fifo_reads_engine.py": {
        "test_entry_facts_bodies_refuses_a_fifo": WHY["test_g11_fifo_reads_engine"],
        "test_entry_facts_empty_ledger_is_not_read": WHY["test_g11_fifo_reads_engine"],
        "test_entry_facts_inputs_over_the_cap": WHY["test_g11_fifo_reads_engine"],
        "test_entry_facts_ledger_fifo_and_symlink_are_not_read": WHY["test_g11_fifo_reads_engine"],
        "test_entry_facts_ledger_race_never_hangs": WHY["test_g11_fifo_reads_engine"],
        "test_entry_facts_reads_a_ledger_over_the_cap": WHY["test_g11_fifo_reads_engine"],
        "test_entry_facts_refuses_a_fifo": WHY["test_g11_fifo_reads_engine"],
        "test_entry_facts_stamps_refuses_a_fifo": WHY["test_g11_fifo_reads_engine"],
        "test_intake_check_board_json_refuses_a_fifo": WHY["test_g11_fifo_reads_engine"],
        "test_intake_check_db_symlink_refused": WHY["test_g11_fifo_reads_engine"],
        "test_intake_check_reads_a_db_over_the_cap": WHY["test_g11_fifo_reads_engine"],
        "test_intake_check_refuses_a_fifo": WHY["test_g11_fifo_reads_engine"],
        "test_intake_check_refuses_a_file_over_the_cap": WHY["test_g11_fifo_reads_engine"],
        "test_same_entry_facts": WHY["test_g11_fifo_reads_engine"],
        "test_same_intake_check": WHY["test_g11_fifo_reads_engine"],
    },
    "engine/tests/test_g11_fifo_reads_engine_3.py": {
        "test_audit_ready_fifo_refused": WHY["test_g11_fifo_reads_engine_3"],
        "test_audit_ready_race_refused": WHY["test_g11_fifo_reads_engine_3"],
        "test_audit_ready_symlinks_refused": WHY["test_g11_fifo_reads_engine_3"],
        "test_audit_ready_valid_unchanged": WHY["test_g11_fifo_reads_engine_3"],
    },
    "engine/tests/test_g11_fifo_reads_tools_2.py": {
        "test_shadow_daily_board_json_refuses_a_fifo": WHY["test_g11_fifo_reads_tools_2"],
        "test_shadow_daily_refuses_a_fifo": WHY["test_g11_fifo_reads_tools_2"],
    },
    "engine/tests/test_g11_ledger_no_ticket_state.py": {
        "test_cli_missing_table_unchanged": WHY["test_g11_ledger_no_ticket_state"],
        "test_empty_and_text_file_unchanged": WHY["test_g11_ledger_no_ticket_state"],
        "test_ledger_with_table_unchanged": WHY["test_g11_ledger_no_ticket_state"],
        "test_missing_table_one_line_rc1": WHY["test_g11_ledger_no_ticket_state"],
        "test_missing_table_still_writes_facts_json": WHY["test_g11_ledger_no_ticket_state"],
    },
    "engine/tests/test_intake_check.py": {
        "test_1252_shape_live_hash_differs_from_the_ready_hash_at_stage_two": WHY["test_intake_check"],
        "test_a_ready_event_without_hash": WHY["test_intake_check"],
        "test_a_ticket_missing_from_bodies_or_board_is_not_checked": WHY["test_intake_check"],
        "test_all_clean_exit_zero": WHY["test_intake_check"],
        "test_live_body_without_a_five_item_section_is_flagged_b": WHY["test_intake_check"],
        "test_missing_inputs_say_not_checked_and_never_clean": WHY["test_intake_check"],
        "test_stage_mismatch_with_the_board_and_a_closed_issue": WHY["test_intake_check"],
    },
    "engine/tests/test_ready_hash_guard.py": {
        "test_clean_ledger_exit_zero": WHY["test_ready_hash_guard"],
        "test_every_ticket_is_listed_not_a_sample": WHY["test_ready_hash_guard"],
        "test_lists_every_hashless_ready_event_with_ticket_source_writer_ts_and_stage_now": WHY["test_ready_hash_guard"],
    },
    "engine/tests/test_w9_2c_shadow_daily.py": {
        "test_a_clean_day_exits_0_writes_the_day_file_and_one_line_and_touches_no_ledger": WHY["test_w9_2c_shadow_daily"],
        "test_a_day_is_recorded_once_a_bad_day_is_not_overwritten_and_an_identical_rerun_is_allowed": WHY["test_w9_2c_shadow_daily"],
        "test_a_day_with_no_file_restarts_the_streak": WHY["test_w9_2c_shadow_daily"],
        "test_a_diff_day_exits_1_restarts_the_count_and_an_explained_reason_makes_it_clean": WHY["test_w9_2c_shadow_daily"],
        "test_a_ledger_path_with_a_question_mark_or_a_hash_is_opened": WHY["test_w9_2c_shadow_daily"],
        "test_a_not_checked_day_is_replaced_by_one_clean_rerun_and_says_so_but_an_unexplained_day_stays": WHY["test_w9_2c_shadow_daily"],
        "test_an_unreadable_side_exits_2_not_clean_and_restarts_the_count": WHY["test_w9_2c_shadow_daily"],
        "test_old_same_day_orphan_tmp_is_removed_young_and_foreign_kept": WHY["test_w9_2c_shadow_daily"],
    },
    "engine/tests/test_w9_5_audit_replaced.py": {
        "test_the_command_counts_only_the_gaps": WHY["test_w9_5_audit_replaced"],
    },
}


def opener_modules(root):
    found = set()
    for sub in SUBS:
        d = os.path.join(root, sub)
        if not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d)):
            rel = "%s/%s" % (sub, name)
            if not name.endswith(".py") or rel in DEFINERS:
                continue
            with open(os.path.join(d, name), encoding="utf-8") as f:
                tree = ast.parse(f.read(), rel)
            for n in ast.walk(tree):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "connect" and isinstance(n.func.value, ast.Name) and n.func.value.id in ("db", "sqlite3"):
                    found.add(rel)
    return found


def db_arg_modules(root):
    found = set()
    for sub in SUBS:
        d = os.path.join(root, sub)
        if not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d)):
            rel = "%s/%s" % (sub, name)
            if not name.endswith(".py"):
                continue
            with open(os.path.join(d, name), encoding="utf-8") as f:
                text = f.read()
            if re.search(r"""add_argument\(\s*["']--(db|ledger)["']""", text) and "is retired (row 2336)" not in text:
                found.add(rel)
    return found


def fake_tree(files):
    d = tempfile.mkdtemp()
    for rel, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(d, rel)), exist_ok=True)
        with open(os.path.join(d, rel), "w", encoding="utf-8") as f:
            f.write(text)
    return d


class Guard(unittest.TestCase):
    def test_an_unlisted_sqlite_opener_fails(self):      # AP1: the real tree has no module outside the list; a fake tree with one new opener gives exactly that one
        real = opener_modules(ROOT)
        self.assertEqual(sorted(real - set(OPENERS)), [], "a NEW module that opens SQLite")
        root = fake_tree({"tools/new_tool.py": "import sqlite3\ncon = sqlite3.connect('x')\n", "tools/ok_tool.py": "x = 1\n"})
        self.assertEqual(sorted(opener_modules(root) - set(OPENERS)), ["tools/new_tool.py"])
        root = fake_tree({"engine/bifrost/new_mod.py": "from . import db\ncon = db.connect('x')\n"})
        self.assertEqual(sorted(opener_modules(root) - set(OPENERS)), ["engine/bifrost/new_mod.py"])

    def test_an_unlisted_db_arg_tool_fails(self):      # AP2
        real = db_arg_modules(ROOT)
        self.assertEqual(sorted(real - set(DB_ARG_TOOLS)), [], "a NEW tool with a --db or --ledger argument")
        root = fake_tree({"tools/new_tool.py": "ap.add_argument(\"--db\")\n", "tools/gone_tool.py": "ap.add_argument(\"--db\")  # REFUSED: --db is retired (row 2336)\n"})
        self.assertEqual(sorted(db_arg_modules(root) - set(DB_ARG_TOOLS)), ["tools/new_tool.py"])

    def test_a_stale_entry_fails(self):      # AP3: a list entry with no opener or no --db argument left fails, so the lists only shrink
        self.assertEqual(sorted(set(OPENERS) - opener_modules(ROOT)), [], "an opener is gone: shrink OPENERS")
        self.assertEqual(sorted(set(DB_ARG_TOOLS) - db_arg_modules(ROOT)), [], "a --db argument is gone: shrink DB_ARG_TOOLS")
        root = fake_tree({"tools/a.py": "x = 1\n"})
        self.assertEqual(sorted({"tools/a.py"} - opener_modules(root)), ["tools/a.py"])
        self.assertEqual(sorted({"tools/a.py"} - db_arg_modules(root)), ["tools/a.py"])

    def test_every_entry_has_a_class(self):      # AP4: one of the 5 classes; a kv-twin entry names the tool that is its twin and that tool keeps --kv
        for lst in (OPENERS, DB_ARG_TOOLS):
            for rel, cls in lst.items():
                kind, _, twin = cls.partition(":")
                self.assertIn(kind, CLASSES, rel)
                if kind == "ledger-reader-kv-twin":
                    self.assertTrue(twin, rel)
                    paths = [os.path.join(ROOT, s, twin + ".py") for s in SUBS]
                    have = [p for p in paths if os.path.exists(p)]
                    self.assertTrue(have, "%s: twin %s not found" % (rel, twin))
                    with open(have[0], encoding="utf-8") as f:
                        self.assertIn('"--kv"', f.read(), rel)
                else:
                    self.assertEqual(twin, "", rel)
        for rel in set(OPENERS) & set(DB_ARG_TOOLS):
            self.assertEqual(OPENERS[rel], DB_ARG_TOOLS[rel], rel)

    def test_the_four_kv_twin_readers_refuse_db_and_keep_kv(self):      # AP5: one line on stderr, exit 2, nothing opened, stdout empty, and the --kv flag is still there
        for tool, (mod, flag, base) in TWIN_REFUSERS.items():
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch("sqlite3.connect", side_effect=AssertionError("sqlite opened")):
                rc = mod.main(base + [flag, "/nonexistent/l.db"])
            self.assertEqual(rc, 2, tool)
            self.assertEqual(out.getvalue(), "", tool)
            lines = [l for l in err.getvalue().splitlines() if l.startswith("REFUSED: %s is retired (row 2336)" % flag)]
            self.assertEqual(lines, [mod.DB_RETIRED], tool)
            self.assertEqual(len(err.getvalue().splitlines()), 1, tool)
            src = mod.__file__
            with open(src[:-1] if src.endswith("c") else src, encoding="utf-8") as f:
                self.assertIn('"--kv"', f.read(), tool)
            err2 = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err2):
                self.assertEqual(mod.main(base + ["--kv", flag, "x"]), 2, tool)
            self.assertIn(kv_ledger.REFUSAL, err2.getvalue(), tool)

    def test_every_removed_test_file_is_gone(self):      # AP6: a deleted file has a reason
        for rel, why in REMOVED_TEST_FILES.items():
            self.assertFalse(os.path.exists(os.path.join(ROOT, rel)), rel)
            self.assertTrue(why.startswith("SQLite-only"), rel)

    def test_every_removed_test_is_listed(self):      # AP6: each listed test is no longer in its file, with a reason and its KV twin or "no twin"
        for rel, names in REMOVED_TEST_NAMES.items():
            with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
                have = {n.name for n in ast.walk(ast.parse(f.read(), rel)) if isinstance(n, ast.FunctionDef)}
            for name, why in names.items():
                self.assertNotIn(name, have, rel)
                self.assertTrue(why.startswith("SQLite-only") and ("KV twin" in why or "no twin" in why), name)
                self.assertGreater(len(why), 40, name)


if __name__ == "__main__":
    unittest.main()
