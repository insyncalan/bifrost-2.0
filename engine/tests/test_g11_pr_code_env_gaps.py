"""Row 2052 (Bifrost 2.0, G11, P0, follow-up of Row 2038): three gaps where PR code or the QA tools still saw too much.
AP1 the pre-CI smoke child gets the scrubbed env and a scratch HOME; AP2 qa_run.sh starts with an empty output folder;
AP3 honesty_check.py runs isolated (python3 -I); AP4 the PATH given to PR code names fixed system directories only.
Offline: fixture repos, a gate that only execs, a fake honesty check. Nothing touches the network or the box's gh login."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_sa_qa_env_scrub as sa  # noqa: E402

REPO = sa.REPO
SCRIPT = sa.SCRIPT
pre_ci = sa.pre_ci
FIXED_PATH = "/usr/local/bin:/usr/bin:/bin"
FIXED_DIRS = set(FIXED_PATH.split(":"))
SMOKE_DECIDE = ("import json, os\n\n\ndef decide(a, b):\n    with open(%r, 'w') as fh:\n        json.dump({'env': dict(os.environ), 'home_exists': os.path.isdir(os.environ.get('HOME', '/nonexistent'))}, fh)\n"
                "    return {'ok': True, 'state': {'state': '0'}}\n")
PLANTED_JSON = "import os\nopen(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'PLANTED_RAN'), 'w').close()\n"
IMPORTS_JSON = "import json\nimport sys\nsys.exit(0)\n"


class Smoke(sa.Base):
    def smoke_repo(self):
        repo = os.path.join(self.t, "smoke-clone")
        files = {"engine/bifrost/__init__.py": "", "engine/bifrost/decide.py": SMOKE_DECIDE % self.dump, "rules/transitions.json": "{}\n",
                 "engine/tests/test_a.py": sa.PASSING, "engine/xstate/node_modules/.keep": ""}
        os.makedirs(repo)
        sa.git(repo, "init", "-q", "-b", "main")
        shas = []
        for extra in ({}, {"engine/tests/test_b.py": sa.PASSING}):
            for name, text in dict(files, **extra).items():
                p = os.path.join(repo, name)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w") as fh:
                    fh.write(text)
            sa.git(repo, "add", "-f", "-A")
            sa.git(repo, "commit", "-q", "-m", "c")
            shas.append(sa.git(repo, "rev-parse", "HEAD"))
        return repo, shas[0], shas[1]

    def test_the_smoke_child_sees_no_token_and_a_scratch_home(self):
        repo, base, head = self.smoke_repo()
        with mock.patch.dict(os.environ, dict(sa.PLANTED, HOME=self.home)):
            with mock.patch("builtins.print"):
                s, _ = pre_ci.steps({"head": head, "base_sha": base, "named_tests": []}, repo, None)
        self.assertEqual(s["smoke"]["result"], "pass", s["smoke"])
        with open(self.dump) as fh:
            c = json.load(fh)
        for k in sa.PLANTED:
            self.assertNotIn(k, c["env"], "a token name reached the smoke child")
        self.assertNotIn("sa_planted", json.dumps(c))
        self.assertNotEqual(c["env"].get("HOME"), self.home, "the smoke child got the real HOME")
        self.assertTrue(c["home_exists"])
        self.assertEqual(set(c["env"]) - sa.ALLOWED - sa.OWN - sa.SHELL_NOISE, set())


class OutDir(sa.Base):
    def run_with(self, base_files, head_files, before=None, **extra):
        repo, base, head = self.fixture(base_files, head_files)
        out = os.path.join(self.t, "runs", "facts", "local-" + head[:8])
        if before:
            os.makedirs(out)
            before(out)
        r = subprocess.run(["bash", SCRIPT, "--repo", repo, "--head", head, "--base", base], env=self.env(**extra), capture_output=True, text=True, timeout=120)
        return r, out

    def test_a_reused_output_folder_holds_no_old_file(self):
        def old(out):
            for n in ("old_run.txt", "pr-home-note.txt"):
                with open(os.path.join(out, n), "w") as fh:
                    fh.write("from an earlier run\n")
            os.makedirs(os.path.join(out, "old_dir"))
            with open(os.path.join(out, "old_dir", "x"), "w") as fh:
                fh.write("x")
        r, out = self.run_with({"engine/tests/test_a.py": sa.PASSING}, {"engine/tests/test_a.py": sa.PASSING + "\n"}, before=old)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        left = [n for n in ("old_run.txt", "pr-home-note.txt", "old_dir") if os.path.exists(os.path.join(out, n))]
        self.assertEqual(left, [], "files of an earlier run are still in the output folder")

    def test_an_output_folder_that_cannot_be_emptied_refuses_the_run(self):
        def old(out):
            os.makedirs(os.path.join(out, "d"))
            with open(os.path.join(out, "d", "f"), "w") as fh:
                fh.write("stale\n")
            os.chmod(os.path.join(out, "d"), 0o500)
            self.addCleanup(os.chmod, os.path.join(out, "d"), 0o700)
        r, out = self.run_with({"engine/tests/test_a.py": sa.PASSING}, {"engine/tests/test_a.py": sa.PASSING + "\n"}, before=old)
        if os.geteuid() == 0:      # root ignores the 0500 folder, so the run empties it and goes on: assert that instead of the refusal (no skip)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertNotIn("could not be emptied", r.stdout + r.stderr)
            return
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("REFUSED: output folder " + out + " could not be emptied", r.stdout + r.stderr)
        self.assertNotIn(" PASS", r.stdout)

    def test_a_planted_json_module_is_not_imported(self):
        with open(os.path.join(self.t, "json.py"), "w") as fh:      # beside the honesty tool: python3 without -I puts that folder first on sys.path
            fh.write(PLANTED_JSON)
        self.honesty = self.script("honesty.py", IMPORTS_JSON)
        r, _ = self.run_with({"engine/tests/test_a.py": sa.PASSING}, {"engine/tests/test_a.py": sa.PASSING + "\n"}, HONESTY=self.honesty)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.t, "PLANTED_RAN")), "a planted json.py was imported by the honesty check")


class Path(sa.Base):
    def check_path(self, value):
        parts = value.split(":")
        node = shutil.which("node")
        nd = os.path.dirname(os.path.realpath(node)) if node else None
        allowed = FIXED_DIRS | ({nd} if nd else set())
        self.assertTrue(value == FIXED_PATH or (nd and value == FIXED_PATH + ":" + nd), "the PR PATH is not the fixed system list (plus the folder of node): " + value)
        self.assertNotIn(self.bin, parts)
        for d in (self.t, os.path.expanduser("~")):
            self.assertNotIn(d, parts)
        if os.geteuid() != 0:
            for d in parts:
                if d not in allowed:
                    self.assertFalse(os.path.isdir(d) and os.access(d, os.W_OK), d + " is writable by this user")

    def test_the_pr_path_has_no_user_writable_directory(self):
        rc, out, _ = self.run_local({"engine/tests/test_a.py": sa.PASSING}, {"engine/tests/test_a.py": sa.dump_test(self.dump)})
        self.assertEqual(rc, 0, out)
        self.check_path(self.child()["env"]["PATH"])
        src = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"])
        self.check_path(pre_ci.pr_env(src, os.path.join(self.t, "scratch"))["PATH"])
        self.assertIn("PATH", pre_ci.PR_ENV_KEEP)

    def test_the_fixed_path_passes_even_when_the_box_lets_the_user_write_usr_local_bin(self):
        real = os.access
        fake = lambda p, m, *a, **k: True if p == "/usr/local/bin" else real(p, m, *a, **k)  # noqa: E731
        src = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"])
        with mock.patch("os.access", fake), mock.patch("os.geteuid", return_value=1000):
            self.check_path(pre_ci.pr_env(src, os.path.join(self.t, "scratch"))["PATH"])

    def test_a_path_with_a_writable_tmp_dir_appended_fails_the_check(self):
        with self.assertRaises(AssertionError):
            self.check_path(FIXED_PATH + ":" + self.t)
        with self.assertRaises(AssertionError):
            self.check_path(FIXED_PATH + ":" + self.bin)


if __name__ == "__main__":
    unittest.main()
