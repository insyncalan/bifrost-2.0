"""The test-honesty script: three separate checks on the test files a change touches (bifrost copy: reads engine/tests/*.py; standard library only).

    python3 tools/honesty_check.py --base BASE [--head HEAD] [--repo PATH] [--json]

1. No test deleted: every test function a touched test file held at the base is still there at the head (in that file, or
   new in another test file the change touches, so moving a test is not deleting it; a same-name test that file already
   held does not count). A moved file (git's rename detection) is compared with the file it was.
2. No new skip or xfail: a touched test file holds no more skip or expected-failure markers than it did at the base.
3. Assert count not lower: a touched test file holds no fewer asserts (assert statements and assert* calls) than at the base.

It reads the two commits with git and nothing else: no test is run, nothing is written, no model is asked. Exit 0: all three
pass. Exit 1: at least one fails (each is reported on its own line). Exit 2: it could not check (not checked is never a pass).

LIMIT: it counts, it does not judge. An assert swapped for a weaker one, a test body emptied but kept, or a skip written as an
early `return` passes here; the read is what catches those. The assert count is per file: a test MOVED to another file is a false FAIL on check 3 while
check 1 allows the move. The skip/xfail and assert-count checks have no test of their own (one test per row). A file moved and rewritten so far that git no longer pairs it
is a delete and an add: its tests must all be new in touched files, but its assert count is not compared.
"""
import argparse
import ast
import json
import subprocess
import sys

SKIPS = {"skip", "skipIf", "skipUnless", "expectedFailure", "skipTest", "SkipTest", "xfail", "skipif", "importorskip"}
CHECKS = (("deleted", "no test deleted"), ("skips", "no new skip or xfail"), ("asserts", "assert count not lower"))


