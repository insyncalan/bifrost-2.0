"""Row 1982 parts (b) PROOFS and (a) FILES (pr_files, fix_files, the atomic out file, the summary line) of tools/rework_extra.py. Part (b): the PROOFS reader of the rework --extra file (tools/rework_extra.py). Fakes only: no live dume, KV, GitHub or clock.
Part (a) (the files, the atomic out-file write and the summary line) is NOT in this part: test_the_module_source_has_no_gh_or_subprocess_call greps the module text only.
Ruling WO-M41657 (Romanoff): the proofs are taken as written; engine/bifrost/rework.py judges each sha against the fixed head (a different sha = that proof fails, the ticket stays in 4R)."""
import io
import json
import os
import re
import tempfile
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import rework_extra  # noqa: E402
import rework_prs  # noqa: E402
from bifrost import rework  # noqa: E402

HEAD = "a" * 40
OTHER = "b" * 40
THIRD = "c" * 40
NAMES = ("honesty", "named_tests", "affected_tests")
FULL = {n: HEAD for n in NAMES}
GOOD = "Built by: Stark.\n\nhonesty: %s\nnamed_tests: %s\naffected_tests: %s\n" % (HEAD, HEAD, HEAD)
SRC = os.path.join(ROOT, "tools", "rework_extra.py")


def stored(body=GOOD, head=HEAD):
    return {"row": 1, "repo": "insyncalan/bifrost-2.0", "title": "t", "state": "open", "labels": [], "body": body, "comments": [], "body_sha": "x", "fetched_at": "t", "head_sha": head, "pr_state": "open", "pr_merged": False}


def raiser(*a, **k):
    raise OSError("boom")


