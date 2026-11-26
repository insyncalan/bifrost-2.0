"""Plan item 14: build/smoke.sh (the whole suite, the xstate route test, the diagram regeneration check; one command) is proved here on a STUB suite, never on the real one.
STATE.md points at CHECKLIST.md and a commit. A commit cannot name itself, so STATE.md names HEAD (before the commit) or a parent of HEAD (after it): anything older is stale
and fails. Refresh it with `bash smoke.sh --state` before every commit. Where git is absent that check is a SKIP with its reason."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SMOKE, STATE = ROOT / "smoke.sh", ROOT / "STATE.md"
DUBAI = timezone(timedelta(hours=4))
LINE = re.compile(r"^date: (\d\d-\d\d-\d{4} \d\d:\d\d) Dubai$", re.M)
SHA = re.compile(r"^commit: ([0-9a-f]{40})$", re.M)
ME = ("-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false")


def git(*args, cwd):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", *args], cwd=cwd, env={**env, "LC_ALL": "C"}, capture_output=True, text=True)


def why_not(cwd):
    """The reason the commit cannot be checked, or None."""
    if not shutil.which("git"):
        return "git is not installed: the commit of STATE.md is not checked"
    p = git("rev-parse", "--verify", "HEAD", cwd=cwd)
    if p.returncode and "not a git repository" in p.stderr:
        if any((d / ".git").exists() for d in (Path(cwd).resolve(), *Path(cwd).resolve().parents)):
            raise RuntimeError(f"there is a .git that git cannot read: {p.stderr.strip()}")
        return "not a git repository: the commit of STATE.md is not checked"
    if p.returncode:
        raise RuntimeError(p.stderr.strip())
    return None


def words(text, folder, now):
    """What is wrong with STATE.md without git."""
    out, d = [], LINE.findall(text)
    if len(d) != 1:
        out.append("not one date line")
    else:
        try:
            if datetime.strptime(d[0], "%d-%m-%Y %H:%M").replace(tzinfo=DUBAI) > now + timedelta(minutes=1):
                out.append("the date is in the future")
        except ValueError:
            out.append("the date is no date")
    if len(SHA.findall(text)) != 1:
        out.append("not one commit line")
    for f in ("CHECKLIST.md", "CHECKLIST.json", "smoke.sh"):
        if f not in text or not (folder / f).is_file():
            out.append(f"{f} is not named, or is not there")
    return out


def stale(text, cwd):
    """What is wrong with the commit it names: HEAD or a parent of HEAD, and a date not before that commit's. A parent only when HEAD's own STATE.md names it."""
    sha = SHA.findall(text)[0]
    ok = git("rev-parse", "HEAD", "HEAD^@", cwd=cwd).stdout.split()
    if sha not in ok:
        return [f"{sha[:8]} is neither HEAD nor a parent of HEAD ({', '.join(s[:8] for s in ok)}): run bash smoke.sh --state"]
    kept = git("show", "HEAD:./STATE.md", cwd=cwd)                          # a refreshed file that was left out of the commit names a parent too
    if sha != ok[0] and SHA.findall(kept.stdout) != [sha]:
        return ["it names a parent of HEAD but is not the STATE.md of HEAD: run bash smoke.sh --state and commit it"]
    when = datetime.fromtimestamp(int(git("show", "-s", "--format=%ct", sha, cwd=cwd).stdout), DUBAI).replace(second=0)
    if datetime.strptime(LINE.findall(text)[0], "%d-%m-%Y %H:%M").replace(tzinfo=DUBAI) < when:
        return ["the date is before the commit it names"]
    return []


class State(unittest.TestCase):
    def test_it_points_at_the_checklist_with_a_date_that_is_not_ahead(self):
        self.assertEqual(words(STATE.read_text(encoding="utf-8"), ROOT, datetime.now(DUBAI)), [])

    def test_it_names_head_or_its_parent(self):
        why = why_not(ROOT)
        if why:
            self.skipTest(why)
        self.assertEqual(stale(STATE.read_text(encoding="utf-8"), ROOT), [])


class Stub(unittest.TestCase):
    """A build folder whose suite and route test are stubs; the rulesets, the machine and the two diagrams are the real ones."""
    GREEN = "import sys\nopen('ran', 'a').write('x')\nprint('Ran 3 tests in 0.001s\\n\\nOK', file=sys.stderr)\n"

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.b = Path(self.dir.name) / "a folder" / "build"
        (self.b / "tests").mkdir(parents=True)
        for f in ("smoke.sh", "CHECKLIST.md", "CHECKLIST.json"):
            shutil.copy(ROOT / f, self.b / f)
        shutil.copytree(ROOT / "diagrams", self.b / "diagrams")
        for d in ("bifrost", "rulesets", "xstate"):
            (self.b / d).symlink_to(ROOT / d)
        self.suite(self.GREEN)
        self.route("self.assertTrue(True)")

    def suite(self, text):
        (self.b / "run_tests.py").write_text(text)

    def route(self, line):
        (self.b / "tests" / "test_routes_diagram_x6_x9.py").write_text(f"import unittest\nclass R(unittest.TestCase):\n    def test_r(self):\n        {line}\n")

    def smoke(self, *args, load="100000", first=None):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env["GIT_CEILING_DIRECTORIES"] = str(Path(self.dir.name).resolve().parent)      # a temporary folder inside a repository is not that repository
        env.pop("BIFROST_SMOKE_MAX_LOAD", None)
        if load:
            env["BIFROST_SMOKE_MAX_LOAD"] = load
        if first:
            env["PATH"] = f"{first}{os.pathsep}{env['PATH']}"
        return subprocess.run(["bash", str(self.b / "smoke.sh"), *args], cwd=self.dir.name, env=env, capture_output=True, text=True, timeout=120)

    def red(self, part):
        p = self.smoke()
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertRegex(p.stdout, rf"(?m)^RED {re.escape(part)}")
        self.assertRegex(p.stdout, r"(?m)^SMOKE RED")
        self.assertNotIn("SMOKE OK", p.stdout)
        return p.stdout

    def test_green_exits_0_and_prints_the_ran_line(self):
        before = {f.name: f.read_bytes() for f in (self.b / "diagrams").iterdir()}
        p = self.smoke()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertRegex(p.stdout, r"(?m)^OK suite: Ran 3 tests in 0\.001s OK$")
        self.assertRegex(p.stdout, r"(?m)^OK route: Ran 1 test in [\d.]+s OK$")
        self.assertEqual(re.findall(r"(?m)^OK diagram (\S+)$", p.stdout), ["stages.mmd", "stages-xstate.mmd"])
        self.assertRegex(p.stdout, r"(?m)^SMOKE OK$")
        self.assertEqual({f.name: f.read_bytes() for f in (self.b / "diagrams").iterdir()}, before)      # it compares, it never writes

    def test_skipped_tests_are_said(self):
        self.suite("import sys\nprint('test_a (x) ... skipped \\'no git\\'\\nRan 3 tests in 0.1s\\n\\nOK (skipped=1)', file=sys.stderr)\n")
        p = self.smoke()
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn("Ran 3 tests in 0.1s OK (skipped=1)", p.stdout)
        self.assertIn("skipped 'no git'", p.stdout)

    def test_a_red_suite(self):
        fail = "import sys\nprint('FAIL: test_x' + '\\n-' * 30 + '\\nRan 3 tests in 0.1s\\n\\nFAILED (failures=1)', file=sys.stderr)\n"
        out = None
        for text in (fail + "sys.exit(1)", fail, self.GREEN + "sys.exit(1)",                     # its exit code and its words must both be green
                     "print('OK')", "import sys\nprint('Ran 0 tests in 0.0s\\n\\nOK')", "print('Ran 3 tests in 0.1s\\n\\nOK (skipped=3)')", "raise SystemExit(0)", "import os\nos.kill(os.getpid(), 9)"):
            self.suite(text)
            out = self.red("suite")
            if text.startswith(fail):
                self.assertIn("Ran 3 tests in 0.1s FAILED (failures=1)", out)
                self.assertIn("FAIL: test_x", out)

    def test_a_missing_suite(self):
        (self.b / "run_tests.py").unlink()
        self.red("suite")

    def test_a_red_or_missing_route_test(self):
        self.route("self.fail('dead end')")
        out = self.red("route")
        self.assertIn("OK suite", out)
        self.suite("raise SystemExit(1)")
        self.assertIn("RED suite", self.red("route"))                  # a red part does not stop the others
        (self.b / "tests" / "test_routes_diagram_x6_x9.py").unlink()
        self.red("route")

    def test_an_edited_or_missing_diagram_copy(self):
        for f in ("stages.mmd", "stages-xstate.mmd"):
            p = self.b / "diagrams" / f
            good = p.read_bytes()
            for bad in (good.replace(b"Ready to merge", b"Merge ready", 1), good + b"\n", b""):
                self.assertNotEqual(bad, good)
                p.write_bytes(bad)
                self.red(f"diagram {f}")
            p.unlink()
            self.red(f"diagram {f}")
            p.write_bytes(good)
        self.assertEqual(self.smoke().returncode, 0)

    def test_two_empty_diagrams_are_not_equal_diagrams(self):
        (self.b / "xstate").unlink()
        (self.b / "xstate").mkdir()
        (self.b / "xstate" / "diagram.mjs").write_text("")
        (self.b / "diagrams" / "stages-xstate.mmd").write_text("")
        self.red("diagram stages-xstate.mmd")

    def test_over_the_load_limit_nothing_is_run(self):
        p = self.smoke(load="0")
        self.assertEqual(p.returncode, 3)
        self.assertIn("NOT RUN", p.stdout)
        self.assertFalse((self.b / "ran").exists())
        fake = Path(self.dir.name) / "bin"                              # a `cut` that says what the load is; the limit is the script's own 16
        fake.mkdir()
        for n, code in ((16, 3), (15, 0)):
            (fake / "cut").write_text(f"#!/bin/sh\necho {n}\n")
            (fake / "cut").chmod(0o755)
            self.assertEqual(self.smoke(load=None, first=fake).returncode, code, n)

    def test_an_unknown_word_is_refused(self):
        self.assertEqual(self.smoke("--stat").returncode, 2)
        self.assertEqual(self.smoke("--state", "x").returncode, 2)
        self.assertFalse((self.b / "ran").exists())

    def test_state_is_written_from_git_and_the_clock_and_runs_nothing(self):
        if not shutil.which("git"):
            self.skipTest("git is not installed")
        top = self.b.parent
        p = self.smoke("--state")
        self.assertEqual((p.returncode, (self.b / "STATE.md").exists()), (2, False), "no repository: nothing is written")
        self.assertEqual(git("init", "-q", cwd=top).returncode, 0)
        self.assertNotEqual(self.smoke("--state").returncode, 0)                                  # no commit yet
        self.assertFalse((self.b / "STATE.md").exists())
        shas = []
        for n in ("one; Ran 5 tests in 1s OK", "two", "three"):
            self.assertEqual(git(*ME, "commit", "-q", "--allow-empty", "-m", n, cwd=top).returncode, 0)
            self.assertEqual(git("status", "--porcelain", "build/STATE.md", cwd=top).stdout, "")
            shas.append(git("rev-parse", "HEAD", cwd=top).stdout.strip())
            if len(shas) == 1:
                for bad in (("--stat",), ("--state", "x")):
                    self.assertEqual((self.smoke(*bad).returncode, (self.b / "STATE.md").exists()), (2, False), bad)
                p = self.smoke("--state")
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertFalse((self.b / "ran").exists())
                text = (self.b / "STATE.md").read_text()
                self.assertEqual(SHA.findall(text), shas)
                self.assertIn("one; Ran 5 tests in 1s OK", text)
                self.assertEqual(words(text, self.b, datetime.now(DUBAI)), [])
                self.assertEqual(git("add", "build/STATE.md", cwd=top).returncode, 0)             # it goes into the next commit
            got = stale(text, self.b)
            self.assertEqual(got == [], len(shas) < 3, got)                                       # HEAD, then its parent, then stale
        self.assertEqual(self.smoke("--state").returncode, 0)
        self.assertEqual(SHA.findall((self.b / "STATE.md").read_text()), shas[2:])
        self.assertEqual(stale((self.b / "STATE.md").read_text().replace(shas[2], shas[2][::-1]), self.b)[0][-25:], "run bash smoke.sh --state")
        self.assertEqual(stale((self.b / "STATE.md").read_text(), self.b), [])                    # refreshed for the next commit, which then leaves it out:
        self.assertEqual(git(*ME, "commit", "-q", "--allow-empty", "-m", "four", cwd=top).returncode, 0)
        self.assertEqual(stale((self.b / "STATE.md").read_text(), self.b), ["it names a parent of HEAD but is not the STATE.md of HEAD: run bash smoke.sh --state and commit it"])
        self.assertEqual(git("rm", "-q", "--cached", "build/STATE.md", cwd=top).returncode, 0)
        self.assertEqual(git(*ME, "commit", "-q", "-m", "five", cwd=top).returncode, 0)           # HEAD has no STATE.md at all
        text = (self.b / "STATE.md").read_text().replace(shas[2], git("rev-parse", "HEAD^", cwd=top).stdout.strip())
        self.assertIn("is not the STATE.md of HEAD", stale(text, self.b)[0])

    def test_a_repository_that_git_cannot_read_is_an_error_not_a_skip(self):
        if not shutil.which("git"):
            self.skipTest("git is not installed")
        top = self.b.parent
        if git("rev-parse", "--is-inside-work-tree", cwd=top).returncode == 0:
            self.skipTest("the temporary folder is inside a git repository")
        self.assertEqual(why_not(self.b), "not a git repository: the commit of STATE.md is not checked")
        self.assertEqual(git("init", "-q", cwd=top).returncode, 0)
        (top / ".git" / "HEAD").unlink()
        with self.assertRaises(RuntimeError):
            why_not(self.b)


class TheWords(unittest.TestCase):
    NOW = datetime(2026, 11, 25, 5, 0, tzinfo=DUBAI)
    GOOD = "date: 25-11-2026 04:59 Dubai\ncommit: " + "a" * 40 + "\nCHECKLIST.md CHECKLIST.json smoke.sh\n"

    def test_what_is_wrong_is_named(self):
        self.assertEqual(words(self.GOOD, ROOT, self.NOW), [])
        self.assertEqual(words(self.GOOD.replace("04:59", "05:02"), ROOT, self.NOW), ["the date is in the future"])
        self.assertEqual(words(self.GOOD.replace("25-11", "31-11"), ROOT, self.NOW), ["the date is no date"])
        self.assertEqual(words(self.GOOD.replace(" Dubai", ""), ROOT, self.NOW), ["not one date line"])
        self.assertEqual(words(self.GOOD.replace("a" * 40, "a" * 7), ROOT, self.NOW), ["not one commit line"])
        self.assertEqual(words(self.GOOD + "commit: " + "b" * 40 + "\n", ROOT, self.NOW), ["not one commit line"])
        self.assertEqual(words(self.GOOD.replace("CHECKLIST.md", ""), ROOT, self.NOW), ["CHECKLIST.md is not named, or is not there"])

    def test_a_date_before_the_commit_is_wrong(self):
        why = why_not(ROOT)
        if why:
            self.skipTest(why)
        head = git("rev-parse", "HEAD", cwd=ROOT).stdout.strip()
        self.assertEqual(stale(self.GOOD.replace("a" * 40, head).replace("25-11-2026", "01-01-2020"), ROOT), ["the date is before the commit it names"])


if __name__ == "__main__":
    unittest.main()
