"""Row 2038 (Bifrost SA, BIF-01, P0): the QA Server runs PR code with an allowlisted env, no gh auth, node_modules from the BASE lockfile.
Offline: fixture repos, a fake npm and a fake gh on PATH, a gate that only execs. Nothing touches the network or the box's gh login.
AP1 the PR test child holds only allowlisted names; AP2 no gh credentials (tokens, gh config dir, a HOME with .config/gh);
AP3 npm ci reads the BASE lockfile; AP4 the gh reads run in the script's own env, the PR step gets no token; AP5 qa_run.sh and pre_ci.py share one allowlist."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SCRIPT = os.path.join(REPO, "tools", "qa_server", "qa_run.sh")
sys.path.insert(0, os.path.join(REPO, "tools"))
import pre_ci  # noqa: E402

GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="clark", GIT_AUTHOR_EMAIL="clark@users.noreply.github.com", GIT_COMMITTER_NAME="clark", GIT_COMMITTER_EMAIL="clark@users.noreply.github.com")
PASSING = "import unittest\n\n\nclass A(unittest.TestCase):\n    def test_one(self):\n        self.assertEqual(1, 1)\n"
GATE_PLAIN = '#!/bin/bash\nwhile [ $# -gt 0 ] && [ "$1" != env ]; do shift; done\nexec "$@"\n'
EXIT0 = "import sys\nsys.exit(0)\n"
ALLOWED = {"PATH", "LANG", "LC_ALL", "TZ", "BIFROST_TRANSITIONS"}
OWN = {"HOME", "PYTHONPATH"}      # what the QA Server itself sets for the child
SHELL_NOISE = {"PWD", "OLDPWD", "SHLVL", "_", "LC_CTYPE", "__CF_USER_TEXT_ENCODING"}      # a bash gate and python may add these
PLANTED = {"GH_TOKEN": "ghp_sa_planted_1", "GITHUB_TOKEN": "ghp_sa_planted_2", "SA_SECRET_TOKEN": "sa_secret_3", "AWS_SECRET_ACCESS_KEY": "sa_aws_4", "NATS_URL": "nats://sa-planted:4222", "GH_CONFIG_DIR": "/sa/planted/gh"}
FAKE_GH = r'''#!/bin/bash
echo "$* | GH_TOKEN=${GH_TOKEN:-}" >> "$FAKE_GH_LOG"
case "$1 $2" in
  "repo clone") git clone -q "$FAKE_GH_ORIGIN" "$4"; exit $?;;
  "pr checkout") git checkout -q pr; exit $?;;
  "api repos/"*)
    case "$2" in
      */actions/runs?head_sha=*) echo 4242; exit 0;;
      */actions/runs/4242/jobs) echo '[{"name":"Tests","status":"completed","conclusion":"success"}]'; exit 0;;
    esac;;
esac
exit 1
'''
FAKE_NPM = '#!/bin/bash\n{ echo "PWD=$PWD"; echo "ARGS=$*"; cat package-lock.json; } >> "$FAKE_NPM_LOG"\nmkdir -p node_modules\nexit 0\n'


def git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, env=GIT_ENV, check=True, capture_output=True, text=True).stdout.strip()


def dump_test(path):
    return ("import json, os, unittest\n\n\nclass A(unittest.TestCase):\n    def test_one(self):\n"
            "        home = os.environ.get('HOME', '/nonexistent')\n"
            "        with open(%r, 'w') as fh:\n"
            "            json.dump({'env': dict(os.environ), 'gh_hosts': os.path.exists(os.path.join(home, '.config', 'gh', 'hosts.yml'))}, fh)\n" % path)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = self.tmp.name
        self.bin = os.path.join(self.t, "bin")
        os.makedirs(self.bin)
        self.dump = os.path.join(self.t, "child_env.json")
        self.gate = self.script("gate.sh", GATE_PLAIN)
        self.honesty = self.script("honesty.py", EXIT0)
        self.home = os.path.join(self.t, "realhome")
        os.makedirs(os.path.join(self.home, ".config", "gh"))
        with open(os.path.join(self.home, ".config", "gh", "hosts.yml"), "w") as fh:
            fh.write("github.com:\n  oauth_token: sa_planted_login\n")
        self.fake("npm", FAKE_NPM)
        self.fake("gh", FAKE_GH)
        self.npm_log = os.path.join(self.t, "npm.log")
        self.gh_log = os.path.join(self.t, "gh.log")

    def script(self, name, text):
        p = os.path.join(self.t, name)
        with open(p, "w") as fh:
            fh.write(text)
        return p

    def fake(self, name, text):
        p = os.path.join(self.bin, name)
        with open(p, "w") as fh:
            fh.write(text)
        os.chmod(p, 0o755)

    def env(self, **extra):
        e = dict(os.environ, QA_RUNS=os.path.join(self.t, "runs"), QA_LOADGATE=self.gate, HONESTY=self.honesty, PATH=self.bin + os.pathsep + os.environ["PATH"],
                 HOME=self.home, FAKE_NPM_LOG=self.npm_log, FAKE_GH_LOG=self.gh_log)
        e.update(PLANTED)
        e.update(extra)
        for k in ("FACTS", "QA_NAMED", "PRE_CI_FROM", "QA_GH"):
            e.pop(k, None)
        return e

    def fixture(self, base_files, head_files):
        repo = os.path.join(self.t, "clone")
        os.makedirs(repo)
        git(repo, "init", "-q", "-b", "main")
        shas = []
        for files in (base_files, head_files):
            for name, text in files.items():
                p = os.path.join(repo, name)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w") as fh:
                    fh.write(text)
            git(repo, "add", "-A")
            git(repo, "commit", "-q", "-m", "c")
            shas.append(git(repo, "rev-parse", "HEAD"))
        return repo, shas[0], shas[1]

    def run_local(self, base_files, head_files):
        repo, base, head = self.fixture(base_files, head_files)
        r = subprocess.run(["bash", SCRIPT, "--repo", repo, "--head", head, "--base", base], env=self.env(), capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout.strip(), repo

    def child(self):
        with open(self.dump) as fh:
            return json.load(fh)


class ChildEnv(Base):
    def test_pr_tests_get_an_allowlisted_env_only(self):
        rc, out, _ = self.run_local({"engine/tests/test_a.py": PASSING}, {"engine/tests/test_a.py": dump_test(self.dump)})
        self.assertEqual(rc, 0, out)
        names = set(self.child()["env"])
        self.assertEqual(names - ALLOWED - OWN - SHELL_NOISE, set(), "unlisted names reached the PR test child")
        for k in PLANTED:
            self.assertNotIn(k, names)
        self.assertNotIn("sa_secret_3", json.dumps(self.child()["env"]))
        self.assertIn("PATH", names)
        self.assertEqual(self.child()["env"]["PYTHONPATH"], ".")

    def test_pr_tests_see_no_gh_auth(self):
        rc, out, _ = self.run_local({"engine/tests/test_a.py": PASSING}, {"engine/tests/test_a.py": dump_test(self.dump)})
        self.assertEqual(rc, 0, out)
        c = self.child()
        for k in ("GH_TOKEN", "GITHUB_TOKEN", "GH_CONFIG_DIR", "GH_HOST", "XDG_CONFIG_HOME"):
            self.assertNotIn(k, c["env"])
        self.assertNotEqual(c["env"].get("HOME"), self.home)
        self.assertFalse(c["gh_hosts"], "the PR child could read the box's gh login file")
        self.assertNotIn("ghp_sa_planted", json.dumps(c))

    def test_the_pre_ci_child_env_is_the_same_allowlist(self):
        src = dict(os.environ, **PLANTED)
        home = os.path.join(self.t, "scratch-home")
        e = pre_ci.pr_env(src, home)
        self.assertEqual(set(e) - ALLOWED - OWN, set())
        self.assertEqual(e["HOME"], home)
        self.assertEqual(e["PYTHONPATH"], ".")
        for k in PLANTED:
            self.assertNotIn(k, e)
        self.assertEqual(set(pre_ci.PR_ENV_KEEP), ALLOWED)


class BaseLockfile(Base):
    def test_node_modules_come_from_the_base_lockfile(self):
        pkg = '{"name": "x", "lockfileVersion": 3}\n'
        base = {"engine/tests/test_a.py": PASSING, "engine/xstate/package.json": pkg, "engine/xstate/package-lock.json": "BASE-LOCK\n"}
        head = {"engine/tests/test_a.py": PASSING + "\n", "engine/xstate/package-lock.json": "EVIL-LOCK\n"}
        rc, out, repo = self.run_local(base, head)
        self.assertEqual(rc, 0, out)
        with open(self.npm_log) as fh:
            seen = fh.read()
        self.assertIn("BASE-LOCK", seen)
        self.assertNotIn("EVIL-LOCK", seen)
        self.assertIn("ARGS=ci", seen)
        self.assertNotIn("PWD=" + os.path.join(repo, "engine", "xstate") + "\n", seen)      # npm did not run in the PR's folder
        self.assertTrue(os.path.isdir(os.path.join(repo, "engine", "xstate", "node_modules")))
        with open(os.path.join(repo, "engine", "xstate", "package-lock.json")) as fh:
            self.assertEqual(fh.read(), "EVIL-LOCK\n")      # the PR's own file is left as it is

    def test_a_failing_npm_ci_on_the_base_lockfile_is_not_checked(self):
        self.fake("npm", '#!/bin/bash\necho "$@" >> "$FAKE_NPM_LOG"\nexit 1\n')
        pkg = '{"name": "x", "lockfileVersion": 3}\n'
        base = {"engine/tests/test_a.py": PASSING, "engine/xstate/package.json": pkg, "engine/xstate/package-lock.json": "BASE-LOCK\n"}
        head = {"engine/tests/test_a.py": PASSING + "\n"}
        rc, out, repo = self.run_local(base, head)
        self.assertEqual(rc, 2, out)
        self.assertTrue(out.endswith("NOT_CHECKED npm_ci"), out)
        self.assertFalse(os.path.isdir(os.path.join(repo, "engine", "xstate", "node_modules")))

    def test_a_base_without_a_lockfile_is_not_checked_and_npm_is_not_called(self):
        base = {"engine/tests/test_a.py": PASSING}
        head = {"engine/tests/test_a.py": PASSING + "\n", "engine/xstate/package-lock.json": "EVIL-LOCK\n"}
        rc, out, _ = self.run_local(base, head)
        self.assertEqual(rc, 2, out)
        self.assertTrue(out.endswith("NOT_CHECKED npm_ci"), out)
        self.assertFalse(os.path.exists(self.npm_log))


class GhReads(Base):
    def test_gh_reads_stay_outside_the_pr_step(self):
        origin = os.path.join(self.t, "origin")
        os.makedirs(origin)
        git(origin, "init", "-q", "-b", "main")
        for name, text in (("engine/tests/test_a.py", PASSING),):
            os.makedirs(os.path.join(origin, os.path.dirname(name)), exist_ok=True)
            with open(os.path.join(origin, name), "w") as fh:
                fh.write(text)
        git(origin, "add", "-A")
        git(origin, "commit", "-q", "-m", "base")
        git(origin, "checkout", "-q", "-b", "pr")
        with open(os.path.join(origin, "engine/tests/test_b.py"), "w") as fh:
            fh.write(dump_test(self.dump))
        git(origin, "add", "-A")
        git(origin, "commit", "-q", "-m", "head")
        git(origin, "checkout", "-q", "main")
        r = subprocess.run(["bash", SCRIPT, "7"], env=self.env(FAKE_GH_ORIGIN=origin), capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(self.gh_log) as fh:
            calls = fh.read()
        self.assertIn("api repos/", calls)      # the script's own reads ran, in its own env
        self.assertIn("GH_TOKEN=ghp_sa_planted_1", calls)
        c = self.child()
        self.assertNotIn("GH_TOKEN", c["env"])
        self.assertNotIn("GITHUB_TOKEN", c["env"])
        self.assertNotIn("4242", json.dumps(c))      # nothing the gh reads returned went into the PR step


class SameAllowlist(unittest.TestCase):
    def test_qa_run_sh_uses_the_same_allowlist(self):
        with open(SCRIPT, encoding="utf-8") as fh:
            text = fh.read()
        m = re.search(r'^QA_ENV_KEEP="([^"]*)"$', text, re.M)
        self.assertTrue(m, "no QA_ENV_KEEP line in qa_run.sh")
        self.assertEqual(sorted(m.group(1).split()), sorted(pre_ci.PR_ENV_KEEP))
        runs = [ln for ln in text.splitlines() if re.search(r"unittest discover|qa_junit|\$JT|run_tests\.py", ln) and "python3" in ln and not ln.lstrip().startswith("#")]
        self.assertGreaterEqual(len(runs), 2)
        for ln in runs:
            self.assertIn('"${PR_ENV[@]}"', ln, ln)
            self.assertNotRegex(ln, r"\benv PYTHONPATH=")


if __name__ == "__main__":
    unittest.main()
