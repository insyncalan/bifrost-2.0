"""Row 2151: tools/entered_backfill.py plan() plans only the stage 0 rows the sweep reads (sweep_tick.tickets_from_rows is the one rule, reused), lists every refused stage 0 row NOT CHECKED with its reason, never raises on bad input, and the cron line of docs/sweep-tick-install.md equals the --print-cron output.
plan() is a pure function with no command line of its own, so "exit 2" has no home in it: a bad input is one NOT CHECKED line (open question in the PR body). Fakes only: nothing live."""
import ast
import copy
import importlib
import re
import shlex
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))
import sweep_tick  # noqa: E402

GOOD = {"stage": 0, "stage_numbering": 2, "ts": 5}


def plan(rows):
    return importlib.import_module("entered_backfill").plan(rows)


def run_one(row, key="1"):
    return plan({key: row})


class Plan(unittest.TestCase):
    def test_plan_plans_only_what_the_sweep_reads_at_stage_0(self):
        for stage in (0.0, -0.0):
            rows = {"1": dict(GOOD, stage=stage)}
            sweep_tk, sweep_notes = sweep_tick.tickets_from_rows(rows)
            self.assertEqual((sweep_tk, len(sweep_notes)), ({}, 1))
            planned, nc = plan(rows)
            self.assertEqual(planned, [], stage)
            self.assertEqual(nc, sweep_notes, stage)       # the sweep's own line, not a copy of its rule
            self.assertIn("is not in 0..6", nc[0])
        rows = {"1": dict(GOOD)}
        self.assertEqual(sorted(sweep_tick.tickets_from_rows(rows)[0]), ["1"])
        self.assertEqual(plan(rows), ([{"ticket": "1", "entered": 5}], []))

    def test_plan_refuses_old_numbering_and_rework_rows(self):
        shapes = {"no": {"stage": 0, "ts": 5}, "one": dict(GOOD, stage_numbering=1), "rework": dict(GOOD, sub_state="rework")}
        for name, r in shapes.items():
            rows = {"1": r}
            sweep_notes = sweep_tick.tickets_from_rows(rows)[1]
            self.assertEqual(len(sweep_notes), 1, name)
            planned, nc = plan(rows)
            self.assertEqual((planned, nc), ([], sweep_notes), name)
            self.assertTrue(nc[0].startswith("NOT CHECKED: ticket 1: "), name)
        planned, nc = plan({str(i): r for i, r in enumerate(shapes.values(), 1)})
        self.assertEqual((planned, len(nc)), ([], 3))

    def test_a_non_dict_rows_value_is_not_checked(self):
        for bad in ([], None, "x", 0):
            try:
                planned, nc = plan(bad)
            except Exception as e:      # noqa: BLE001
                self.fail("plan(%r) raised %s" % (bad, type(e).__name__))
            self.assertEqual(planned, [], bad)
            self.assertEqual(len(nc), 1, bad)
            self.assertTrue(nc[0].startswith("NOT CHECKED: "), bad)
            self.assertIn(type(bad).__name__, nc[0])

    def test_bad_keys_and_ts_are_not_checked(self):
        for key in ("12.5", "row-12", " 12"):
            planned, nc = run_one(dict(GOOD), key)
            self.assertEqual(planned, [], key)
            self.assertEqual(len(nc), 1, key)
            self.assertTrue(nc[0].startswith("NOT CHECKED: "), key)
        for ts in (0, -1):
            planned, nc = run_one(dict(GOOD, ts=ts))
            self.assertEqual((planned, len(nc)), ([], 1), ts)
            self.assertTrue(nc[0].startswith("NOT CHECKED: "), ts)
        self.assertEqual(run_one(dict(GOOD), "12"), ([{"ticket": "12", "entered": 5}], []))
        self.assertEqual(plan({"1": dict(GOOD, stage=3)}), ([], []))      # another stage stays ignored


class Doc(unittest.TestCase):
    def test_the_doc_cron_line_equals_print_cron(self):
        doc = (ROOT / "docs" / "sweep-tick-install.md").read_text().splitlines()
        lines = [ln.strip() for ln in doc if ln.startswith("    17 * * * * ")]
        self.assertEqual(len(lines), 2, lines)
        vals = {"STATE": "/s t", "CHECKOUT": "/c", "LOGS": "/s t/logs", "CUT.json": "/s t/cut.json", "REPO": "/r"}
        for ln, extra in ((lines[0], []), (lines[1], ["--cut", vals["CUT.json"], "--repo", vals["REPO"]])):
            words = []
            for w in ln.split(" "):
                sub = re.sub(r"CUT\.json|STATE|CHECKOUT|LOGS|REPO", lambda m: vals[m.group(0)], w)
                words.append(shlex.quote(sub) if sub != w else w)      # a word that held a placeholder is quoted as the tool quotes it
            want = " ".join(words)
            got = []
            rc = sweep_tick.main(["--print-cron", "--state-dir", vals["STATE"], "--checkout", vals["CHECKOUT"], "--logs-dir", vals["LOGS"]] + extra, out=got.append)
            self.assertEqual(rc, 0)
            self.assertEqual(want, got[1])


class NoWrite(unittest.TestCase):
    def test_the_fix_adds_no_write_path(self):
        src = (ROOT / "tools" / "entered_backfill.py").read_text()
        # row 2212: the file now also holds the command line (main, apply_rows); the no-write check is about the PURE planner, so it reads only plan() and its two helpers
        tree = ast.Module(body=[n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name in ("plan", "_int_s", "_digits")], type_ignores=[])
        mods = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                mods |= {a.name for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                mods.add(n.module)
        self.assertLessEqual(mods, {"sweep_tick"}, mods)
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        for bad in ("open", "write", "write_text", "write_bytes", "guard", "put", "apply", "system", "run", "Popen", "exec", "eval", "remove", "unlink"):
            self.assertNotIn(bad, names)
        rows = {"1": copy.deepcopy(GOOD), "2": {"stage": 0, "ts": 3}}
        before = copy.deepcopy(rows)
        plan(rows)
        self.assertEqual(rows, before)


if __name__ == "__main__":
    unittest.main()
