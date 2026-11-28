"""W10-3: the Stop hook blocks a stop while pre-CI fails and names what failed (functional); it allows the 9th stop and anything not checked (regression)."""
import io
import json
import os
import sys
import tempfile
import subprocess
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import stop_hook_install as inst  # noqa: E402
import stop_hook_pre_ci as h  # noqa: E402

FX = Path(__file__).resolve().parent / "fixtures" / "pre_ci"
TOOLS = Path(__file__).resolve().parents[2] / "tools"


class StopHook(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.state = os.path.join(d.name, "state")
        os.mkdir(self.state)

    def fake(self, code, out="", sleep=0):
        self.n = getattr(self, "n", 0) + 1
        p = os.path.join(self.dir, f"fake{self.n}.py")
        Path(p).write_text(f"import sys, time\ntime.sleep({sleep})\nprint({out!r})\nsys.exit({code})\n")
        return f"{sys.executable} {p}"

    def run_hook(self, cmd, sid="s1", timeout=30, active=True):
        out, err = io.StringIO(), io.StringIO()
        hook = {"session_id": sid, "hook_event_name": "Stop", "stop_hook_active": active}
        code = h.main(["--cmd", cmd, "--state", self.state, "--timeout", str(timeout)], stdin=io.StringIO(json.dumps(hook)), stdout=out, stderr=err)
        return code, out.getvalue(), err.getvalue()

    def test_a_failing_step_blocks_the_stop_and_the_reason_names_it(self):
        code, out, err = self.run_hook(self.fake(1, "FAIL named_tests: tests/test_x.py::test_a"))
        self.assertEqual(code, 0)
        got = json.loads(out)
        self.assertEqual(got["decision"], "block")
        self.assertIn("FAIL named_tests: tests/test_x.py::test_a", got["reason"])
        self.assertIn("block 1 of 8", got["reason"])

    def test_a_crash_with_a_traceback_is_not_checked_and_every_fail_line_is_named(self):
        code, out, err = self.run_hook(self.fake(1, "Traceback (most recent call last):\n  File x\nValueError: boom"))
        self.assertEqual((code, out, "no FAIL line" in err), (0, "", True))
        many = "\n".join(f"FAIL step{i}" for i in range(40)) + "\nsummary line"
        reason = json.loads(self.run_hook(self.fake(1, many))[1])["reason"]
        self.assertTrue(all(f"FAIL step{i}" in reason for i in range(40)))

    def test_a_green_run_allows_and_resets_the_count(self):
        self.run_hook(self.fake(1, "FAIL x"))
        self.run_hook(self.fake(1, "FAIL x"))
        self.assertEqual(self.run_hook(self.fake(0, "ok"))[1], "")
        self.assertIn("block 1 of 8", json.loads(self.run_hook(self.fake(1, "FAIL x"))[1])["reason"])

    def test_the_ninth_stop_is_allowed_with_a_note_and_the_count_is_per_session(self):
        cmd = self.fake(1, "FAIL x")
        for i in range(8):
            self.assertEqual(json.loads(self.run_hook(cmd)[1])["decision"], "block", i)
        code, out, err = self.run_hook(cmd)
        self.assertEqual((out, "stop allowed after 8 blocks" in err), ("", True))
        self.assertIn("block 1 of 8", json.loads(self.run_hook(cmd, sid="s2")[1])["reason"])

    def test_a_stop_that_is_not_a_continuation_starts_a_new_count(self):
        cmd = self.fake(1, "FAIL x")
        for _ in range(3):
            self.run_hook(cmd)
        self.assertIn("block 1 of 8", json.loads(self.run_hook(cmd, active=False)[1])["reason"])
        self.assertIn("block 2 of 8", json.loads(self.run_hook(cmd)[1])["reason"])

    def test_exit_2_a_timeout_a_missing_command_and_bad_input_are_not_checked_and_never_block(self):
        for cmd, kw in ((self.fake(2, "boom"), {}), (self.fake(0, "", sleep=3), {"timeout": 1}), ("/nonexistent/pre_ci", {}), ("", {})):
            code, out, err = self.run_hook(cmd, **kw)
            self.assertEqual((code, out, "not checked" in err), (0, "", True), cmd)
        for bad in ("not json", json.dumps({"session_id": "../x"}), json.dumps({})):
            err = io.StringIO()
            out = io.StringIO()
            h.main(["--cmd", self.fake(1, "FAIL"), "--state", self.state], stdin=io.StringIO(bad), stdout=out, stderr=err)
            self.assertEqual((out.getvalue(), "not checked" in err.getvalue()), ("", True), bad)


class EndToEnd(unittest.TestCase):
    """The script as the hook runs it: a process, the hook JSON on stdin, a pre_ci.py fixture as the command."""

    def hook(self, fixture, state, active=True):
        cmd = f"{sys.executable} {FX / fixture}"
        return subprocess.run([sys.executable, str(TOOLS / "stop_hook_pre_ci.py"), "--cmd", cmd, "--state", state], input=json.dumps({"session_id": "e2e", "hook_event_name": "Stop", "stop_hook_active": active}),
                              capture_output=True, text=True, timeout=60)

    def test_a_failing_fixture_blocks_naming_its_steps_and_a_green_one_passes(self):
        with tempfile.TemporaryDirectory() as state:
            bad = self.hook("failing_pre_ci.py", state)
            self.assertEqual(bad.returncode, 0)
            got = json.loads(bad.stdout)
            self.assertEqual(got["decision"], "block")
            self.assertIn("FAIL named_tests tests/test_x.py::test_a", got["reason"])
            self.assertIn("FAIL compile_py39", got["reason"])
            ok = self.hook("green_pre_ci.py", state)
            self.assertEqual((ok.returncode, ok.stdout), (0, ""))


class FactsFromGit(unittest.TestCase):
    def _repo(self, d):
        for a in (["init", "-q", "-b", "main"], ["-c", "user.name=t", "-c", "user.email=t@users.noreply.github.com", "commit", "-q", "--allow-empty", "-m", "x"]):
            subprocess.run(["git", "-C", d] + a, check=True)
        subprocess.run(["git", "-C", d, "update-ref", "refs/remotes/origin/main", "HEAD"], check=True)
        return subprocess.run(["git", "-C", d, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()

    def test_the_hook_writes_head_and_base_from_git_and_runs_the_command_in_the_repo(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as st:
            sha = self._repo(d)
            script = Path(d, "show.py")
            script.write_text("import json, os, sys\nf = json.load(open(sys.argv[1]))\nprint(f['head'] == f['base_sha'], os.path.realpath(sys.argv[2]) == os.path.realpath(os.getcwd()), len(f['head']))\nprint('FAIL ' + json.dumps(f))\nsys.exit(1)\n")
            reason, note = h.decide({"session_id": "f1", "cwd": d}, f"{sys.executable} show.py {{facts}} {{repo}}", st)
            self.assertEqual(json.loads(reason.split("FAIL ", 1)[1]), {"head": sha, "base_sha": sha})

    def test_a_field_git_cannot_give_is_not_checked_and_the_stop_is_allowed(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as st:
            self.assertEqual(h.decide({"session_id": "f2", "cwd": d}, f"{sys.executable} -c 'import sys; sys.exit(1)' {{facts}}", st)[0], None)
            _, note = h.decide({"session_id": "f2", "cwd": d}, "false {facts}", st)
            self.assertIn("not checked", note)

    def test_no_facts_file_stays_behind_on_any_exit(self):
        old = tempfile.tempdir
        try:
            for code, lines in ((0, ""), (1, "FAIL x"), (2, ""), (1, "")):
                with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as st, tempfile.TemporaryDirectory() as scratch:
                    self._repo(d)
                    Path(d, "p.py").write_text(f"import sys\nprint({lines!r})\nsys.exit({code})\n")
                    tempfile.tempdir = scratch
                    h.decide({"session_id": "c1", "cwd": d}, f"{sys.executable} p.py {{facts}}", st)
                    tempfile.tempdir = old
                    self.assertEqual(os.listdir(scratch), [], f"exit {code}")
                    self.assertEqual([n for n in os.listdir(st) if "facts" in n], [])
        finally:
            tempfile.tempdir = old

    def test_a_hostile_repo_path_reaches_the_command_whole(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as st:
            d = os.path.join(root, "a b;c'd\"e\nf $(x)")
            os.mkdir(d)
            self._repo(d)
            Path(d, "show.py").write_text("import os, sys\nsys.stderr.write('A' if sys.argv[2] == os.getcwd() else 'B')\nprint('FAIL ' + ('same' if sys.argv[2] == os.getcwd() else 'differs'))\nsys.exit(1)\n")
            reason, note = h.decide({"session_id": "c2", "cwd": d}, f"{sys.executable} show.py {{facts}} {{repo}}", st)
            self.assertIn("FAIL same", reason)

    def test_named_tests_are_every_test_function_in_the_test_files_changed_on_the_branch(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as st:
            self._repo(d)
            Path(d, "engine", "tests").mkdir(parents=True)
            Path(d, "engine", "tests", "test_zz.py").write_text("import unittest\n\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n\n    def helper(self):\n        pass\n\n\ndef test_b():\n    pass\n")
            Path(d, "engine", "notes.py").write_text("def test_not_in_a_tests_folder():\n    pass\n")
            subprocess.run(["git", "-C", d, "add", "-A"], check=True)
            subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@users.noreply.github.com", "commit", "-q", "-m", "y"], check=True)
            path, why = h._facts(d, st)
            self.assertIsNone(why)
            self.assertEqual(json.loads(Path(path).read_text())["named_tests"], ["tests/test_zz.py::test_a", "tests/test_zz.py::test_b"])

    def test_an_untouched_test_in_a_changed_file_is_not_named_and_the_list_equals_the_pre_cis_own(self):
        sys.path.insert(0, str(ROOT / "engine"))
        from bifrost import exit_check
        with tempfile.TemporaryDirectory() as d:
            self._repo(d)
            Path(d, "engine", "tests").mkdir(parents=True)
            f = Path(d, "engine", "tests", "test_zz.py")
            f.write_text("def test_old():\n    pass\n\n\ndef test_edit():\n    pass\n")
            subprocess.run(["git", "-C", d, "add", "-A"], check=True)
            subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@users.noreply.github.com", "commit", "-q", "-m", "a"], check=True)
            subprocess.run(["git", "-C", d, "update-ref", "refs/remotes/origin/main", "HEAD"], check=True)
            f.write_text("def test_old():\n    pass\n\n\ndef test_edit():\n    assert True\n\n\ndef test_new():\n    pass\n")
            subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@users.noreply.github.com", "commit", "-q", "-am", "b"], check=True)
            base = subprocess.run(["git", "-C", d, "rev-parse", "origin/main"], capture_output=True, text=True).stdout.strip()
            head = subprocess.run(["git", "-C", d, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
            mine = h._changed_tests(d, base, head)
            self.assertEqual(mine, ["tests/test_zz.py::test_edit", "tests/test_zz.py::test_new"])
            self.assertEqual(mine, exit_check.tests_changed(d, base, head))

    def test_no_changed_test_file_leaves_named_tests_out(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as st:
            self._repo(d)
            path, why = h._facts(d, st)
            self.assertNotIn("named_tests", json.loads(Path(path).read_text()))


ROOT = Path(__file__).resolve().parents[2]


def _clone_with_one_test(tmp, body):
    """A fresh git repo holding this repo's tracked files as origin/main, plus ONE commit that adds engine/tests/test_zz_real.py with BODY -> its path. Needs engine/xstate/node_modules in this repo (npm ci): it is linked in, never copied."""
    import shutil
    names = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True, check=True).stdout.splitlines()
    for n in names:
        if os.path.exists(ROOT / n):
            os.makedirs(os.path.dirname(os.path.join(tmp, n)) or tmp, exist_ok=True)
            shutil.copy2(ROOT / n, os.path.join(tmp, n))
    git = ["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@users.noreply.github.com"]
    subprocess.run(git + ["init", "-q", "-b", "main"], check=True)
    subprocess.run(git + ["add", "-A"], check=True)
    subprocess.run(git + ["commit", "-q", "-m", "base"], check=True)
    subprocess.run(git + ["update-ref", "refs/remotes/origin/main", "HEAD"], check=True)
    nm = ROOT / "engine" / "xstate" / "node_modules"
    assert nm.is_dir(), "engine/xstate/node_modules is missing: run npm ci in engine/xstate"
    os.symlink(nm, os.path.join(tmp, "engine", "xstate", "node_modules"))
    Path(tmp, "engine", "tests", "test_zz_real.py").write_text(body)
    subprocess.run(git + ["add", "engine/tests/test_zz_real.py"], check=True)       # node_modules stays untracked (.gitignore)
    subprocess.run(git + ["commit", "-q", "-m", "one test"], check=True)
    return tmp


REAL_CMD = f"{sys.executable} tools/pre_ci.py {{facts}} --repo {{repo}} --no-gate"


class RealPreCi(unittest.TestCase):
    """The hook with the REAL tools/pre_ci.py (not a stand-in) on a branch that adds one test: GREEN means the tests changed on this branch pass, not the ticket's named tests."""

    def test_a_branch_whose_changed_test_passes_is_allowed_with_nothing_said(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as st:
            _clone_with_one_test(tmp, "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.assertEqual(1, 1)\n")
            self.assertEqual(h.decide({"session_id": "real1", "cwd": tmp}, REAL_CMD, st, 600), (None, None))

    def test_a_branch_whose_changed_test_fails_is_blocked_naming_the_named_step(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as st:
            _clone_with_one_test(tmp, "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_bad(self):\n        self.assertEqual(1, 2)\n")
            reason, note = h.decide({"session_id": "real2", "cwd": tmp}, REAL_CMD, st, 600)
            self.assertIsNone(note)
            self.assertIn("FAIL named", reason)


class Install(unittest.TestCase):
    def test_the_hook_is_added_once_and_other_settings_are_kept(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "settings.json")
            Path(f).write_text(json.dumps({"permissions": {"allow": ["Bash(ls)"]}, "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "other"}]}]}}))
            for _ in range(2):
                out = io.StringIO()
                self.assertEqual(inst.main(["--settings", f, "--pre-ci", "python3 pre_ci.py", "--apply"], stdout=out), 0)
            cfg = json.loads(Path(f).read_text())
            self.assertEqual(cfg["permissions"], {"allow": ["Bash(ls)"]})
            cmds = [h["command"] for g in cfg["hooks"]["Stop"] for h in g["hooks"]]
            self.assertEqual((len(cmds), cmds[0], "stop_hook_pre_ci.py" in cmds[1]), (2, "other", True))
            self.assertEqual(cfg["hooks"]["Stop"][1]["hooks"][0]["type"], "command")

    def test_a_dry_run_writes_nothing_and_a_bad_settings_file_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "settings.json")
            out = io.StringIO()
            self.assertEqual(inst.main(["--settings", f, "--pre-ci", "x", "--create"], stdout=out), 0)
            self.assertEqual((os.path.exists(f), "Stop" in out.getvalue()), (False, True))
            Path(f).write_text("[1]")
            err = io.StringIO()
            self.assertEqual(inst.main(["--settings", f, "--pre-ci", "x", "--apply"], stderr=err), 2)
            self.assertEqual(Path(f).read_text(), "[1]")

    def test_gap1_a_missing_file_is_refused_unless_create(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "settings.json")
            for extra in ([], ["--apply"]):
                err = io.StringIO()
                self.assertEqual(inst.main(["--settings", f, "--pre-ci", "x"] + extra, stderr=err), 2)
                self.assertFalse(os.path.exists(f))
            self.assertEqual(inst.main(["--settings", f, "--pre-ci", "x", "--create", "--apply"], stdout=io.StringIO()), 0)
            self.assertEqual(oct(os.stat(f).st_mode & 0o777), "0o600")
            self.assertIn("Stop", json.loads(Path(f).read_text())["hooks"])

    def test_create_makes_the_missing_parent_folder_and_a_dry_run_makes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, ".claude", "settings.json")
            self.assertEqual(inst.main(["--settings", f, "--pre-ci", "x", "--create"], stdout=io.StringIO()), 0)
            self.assertFalse(os.path.exists(os.path.dirname(f)))
            self.assertEqual(inst.main(["--settings", f, "--pre-ci", "x", "--create", "--apply"], stdout=io.StringIO()), 0)
            self.assertIn("Stop", json.loads(Path(f).read_text())["hooks"])
            self.assertEqual(os.listdir(os.path.dirname(f)), ["settings.json"])

    def test_gap2_wrong_types_are_a_clean_refusal(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "settings.json")
            for bad in ({"hooks": "x"}, {"hooks": []}, {"hooks": {"Stop": "x"}}, {"hooks": {"Stop": {}}}):
                Path(f).write_text(json.dumps(bad))
                err = io.StringIO()
                self.assertEqual(inst.main(["--settings", f, "--pre-ci", "x", "--apply"], stderr=err), 2)
                self.assertIn("not changed", err.getvalue())
                self.assertEqual(json.loads(Path(f).read_text()), bad)
            self.assertEqual(sorted(os.listdir(d)), ["settings.json"])

    def test_gap3_a_backup_is_made_before_the_write_and_reported(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "settings.json")
            Path(f).write_text('{"a": 1}')
            out = io.StringIO()
            self.assertEqual(inst.main(["--settings", f, "--pre-ci", "x", "--apply"], stdout=out), 0)
            baks = [n for n in os.listdir(d) if n.startswith("settings.json.bak-")]
            self.assertEqual(len(baks), 1)
            self.assertRegex(baks[0], r"^settings\.json\.bak-\d{8}-\d{4}")
            self.assertEqual(Path(d, baks[0]).read_text(), '{"a": 1}')
            self.assertIn(os.path.join(d, baks[0]), out.getvalue())

    def test_gap4_mode_is_kept_and_a_symlink_is_followed(self):
        with tempfile.TemporaryDirectory() as d:
            real = os.path.join(d, "real.json")
            link = os.path.join(d, "settings.json")
            Path(real).write_text("{}")
            os.chmod(real, 0o640)
            os.symlink(real, link)
            self.assertEqual(inst.main(["--settings", link, "--pre-ci", "x", "--apply"], stdout=io.StringIO()), 0)
            self.assertTrue(os.path.islink(link))
            self.assertEqual(oct(os.stat(real).st_mode & 0o777), "0o640")
            self.assertIn("Stop", json.loads(Path(real).read_text())["hooks"])

    def test_gap5_our_entry_is_found_by_script_name_and_updated_not_doubled(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "settings.json")
            old = "/old/place/python  /old/place/tools/stop_hook_pre_ci.py --cmd 'old cmd'"
            Path(f).write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": old, "timeout": 5}]}]}}))
            self.assertEqual(inst.main(["--settings", f, "--pre-ci", "new cmd", "--timeout", "99", "--apply"], stdout=io.StringIO()), 0)
            hooks = [h for g in json.loads(Path(f).read_text())["hooks"]["Stop"] for h in g["hooks"]]
            self.assertEqual(len(hooks), 1)
            self.assertIn("new cmd", hooks[0]["command"])
            self.assertEqual((hooks[0]["timeout"], "/old/place" in hooks[0]["command"]), (99, False))

    def test_gap6_the_temp_file_is_removed_when_the_write_fails(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "settings.json")
            Path(f).write_text("{}")
            real_replace = os.replace
            def boom(*a, **k):
                raise OSError("disk full")
            os.replace = boom
            try:
                err = io.StringIO()
                self.assertEqual(inst.main(["--settings", f, "--pre-ci", "x", "--apply"], stderr=err), 2)
            finally:
                os.replace = real_replace
            self.assertEqual(Path(f).read_text(), "{}")
            self.assertEqual([n for n in os.listdir(d) if not n.startswith("settings.json")], [])

    def test_gap4_a_stop_entry_that_is_not_an_object_with_a_hooks_list_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "settings.json")
            for bad in ({"hooks": {"Stop": ["x"]}}, {"hooks": {"Stop": [{"hooks": "x"}]}}, {"hooks": {"Stop": [{"hooks": {}}]}}, {"hooks": {"Stop": [{}]}}, {"hooks": {"Stop": [{"hooks": ["x"]}]}}):
                Path(f).write_text(json.dumps(bad))
                err = io.StringIO()
                self.assertEqual(inst.main(["--settings", f, "--pre-ci", "x", "--apply"], stderr=err), 2)
                self.assertEqual(json.loads(Path(f).read_text()), bad)
            self.assertEqual(sorted(os.listdir(d)), ["settings.json"])

    def test_gap5_a_command_that_only_mentions_the_script_name_is_not_ours(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "settings.json")
            mine = "echo stop_hook_pre_ci.py"
            Path(f).write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": mine}]}]}}))
            self.assertEqual(inst.main(["--settings", f, "--pre-ci", "x", "--apply"], stdout=io.StringIO()), 0)
            cmds = [h["command"] for g in json.loads(Path(f).read_text())["hooks"]["Stop"] for h in g["hooks"]]
            self.assertEqual(len(cmds), 2)
            self.assertEqual(cmds[0], mine)
            self.assertTrue(inst._is_ours(cmds[1]))
            self.assertTrue(inst._is_ours("/x/y/stop_hook_pre_ci.py --cmd z"))
            self.assertFalse(inst._is_ours("cat /x/stop_hook_pre_ci.py"))
            self.assertFalse(inst._is_ours(None))

    def test_gap6_a_second_apply_that_changes_nothing_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "settings.json")
            Path(f).write_text("{}")
            self.assertEqual(inst.main(["--settings", f, "--pre-ci", "x", "--apply"], stdout=io.StringIO()), 0)
            before = (Path(f).read_text(), os.stat(f).st_mtime_ns, sorted(os.listdir(d)))
            out = io.StringIO()
            self.assertEqual(inst.main(["--settings", f, "--pre-ci", "x", "--apply"], stdout=out), 0)
            self.assertEqual((Path(f).read_text(), os.stat(f).st_mtime_ns, sorted(os.listdir(d))), before)
            self.assertIn("nothing written", out.getvalue())


if __name__ == "__main__":
    unittest.main()
