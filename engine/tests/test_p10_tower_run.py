"""P10 D5 and D8: tower/p10_tower_run.py runs the two real commands of docs/p10-views/done.json and says PASS, FAIL or NOT CHECKED per item.
Every test here uses a FAKE runner (no ledger, no process): what the real commands print is the job of the tower run. LIMIT: this shows the judging, not the views."""
import ast
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "tower"))
import p10_tower_run as P  # noqa: E402

DONE = ENGINE.parent / "docs" / "p10-views" / "done.json"
GOOD = {"views_build.py": (0, "views_build: 22 rows written to {V}\n"), "views_check.py": (0, "release                  OK          age 1 \npanel                    OK          age 1 \n"),
        "views_sidebyside.py": (0, "3000     same \n20 rows compared, 3 with a difference\n")}


class Fake:
    def __init__(self, **over):
        self.table, self.calls, self.vdir = dict(GOOD, **over), [], ""

    def __call__(self, cmd, cwd):
        self.calls.append((list(cmd), cwd))
        name = os.path.basename(cmd[1])
        if name == "views_build.py":
            Path(cmd[cmd.index("--out") + 1], "release.json").write_text("{}")
        rc, text = self.table[name]
        return rc, text.replace("{V}", self.vdir)


class Case(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(prefix="p10tr-")
        self.addCleanup(self.t.cleanup)
        self.db, self.old, self.v = (os.path.join(self.t.name, n) for n in ("l.db", "old.json", "views"))
        Path(self.db).write_text("x")
        Path(self.old).write_text("{}")

    def go(self, fake=None, extra=(), db=None, old=None, rows="20"):
        fake = fake or Fake()
        fake.vdir = self.v
        lines = []
        rc = P.run(["--db", db or self.db, "--old-release", old or self.old, "--views-dir", self.v, "--rows", rows, "--python", "PY", *extra], runner=fake, out=lines.append)
        return rc, lines, fake

    def item(self, lines, k):
        return [x for x in lines if x.startswith(k + " ")][0]


class A_Judging(Case):
    def test_both_pass_exit_0_one_line_per_item(self):
        rc, lines, f = self.go()
        self.assertEqual(rc, 0)
        self.assertEqual([x.split(" ")[:2] for x in lines if x[:2] in ("D5", "D8")], [["D5", "PASS"], ["D8", "PASS"]])
        self.assertEqual(len([x for x in lines if x[:2] in ("D5", "D8")]), 2)

    def test_d5_exit_1_with_a_difference_still_passes_as_done_json_says_exit_0_or_1(self):
        rc, lines, _ = self.go(Fake(**{"views_sidebyside.py": (1, "20 rows compared, 20 with a difference\n")}))
        self.assertEqual((rc, self.item(lines, "D5")[:7]), (0, "D5 PASS"))

    def test_d8_exit_1_is_a_fail_exit_1(self):
        rc, lines, f = self.go(Fake(**{"views_build.py": (1, "views_build: 22 rows written to {V}\n")}))
        self.assertEqual((rc, self.item(lines, "D8")[:7]), (1, "D8 FAIL"))

    def test_d8_check_exit_1_is_a_fail(self):
        rc, lines, _ = self.go(Fake(**{"views_check.py": (1, "release OK\n")}))
        self.assertEqual((rc, self.item(lines, "D8")[:7]), (1, "D8 FAIL"))

    def test_d5_exit_3_is_a_fail(self):
        rc, lines, _ = self.go(Fake(**{"views_sidebyside.py": (3, "20 rows compared, 1 with a difference\n")}))
        self.assertEqual((rc, self.item(lines, "D5")[:7]), (1, "D5 FAIL"))

    def test_exit_2_of_a_command_is_not_checked_exit_2(self):
        rc, lines, _ = self.go(Fake(**{"views_sidebyside.py": (2, "not checked: x\n")}))
        self.assertEqual((rc, self.item(lines, "D5")[:14]), (2, "D5 NOT CHECKED"))

    def test_d5_missing_expected_last_line_is_a_fail(self):
        rc, lines, _ = self.go(Fake(**{"views_sidebyside.py": (0, "20 rows compared, 3 with a difference\nextra line\n")}))
        self.assertEqual((rc, self.item(lines, "D5")[:7]), (1, "D5 FAIL"))

    def test_d5_row_count_other_than_20_is_a_fail(self):
        rc, lines, _ = self.go(Fake(**{"views_sidebyside.py": (0, "7 rows compared, 3 with a difference\n")}))
        self.assertEqual((rc, self.item(lines, "D5")[:7]), (1, "D5 FAIL"))

    def test_d8_missing_rows_written_text_is_a_fail(self):
        rc, lines, f = self.go(Fake(**{"views_build.py": (0, "done\n")}))
        self.assertEqual((rc, self.item(lines, "D8")[:7]), (1, "D8 FAIL"))
        self.assertEqual(len([c for c in f.calls if "views_check.py" in c[0][1]]), 0)

    def test_d8_a_FAIL_line_in_the_check_output_is_a_fail_though_exit_0(self):
        rc, lines, _ = self.go(Fake(**{"views_check.py": (0, "panel FAIL missing\n")}))
        self.assertEqual((rc, self.item(lines, "D8")[:7]), (1, "D8 FAIL"))

    def test_d8_second_command_runs_only_after_the_first_exited_0(self):
        _, _, f = self.go(Fake(**{"views_build.py": (1, "views_build: 22 rows written to {V}\n")}))
        self.assertEqual([os.path.basename(c[0][1]) for c in f.calls if "views_sidebyside" not in c[0][1]], ["views_build.py"])
        _, _, f = self.go(Fake(), extra=["--reuse"])
        self.assertEqual([os.path.basename(c[0][1]) for c in f.calls], ["views_build.py", "views_check.py", "views_sidebyside.py"])

    def test_the_runner_raising_is_not_checked(self):
        def boom(cmd, cwd):
            raise OSError("no")
        lines = []
        rc = P.run(["--db", self.db, "--old-release", self.old, "--views-dir", self.v], runner=boom, out=lines.append)
        self.assertEqual((rc, self.item(lines, "D8")[:14]), (2, "D8 NOT CHECKED"))


class B_NotChecked(Case):
    def test_missing_db_is_not_checked_naming_it_and_runs_no_command(self):
        miss = os.path.join(self.t.name, "nope.db")
        rc, lines, f = self.go(db=miss)
        self.assertEqual(rc, 2)
        self.assertTrue(self.item(lines, "D8").startswith("D8 NOT CHECKED") and miss in self.item(lines, "D8"))
        self.assertEqual(f.calls, [])

    def test_missing_old_release_is_d5_not_checked_naming_it_and_d8_still_runs(self):
        miss = os.path.join(self.t.name, "gone.json")
        rc, lines, f = self.go(old=miss)
        self.assertEqual(rc, 2)
        self.assertTrue(self.item(lines, "D5").startswith("D5 NOT CHECKED") and miss in self.item(lines, "D5"))
        self.assertEqual(self.item(lines, "D8")[:7], "D8 PASS")

    def test_non_empty_views_dir_is_refused_and_untouched_unless_reuse(self):
        os.mkdir(self.v)
        Path(self.v, "keep.txt").write_text("k")
        rc, lines, f = self.go()
        self.assertEqual((rc, f.calls, os.listdir(self.v)), (2, [], ["keep.txt"]))
        self.assertTrue("not empty" in self.item(lines, "D5") and "not empty" in self.item(lines, "D8"))
        rc, _, f = self.go(extra=["--reuse"])
        self.assertEqual(rc, 0)

    def test_absent_views_dir_is_created_and_an_empty_one_is_accepted(self):
        self.assertEqual(self.go()[0], 0)
        self.assertTrue(os.path.isdir(self.v))

    def test_no_arguments_is_exit_2_with_both_lines(self):
        lines = []
        self.assertEqual(P.run([], runner=Fake(), out=lines.append), 2)
        self.assertEqual([x[:14] for x in lines if x[:1] == "D"], ["D5 NOT CHECKED", "D8 NOT CHECKED"])


class C_Output(Case):
    def test_commands_printed_exactly(self):
        _, lines, f = self.go()
        eng = P.shlex.quote(str(ENGINE))
        self.assertEqual([x for x in lines if x.startswith("RUN")], [
            "RUN (cd %s && PY tower/views_build.py --db %s --out %s)" % (eng, self.db, self.v),
            "RUN (cd %s && PY tower/views_check.py --db %s --views %s)" % (eng, self.db, self.v),
            "RUN (cd %s && PY tower/views_sidebyside.py --old %s --new %s/release.json --rows 20)" % (eng, self.old, self.v)])
        self.assertTrue(all(c[1] == str(ENGINE) for c in f.calls))

    def test_done_json_is_never_written_and_nothing_is_ticked(self):
        before = DONE.read_bytes()
        self.go()
        self.go(Fake(**{"views_build.py": (1, "x")}), extra=["--reuse"])
        self.assertEqual(DONE.read_bytes(), before)
        self.assertEqual([i["passes"] for i in json.loads(before)["items"] if i["id"] in ("D5", "D8")], [False, False])

    def test_the_expected_text_is_read_from_done_json_not_hardcoded(self):
        d = json.loads(DONE.read_text())
        for i in d["items"]:
            if i["id"] == "D5":
                i["expected"] = "exit 0 and a last line 'N rows compared, M with a difference' with N = 20"
            if i["id"] == "D8":
                i["expected"] = "prints 'built N files into <VIEWS_DIR>' and exits 0"
        alt = os.path.join(self.t.name, "done.json")
        Path(alt).write_text(json.dumps(d))
        fake = Fake(**{"views_build.py": (0, "built 2 files into {V}\n"), "views_sidebyside.py": (1, "20 rows compared, 3 with a difference\n")})
        fake.vdir = self.v
        lines = []
        rc = P.run(["--db", self.db, "--old-release", self.old, "--views-dir", self.v, "--python", "PY"], runner=fake, out=lines.append, done_json=alt)
        self.assertEqual((rc, self.item(lines, "D8")[:7], self.item(lines, "D5")[:7]), (1, "D8 PASS", "D5 FAIL"))      # exit 1 is a fail once the text says only exit 0

    def test_the_one_process_start_is_pinned(self):
        calls = [(n.lineno, ast.unparse(n.func)) for n in ast.walk(ast.parse((ENGINE / "tower" / "p10_tower_run.py").read_text())) if isinstance(n, ast.Call)
                 and ast.unparse(n.func) in ("subprocess.run", "subprocess.Popen", "os.system", "os.popen", "subprocess.call", "subprocess.check_output")]
        self.assertEqual([c[1] for c in calls], ["subprocess.run"])

    def test_stdlib_only(self):
        mods = {a.name.split(".")[0] for n in ast.walk(ast.parse((ENGINE / "tower" / "p10_tower_run.py").read_text())) if isinstance(n, ast.Import) for a in n.names}
        self.assertEqual(mods, {"json", "os", "re", "shlex", "subprocess", "sys"})


if __name__ == "__main__":
    unittest.main()
