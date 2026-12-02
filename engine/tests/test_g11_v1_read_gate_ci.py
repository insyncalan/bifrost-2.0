"""Row 1978 (G11, V1 gap P-read-gate-ci): tools/read_gate_check.py fails a PR when live_gates finds no non-author READ APPROVE
on the exact head, and the job `read-gate` in .github/workflows/bifrost-ci.yml runs it with a read-only token.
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

YML = os.path.join(ROOT, ".github", "workflows", "bifrost-ci.yml")
HONESTY = os.path.join(ROOT, "tools", "honesty_check.py")
NOW = calendar.timegm((2026, 12, 2, 12, 0, 0))
HEAD_A, HEAD_B = "a" * 40, "b" * 40
REPO, PR = "insyncalan/bifrost-2.0", 7
T10, T11 = "2026-12-02T10:00:00Z", "2026-12-02T11:00:00Z"


def pr_json(head=HEAD_A, body="Built by: Builder One\n", state="open"):
    return {"number": PR, "state": state, "head": {"sha": head}, "user": {"login": "insyncalan"}, "body": body}


def comment(cid, login, line, at=T10):
    return {"id": cid, "user": {"login": login}, "body": line, "created_at": at}


def read_line(sha, verdict="APPROVE", by="Reader Two"):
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
            page = int(re.search(r"page=(\d+)", path).group(1))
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
        rc, out = run(Api(comments=[comment(1, "readertwo", "looks fine to me")]))
        self.assertEqual((rc, len(out)), (1, 1))
        self.assertIn(HEAD_A, out[0])

    def test_a_read_on_the_head_passes_and_a_new_head_fails(self):
        cs = [comment(1, "readertwo", read_line(HEAD_A))]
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
            "author reads own PR": [comment(1, "insyncalan", read_line(HEAD_A, by="Builder One"))],
            "author posts own READ under own login": [comment(1, "builderone", read_line(HEAD_A, by="Builder One"))],
            "relay login without a named reader": [comment(1, "insyncalan", "READ %d %s APPROVE" % (PR, HEAD_A[:8]))],
            "relay login named as the reader": [comment(1, "insyncalan", read_line(HEAD_A, by="dume"))],
            "a READ on an older head": [comment(1, "readertwo", read_line("c" * 40))],
            "a stranger posts the READ of another reader": [comment(1, "someoneelse", read_line(HEAD_A))],
            "a READ of another PR": [comment(1, "readertwo", "READ 8 %s APPROVE (Reader Two)" % HEAD_A[:8])],
        }
        for name, cs in cases.items():
            with self.subTest(name):
                rc, out = run(Api(comments=cs))
                self.assertEqual((rc, len(out)), (1, 1), out)
                self.assertNotIn("PASS", out[0])
                self.assertIn(HEAD_A, out[0])

    def test_changes_after_approve_fails(self):
        cs = [comment(1, "readertwo", read_line(HEAD_A), T10), comment(2, "readerthree", read_line(HEAD_A, "CHANGES", "Reader Three"), T11)]
        rc, out = run(Api(comments=cs))
        self.assertEqual((rc, len(out)), (1, 1), out)
        cs = [comment(1, "readertwo", read_line(HEAD_A, "CHANGES"), T10), comment(2, "readertwo", read_line(HEAD_A), T11)]
        self.assertEqual(run(Api(comments=cs))[0], 0)               # the newest READ by time wins

    def test_a_retracted_approve_does_not_count(self):
        cs = [comment(1, "readertwo", read_line(HEAD_A), T10), comment(2, "readertwo", "READ %d %s RETRACTED (Reader Two)" % (PR, HEAD_A[:8]), T11)]
        rc, out = run(Api(comments=cs))
        self.assertEqual((rc, len(out)), (1, 1), out)

    def test_comments_are_read_page_by_page(self):
        filler = [comment(i, "someoneelse", "noise") for i in range(2, 102)]       # 100 comments fill page 1; the READ is on page 2
        api = Api(comments=filler + [comment(200, "readertwo", read_line(HEAD_A))])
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
                rc, out = run(Api(comments=[comment(1, "readertwo", read_line(HEAD_A))]), env=env)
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

    def test_the_tool_reads_and_never_writes(self):
        api = Api(comments=[comment(1, "readertwo", read_line(HEAD_A))])
        run(api)
        self.assertEqual(len(api.paths), 2, api.paths)
        self.assertTrue(all(p.startswith("/repos/%s/" % REPO) for p in api.paths), api.paths)
        src = open(os.path.join(ROOT, "tools", "read_gate_check.py"), encoding="utf-8").read()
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
        src = open(__file__, encoding="utf-8").read()
        self.assertNotRegex(src, r"unittest\.(skip|expectedFailure)|\.skipTest\(|pytest\.mark|xfail")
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


def _text():
    with open(YML, encoding="utf-8") as f:
        return f.read()


def _job(t, jid):
    m = re.search(r"(?ms)^  %s:\n(.*?)(?=^  \S|\Z)" % re.escape(jid), t.split("\njobs:\n", 1)[1])
    return m.group(1) if m else ""


class Workflow(unittest.TestCase):
    def test_the_job_runs_on_both_events_with_read_permission(self):
        t = _text()
        top = t.split("\njobs:\n", 1)[0]
        self.assertRegex(top, r"(?m)^  pull_request:")
        self.assertRegex(top, r"(?m)^  issue_comment:\n    types: \[created\]\s*$")          # a later READ comment re-evaluates the head
        self.assertRegex(top, r"(?m)^permissions:\n  contents: read\n(?!  )")               # the workflow default stays contents: read
        job = _job(t, "read-gate")
        self.assertTrue(job, "no job read-gate")
        self.assertRegex(job, r"(?m)^    permissions:\n      contents: read\n      pull-requests: read\n(?!      )")   # exactly these two, both read
        self.assertNotRegex(t, r"(?i):\s*write\b")
        self.assertNotIn("secrets.", t)
        self.assertNotIn("pull_request_target", t)
        self.assertNotIn("continue-on-error", job)
        self.assertNotIn("|| true", job)
        self.assertIn("python3 tools/read_gate_check.py", job)
        self.assertRegex(job, r"GITHUB_TOKEN: \$\{\{ github\.token \}\}")                    # the repo's own token, read only
        self.assertIn("pull_request", job.split("steps:", 1)[0])                             # the job's `if` names both events
        self.assertIn("issue_comment", job.split("steps:", 1)[0])
        self.assertIn("github.event.issue.pull_request", job)                                # a comment on a plain issue does nothing

    def test_the_job_passes_the_pr_through_env_and_pins_its_actions(self):
        t = _text()
        job = _job(t, "read-gate")
        for m in re.finditer(r"(?ms)^\s+run:\s*(.*?)(?=^      - |\Z)", job):
            self.assertNotIn("${{", m.group(1), "untrusted input in a run: block")
        self.assertRegex(job, r"(?m)^\s+PR_NUMBER: \$\{\{ github\.event\.pull_request\.number \|\| github\.event\.issue\.number \}\}")
        self.assertIn('"$PR_NUMBER"', job)
        for m in re.finditer(r"uses:\s*(\S+)", job):
            self.assertRegex(m.group(1), r"^actions/[a-z-]+@[0-9a-f]{40}$")
        self.assertNotIn("persist-credentials: true", job)

    def test_the_comment_event_never_runs_the_engine_job_or_cancels_a_push_run(self):
        t = _text()
        self.assertRegex(_job(t, "engine"), r"(?m)^    if: github\.event_name != 'issue_comment'\s*$")
        top = t.split("\njobs:\n", 1)[0]
        grp = re.search(r"(?m)^  group: (.*)$", top).group(1)
        self.assertIn("github.event.issue.number", grp)       # a comment run has its own group, not the group of main
        self.assertIn("github.ref", grp)

    def test_the_other_jobs_are_still_there(self):
        t = _text()
        for jid in ("engine", "scan"):
            self.assertTrue(_job(t, jid), jid)
        self.assertRegex(t, r"(?m)^  push:\s*$")


if __name__ == "__main__":
    unittest.main()
