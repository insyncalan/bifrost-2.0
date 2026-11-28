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


class D_Review298(Case):
    def raiser(self, name, exc):
        base = Fake()

        def f(cmd, cwd):
            if os.path.basename(cmd[1]) == name:
                base.calls.append(cmd)
                raise exc
            return base(cmd, cwd)
        base.vdir = self.v
        return f

    def test_d5_runner_raising_is_not_checked_exit_2(self):
        lines = []
        rc = P.run(["--db", self.db, "--old-release", self.old, "--views-dir", self.v, "--python", "PY"], runner=self.raiser("views_sidebyside.py", OSError("no")), out=lines.append)
        self.assertEqual((rc, self.item(lines, "D5"), self.item(lines, "D8")[:7]), (2, "D5 NOT CHECKED cannot run: OSError", "D8 PASS"))

    def test_d8_check_runner_raising_is_not_checked_not_pass(self):
        lines = []
        rc = P.run(["--db", self.db, "--old-release", self.old, "--views-dir", self.v, "--python", "PY"], runner=self.raiser("views_check.py", OSError("no")), out=lines.append)
        self.assertEqual((rc, self.item(lines, "D8")), (2, "D8 NOT CHECKED cannot run: OSError"))

    def test_timeout_is_not_checked_not_a_traceback_in_d8_build_d8_check_and_d5(self):
        for name, key, other in (("views_build.py", "D8", "D5"), ("views_check.py", "D8", None), ("views_sidebyside.py", "D5", None)):
            with self.subTest(name):
                self.setUp()
                lines = []
                exc = P.subprocess.TimeoutExpired("PY", 1800)
                rc = P.run(["--db", self.db, "--old-release", self.old, "--views-dir", self.v, "--python", "PY"], runner=self.raiser(name, exc), out=lines.append)
                self.assertEqual((rc, self.item(lines, key)), (2, key + " NOT CHECKED cannot run: TimeoutExpired"))

    def test_d5_text_before_or_after_the_line_does_not_pass(self):
        for last in ("x 20 rows compared, 3 with a difference", "20 rows compared, 3 with a difference x", "20 rows compared, 3 with a difference."):
            with self.subTest(last):
                self.setUp()
                rc, lines, _ = self.go(Fake(**{"views_sidebyside.py": (0, last + "\n")}))
                self.assertEqual(rc, 1)
                self.assertTrue(self.item(lines, "D5").startswith("D5 FAIL exit 0 but the expected text /"), self.item(lines, "D5"))

    def test_rows_zero_and_non_digit_are_refused_exit_2_exact_lines(self):
        for bad in ("0", "abc", "-1", "2.5", "\u00b2", ""):
            with self.subTest(bad):
                self.setUp()
                rc, lines, f = self.go(rows=bad)
                self.assertEqual((rc, f.calls), (2, []))
                self.assertEqual(lines[1:], ["D5 NOT CHECKED no or bad arguments", "D8 NOT CHECKED no or bad arguments"])
                self.assertTrue(lines[0].startswith("usage: p10_tower_run.py"))

    def test_rows_other_than_20_is_a_d5_fail_naming_done_json_and_no_d5_command(self):
        rc, lines, f = self.go(Fake(**{"views_sidebyside.py": (0, "5 rows compared, 1 with a difference\n")}), rows="5")
        self.assertEqual((rc, self.item(lines, "D5"), self.item(lines, "D8")[:7]), (1, "D5 FAIL --rows 5 but done.json expects N = 20", "D8 PASS"))
        self.assertEqual([c for c in f.calls if "views_sidebyside.py" in c[0][1]], [])

    def test_rows_above_20_is_also_a_d5_fail(self):
        rc, lines, f = self.go(rows="25")
        self.assertEqual((rc, self.item(lines, "D5")), (1, "D5 FAIL --rows 25 but done.json expects N = 20"))

    def test_real_runner_sets_the_1800_second_timeout_and_returns_code_and_output(self):
        seen = {}

        def fake_run(cmd, **kw):
            seen.update(kw)
            return type("R", (), {"returncode": 3, "stdout": "o", "stderr": "e"})()
        old = P.subprocess.run
        P.subprocess.run = fake_run
        try:
            self.assertEqual(P.real_runner(["x"], "/c"), (3, "oe"))
        finally:
            P.subprocess.run = old
        self.assertEqual((seen["timeout"], seen["cwd"]), (1800, "/c"))

    def test_views_dir_inside_the_repo_is_refused_exit_2_and_nothing_made(self):
        repo = os.path.join(self.t.name, "repo")
        os.mkdir(repo)
        for vd in (os.path.join(repo, "views"), repo, os.path.join(repo, "a", "..", "views")):
            with self.subTest(vd):
                fake, lines = Fake(), []
                fake.vdir = vd
                rc = P.run(["--db", self.db, "--old-release", self.old, "--views-dir", vd, "--python", "PY"], runner=fake, out=lines.append, repo=repo)
                self.assertEqual((rc, fake.calls, os.listdir(repo)), (2, [], []))
                self.assertEqual(lines[1:], ["D5 NOT CHECKED views dir inside the repo", "D8 NOT CHECKED views dir inside the repo"])
        sib = os.path.join(self.t.name, "repo-views")
        fake, lines = Fake(), []
        fake.vdir = sib
        rc = P.run(["--db", self.db, "--old-release", self.old, "--views-dir", sib, "--python", "PY"], runner=fake, out=lines.append, repo=repo)
        self.assertEqual(rc, 0)          # a sibling whose name starts with the repo name is not inside it

    def test_the_real_repo_root_is_the_default_guard(self):
        self.assertEqual(P.REPO, str(ENGINE.parent))

    def test_reuse_with_a_stale_release_json_is_d5_not_checked_when_this_run_did_not_build(self):
        os.mkdir(self.v)
        Path(self.v, "release.json").write_text("{}")
        for over in ({"views_build.py": (1, "views_build: 22 rows written to {V}\n")}, {"views_build.py": (0, "done\n")}):
            with self.subTest(over):
                rc, lines, f = self.go(Fake(**over), extra=["--reuse"])
                self.assertEqual((rc, self.item(lines, "D5")[:14]), (2, "D5 NOT CHECKED"))
                self.assertIn("cannot show release.json belongs to this run", self.item(lines, "D5"))
                self.assertEqual([c for c in f.calls if "views_sidebyside.py" in c[0][1]], [])
        rc, lines, _ = self.go(extra=["--reuse"])
        self.assertEqual((rc, self.item(lines, "D5")[:7]), (0, "D5 PASS"))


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


