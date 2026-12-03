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
PLANTED_JSON = "import os\nopen(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'PLANTED_RAN'), 'w').close()\n"
IMPORTS_JSON = "import json\nimport sys\nsys.exit(0)\n"


class Smoke(sa.Base):
    def smoke_repo(self):
        repo = os.path.join(self.t, "smoke-clone")
        files = {"engine/bifrost/__init__.py": "", ".nvmrc": "24.22.1\n", "rules/transitions.json": "{}\n",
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

    def fake_node(self, d, version="v24.22.1", marker=None):
        """a fake node in a temp dir: `--version` answers `version`; otherwise it dumps argv0 and its env to self.dump and answers one decision"""
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "node")
        with open(p, "w") as fh:
            fh.write("#!/usr/bin/env python3\nimport json, os, sys\n"
                     "if sys.argv[1:] == ['--version']:\n    print(%r); sys.exit(0)\n"
                     "json.dump({'argv0': sys.argv[0], 'env': dict(os.environ), 'cwd': os.getcwd(), 'home_exists': os.path.isdir(os.environ.get('HOME', '/nonexistent'))}, open(%r, 'w'))\n"
                     "print(json.dumps({'ok': True, 'state': {'state': '0'}}))\n" % (version, marker or self.dump))
        os.chmod(p, 0o755)
        return p

    def smoke(self, runner_path):
        repo, base, head = self.smoke_repo()
        with mock.patch.dict(os.environ, dict(sa.PLANTED, HOME=self.home, PATH=runner_path)):
            with mock.patch("builtins.print"):
                s, _ = pre_ci.steps({"head": head, "base_sha": base, "named_tests": []}, repo, None)
        return s

    def test_the_smoke_child_sees_no_token_and_a_scratch_home(self):
        runner = os.path.join(self.t, "runner")
        node = self.fake_node(runner)
        s = self.smoke(runner + ":/usr/bin:/bin")
        self.assertEqual(s["smoke"]["result"], "pass", s["smoke"])
        with open(self.dump) as fh:
            c = json.load(fh)
        for k in sa.PLANTED:
            self.assertNotIn(k, c["env"], "a token name reached the smoke child")
        self.assertNotIn("sa_planted", json.dumps(c))
        self.assertNotEqual(c["env"].get("HOME"), self.home, "the smoke child got the real HOME")
        self.assertTrue(c["home_exists"])
        self.assertEqual(set(c["env"]) - sa.ALLOWED - sa.OWN - sa.SHELL_NOISE, set())
        self.assertEqual(c["env"]["PATH"], FIXED_PATH, "no node folder is added to the PR-code PATH")
        self.assertEqual(c["argv0"], node)

    def test_a_shadow_node_of_another_version_on_the_fixed_path_cannot_win(self):
        """CI row 2052: a preinstalled node (v24.22.3 in /usr/bin) must not shadow the runner's node (v24.22.1, first on the runner PATH)"""
        runner, shadow = os.path.join(self.t, "runner"), os.path.join(self.t, "shadow")
        self.fake_node(runner)
        self.fake_node(shadow, version="v24.22.3", marker=os.path.join(self.t, "SHADOW_RAN"))
        s = self.smoke(runner + ":" + shadow + ":/usr/bin:/bin")
        self.assertEqual(s["smoke"]["result"], "pass", s["smoke"])
        self.assertFalse(os.path.exists(os.path.join(self.t, "SHADOW_RAN")))
        with open(self.dump) as fh:
            self.assertEqual(json.load(fh)["argv0"], os.path.join(runner, "node"))

    def test_a_runner_node_that_is_not_the_pinned_version_fails_the_smoke(self):
        runner = os.path.join(self.t, "runner")
        self.fake_node(runner, version="v24.22.3")
        s = self.smoke(runner + ":/usr/bin:/bin")
        self.assertEqual(s["smoke"]["result"], "fail", s["smoke"])
        self.assertIn("24.22.1", s["smoke"]["why"])
        self.assertFalse(os.path.exists(self.dump), "node ran a decision although its version is not the pin")

    def test_no_node_on_the_runner_path_fails_the_smoke(self):
        empty = os.path.join(self.t, "empty")
        os.makedirs(empty)
        s = self.smoke(empty + ":/usr/bin:/bin")
        self.assertEqual(s["smoke"]["result"], "fail", s["smoke"])
        self.assertIn("node", s["smoke"]["why"])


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
        self.assertEqual(value, FIXED_PATH, "the PR PATH is not exactly the fixed system list")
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


