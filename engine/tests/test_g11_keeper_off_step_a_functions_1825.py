"""Row 1825: step A of tools/keeper_off.py also counts a blocker W9-4a, W9-4b, W9-4c or W9-4i as on origin/main when its function is defined there (git show origin/main:PATH), not only when a commit subject names the id.
Fixtures only: stub envs and a fake runner; nothing opens git, crontab, the tower or GitHub."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import keeper_off as k  # noqa: E402
import keeper_off_env as ke  # noqa: E402

ALL = ["W9-4a", "W9-4b", "W9-4c", "W9-4i"]
SUBJECTS_WITHOUT_IDS = "abc1 Row 1881: a facts collector\nabc2 Row 2083: redaction\nabc3 Row 1879: patch text"
SUBJECTS_WITH_IDS = "\n".join("abc%d Row %d: %s" % (i, i, t) for i, t in enumerate(["W9-4a daily_cut", "W9-4b poller", "W9-4c intake", "W9-4i board writer"]))


class StubEnv:
    """git_log() and, when given, blocker_functions(): any other attribute is a failure."""

    def __init__(self, log, functions=None):
        self._log = log
        if functions is not None:
            self.blocker_functions = lambda: dict(functions)

    def git_log(self):
        return self._log

    def __getattr__(self, name):
        if name == "blocker_functions":
            raise AttributeError(name)      # an env that has no function reader
        raise AssertionError("step A used " + name)


class Runner:
    def __init__(self, files=None, fail=()):
        self.calls, self.files, self.fail = [], files or {}, set(fail)

    def __call__(self, argv, cwd=None):
        self.calls.append((list(argv), cwd))
        path = argv[-1].split(":", 1)[1]
        if path in self.fail:
            return 128, ""
        return 0, self.files.get(path, "")


def real_env(runner):
    return ke.RealEnv("/state", "/repo", "/repo/engine", runner=runner)


FILES = {path: "import os\n\ndef %s(a, b=None):\n    pass\n" % name for path, name in ke.BLOCKER_FUNCTIONS.values()}


class StepA(unittest.TestCase):
    def test_blockers_on_main_by_function_pass_when_no_subject_names_the_ids(self):
        r = k._a(StubEnv(SUBJECTS_WITHOUT_IDS, dict.fromkeys(ALL, True)), {})
        self.assertEqual((r["status"], r["seen"]), ("ok", "all four on origin/main: W9-4a, W9-4b, W9-4c, W9-4i"))

    def test_one_blocker_without_its_function_and_without_a_subject_is_refused_by_name(self):
        r = k._a(StubEnv(SUBJECTS_WITHOUT_IDS, dict(dict.fromkeys(ALL, True), **{"W9-4b": False})), {})
        self.assertEqual((r["status"], r["seen"]), ("refused", "not on origin/main: W9-4b"))

    def test_no_function_and_no_subject_refuses_all_four(self):
        r = k._a(StubEnv(SUBJECTS_WITHOUT_IDS, dict.fromkeys(ALL, False)), {})
        self.assertEqual((r["status"], r["seen"]), ("refused", "not on origin/main: W9-4a, W9-4b, W9-4c, W9-4i"))

    def test_a_subject_with_the_id_still_counts_and_an_env_without_functions_works_as_before(self):
        self.assertEqual(k._a(StubEnv(SUBJECTS_WITH_IDS), {})["status"], "ok")
        self.assertEqual(k._a(StubEnv(SUBJECTS_WITH_IDS, dict.fromkeys(ALL, False)), {})["status"], "ok")
        r = k._a(StubEnv(SUBJECTS_WITH_IDS.replace("W9-4c", "W9-4x")), {})
        self.assertEqual((r["status"], r["seen"]), ("refused", "not on origin/main: W9-4c"))


class RealEnvFunctions(unittest.TestCase):
    def test_reads_the_four_files_with_git_show_and_finds_the_functions(self):
        run = Runner(FILES)
        got = real_env(run).blocker_functions()
        self.assertEqual(got, dict.fromkeys(ALL, True))
        self.assertEqual([c for c, _ in run.calls], [["git", "show", "origin/main:" + p] for p, _ in ke.BLOCKER_FUNCTIONS.values()])
        self.assertTrue(all(cwd == "/repo" for _, cwd in run.calls))

    def test_a_failed_read_or_a_file_without_the_function_is_false_never_an_error(self):
        path_b = ke.BLOCKER_FUNCTIONS["W9-4b"][0]
        path_c = ke.BLOCKER_FUNCTIONS["W9-4c"][0]
        files = dict(FILES, **{path_c: "def other():\n    pass\n"})
        got = real_env(Runner(files, fail=[path_b])).blocker_functions()
        self.assertEqual(got, {"W9-4a": True, "W9-4b": False, "W9-4c": False, "W9-4i": True})

    def test_a_longer_name_or_a_call_is_not_the_function(self):
        path = ke.BLOCKER_FUNCTIONS["W9-4b"][0]
        files = dict(FILES, **{path: "def poll_once_old(a):\n    pass\nx = poll_once(1)\n"})
        self.assertFalse(real_env(Runner(files)).blocker_functions()["W9-4b"])

    def test_step_a_with_the_real_env_passes_by_function_and_writes_nothing(self):
        env = real_env(Runner(FILES))
        env.git_log = lambda: SUBJECTS_WITHOUT_IDS
        self.assertEqual(k._a(env, {})["status"], "ok")


class MapMatchesTheRepo(unittest.TestCase):
    def test_every_mapped_function_is_defined_in_its_file_in_this_checkout(self):
        for tag, (path, name) in ke.BLOCKER_FUNCTIONS.items():
            src = (ROOT / path).read_text(encoding="utf-8")
            self.assertRegex(src, r"(?m)^\s*def " + re.escape(name) + r"\(", tag + " " + path)

    def test_the_map_names_exactly_the_four_step_a_blockers(self):
        self.assertEqual(sorted(ke.BLOCKER_FUNCTIONS), sorted(k.BLOCKERS))


if __name__ == "__main__":
    unittest.main()