class E_Harden(Case):
    """Added after a mutation sweep of p10_tower_run.py: each test pins a value that a mutant left unchanged."""

    def alt_done(self, d5=None, d8=None):
        d = json.loads(DONE.read_text())
        for i in d["items"]:
            if i["id"] == "D5" and d5 is not None:
                i["expected"] = d5
            if i["id"] == "D8" and d8 is not None:
                i["expected"] = d8
        alt = os.path.join(self.t.name, "alt-done.json")
        Path(alt).write_text(json.dumps(d))
        return alt

    def run_alt(self, alt, fake=None, rows="20"):
        fake = fake or Fake()
        fake.vdir = self.v
        lines = []
        rc = P.run(["--db", self.db, "--old-release", self.old, "--views-dir", self.v, "--rows", rows, "--python", "PY"], runner=fake, out=lines.append, done_json=alt)
        return rc, lines

    def test_the_phrase_looked_for_is_the_first_quoted_one_that_holds_the_marker_not_the_first_quoted_one(self):
        alt = self.alt_done("exit 0 or 1, not 'x' and a last line 'N rows compared, M with a difference' with N = 20", "after 'noise' it prints 'views_build: N rows written to <VIEWS_DIR>' and exits 0")
        rc, lines = self.run_alt(alt)
        self.assertEqual((rc, self.item(lines, "D5")[:7], self.item(lines, "D8")[:7]), (0, "D5 PASS", "D8 PASS"))

    def test_an_expected_text_without_a_quoted_phrase_is_not_checked_never_fail_and_never_pass(self):
        rc, lines = self.run_alt(self.alt_done("exit 0 or 1 with N = 20"))
        self.assertEqual((rc, self.item(lines, "D5")), (2, "D5 NOT CHECKED the expected text of done.json has no phrase this script can look for"))

    def test_d5_last_line_is_the_last_non_blank_line_and_surrounding_blanks_are_ignored(self):
        for out in ("20 rows compared, 3 with a difference  \n", "20 rows compared, 3 with a difference\n\n  \n\n", "  20 rows compared, 3 with a difference\n"):
            with self.subTest(out):
                self.setUp()
                rc, lines, _ = self.go(Fake(**{"views_sidebyside.py": (0, out)}))
                self.assertEqual((rc, self.item(lines, "D5")[:7]), (0, "D5 PASS"))

    def test_d8_a_word_that_only_contains_fail_is_not_a_fail_line(self):
        rc, lines, _ = self.go(Fake(**{"views_check.py": (0, "release OK age 1 FAILURES none, NOFAIL\n")}))
        self.assertEqual((rc, self.item(lines, "D8")[:7]), (0, "D8 PASS"))

    def test_rows_default_to_20_when_done_json_names_no_n_and_a_21_is_the_fail(self):
        alt = self.alt_done("exit 0 or 1 and a last line 'N rows compared, M with a difference'")
        rc, lines = self.run_alt(alt)
        self.assertEqual((rc, self.item(lines, "D5")[:7]), (0, "D5 PASS"))
        self.setUp()
        rc, lines = self.run_alt(alt, Fake(**{"views_sidebyside.py": (0, "21 rows compared, 3 with a difference\n")}), rows="21")
        self.assertEqual((rc, self.item(lines, "D5")), (1, "D5 FAIL --rows 21 but done.json expects N = 20"))

    def test_rows_with_a_leading_zero_are_run_and_printed_as_the_number(self):
        rc, lines, f = self.go(rows="020")
        self.assertEqual(rc, 0)
        self.assertTrue([x for x in lines if x.startswith("RUN") and x.endswith("--rows 20)")], lines)
        self.assertEqual(f.calls[-1][0][-2:], ["--rows", "20"])

    def test_a_flag_that_is_the_last_argument_has_no_value_and_takes_its_default(self):
        fake = Fake()
        fake.vdir = self.v
        lines = []
        rc = P.run(["--db", self.db, "--old-release", self.old, "--views-dir", self.v, "--rows"], runner=fake, out=lines.append)
        self.assertEqual(rc, 0)
        self.assertTrue(lines[0].startswith("RUN") and (" %s tower/views_build.py" % P.shlex.quote(P.sys.executable)) in lines[0], lines[0])
        self.assertEqual(fake.calls[-1][0][-2:], ["--rows", "20"])

    def test_the_usage_the_refusal_and_the_not_checked_lines_say_exactly_this(self):
        lines = []
        P.run([], runner=Fake(), out=lines.append)
        self.assertEqual(lines[0], "usage: p10_tower_run.py --db LEDGER.db --old-release PATH --views-dir DIR [--rows 20] [--python PATH] [--reuse]")
        repo = os.path.join(self.t.name, "repo")
        os.mkdir(repo)
        lines = []
        P.run(["--db", self.db, "--old-release", self.old, "--views-dir", os.path.join(repo, "v")], runner=Fake(), out=lines.append, repo=repo)
        self.assertEqual(lines[0], "refused: --views-dir %s is inside the repo %s (private release data must not land in it)" % (os.path.join(repo, "v"), repo))
        miss = os.path.join(self.t.name, "nope.db")
        _, lines, _ = self.go(db=miss)
        self.assertEqual(self.item(lines, "D8"), "D8 NOT CHECKED ledger db %s does not exist" % miss)
        Path(self.v).write_text("a file")
        _, lines, _ = self.go()
        self.assertEqual([self.item(lines, "D5"), self.item(lines, "D8")], ["D5 NOT CHECKED %s is not a directory" % self.v, "D8 NOT CHECKED %s is not a directory" % self.v])

    def test_exit_2_says_the_last_output_line_of_the_command(self):
        _, lines, _ = self.go(Fake(**{"views_sidebyside.py": (2, "first line\nnot checked: x\n\n")}))
        self.assertEqual(self.item(lines, "D5"), "D5 NOT CHECKED exit 2 (the command says not checked): not checked: x")

    def test_a_missing_text_says_where_it_looked_the_last_line_for_d5_and_the_whole_output_for_d8(self):
        _, lines, _ = self.go(Fake(**{"views_sidebyside.py": (0, "nothing\n"), "views_build.py": (0, "done\n")}))
        self.assertTrue(self.item(lines, "D5").startswith("D5 FAIL exit 0 but the expected text /") and self.item(lines, "D5").endswith("/ is not the last line"), self.item(lines, "D5"))
        self.assertTrue(self.item(lines, "D8").startswith("D8 FAIL exit 0 but the expected text /") and self.item(lines, "D8").endswith("/ is not in the output"), self.item(lines, "D8"))

    def test_a_refused_exit_names_the_accepted_exits(self):
        _, lines, _ = self.go(Fake(**{"views_sidebyside.py": (3, "x\n"), "views_build.py": (1, "x\n")}))
        self.assertEqual(self.item(lines, "D5"), "D5 FAIL exit 3, accepted [0, 1]")
        self.assertEqual(self.item(lines, "D8"), "D8 FAIL exit 1, accepted [0]")


if __name__ == "__main__":
    unittest.main()
