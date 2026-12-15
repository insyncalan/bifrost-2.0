"""Row 2336 (retire the SQLite path), slice 1: tools/ledger_recompute_daily.py loses --db (refused with one named line, exit 2) and with it the last caller of ledger.recompute.
The AP1 scan is a SHRINKING allowlist: the callers of ledger.submit / ledger.recompute that are still to go (REMAINING) must match what the code has EXACTLY, so a new caller, or a caller removed without shrinking the list, fails here. The last slice empties it = AP1's 0 callers.
Fakes only: no network, no live KV, no SQLite file is opened."""
import ast
import contextlib
import io
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
from bifrost import kv_ledger  # noqa: E402
import ledger_recompute_daily as rd  # noqa: E402

REMAINING = {      # callers of ledger.submit / ledger.recompute still to be retired (slices 2..n of row 2336); only ever shrinks
    "engine/bifrost/back_move.py", "engine/bifrost/cutover.py", "engine/bifrost/event_writers.py", "engine/bifrost/feed.py", "engine/bifrost/merge_event.py",
    "engine/bifrost/red_marker.py", "engine/bifrost/rederive.py", "engine/bifrost/seed_stage.py",
    "tools/pickup_path.py", "tools/release_tick.py",
}
DEFINERS = {"engine/bifrost/ledger.py", "engine/bifrost/envelope.py"}      # where submit and recompute are defined (not callers)
DB_TOOLS_DONE = ("ledger_recompute_daily", "qa_submit", "rework_tick", "exit_tick", "exit_facts")      # tools whose --db is refused (slices 1, 2); grows per slice
STDOUT_REFUSERS = ("exit_tick", "exit_facts")
EXTRA_ARGS = {"rework_tick": ["--prs", "/nonexistent/prs.json"], "exit_facts": ["--gh-facts", "/nonexistent/g", "--bodies", "/nonexistent/b", "--runlog", "/nonexistent/r", "--out", "/nonexistent/o"]}      # a tool whose parser needs more than --db to reach the refusal
KV_TOOLS = ("ledger_recompute_daily", "qa_submit", "rework_tick", "exit_tick", "exit_facts")      # tools that must keep their --kv flag
REMOVED_TESTS = {      # R4: a removed test, its file, its reason (the PR body lists the same)
    "engine/tests/test_w3_3b_recompute_daily.py": "8 tests, every one builds a SQLite ledger and runs ledger_recompute_daily --db; the recompute they pin has no KV form (the KV holds no event log: --kv is NOT CHECKED, pinned by test_kv_ledger_recompute_daily.py)",
}


def callers():
    found = set()
    for sub in ("engine/bifrost", "tools"):
        for name in sorted(os.listdir(os.path.join(ROOT, sub))):
            rel = "%s/%s" % (sub, name)
            if not name.endswith(".py") or rel in DEFINERS:
                continue
            with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
                tree = ast.parse(f.read(), rel)
            for n in ast.walk(tree):
                if isinstance(n, ast.Call):
                    f_ = n.func
                    if isinstance(f_, ast.Attribute) and f_.attr in ("submit", "recompute") and isinstance(f_.value, ast.Name) and f_.value.id in ("ledger", "envelope"):
                        found.add(rel)
                    elif isinstance(f_, ast.Name) and f_.id in ("submit", "recompute") and name != "ledger.py":
                        found.add(rel)
    return found


class Scan(unittest.TestCase):
    def test_no_module_calls_ledger_submit_or_recompute_on_sqlite(self):      # AP1 (slice 1: the allowlist is exact; the end state is the empty set)
        found = callers()
        self.assertEqual(sorted(found - REMAINING), [], "a NEW caller of ledger.submit / ledger.recompute")
        self.assertEqual(sorted(REMAINING - found), [], "a caller is gone: shrink REMAINING")
        self.assertNotIn("tools/ledger_recompute_daily.py", found)

    def test_every_db_tool_refuses_db_or_lost_the_flag(self):      # AP2: each finished tool refuses --db with ONE named line on stderr, exit 2, and opens nothing
        for tool in DB_TOOLS_DONE:
            mod = __import__(tool)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch("sqlite3.connect", side_effect=AssertionError("sqlite opened")):
                rc = mod.main(["--db", "/nonexistent/l.db"] + EXTRA_ARGS.get(tool, []))
            self.assertEqual(rc, 2, tool)
            said = out if tool in STDOUT_REFUSERS else err      # exit_tick and exit_facts print their refusal lines on stdout (their reports all go there)
            self.assertEqual([l for l in said.getvalue().splitlines() if l.startswith("REFUSED: --db is retired")], [mod.DB_RETIRED], tool)
            if tool not in STDOUT_REFUSERS:
                self.assertEqual(out.getvalue(), "", tool)

    def test_every_tool_keeps_its_kv_flag(self):      # AP3 pin (passes before and after): the KV flag is still there
        for tool in KV_TOOLS:
            with open(os.path.join(ROOT, "tools", tool + ".py"), encoding="utf-8") as f:
                self.assertIn('"--kv"', f.read(), tool)

    def test_every_removed_test_is_listed_in_the_pr_body(self):      # AP4: each removed test file is gone and has a reason (the PR body carries this same list)
        for rel, why in REMOVED_TESTS.items():
            self.assertFalse(os.path.exists(os.path.join(ROOT, rel)), rel)
            self.assertGreater(len(why), 20, rel)

    def test_recompute_daily_kv_is_unchanged_and_db_is_refused(self):      # AP5: --kv prints the one NOT CHECKED line, exit 2, 0 ok lines; --db is refused (above); --kv with --db keeps the shared refusal
        class Fake:
            def rows(self):
                return {"1": {"stage": 2, "stage_numbering": 2}}

            def failed_lines(self):
                return []

            def close(self):
                pass
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch.object(kv_ledger, "cli_open", lambda by: Fake()):
            rc = rd.main(["--kv", "--day", "2026-11-28"])
        lines = out.getvalue().splitlines()
        self.assertEqual(rc, 2)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("NOT CHECKED: the KV holds no event log to recompute from", lines[0])
        self.assertFalse(any(l.endswith(" ok") for l in lines))
        err2 = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err2):
            self.assertEqual(rd.main(["--kv", "--db", "x"]), 2)
        self.assertIn("--db", err2.getvalue())


if __name__ == "__main__":
    unittest.main()