# Named waivers: ONE test, exact file path and exact test name ("Class.test_x" as tests_in gives it), no wildcard and no pattern. A waived
# test that is gone at the head is not reported by check 1, and the asserts it held at the base are not counted against the file in check 3.
# Nothing else is waived: any other deleted test or lost assert still fails.
WAIVERS = {
    ("engine/tests/test_defect_2166.py", "Closed.test_the_fix_touches_only_sweep_tick_closed"): "clark-plan #2318 ruling 16:05",
    ("engine/tests/test_defect_2193.py", "Daily.test_a_real_clean_day_still_counts_2193"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_defect_2193.py", "Daily.test_an_empty_input_or_truncated_day_is_not_clean"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_defect_2193.py", "Daily.test_copy_files_do_not_count_for_the_streak"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_defect_2193.py", "Daily.test_shadow_daily_rows_output_and_temp_name"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_entry_check_unread_dependency.py", "Facts.test_an_unknown_dependency_of_the_top_row_is_not_checked_from_ledger_and_kv_facts"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_entry_facts.py", "Facts.test_all_read_exits_0_some_not_checked_exits_1"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_entry_facts.py", "Facts.test_board_file_is_copied_exact"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_entry_facts.py", "Facts.test_board_file_without_the_ticket_is_not_checked"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_entry_facts.py", "Facts.test_busy_ticket_without_a_body_makes_busy_not_checked"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_entry_facts.py", "Facts.test_depends_and_busy_come_from_body_and_ledger"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_entry_facts.py", "Facts.test_file_named_by_body_but_missing_on_main_is_not_checked"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_entry_facts.py", "Facts.test_git_error_is_not_checked_not_empty"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_entry_facts.py", "Facts.test_ledger_state_and_events_are_read"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_entry_facts.py", "Facts.test_missing_ledger_file_is_not_checked_not_created"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_entry_facts.py", "Facts.test_no_board_file_board_fields_are_not_checked"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_entry_facts.py", "Facts.test_no_bodies_file_means_body_facts_not_checked"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_entry_facts.py", "Facts.test_not_checked_summary_counts_match"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_entry_facts.py", "Facts.test_output_is_deterministic_and_idempotent"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_entry_facts.py", "Facts.test_ticket_not_in_ledger_is_not_checked"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_entry_facts_queue_rows.py", "QueueRows.test_a_row_past_stage_1_is_not_a_queue_row"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_entry_facts_queue_rows.py", "QueueRows.test_an_unreadable_row_is_not_checked_and_stops_the_walk"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_entry_facts_queue_rows.py", "QueueRows.test_end_to_end_the_top_row_fails_the_clash_gate_and_the_next_ticket_passes_queue_order"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_entry_facts_queue_rows.py", "QueueRows.test_no_queue_in_the_board_or_the_ticket_not_in_it_keeps_queue_top_alone"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_entry_facts_queue_rows.py", "QueueRows.test_queue_rows_are_the_rows_ahead_in_order_up_to_the_ticket"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_entry_facts_queue_rows.py", "QueueRows.test_rows_use_the_tickets_own_pickup_and_head_and_no_nested_summary"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_entry_facts_queue_rows.py", "QueueRows.test_the_cost_is_local_only_no_github_and_one_git_pair_per_file_of_a_built_row"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_entry_facts_queue_rows.py", "QueueRows.test_the_walk_stops_at_the_first_passing_row"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_ascii_digits.py", "Ap1EntryFacts.test_ap1_entry_facts_refuses_unicode_digits"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_ascii_digits_2089_ap1.py", "Ap1.test_entry_facts_depends_on_line_takes_ascii_digits_only"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_fifo_reads_engine.py", "Fifo.test_entry_facts_bodies_refuses_a_fifo"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_fifo_reads_engine.py", "Fifo.test_entry_facts_empty_ledger_is_not_read"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_fifo_reads_engine.py", "Fifo.test_entry_facts_inputs_over_the_cap"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_fifo_reads_engine.py", "Fifo.test_entry_facts_ledger_fifo_and_symlink_are_not_read"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_fifo_reads_engine.py", "Fifo.test_entry_facts_ledger_race_never_hangs"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_fifo_reads_engine.py", "Fifo.test_entry_facts_reads_a_ledger_over_the_cap"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_fifo_reads_engine.py", "Fifo.test_entry_facts_refuses_a_fifo"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_fifo_reads_engine.py", "Fifo.test_entry_facts_stamps_refuses_a_fifo"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_fifo_reads_engine.py", "Fifo.test_intake_check_board_json_refuses_a_fifo"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_fifo_reads_engine.py", "Fifo.test_intake_check_db_symlink_refused"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_fifo_reads_engine.py", "Fifo.test_intake_check_reads_a_db_over_the_cap"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_fifo_reads_engine.py", "Fifo.test_intake_check_refuses_a_fifo"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_fifo_reads_engine.py", "Fifo.test_intake_check_refuses_a_file_over_the_cap"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_fifo_reads_engine.py", "Fifo.test_same_entry_facts"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_fifo_reads_engine.py", "Fifo.test_same_intake_check"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_fifo_reads_engine_3.py", "F2a.test_audit_ready_fifo_refused"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_fifo_reads_engine_3.py", "F2a.test_audit_ready_race_refused"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_fifo_reads_engine_3.py", "F2a.test_audit_ready_symlinks_refused"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_fifo_reads_engine_3.py", "F2a.test_audit_ready_valid_unchanged"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_fifo_reads_tools_2.py", "Fifo.test_shadow_daily_board_json_refuses_a_fifo"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_fifo_reads_tools_2.py", "Fifo.test_shadow_daily_refuses_a_fifo"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_ledger_no_ticket_state.py", "EntryFacts.test_empty_and_text_file_unchanged"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_ledger_no_ticket_state.py", "EntryFacts.test_ledger_with_table_unchanged"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_ledger_no_ticket_state.py", "EntryFacts.test_missing_table_one_line_rc1"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_ledger_no_ticket_state.py", "EntryFacts.test_missing_table_still_writes_facts_json"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_g11_ledger_no_ticket_state.py", "IntakeCheck.test_cli_missing_table_unchanged"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_intake_check.py", "Intake.test_1252_shape_live_hash_differs_from_the_ready_hash_at_stage_two"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_intake_check.py", "Intake.test_a_ready_event_without_hash"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_intake_check.py", "Intake.test_a_ticket_missing_from_bodies_or_board_is_not_checked"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_intake_check.py", "Intake.test_all_clean_exit_zero"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_intake_check.py", "Intake.test_live_body_without_a_five_item_section_is_flagged_b"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_intake_check.py", "Intake.test_missing_inputs_say_not_checked_and_never_clean"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_intake_check.py", "Intake.test_stage_mismatch_with_the_board_and_a_closed_issue"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_p1_entry_check.py", "Facts.test_a_passing_entry_yields_no_digest_line"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_p1_entry_check.py", "Facts.test_a_stale_stamp_fails_entry_with_its_own_reason"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_p1_entry_check.py", "Facts.test_a_ticket_with_all_four_facts_good_passes_entry"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_p1_entry_check.py", "Facts.test_digest_line_for_each_blocking_fact_is_exact"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_p1_entry_check.py", "Facts.test_failing_lint_fails_entry_with_its_own_reason"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_p1_entry_check.py", "Facts.test_files_already_on_main_fail_entry_with_their_own_reason"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_p1_entry_check.py", "Facts.test_missing_named_tests_fail_entry_with_their_own_reason"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_ready_hash_guard.py", "Audit.test_clean_ledger_exit_zero"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_ready_hash_guard.py", "Audit.test_every_ticket_is_listed_not_a_sample"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_ready_hash_guard.py", "Audit.test_lists_every_hashless_ready_event_with_ticket_source_writer_ts_and_stage_now"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_w9_2c_shadow_daily.py", "Daily.test_a_clean_day_exits_0_writes_the_day_file_and_one_line_and_touches_no_ledger"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_w9_2c_shadow_daily.py", "Daily.test_a_day_is_recorded_once_a_bad_day_is_not_overwritten_and_an_identical_rerun_is_allowed"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_w9_2c_shadow_daily.py", "Daily.test_a_day_with_no_file_restarts_the_streak"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_w9_2c_shadow_daily.py", "Daily.test_a_diff_day_exits_1_restarts_the_count_and_an_explained_reason_makes_it_clean"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_w9_2c_shadow_daily.py", "Daily.test_a_ledger_path_with_a_question_mark_or_a_hash_is_opened"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_w9_2c_shadow_daily.py", "Daily.test_a_not_checked_day_is_replaced_by_one_clean_rerun_and_says_so_but_an_unexplained_day_stays"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_w9_2c_shadow_daily.py", "Daily.test_an_unreadable_side_exits_2_not_clean_and_restarts_the_count"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_w9_2c_shadow_daily.py", "Row2279.test_old_same_day_orphan_tmp_is_removed_young_and_foreign_kept"): "clark-plan #2358 Q4 ruling",
    ("engine/tests/test_w9_5_audit_replaced.py", "Replaced.test_the_command_counts_only_the_gaps"): "clark-plan #2358 Q4 ruling",
}


# Named class waivers (row 2366): EXACT (file, class) keys, no wildcard, no pattern. A class named here that is gone at the head gives back ALL the asserts it held at the
# base in check 3 (it holds no test; its helpers were kept for the count by row 2358a). Nothing else is given back.
CLASS_WAIVERS = {
    ("engine/tests/test_entry_check_unread_dependency.py", "FactsHelpers"): "clark-plan #2366",
    ("engine/tests/test_entry_facts_queue_rows.py", "QueueRowsHelpers"): "clark-plan #2366",
}

class CannotCheck(Exception):
    pass


def tests_in(source):
    """The test functions of a file: "Class.test_x" for a method, "test_x" for a plain function."""
    out = set()
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            out.add(node.name)
        elif isinstance(node, ast.ClassDef):
            for sub in ast.walk(node):
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) and sub.name.startswith("test"):
                    out.add("%s.%s" % (node.name, sub.name))
    return out