class FakeNodeDir(sa.Base):
    """Row 2052 ruling (Romanoff, rule a): the folder of node joins the PR PATH only if it is root-owned, not group/world-writable and not under HOME.
    The owner and mode are stubbed (the tests run as uid 1000); the node file is a fake in a temp dir, never the box's own node."""
    def node_dir(self, under_home=False):
        base = self.home if under_home else self.t
        d = os.path.realpath(os.path.join(base, ".nvm", "versions", "node", "v20", "bin" if under_home else "nodebin"))
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "node")
        with open(p, "w") as fh:
            fh.write("#!/bin/sh\nexit 0\n")
        os.chmod(p, 0o755)
        return d

    def pre_ci_path(self, d, uid, mode, home=None):
        real = os.stat

        def fake_stat(path, *a, **k):
            if os.fspath(path) == d:
                return os.stat_result((0o040000 | mode, 1, 1, 2, uid, 0, 4096, 0, 0, 0))
            return real(path, *a, **k)
        src = {"PATH": d + ":/usr/bin:/bin", "LANG": "C"}
        with mock.patch.dict(os.environ, {"HOME": home or self.home}), mock.patch("os.stat", fake_stat):
            return pre_ci.pr_env(src, os.path.join(self.t, "scratch"))["PATH"]

    def qa_path(self, d, owner, mode, path_dirs=None):
        stat = ('#!/bin/bash\nif [ "$1" = -c ] && [ "$3" = "$FAKE_STAT_DIR" ]; then echo "$FAKE_STAT_OUT"; exit 0; fi\nexec /usr/bin/stat "$@"\n')
        self.fake("stat", stat)
        if path_dirs is None:
            path_dirs = [d]
        env = self.env(FAKE_STAT_DIR=d, FAKE_STAT_OUT="%s %s" % (owner, mode))
        env["PATH"] = os.pathsep.join(path_dirs + [self.bin, "/usr/bin", "/bin"])
        repo_files = {"engine/tests/test_a.py": sa.PASSING}
        repo, base, head = self.fixture(repo_files, {"engine/tests/test_a.py": sa.dump_test(self.dump)})
        r = subprocess.run(["bash", SCRIPT, "--repo", repo, "--head", head, "--base", base], env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return self.child()["env"]["PATH"]


class PrEnvNeverAddsNode(FakeNodeDir):
    def test_the_pr_path_is_exactly_the_fixed_list_whatever_node_is_found(self):
        d = self.node_dir()
        self.assertEqual(self.pre_ci_path(d, 0, 0o755), FIXED_PATH)
        self.assertEqual(self.pre_ci_path(self.node_dir(under_home=True), 0, 0o755), FIXED_PATH)


class NodeDirRuleQaRun(FakeNodeDir):
    def test_a_root_owned_0755_dir_is_added(self):
        d = self.node_dir()
        self.assertEqual(self.qa_path(d, 0, 755), FIXED_PATH + ":" + d)

    def test_a_user_owned_dir_is_refused(self):
        d = self.node_dir()
        self.assertEqual(self.qa_path(d, os.getuid(), 755), FIXED_PATH)

    def test_a_root_owned_dir_under_home_is_refused(self):
        d = self.node_dir(under_home=True)
        self.assertEqual(self.qa_path(d, 0, 755), FIXED_PATH)

    def test_a_root_owned_dir_with_mode_775_is_refused(self):
        self.assertEqual(self.qa_path(self.node_dir(), 0, 775), FIXED_PATH)

    def test_a_root_owned_dir_with_mode_757_is_refused(self):
        self.assertEqual(self.qa_path(self.node_dir(), 0, 757), FIXED_PATH)

    def test_a_root_owned_dir_with_mode_777_is_refused(self):
        self.assertEqual(self.qa_path(self.node_dir(), 0, 777), FIXED_PATH)

    def test_a_root_owned_dir_with_mode_1777_is_refused(self):
        self.assertEqual(self.qa_path(self.node_dir(), 0, 1777), FIXED_PATH)

    def test_no_node_on_the_path_gives_exactly_the_fixed_list(self):
        self.assertEqual(self.qa_path(os.path.join(self.t, "none"), 0, 755, path_dirs=[]), FIXED_PATH)


if __name__ == "__main__":
    unittest.main()