class Extra(unittest.TestCase):
    def nc(self, body, head=HEAD):
        with self.assertRaises(rework_extra.NotChecked) as c:
            rework_extra.parse_proofs(body, head)
        return str(c.exception)

    def test_proofs_come_from_the_pr_body_lines_on_the_fixed_head(self):
        self.assertEqual(rework_extra.parse_proofs(GOOD, HEAD), FULL)
        bullets = "text\n- honesty: %s\n  - named_tests: %s\n  affected_tests: %s" % (HEAD, HEAD, HEAD)
        self.assertEqual(rework_extra.parse_proofs(bullets, HEAD), FULL)
        self.assertEqual(rework_extra.parse_proofs(GOOD + "honesty: %s\n" % HEAD, HEAD), FULL)      # same sha twice is fine
        for n in NAMES:      # a missing line
            body = "\n".join("%s: %s" % (m, HEAD) for m in NAMES if m != n)
            self.assertIn(n, self.nc(body))
        for bad in (HEAD[:39], HEAD + "a", "A" * 40, "g" * 40, "", "`%s`" % HEAD):      # a malformed sha
            self.assertIn("honesty", self.nc(GOOD.replace("honesty: " + HEAD, "honesty: " + bad)))
        other = GOOD.replace("named_tests: " + HEAD, "named_tests: " + OTHER)      # a sha that is not the fixed head is passed through (rework.py judges it)
        self.assertEqual(rework_extra.parse_proofs(other, HEAD), dict(FULL, named_tests=OTHER))
        self.assertIn("duplicate", self.nc(GOOD + "affected_tests: %s\n" % OTHER).lower())
        self.assertIn("honesty", self.nc(GOOD.replace("honesty:", "Honesty:")))      # names are case-sensitive
        self.assertIn("fixed head", self.nc(GOOD, OTHER[:10]))      # the fixed head itself must be a full sha

    def test_an_unread_source_is_not_checked(self):
        def entry(reader):
            return rework_extra.proofs_entry(reader, "T1", 7, HEAD)
        ok = entry(lambda repo_pr: stored())
        self.assertEqual(ok, {"ticket": "T1", "proofs": FULL})
        for reader in (raiser, lambda *a: "text", lambda *a: None, lambda *a: [stored()], lambda *a: {"head_sha": HEAD},
                       lambda *a: stored(body=None), lambda *a: stored(body=5),
                       lambda *a: stored(body="no lines")):
            e = entry(reader)
            self.assertEqual(set(e), {"ticket", "not_checked"}, e)
            self.assertTrue(e["not_checked"] and all(isinstance(w, str) and w for w in e["not_checked"]), e)
        for head in (OTHER, None):      # the stored head is not compared here (WO-M41657): the body lines are taken as written
            self.assertEqual(entry(lambda *a: stored(head=head)), {"ticket": "T1", "proofs": FULL})
        self.assertIn("not wired", rework_extra.proofs_entry(rework_extra.default_reader, "T1", 7, HEAD)["not_checked"][0])
        self.assertIn("not text", self.nc(None))
        self.assertIn("not text", self.nc(b"honesty"))

    def test_a_proof_sha_that_is_not_the_fixed_head_fails_the_ticket_in_rework_py(self):
        row = {"stage": 4, "stage_numbering": 2, "sub_state": "rework", "builder": "lead-a", "gh_state": {"pr": 7, "head_sha": HEAD},
               "rework_job": {"head": OTHER, "lead": "lead-a", "opened_at": "t", "closed_at": None},
               "read_record": {"sha8": HEAD[:8], "head": HEAD, "verdict": "APPROVE", "by": "x", "commenter": "x", "at": 1}}

        def result(body):
            got = rework_extra.proofs_entry(lambda n: stored(body=body), "T1", 7, HEAD)
            self.assertNotIn("not_checked", got)
            e = rework_prs.entry(row, {"pr_files": ["a.py"], "fix_files": ["a.py"], "proofs": got["proofs"]})
            self.assertNotIn("not_checked", e)      # an entry, not NOT CHECKED
            return rework.submit("T1", e["failed_head"], e["fixed_head"], e["pr_files"], e["fix_files"], e["proofs"], e["read_head"])
        ok = result(GOOD)
        self.assertEqual((ok["result"], ok["reasons"]), ("pass", []))
        bad = result("honesty: %s\nnamed_tests: %s\naffected_tests: %s\n" % (OTHER, OTHER, OTHER))
        self.assertEqual(bad["result"], "fail")
        self.assertEqual(bad["reasons"], ["%s not passed on the fixed head" % n for n in NAMES])
        one = result(GOOD.replace("honesty: " + HEAD, "honesty: " + OTHER))
        self.assertEqual((one["result"], one["reasons"]), ("fail", ["honesty not passed on the fixed head"]))

    def test_the_module_source_has_no_gh_or_subprocess_call(self):
        # A grep of the module TEXT (not a run): the module starts no process and makes no gh call; the one write is the out file (test_reads_only_the_dume_store_and_writes_atomically).
        with open(SRC) as f:
            src = f.read()
        self.assertNotRegex(src, r"(?m)^\s*(import|from)\s+(requests|urllib|http|socket|shutil)\b")
        self.assertNotRegex(src, r"requests\.|urllib|\bgh\s|\bgh\b\(|os\.system|Popen")
        calls = []

        def reader(repo_pr):
            calls.append(repo_pr)
            return stored()
        rework_extra.proofs_entry(reader, "T1", 7, HEAD)
        self.assertEqual(calls, [7])

    # ---- part (a): the files, the entry, the atomic write, the summary line ----
    def test_pr_files_come_from_the_diff_of_the_failed_head(self):
        calls = []

        def names(a, b, dots=2):
            calls.append((a, b, dots))
            return ["a.py", "b/c.py"]
        self.assertEqual(rework_extra.pr_files(names, lambda: THIRD, OTHER), ["a.py", "b/c.py"])
        self.assertEqual(calls, [(THIRD, OTHER, 3)])      # main tip ... failed head: THREE dots
        for f in (lambda a, b, dots=2: [], lambda a, b, dots=2: "x.py", lambda a, b, dots=2: [1], lambda a, b, dots=2: None, lambda a, b, dots=2: [""], raiser):
            with self.assertRaises(rework_extra.NotChecked):
                rework_extra.pr_files(f, lambda: THIRD, OTHER)
        for tip in (lambda: "main", lambda: "A" * 40, lambda: THIRD[:39], lambda: None, raiser):      # a bad main tip: no diff is run
            before = len(calls)
            with self.assertRaises(rework_extra.NotChecked):
                rework_extra.pr_files(names, tip, OTHER)
            self.assertEqual(len(calls), before)
        for bad in ("A" * 40, OTHER[:39], None, 5):      # a bad failed head: no diff is run
            before = len(calls)
            with self.assertRaises(rework_extra.NotChecked):
                rework_extra.pr_files(names, lambda: THIRD, bad)
            self.assertEqual(len(calls), before)
        with self.assertRaises(rework_extra.NotChecked) as c:
            rework_extra.pr_files(lambda a, b, dots=2: rework_extra.default_diff_names(a, b, git_dir="/nonexistent/none.git", dots=dots), lambda: THIRD, OTHER)
        self.assertIn("mirror dir not wired", str(c.exception))

    def test_fix_files_come_from_the_diff_of_the_fixed_head(self):
        calls = []

        def names(a, b):
            calls.append((a, b))
            return ["x.py", "y.py"]
        self.assertEqual(rework_extra.fix_files(names, OTHER, HEAD), ["x.py", "y.py"])
        self.assertEqual(calls, [(OTHER, HEAD)])
        for f, t in ((lambda a, b: [], HEAD), (lambda a, b: "x.py", HEAD), (lambda a, b: [1], HEAD), (lambda a, b: None, HEAD), (raiser, HEAD), (lambda a, b: [""], HEAD)):
            with self.assertRaises(rework_extra.NotChecked):
                rework_extra.fix_files(f, OTHER, t)
        for a, b in (("A" * 40, HEAD), (OTHER[:39], HEAD), (OTHER, HEAD + "a"), (None, HEAD), (OTHER, 5)):      # a bad sha: no diff is run
            before = len(calls)
            with self.assertRaises(rework_extra.NotChecked):
                rework_extra.fix_files(names, a, b)
            self.assertEqual(len(calls), before)
        with self.assertRaises(rework_extra.NotChecked) as c:
            rework_extra.fix_files(lambda a, b: rework_extra.default_diff_names(a, b, git_dir="/nonexistent/none.git"), OTHER, HEAD)
        self.assertIn("mirror dir not wired", str(c.exception))

    def test_reads_only_the_dume_store_and_writes_atomically(self):
        job = {"pr": 7, "failed_head": OTHER, "fixed_head": HEAD}
        rd = lambda n: stored()      # noqa: E731
        dn = lambda a, b, dots=2: (["a.py", "b/c.py"] + (["x.py"] if b == HEAD else [])) if dots == 3 else ["x.py"]      # noqa: E731
        tip = lambda: THIRD      # noqa: E731
        want = {"pr_files": ["a.py", "b/c.py"], "fix_files": ["x.py"], "proofs": FULL}
        e = rework_extra.extra_entry(rd, dn, tip, "T1", job)
        self.assertEqual(e, {"ticket": "T1", "extra": want})
        row = {"stage": 4, "stage_numbering": 2, "sub_state": "rework", "builder": "lead-a", "gh_state": {"pr": 7, "head_sha": HEAD},
               "rework_job": {"head": OTHER, "lead": "lead-a", "opened_at": "t", "closed_at": None},
               "read_record": {"sha8": HEAD[:8], "head": HEAD, "verdict": "APPROVE", "by": "x", "commenter": "x", "at": 1}}
        self.assertNotIn("not_checked", rework_prs.entry(row, e["extra"]))      # the shape rework_prs accepts
        for bad in (dict(job, pr="7"), dict(job, failed_head="x"), {}, None):
            self.assertIn("not_checked", rework_extra.extra_entry(rd, dn, tip, "T1", bad))
        self.assertIn("not_checked", rework_extra.extra_entry(rd, lambda a, b, dots=2: rework_extra.default_diff_names(a, b, git_dir="/nonexistent/none.git", dots=dots), tip, "T1", job))
        with tempfile.TemporaryDirectory() as d:
            jobs, outp = os.path.join(d, "jobs.json"), os.path.join(d, "extra.json")
            with open(jobs, "w") as f:
                json.dump({"T1": job, "T2": dict(job, pr=8)}, f)
            lines, seen = [], []

            def reader(n):
                seen.append(n)
                if n == 8:
                    raise OSError("boom")
                return rd(n)
            rc = rework_extra.main(["--jobs", jobs, "--out", outp], dn, tip, lines.append, body_reader=reader)
            self.assertEqual(rc, 2)
            self.assertEqual(lines, ["rework-extra entries=2 not_checked=1 written=%s" % os.path.abspath(outp)])
            with open(outp) as f:
                self.assertEqual(json.load(f), {"T1": want})      # the unread ticket is left out: rework_prs lists it NOT CHECKED
            self.assertEqual(sorted(os.listdir(d)), ["extra.json", "jobs.json"])      # no temp file left
            self.assertEqual(sorted(seen), [7, 8])      # only the PR bodies are read through the reader; no pr diff
            lines.clear()
            self.assertEqual(rework_extra.main(["--jobs", jobs, "--out", outp], dn, tip, lines.append, body_reader=rd), 0)
            self.assertIn("not_checked=0", lines[0])
            # a failed write: rc 2, NOT CHECKED, the old file stays whole, no temp file
            with open(outp) as f:
                old = f.read()
            lines.clear()
            real = os.replace

            def fail(a, b):
                raise OSError("disk")
            os.replace = fail
            try:
                self.assertEqual(rework_extra.main(["--jobs", jobs, "--out", outp], dn, tip, lines.append, body_reader=rd), 2)
            finally:
                os.replace = real
            self.assertTrue(lines[0].startswith("NOT CHECKED:") and "written=" not in lines[0], lines)
            with open(outp) as f:
                self.assertEqual(f.read(), old)
            self.assertEqual(sorted(os.listdir(d)), ["extra.json", "jobs.json"])
            for argv in ([], ["--out", outp], ["--jobs", os.path.join(d, "none"), "--out", outp]):
                lines.clear()
                self.assertEqual(rework_extra.main(argv, dn, tip, lines.append, body_reader=rd), 2)

    def test_the_default_diff_runs_git_in_a_bare_repo_with_two_shas(self):
        def git(*a, cwd=None, env=None):
            p = subprocess.run(["git"] + list(a), cwd=cwd, capture_output=True, text=True, env=env)
            self.assertEqual(p.returncode, 0, p.stderr)
            return p.stdout.strip()
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, HOME=d, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
            work, bare = os.path.join(d, "w"), os.path.join(d, "mirror", "insyncalan__bifrost-2.0.git")
            os.makedirs(work)
            git("init", "-q", cwd=work, env=env)
            for name, text in (("keep.py", "1"), ("a.py", "1")):
                with open(os.path.join(work, name), "w") as f:
                    f.write(text)
            git("add", "-A", cwd=work, env=env)
            git("commit", "-qm", "one", cwd=work, env=env)
            first = git("rev-parse", "HEAD", cwd=work, env=env)
            os.makedirs(os.path.join(work, "sub"))
            for name, text in (("a.py", "2"), ("sub/b.py", "1")):
                with open(os.path.join(work, name), "w") as f:
                    f.write(text)
            git("add", "-A", cwd=work, env=env)
            git("commit", "-qm", "two", cwd=work, env=env)
            second = git("rev-parse", "HEAD", cwd=work, env=env)
            git("clone", "-q", "--bare", work, bare, env=env)
            self.assertEqual(rework_extra.default_diff_names(first, second, git_dir=bare), ["a.py", "sub/b.py"])
            self.assertEqual(rework_extra.default_diff_names(first, first, git_dir=bare), [])
            # the path comes from DUME_MIRROR, else ~/wo/mirror: the repo dir is <mirror>/insyncalan__bifrost-2.0.git
            old = os.environ.get("DUME_MIRROR")
            os.environ["DUME_MIRROR"] = os.path.join(d, "mirror")
            try:
                self.assertEqual(rework_extra.default_diff_names(first, second), ["a.py", "sub/b.py"])
                os.environ["DUME_MIRROR"] = os.path.join(d, "nomirror")
                with self.assertRaises(rework_extra.NotChecked) as c:
                    rework_extra.default_diff_names(first, second)
                self.assertIn("mirror dir not wired", str(c.exception))
            finally:
                if old is None:
                    del os.environ["DUME_MIRROR"]
                else:
                    os.environ["DUME_MIRROR"] = old
            with self.assertRaises(rework_extra.NotChecked):      # a sha that is not in the repo: git fails
                rework_extra.default_diff_names("e" * 40, second, git_dir=bare)
            with self.assertRaises(rework_extra.NotChecked):      # not 40 lowercase hex: git is not run
                rework_extra.default_diff_names("HEAD", second, git_dir=bare)

    def test_the_default_diff_returns_unquoted_non_ascii_and_spaced_names(self):
        def git(*a, cwd=None, env=None):
            p = subprocess.run(["git"] + list(a), cwd=cwd, capture_output=True, text=True, env=env)
            self.assertEqual(p.returncode, 0, p.stderr)
            return p.stdout.strip()
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, HOME=d, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
            work, bare = os.path.join(d, "w"), os.path.join(d, "mirror", "insyncalan__bifrost-2.0.git")
            os.makedirs(work)
            git("init", "-q", cwd=work, env=env)
            with open(os.path.join(work, "keep.py"), "w") as f:
                f.write("1")
            git("add", "-A", cwd=work, env=env)
            git("commit", "-qm", "one", cwd=work, env=env)
            first = git("rev-parse", "HEAD", cwd=work, env=env)
            for name in ("caf\u00e9.py", "with space.py", "sub dir/\u65e5\u672c.py"):
                os.makedirs(os.path.dirname(os.path.join(work, name)), exist_ok=True)
                with open(os.path.join(work, name), "w") as f:
                    f.write("1")
            git("add", "-A", cwd=work, env=env)
            git("commit", "-qm", "two", cwd=work, env=env)
            second = git("rev-parse", "HEAD", cwd=work, env=env)
            git("clone", "-q", "--bare", work, bare, env=env)
            got = rework_extra.default_diff_names(first, second, git_dir=bare)
            self.assertEqual(sorted(got), sorted(["caf\u00e9.py", "with space.py", "sub dir/\u65e5\u672c.py"]))

    def test_the_default_diff_turns_a_git_failure_a_timeout_and_bad_bytes_into_not_checked(self):
        import unittest.mock as mock
        with tempfile.TemporaryDirectory() as d:
            ok = subprocess.CompletedProcess([], 0, stdout=b"a.py\x00sub/b.py\x00", stderr=b"")
            with mock.patch.object(rework_extra.subprocess, "run", return_value=ok) as run:
                self.assertEqual(rework_extra.default_diff_names(HEAD, OTHER, git_dir=d), ["a.py", "sub/b.py"])
            self.assertIn("-z", run.call_args[0][0])
            self.assertIn(HEAD + " " + OTHER, " ".join(run.call_args[0][0]))      # two dots (two args) by default
            with mock.patch.object(rework_extra.subprocess, "run", return_value=ok) as run3:
                self.assertEqual(rework_extra.default_diff_names(HEAD, OTHER, git_dir=d, dots=3), ["a.py", "sub/b.py"])
            self.assertIn(HEAD + "..." + OTHER, run3.call_args[0][0])      # three dots: one arg
            self.assertIsInstance(run.call_args[1].get("timeout"), (int, float))
            self.assertEqual(run.call_args[1]["timeout"], rework_extra.GIT_TIMEOUT)
            self.assertGreater(rework_extra.GIT_TIMEOUT, 0)
            self.assertLessEqual(rework_extra.GIT_TIMEOUT, 60)
            for exc in (FileNotFoundError("/secret/path/git"), OSError("boom /secret"), subprocess.TimeoutExpired(["git", "/secret"], 30), subprocess.SubprocessError("x")):
                with mock.patch.object(rework_extra.subprocess, "run", side_effect=exc):
                    with self.assertRaises(rework_extra.NotChecked) as c:
                        rework_extra.default_diff_names(HEAD, OTHER, git_dir=d)
                self.assertIn(type(exc).__name__, str(c.exception))
                self.assertNotIn("secret", str(c.exception))
            bad = subprocess.CompletedProcess([], 0, stdout=b"a.py\x00\xff\xfe\x00", stderr=b"")
            with mock.patch.object(rework_extra.subprocess, "run", return_value=bad):
                with self.assertRaises(rework_extra.NotChecked):
                    rework_extra.default_diff_names(HEAD, OTHER, git_dir=d)

    def test_pr_files_and_fix_files_come_from_the_real_git_diffs_in_a_bare_repo_after_main_moved(self):
        def git(*a, cwd=None, env=None):
            p = subprocess.run(["git"] + list(a), cwd=cwd, capture_output=True, text=True, env=env)
            self.assertEqual(p.returncode, 0, p.stderr)
            return p.stdout.strip()

        def put(work, name):
            with open(os.path.join(work, name), "w") as f:
                f.write("content of " + name + "\n" * 3)      # distinct text: no rename detection between the files
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, HOME=d, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
            work, bare = os.path.join(d, "w"), os.path.join(d, "mirror", "insyncalan__bifrost-2.0.git")
            os.makedirs(work)
            git("init", "-q", "-b", "main", cwd=work, env=env)
            put(work, "keep.py")
            git("add", "-A", cwd=work, env=env)
            git("commit", "-qm", "base", cwd=work, env=env)
            git("checkout", "-q", "-b", "feat", cwd=work, env=env)
            put(work, "feat.py")
            git("add", "-A", cwd=work, env=env)
            git("commit", "-qm", "failed", cwd=work, env=env)
            failed = git("rev-parse", "HEAD", cwd=work, env=env)
            put(work, "fix.py")
            git("add", "-A", cwd=work, env=env)
            git("commit", "-qm", "fixed", cwd=work, env=env)
            fixed = git("rev-parse", "HEAD", cwd=work, env=env)
            git("checkout", "-q", "main", cwd=work, env=env)      # main moves on AFTER the branch point
            put(work, "later.py")
            git("add", "-A", cwd=work, env=env)
            git("commit", "-qm", "main moved", cwd=work, env=env)
            tip = git("rev-parse", "HEAD", cwd=work, env=env)
            git("clone", "-q", "--bare", work, bare, env=env)
            with self.assertRaises(rework_extra.NotChecked):      # no mirror main ref yet
                rework_extra.default_main_tip(git_dir=bare)
            git("--git-dir=" + bare, "update-ref", "refs/mirror/heads/main", tip, env=env)
            self.assertEqual(rework_extra.default_main_tip(git_dir=bare), tip)
            dn = lambda a, b, dots=2: rework_extra.default_diff_names(a, b, git_dir=bare, dots=dots)      # noqa: E731
            self.assertEqual(rework_extra.pr_files(dn, lambda: rework_extra.default_main_tip(git_dir=bare), failed), ["feat.py"])      # three dots: not main's later.py
            self.assertEqual(dn(tip, failed), ["feat.py", "later.py"])      # two dots would list main's file too
            self.assertEqual(rework_extra.fix_files(dn, failed, fixed), ["fix.py"])
            with self.assertRaises(rework_extra.NotChecked):      # a sha that is not in the mirror
                rework_extra.pr_files(dn, lambda: tip, "e" * 40)
            with self.assertRaises(rework_extra.NotChecked):
                rework_extra.pr_files(dn, lambda: "e" * 40, failed)

    def test_the_main_tip_is_read_from_the_mirror_and_a_bad_one_is_not_checked(self):
        import unittest.mock as mock
        with tempfile.TemporaryDirectory() as d:
            ok = subprocess.CompletedProcess([], 0, stdout=(THIRD + "\n").encode(), stderr=b"")
            with mock.patch.object(rework_extra.subprocess, "run", return_value=ok) as run:
                self.assertEqual(rework_extra.default_main_tip(git_dir=d), THIRD)
            self.assertIn("refs/mirror/heads/main", run.call_args[0][0])
            self.assertEqual(run.call_args[1]["timeout"], rework_extra.GIT_TIMEOUT)
            for out in (b"", b"main\n", b"A" * 40, THIRD[:39].encode(), b"\xff\xfe"):
                with mock.patch.object(rework_extra.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout=out, stderr=b"")):
                    with self.assertRaises(rework_extra.NotChecked):
                        rework_extra.default_main_tip(git_dir=d)
            with mock.patch.object(rework_extra.subprocess, "run", return_value=subprocess.CompletedProcess([], 128, stdout=b"", stderr=b"")):
                with self.assertRaises(rework_extra.NotChecked):
                    rework_extra.default_main_tip(git_dir=d)
            for exc in (FileNotFoundError("/secret"), OSError("x"), subprocess.TimeoutExpired(["git"], 30)):
                with mock.patch.object(rework_extra.subprocess, "run", side_effect=exc):
                    with self.assertRaises(rework_extra.NotChecked) as c:
                        rework_extra.default_main_tip(git_dir=d)
                self.assertIn(type(exc).__name__, str(c.exception))
                self.assertNotIn("secret", str(c.exception))
            with self.assertRaises(rework_extra.NotChecked) as c:
                rework_extra.default_main_tip(git_dir="/nonexistent/none.git")
            self.assertIn("mirror dir not wired", str(c.exception))

    def test_a_renamed_file_lists_the_old_and_the_new_path(self):
        """Romanoff Q5 (WO-M41879): both git diff commands pass --no-renames, so a rename lists the old and the new path (two dots and three dots)."""
        def git(*a, cwd=None, env=None):
            p = subprocess.run(["git"] + list(a), cwd=cwd, capture_output=True, text=True, env=env)
            self.assertEqual(p.returncode, 0, p.stderr)
            return p.stdout.strip()
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, HOME=d, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
            work, bare = os.path.join(d, "w"), os.path.join(d, "mirror", "insyncalan__bifrost-2.0.git")
            os.makedirs(work)
            git("init", "-q", cwd=work, env=env)
            with open(os.path.join(work, "old_name.py"), "w") as f:
                f.write("same text\n" * 20)
            git("add", "-A", cwd=work, env=env)
            git("commit", "-qm", "one", cwd=work, env=env)
            first = git("rev-parse", "HEAD", cwd=work, env=env)
            git("mv", "old_name.py", "new_name.py", cwd=work, env=env)
            git("commit", "-qm", "two", cwd=work, env=env)
            second = git("rev-parse", "HEAD", cwd=work, env=env)
            git("clone", "-q", "--bare", work, bare, env=env)
            self.assertEqual(sorted(rework_extra.default_diff_names(first, second, git_dir=bare)), ["new_name.py", "old_name.py"])
            self.assertEqual(sorted(rework_extra.default_diff_names(first, second, git_dir=bare, dots=3)), ["new_name.py", "old_name.py"])

    def test_main_with_the_real_defaults_reads_the_mirror_by_keyword_dots(self):
        """Parker B1: main() with the REAL default_diff_names and default_main_tip against a temp bare mirror (DUME_MIRROR) holding refs/mirror/heads/main: pr_files is the three-dot diff, never 'mirror dir not wired'."""
        def git(*a, cwd=None, env=None):
            p = subprocess.run(["git"] + list(a), cwd=cwd, capture_output=True, text=True, env=env)
            self.assertEqual(p.returncode, 0, p.stderr)
            return p.stdout.strip()

        def put(work, name, text):
            with open(os.path.join(work, name), "w") as f:
                f.write(text)
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, HOME=d, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
            work, mirror = os.path.join(d, "w"), os.path.join(d, "mirror")
            bare = os.path.join(mirror, "insyncalan__bifrost-2.0.git")
            os.makedirs(work)
            git("init", "-q", "-b", "main", cwd=work, env=env)
            put(work, "base.py", "base one\n" * 20)
            git("add", "-A", cwd=work, env=env)
            git("commit", "-qm", "base", cwd=work, env=env)
            git("checkout", "-q", "-b", "feat", cwd=work, env=env)
            put(work, "feat.py", "feature text\n" * 20)
            git("add", "-A", cwd=work, env=env)
            git("commit", "-qm", "failed head", cwd=work, env=env)
            failed = git("rev-parse", "HEAD", cwd=work, env=env)
            put(work, "fix.py", "fix text, different\n" * 20)
            git("add", "-A", cwd=work, env=env)
            git("commit", "-qm", "fixed head", cwd=work, env=env)
            fixed = git("rev-parse", "HEAD", cwd=work, env=env)
            git("checkout", "-q", "main", cwd=work, env=env)
            put(work, "later.py", "main moved on, other text\n" * 20)
            git("add", "-A", cwd=work, env=env)
            git("commit", "-qm", "main moves", cwd=work, env=env)
            tip = git("rev-parse", "HEAD", cwd=work, env=env)
            git("clone", "-q", "--bare", work, bare, env=env)
            git("fetch", "-q", work, "feat", env=env, cwd=bare)
            git("update-ref", "refs/mirror/heads/main", tip, cwd=bare, env=env)
            jobs, outp = os.path.join(d, "jobs.json"), os.path.join(d, "extra.json")
            with open(jobs, "w") as f:
                json.dump({"T1": {"pr": 7, "failed_head": failed, "fixed_head": fixed}}, f)
            body = "Built by: Stark.\n\n" + "".join("%s: %s\n" % (n, fixed) for n in NAMES)
            old = os.environ.get("DUME_MIRROR")
            os.environ["DUME_MIRROR"] = mirror
            try:
                lines = []
                rc = rework_extra.main(["--jobs", jobs, "--out", outp], None, None, lines.append, body_reader=lambda n: stored(body))
            finally:
                if old is None:
                    del os.environ["DUME_MIRROR"]
                else:
                    os.environ["DUME_MIRROR"] = old
            self.assertEqual((rc, lines), (0, ["rework-extra entries=1 not_checked=0 written=%s" % os.path.abspath(outp)]))
            with open(outp) as f:
                got = json.load(f)
            self.assertEqual(got["T1"]["pr_files"], ["feat.py"])      # three dots: main's later.py is not listed
            self.assertEqual(got["T1"]["fix_files"], ["fix.py"])

    def test_honesty_check_passes_on_the_branch(self):
        names = sorted(n for n in dir(Extra) if n.startswith("test_"))
        self.assertEqual(names, [
            "test_a_proof_sha_that_is_not_the_fixed_head_fails_the_ticket_in_rework_py",
            "test_a_renamed_file_lists_the_old_and_the_new_path",
            "test_an_unread_source_is_not_checked",
            "test_fix_files_come_from_the_diff_of_the_fixed_head",
            "test_honesty_check_passes_on_the_branch",
            "test_main_with_the_real_defaults_reads_the_mirror_by_keyword_dots",
            "test_pr_files_and_fix_files_come_from_the_real_git_diffs_in_a_bare_repo_after_main_moved",
            "test_pr_files_come_from_the_diff_of_the_failed_head",
            "test_proofs_come_from_the_pr_body_lines_on_the_fixed_head",
            "test_reads_only_the_dume_store_and_writes_atomically",
            "test_the_default_diff_returns_unquoted_non_ascii_and_spaced_names",
            "test_the_default_diff_runs_git_in_a_bare_repo_with_two_shas",
            "test_the_default_diff_turns_a_git_failure_a_timeout_and_bad_bytes_into_not_checked",
            "test_the_main_tip_is_read_from_the_mirror_and_a_bad_one_is_not_checked",
            "test_the_module_source_has_no_gh_or_subprocess_call",
        ])
        with open(__file__) as f:
            self.assertNotRegex(f.read(), r"@unittest\.(skip|expectedFailure)|\.skipTest\(")

        def ok(ref):
            return subprocess.run(["git", "rev-parse", "--verify", "-q", ref + "^{commit}"], cwd=ROOT, capture_output=True).returncode == 0
        base = next((r for r in ("origin/main", "main", "HEAD^") if ok(r)), None)
        if base is None:
            return
        p = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "honesty_check.py"), "--base", base, "--head", "HEAD", "--repo", ROOT], capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()
