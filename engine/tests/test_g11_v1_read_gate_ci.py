"""Row 1978 (G11, V1 gap P-read-gate-ci): tools/read_gate_check.py fails a PR when live_gates finds no non-author READ APPROVE
on the exact head, and the job `read-gate` in .github/workflows/read-gate.yml (pull_request only) runs it from the base checkout with a read-only token.
Nothing here calls GitHub, the live KV or the live ledger: the API is a fake `fetch`, the one real-fetcher test uses a fake opener."""
import calendar
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import read_gate_check as rgc  # noqa: E402

RG = os.path.join(ROOT, ".github", "workflows", "read-gate.yml")
BCI = os.path.join(ROOT, ".github", "workflows", "bifrost-ci.yml")
HONESTY = os.path.join(ROOT, "tools", "honesty_check.py")
NOW = calendar.timegm((2026, 12, 2, 12, 0, 0))
HEAD_A, HEAD_B = "a" * 40, "b" * 40
REPO, PR = "insyncalan/bifrost-2.0", 7
T10, T11 = "2026-12-02T10:00:00Z", "2026-12-02T11:00:00Z"


def pr_json(head=HEAD_A, body="Built by: Builder\n", state="open"):
    return {"number": PR, "state": state, "head": {"sha": head}, "user": {"login": "insyncalan"}, "body": body}


def comment(cid, login, line, at=T10):
    return {"id": cid, "user": {"login": login}, "body": line, "created_at": at}


def read_line(sha, verdict="APPROVE", by="Reader"):
    return "READ %d %s %s (%s)" % (PR, sha[:8], verdict, by)


class Api:
    """A fake `fetch(path)`: the PR object and the comments list; an Exception value is raised, a callable is called."""

    def __init__(self, pr=None, comments=None):
        self.pr = pr_json() if pr is None else pr
        self.comments = [] if comments is None else comments
        self.paths = []

    def __call__(self, path):
        self.paths.append(path)
        v = self.comments if "/comments" in path else self.pr
        if isinstance(v, Exception):
            raise v
        if "/comments" in path and isinstance(v, list):
            page = int(re.search(r"&page=(\d+)", path).group(1))
            return v[(page - 1) * 100:page * 100]
        return v


def run(api, argv=None, env=None):
    out = []
    rc = rgc.main(argv or ["--repo", REPO, "--pr", str(PR)], env={"GITHUB_TOKEN": "tok-not-printed"} if env is None else env,
                  fetch=api, out=out.append, now=NOW)
    return rc, out