def skips_in(source):
    """How many skip and expected-failure markers a file holds (decorators, self.skipTest, raise SkipTest, pytest marks)."""
    count = 0
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Attribute) and node.attr in SKIPS:
            count += 1
        elif isinstance(node, ast.Name) and node.id in SKIPS:
            count += 1
    return count


def asserts_in(source, only=None):
    """How many asserts a file holds: assert statements and calls of a name that starts with "assert". only="Class.test_x" counts
    the asserts of that one test function."""
    tree = ast.parse(source)
    if only is not None:
        cls, _, fn = only.rpartition(".")
        scope = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == cls] if cls else [tree]
        tree = ast.Module(body=[f for sc in scope for f in sc.body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) and f.name == fn], type_ignores=[])
    return count_asserts(tree)


def count_asserts(tree):
    """The assert statements and the calls of a name that starts with "assert" under one ast node."""
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert):
            count += 1
        elif isinstance(node, ast.Call):
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if name.startswith("assert"):
                count += 1
    return count


def classes_in(source):
    """The names of the classes of a file (any depth)."""
    return {n.name for n in ast.walk(ast.parse(source)) if isinstance(n, ast.ClassDef)}


def class_asserts_in(source, cls):
    """How many asserts the class(es) called cls hold, all methods. Row 2366."""
    return sum(count_asserts(n) for n in ast.walk(ast.parse(source)) if isinstance(n, ast.ClassDef) and n.name == cls)


def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True)
    if r.returncode:
        raise CannotCheck("git %s failed" % args[0])
    return r.stdout.decode("utf-8", "replace")


def is_test_file(path):
    return path.startswith("engine/tests/") and path.endswith(".py")


def changed(repo, base, head):
    """[(status, path, path at the base)] for the files that differ between the merge base and the head. A moved file is one
    entry, status R, with the path it had."""
    mb = git(repo, "merge-base", base, head).strip()
    out = []
    for line in git(repo, "diff", "--name-status", "-M", mb, head).splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and parts[0][:1] == "R":
            out.append(("R", parts[2], parts[1]))
        elif len(parts) >= 2:
            out.append((parts[0][:1], parts[-1], parts[-1]))
    return mb, out


def check(repo, base, head="HEAD"):
    """The three checks as one result: {"ok", "files", "deleted", "skips", "asserts", "errors"}. Raises CannotCheck."""
    mb, files = changed(repo, base, head)
    touched = [(s, p, was) for s, p, was in files if is_test_file(p) or is_test_file(was)]
    result = {"ok": True, "files": sorted(p for _, p, _ in touched), "deleted": [], "skips": [], "asserts": [], "errors": []}
    before, after = {}, {}
    for status, path, was in touched:
        if status != "A":
            before[path] = git(repo, "show", "%s:%s" % (mb, was))
        if status != "D":
            after[path] = git(repo, "show", "%s:%s" % (head, path))
    old, new = {}, {}
    for path in sorted(set(before) | set(after)):
        try:
            src = before.get(path)
            old[path] = (tests_in(src), skips_in(src), asserts_in(src)) if src is not None else (set(), 0, 0)
        except (SyntaxError, ValueError):
            old[path] = (set(), 0, 0)            # the base did not parse: nothing to hold the head to
        try:
            src = after.get(path)
            new[path] = (tests_in(src), skips_in(src), asserts_in(src)) if src is not None else (set(), 0, 0)
        except (SyntaxError, ValueError):
            result["errors"].append("%s: does not parse" % path)
    for path in sorted(new):
        moved_in = set()                         # tests that are new in another touched file: moved there, not deleted
        for other in new:
            if other != path:
                moved_in |= new[other][0] - old[other][0]
        waived_asserts = 0
        for name in sorted(old[path][0] - new[path][0] - moved_in):
            if (path, name) in WAIVERS:
                waived_asserts += asserts_in(before[path], only=name)
                continue
            result["deleted"].append("%s: %s" % (path, name))
        if path in before and path in after:      # row 2366: a class named in CLASS_WAIVERS that is gone at the head gives back its asserts
            for c in sorted(classes_in(before[path]) - classes_in(after[path])):
                if (path, c) in CLASS_WAIVERS:
                    waived_asserts += class_asserts_in(before[path], c)
        if new[path][1] > old[path][1]:
            result["skips"].append("%s: %d -> %d" % (path, old[path][1], new[path][1]))
        if path in before and path in after and new[path][2] < old[path][2] - waived_asserts:
            result["asserts"].append("%s: %d -> %d" % (path, old[path][2], new[path][2]))
    result["ok"] = not (result["deleted"] or result["skips"] or result["asserts"] or result["errors"])
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", default=".")
    ap.add_argument("--base", required=True)
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        result = check(a.repo, a.base, a.head)
    except CannotCheck as exc:
        print("Test honesty: not checked (%s)" % exc)
        return 2
    if a.json:
        print(json.dumps(result, indent=1))
        return 0 if result["ok"] else 1
    for key, label in CHECKS:
        print("%s: %s" % (label, "FAIL" if result[key] else "pass"))
        for line in result[key]:
            print("  " + line)
    for line in result["errors"]:
        print("not checked: " + line)
    print("Test honesty: %s (%d test file%s touched)" % ("passed" if result["ok"] else "FAILED", len(result["files"]),
                                                        "" if len(result["files"]) == 1 else "s"))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