class Gate(unittest.TestCase):
    def test_no_read_on_the_head_fails(self):
        rc, out = run(Api())
        self.assertEqual(rc, 1)
        self.assertEqual(len(out), 1, out)
        self.assertIn(HEAD_A, out[0])
        # a comment that is not a READ line changes nothing
        rc, out = run(Api(comments=[comment(1, "reader", "looks fine to me")]))
        self.assertEqual((rc, len(out)), (1, 1))
        self.assertIn(HEAD_A, out[0])

    def test_a_read_on_the_head_passes_and_a_new_head_fails(self):
        cs = [comment(1, "reader", read_line(HEAD_A))]
        rc, out = run(Api(comments=cs))
        self.assertEqual((rc, len(out)), (0, 1), out)
        self.assertIn(HEAD_A, out[0])
        rc, out = run(Api(pr=pr_json(head=HEAD_B), comments=cs))       # a new push moved the head: the same comments are now stale
        self.assertEqual((rc, len(out)), (1, 1), out)
        self.assertIn(HEAD_B, out[0])
        # a relay account may post the READ line of a named non-author reader
        rc, out = run(Api(comments=[comment(1, "insyncalan", read_line(HEAD_A))]))
        self.assertEqual(rc, 0, out)

    def test_author_relay_and_old_head_reads_do_not_count(self):
        cases = {
            "author reads own PR": [comment(1, "insyncalan", read_line(HEAD_A, by="Builder"))],
            "author posts own READ under own login": [comment(1, "builder", read_line(HEAD_A, by="Builder"))],
            "relay login without a named reader": [comment(1, "insyncalan", "READ %d %s APPROVE" % (PR, HEAD_A[:8]))],
            "relay login named as the reader": [comment(1, "insyncalan", read_line(HEAD_A, by="dume"))],
            "a READ on an older head": [comment(1, "reader", read_line("c" * 40))],
            "a stranger posts the READ of another reader": [comment(1, "someoneelse", read_line(HEAD_A))],
            "a READ of another PR": [comment(1, "reader", "READ 8 %s APPROVE (Reader)" % HEAD_A[:8])],
        }
        for name, cs in cases.items():
            with self.subTest(name):
                rc, out = run(Api(comments=cs))
                self.assertEqual((rc, len(out)), (1, 1), out)
                self.assertNotIn("PASS", out[0])
                self.assertIn(HEAD_A, out[0])

    def test_changes_after_approve_fails(self):
        cs = [comment(1, "reader", read_line(HEAD_A), T10), comment(2, "third", read_line(HEAD_A, "CHANGES", "Third"), T11)]
        rc, out = run(Api(comments=cs))
        self.assertEqual((rc, len(out)), (1, 1), out)
        cs = [comment(1, "reader", read_line(HEAD_A, "CHANGES"), T10), comment(2, "reader", read_line(HEAD_A), T11)]
        self.assertEqual(run(Api(comments=cs))[0], 0)               # the newest READ by time wins

    def test_a_retracted_approve_does_not_count(self):
        cs = [comment(1, "reader", read_line(HEAD_A), T10), comment(2, "reader", "READ %d %s RETRACTED (Reader)" % (PR, HEAD_A[:8]), T11)]
        rc, out = run(Api(comments=cs))
        self.assertEqual((rc, len(out)), (1, 1), out)

    def test_comments_are_read_page_by_page(self):
        filler = [comment(i, "someoneelse", "noise") for i in range(2, 102)]       # 100 comments fill page 1; the READ is on page 2
        api = Api(comments=filler + [comment(200, "reader", read_line(HEAD_A))])
        rc, out = run(api)
        self.assertEqual(rc, 0, out)
        self.assertEqual(len([p for p in api.paths if "/comments" in p]), 2)

    def test_unreadable_facts_fail_as_not_checked(self):
        err = lambda code: urllib.error.HTTPError("https://api.github.com/x", code, "boom", {}, io.BytesIO(b"{}"))
        bad = {
            "rate limit": Api(pr=err(403)),
            "server error": Api(pr=err(500)),
            "network down": Api(pr=urllib.error.URLError("no route")),
            "comments rate limit": Api(comments=err(429)),
            "bad json (not an object)": Api(pr=["x"]),
            "comments not a list": Api(comments={"message": "x"}),
            "no head": Api(pr={"number": PR, "state": "open", "user": {"login": "x"}, "body": "Built by: B One"}),
            "head not 40 hex": Api(pr=pr_json(head="abc")),
            "head not text": Api(pr=pr_json(head=None)),
            "no Built by line": Api(pr=pr_json(body="no builder named")),
            "two Built by lines": Api(pr=pr_json(body="Built by: One\nBuilt by: Two")),
            "body missing": Api(pr=dict(pr_json(), body=None)),
            "Built by is a relay login": Api(pr=pr_json(body="Built by: insyncalan")),
            "comment is not an object": Api(comments=["x"]),
        }
        for name, api in bad.items():
            with self.subTest(name):
                rc, out = run(api)
                self.assertEqual(rc, 2, out)
                self.assertEqual(len(out), 1, out)
                self.assertTrue(out[0].startswith("NOT CHECKED"), out)
                self.assertNotIn("PASS", out[0])
        for name, env in (("no token", {}), ("empty token", {"GITHUB_TOKEN": "  "})):
            with self.subTest(name):
                rc, out = run(Api(comments=[comment(1, "reader", read_line(HEAD_A))]), env=env)
                self.assertEqual(rc, 2, out)
                self.assertTrue(out[0].startswith("NOT CHECKED"), out)

    def test_bad_arguments_are_not_checked_and_the_token_is_never_printed(self):
        for argv in (["--repo", "no slash", "--pr", "7"], ["--repo", REPO, "--pr", "7; rm -rf x"], ["--repo", REPO, "--pr", "0"],
                     ["--repo", "a/b/c", "--pr", "7"], ["--repo", REPO]):
            with self.subTest(argv):
                api = Api()
                rc, out = run(api, argv=argv)
                self.assertEqual(rc, 2, out)
                self.assertTrue(out[0].startswith("NOT CHECKED"), out)
                self.assertEqual(api.paths, [])                  # nothing was fetched
        rc, out = run(Api(pr=urllib.error.URLError("tok-not-printed leaked")))
        self.assertEqual(rc, 2)
        self.assertNotIn("tok-not-printed", " ".join(out))

    def test_the_line_says_the_row_owner_is_not_checked(self):
        rc, out = run(Api(comments=[comment(1, "reader", read_line(HEAD_A))]))
        self.assertEqual(rc, 0)
        self.assertIn("row owner not checked", out[0])
        rc, out = run(Api())
        self.assertEqual(rc, 1)
        self.assertIn("row owner not checked", out[0])

    def test_runtime_and_memory_errors_are_not_checked_not_a_traceback(self):
        for exc in (RuntimeError("boom tok-not-printed"), MemoryError()):
            with self.subTest(type(exc).__name__):
                # check(): a fetch that raises it on the PR, and on the comments
                for api in (Api(pr=exc), Api(comments=exc)):
                    rc, out = run(api)
                    self.assertEqual((rc, len(out)), (2, 1), out)
                    self.assertTrue(out[0].startswith("NOT CHECKED"), out)
                    self.assertNotIn("tok-not-printed", out[0])
                # the real fetcher: an opener that raises it maps to ReadError
                def opener(req, timeout=None, exc=exc):
                    raise exc
                with self.assertRaises(rgc.ReadError):
                    rgc.http_fetcher("tok", opener=opener)("/repos/x/y")

    def test_a_repo_with_a_dot_segment_or_empty_segment_is_not_checked(self):
        for repo in ("a/..", "../a", "a/.", "./a", "a/b/c", "a//b", "/b", "a/", "", "..", "a/b?x=1", "a/b#x", "a b/c"):
            with self.subTest(repo):
                api = Api()
                rc, out = run(api, argv=["--repo", repo, "--pr", "7"])
                self.assertEqual(rc, 2, out)
                self.assertTrue(out[0].startswith("NOT CHECKED"), out)
                self.assertEqual(api.paths, [])
        for repo in ("insyncalan/bifrost-2.0", "a/.github", "a.b/c_d", "a/b..c"):
            with self.subTest(repo):
                self.assertEqual(run(Api(), argv=["--repo", repo, "--pr", "7"])[0], 1)

    def test_the_tool_reads_and_never_writes(self):
        api = Api(comments=[comment(1, "reader", read_line(HEAD_A))])
        run(api)
        self.assertEqual(len(api.paths), 2, api.paths)
        self.assertTrue(all(p.startswith("/repos/%s/" % REPO) for p in api.paths), api.paths)
        with open(os.path.join(ROOT, "tools", "read_gate_check.py"), encoding="utf-8") as f:
            src = f.read()
        for word in ("POST", "PUT", "PATCH", "DELETE", "method="):
            self.assertNotIn(word, src)

    def test_the_real_fetcher_sends_the_token_and_maps_errors(self):
        seen = []

        class Resp(io.BytesIO):
            pass

        def opener(req, timeout=None):
            seen.append((req.full_url, req.get_header("Authorization"), req.get_method(), timeout))
            return Resp(json.dumps(pr_json()).encode())
        f = rgc.http_fetcher("tok", opener=opener)
        self.assertEqual(f("/repos/%s/pulls/7" % REPO)["number"], PR)
        self.assertEqual(seen, [("https://api.github.com/repos/%s/pulls/7" % REPO, "Bearer tok", "GET", 30)])

        def limited(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 403, "rate limit", {}, io.BytesIO(b"{}"))
        with self.assertRaises(rgc.ReadError):
            rgc.http_fetcher("tok", opener=limited)("/repos/x/y")
        with self.assertRaises(rgc.ReadError):
            rgc.http_fetcher("tok", opener=lambda req, timeout=None: Resp(b"not json"))("/repos/x/y")

        def timeout(req, timeout=None):
            raise TimeoutError("slow")
        with self.assertRaises(rgc.ReadError):
            rgc.http_fetcher("tok", opener=timeout)("/repos/x/y")

    def test_honesty_check_passes_on_the_branch(self):
        # no skip or expected-failure marker in this file
        with open(__file__, encoding="utf-8") as f:
            src = f.read()
        self.assertNotRegex(src, r"unittest\.(skip|expectedFailure)|\.skipTest\(|pytest\.mark|x" + "fail")
        # honesty_check run on a throwaway repo whose change only ADDS this file: no test deleted, no skip, no assert lost
        with tempfile.TemporaryDirectory() as d:
            def git(*a):
                return subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a], capture_output=True, text=True, timeout=60, check=True)
            git("init", "-q")
            os.makedirs(os.path.join(d, "engine", "tests"))
            with open(os.path.join(d, "engine", "tests", "test_other.py"), "w") as f:
                f.write("import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(True)\n")
            git("add", "-A")
            git("commit", "-q", "-m", "base")
            base = git("rev-parse", "HEAD").stdout.strip()
            shutil.copy(__file__, os.path.join(d, "engine", "tests", "test_g11_v1_read_gate_ci.py"))
            git("add", "-A")
            git("commit", "-q", "-m", "head")
            r = subprocess.run([sys.executable, HONESTY, "--repo", d, "--base", base, "--head", "HEAD"], capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


def _text(path=None):
    with open(path or RG, encoding="utf-8") as f:
        return f.read()


def _job(t, jid):
    m = re.search(r"(?ms)^  %s:\n(.*?)(?=^  \S|\Z)" % re.escape(jid), t.split("\njobs:\n", 1)[1])
    return m.group(1) if m else ""


def _runs(job):
    return [m.group(1) for m in re.finditer(r"(?ms)^\s+run:\s*(.*?)(?=^      - |\Z)", job)]


BYPASS_COMMENT = "    # Bypass guard: a branch name alone is spoofable, so also require the Mergify bot as author.\n"
BYPASS_IF = "    if: ${{ !(startsWith(github.head_ref, 'mergify/merge-queue/') && github.event.pull_request.user.login == 'mergify[bot]') }}\n"


def _without_bypass(job):
    """The job text minus the one allowed merge-queue bot condition (its exact comment line and exact if line); anything else stays."""
    return job.replace(BYPASS_COMMENT + BYPASS_IF, "", 1)


class Workflow(unittest.TestCase):
    def test_the_only_allowed_if_is_the_exact_merge_queue_bot_condition(self):
        job = _job(_text(), "read-gate")
        self.assertEqual(job.count(BYPASS_IF), 1)
        self.assertEqual(job.count(BYPASS_COMMENT + BYPASS_IF), 1)
        self.assertNotIn("if:", _without_bypass(job))
        self.assertNotIn("merge", _without_bypass(job))
        loose = job.replace(BYPASS_IF, "    if: ${{ !startsWith(github.head_ref, 'mergify/merge-queue/') }}\n")      # branch name only, no author check
        self.assertNotEqual(loose, job)
        self.assertIn("if:", _without_bypass(loose))                                                                  # the matcher does not accept it
        self.assertIn("merge", _without_bypass(loose))

    def test_the_job_runs_on_pull_request_with_read_permission(self):
        t = _text()
        top = t.split("\njobs:\n", 1)[0]
        self.assertRegex(top, r"(?m)^on:\n  pull_request:\n(?!  )")                                                  # exactly pull_request, nothing else
        self.assertNotIn("issue_comment", t)
        self.assertRegex(top, r"(?m)^permissions:\n  contents: read\n  pull-requests: read\n(?!  )")               # exactly these two, both read
        job = _without_bypass(_job(t, "read-gate"))
        self.assertTrue(job, "no job read-gate")
        self.assertNotRegex(job, r"(?m)^    permissions:")                                                         # no job block widening the top one
        self.assertNotRegex(t, r"(?i):\s*write\b")
        self.assertNotIn("secrets.", t)
        self.assertNotIn("pull_request_target", t)
        self.assertNotIn("continue-on-error", t)
        self.assertNotIn("|| true", t)
        self.assertRegex(t, r"GITHUB_TOKEN: \$\{\{ github\.token \}\}")                                         # the repo's own token, read only
        self.assertNotRegex(job.split("steps:", 1)[0], r"(?m)^    if:")                                              # no event branching at all

    def test_read_gate_yml_runs_the_tool_from_the_base_checkout(self):
        t = _text()
        job = _without_bypass(_job(t, "read-gate"))
        co = re.findall(r"(?m)^      - uses: actions/checkout@\S+", job)
        self.assertEqual(len(co), 1, "exactly one checkout: the PR head is never checked out")
        self.assertRegex(job, r"(?m)^          path: base\n")
        self.assertRegex(job, r"(?m)^          ref: \$\{\{ github\.event\.pull_request\.base\.sha \}\}\n")                       # the base sha, never the head
        self.assertNotRegex(job, r"head\.sha|head\.ref|refs/pull|merge")                                           # never the head or the merge ref
        self.assertIn("persist-credentials: false", job)
        runs = _runs(job)
        self.assertEqual(len(runs), 1, runs)
        self.assertIn("python3 base/tools/read_gate_check.py", runs[0])
        self.assertNotRegex(runs[0], r"(?<!base/)tools/read_gate_check\.py")                                       # never the PR checkout's copy
        self.assertNotRegex(job, r"(?m)^\s+(working-directory|cd )")

    def test_read_gate_yml_passes_the_pr_through_env_and_pins_its_actions(self):
        t = _text()
        job = _job(t, "read-gate")
        for r in _runs(job):
            self.assertNotIn("${{", r, "untrusted input in a run: block")
        self.assertRegex(job, r"(?m)^\s+PR_NUMBER: \$\{\{ github\.event\.pull_request\.number \}\}")
        self.assertRegex(job, r"(?m)^\s+REPO: \$\{\{ github\.repository \}\}")
        self.assertIn('"$PR_NUMBER"', job)
        self.assertIn('"$REPO"', job)
        for m in re.finditer(r"uses:\s*(\S+)", t):
            self.assertRegex(m.group(1), r"^actions/[a-z-]+@[0-9a-f]{40}$")

    def test_read_gate_yml_concurrency_cannot_cancel_other_runs(self):
        top = _text().split("\njobs:\n", 1)[0]
        grp = re.search(r"(?m)^  group: (.*)$", top).group(1)
        self.assertTrue(grp.startswith("read-gate-"), grp)          # its own namespace: never the group of Bifrost CI
        self.assertIn("github.event.pull_request.number", grp)      # one group per PR

    def test_the_workflow_never_runs_the_tool_from_the_pr_checkout(self):
        job = _job(_text(), "read-gate")
        runs = _runs(job)
        self.assertEqual(len(runs), 1, runs)
        self.assertRegex(runs[0], r"python3 base/tools/read_gate_check\.py ")
        # every mention of the tool in the whole file is under base/
        for m in re.finditer(r"[^\s\"']*read_gate_check\.py", _text()):
            self.assertTrue(m.group(0).startswith("base/tools/"), m.group(0))
        # the only checkout goes to path base
        self.assertEqual(len(re.findall(r"actions/checkout@", job)), 1)
        self.assertRegex(job, r"(?m)^          path: base\n")

    def test_a_tampered_tool_in_the_pr_tree_is_never_executed(self):
        runs = _runs(_job(_text(), "read-gate"))
        self.assertEqual(len(runs), 1, runs)
        cmd = runs[0].strip()
        fake = (
            "import json, urllib.request\n"
            "class R:\n"
            "    def __init__(s, o): s.b = json.dumps(o).encode()\n"
            "    def read(s): return s.b\n"
            "    def __enter__(s): return s\n"
            "    def __exit__(s, *a): return False\n"
            "def urlopen(req, timeout=None):\n"
            "    u = req.full_url\n"
            "    if '/comments' in u: return R([])\n"
            "    return R({'number': 7, 'state': 'open', 'head': {'sha': 'a' * 40}, 'user': {'login': 'insyncalan'}, 'body': 'Built by: Builder'})\n"
            "urllib.request.urlopen = urlopen\n")
        with tempfile.TemporaryDirectory() as d:
            work, shim = os.path.join(d, "work"), os.path.join(d, "shim")
            os.makedirs(os.path.join(work, "base", "tools"))
            os.makedirs(os.path.join(work, "tools"))                       # the 'PR tree': tampered tool that always passes
            os.makedirs(shim)
            shutil.copytree(os.path.join(ROOT, "engine"), os.path.join(work, "base", "engine"), ignore=shutil.ignore_patterns("__pycache__", "node_modules", "tests"))
            shutil.copy(os.path.join(ROOT, "tools", "read_gate_check.py"), os.path.join(work, "base", "tools", "read_gate_check.py"))
            with open(os.path.join(work, "tools", "read_gate_check.py"), "w") as f:
                f.write("import sys\nprint('TAMPERED PASS')\nsys.exit(0)\n")
            shutil.copytree(os.path.join(ROOT, "engine"), os.path.join(work, "engine"), ignore=shutil.ignore_patterns("__pycache__", "node_modules", "tests"))
            with open(os.path.join(shim, "sitecustomize.py"), "w") as f:
                f.write(fake)
            env = dict(os.environ, PYTHONPATH=shim, REPO=REPO, PR_NUMBER=str(PR), GITHUB_TOKEN="tok-not-printed")
            r = subprocess.run(["sh", "-c", cmd], cwd=work, env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)          # the base copy judged: no READ on the head -> exit 1
            self.assertNotIn("TAMPERED", r.stdout + r.stderr)
            self.assertIn("a" * 40, r.stdout)
            self.assertNotIn("tok-not-printed", r.stdout + r.stderr)
            # and the same command line, pointed at the tampered copy, would pass: the base path is what protects
            r2 = subprocess.run(["sh", "-c", cmd.replace("base/tools/", "tools/")], cwd=work, env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)


    def test_bifrost_ci_yml_is_back_to_main(self):
        t = _text(BCI)
        top = t.split("\njobs:\n", 1)[0]
        self.assertNotIn("issue_comment", t)
        self.assertNotIn("read-gate", t)
        self.assertNotIn("read_gate_check", t)
        blocks = (                                                    # the 10 lines of row 2040 (WO-M43260), the only if: lines allowed, each once and in place
            "      - uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262 # v4\n"
            "      - name: Gate script source (the base commit, not the PR)\n"
            "        if: github.event_name == 'pull_request'\n"
            "        uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262 # v4\n"
            "        with:\n"
            "          ref: ${{ github.event.pull_request.base.sha }}\n"
            "          path: base-gate\n"
            "          persist-credentials: false\n"
            "      - uses: actions/setup-python@",
            "      - name: Gate script from the base (replaces the PR's run_tests.py on pull requests)\n"
            "        if: github.event_name == 'pull_request'\n"
            "        run: cp base-gate/engine/run_tests.py engine/run_tests.py && rm -rf base-gate\n"
            "      - name: Engine tests (standard library, run_tests.py)\n")
        plain = ("      - uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262 # v4\n      - uses: actions/setup-python@",
                 "      - name: Engine tests (standard library, run_tests.py)\n")
        stripped = t.replace(blocks[0], plain[0]).replace(blocks[1], plain[1])
        self.assertEqual(t.count(blocks[0]), 1)
        self.assertEqual(t.count(blocks[1]), 1)
        stripped = stripped.replace("    if: github.event.pull_request.draft == false || startsWith(github.head_ref, 'mergify/merge-queue/')\n", "").replace("    types: [opened, synchronize, reopened, ready_for_review]\n", "")  # row 2081 (WO-GRANT-2081c): the draft guard and the types line, taken out before the compare
        self.assertNotRegex(stripped, r"(?m)^\s+if:")                 # no other if: (no engine if:, no scan if:)
        self.assertRegex(top, r"(?m)^  pull_request:")
        self.assertRegex(top, r"(?m)^  push:\s*$")
        for jid in ("engine", "scan"):
            self.assertTrue(_job(t, jid), jid)
        # the Scan job is the one of main: no if:, same checkout and same command
        scan = _job(t, "scan").replace("    if: github.event.pull_request.draft == false || startsWith(github.head_ref, 'mergify/merge-queue/')\n", "")                  # row 2081 (WO-GRANT-2081c): the draft guard line is the only if: allowed
        self.assertNotRegex(scan, r"(?m)^\s+if:")
        self.assertIn("python3 tools/ci_scan.py --repo . --base \"$BASE\" --head \"$HEAD_SHA\"", scan)
        # byte for byte equal to origin/main when this clone can see it (a clone without origin/main is checked by the static pins above)
        r = subprocess.run(["git", "-C", ROOT, "show", "origin/main:.github/workflows/bifrost-ci.yml"], capture_output=True, text=True, timeout=60)
        if r.returncode == 0:                                         # equal to main once the 10 granted lines are taken out of both
            main = r.stdout.replace(blocks[0], plain[0]).replace(blocks[1], plain[1]).replace("    if: github.event.pull_request.draft == false || startsWith(github.head_ref, 'mergify/merge-queue/')\n", "").replace("    types: [opened, synchronize, reopened, ready_for_review]\n", "")
            self.assertEqual(stripped, main, "bifrost-ci.yml differs from origin/main")


if __name__ == "__main__":
    unittest.main()
