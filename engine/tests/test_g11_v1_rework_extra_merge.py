"""Row 1985 (follow-up of row 1982, Parker M1 on #783): fix_files of tools/rework_extra.py leave out files that came only from a merge of main into the PR branch.
The fix list (two dots, failed head to fixed head) is cut to the paths of the PR's own lists: the failed-head list and the fixed-head list (three dots from the main tip). A path in neither came from main.
Real git in a temp bare repo for the merge case; fakes for the rest. Nothing here starts GitHub, Dum-E, the KV or the ledger."""
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import rework_extra  # noqa: E402
from bifrost import rework  # noqa: E402

FAILED = "a" * 40
FIXED = "b" * 40
TIP = "c" * 40
GOOD = "honesty: %s\nnamed_tests: %s\naffected_tests: %s\n" % ((FIXED,) * 3)
JOB = {"pr": 7, "failed_head": FAILED, "fixed_head": FIXED}


def reader(n):
    return {"body": GOOD, "head_sha": FIXED}


def fakes(pr_failed, pr_fixed, two_dots):
    def dn(a, b, dots=2):
        if dots == 2:
            return list(two_dots)
        return list(pr_failed if b == FAILED else pr_fixed)
    return dn, (lambda: TIP)


class Merge(unittest.TestCase):
    def test_fix_files_leave_out_files_that_came_only_from_a_merge_of_main(self):
        dn, tip = fakes(["feat.py"], ["feat.py"], ["feat.py", "later.py", "other_main.py"])
        e = rework_extra.extra_entry(reader, dn, tip, "T", JOB)
        self.assertEqual(e["extra"]["fix_files"], ["feat.py"])
        self.assertEqual(e["extra"]["pr_files"], ["feat.py"])

    def test_a_merge_of_main_does_not_refuse_a_good_fix(self):
        def git(*a, cwd=None, env=None):
            p = subprocess.run(["git"] + list(a), cwd=cwd, capture_output=True, text=True, env=env)
            self.assertEqual(p.returncode, 0, p.stderr)
            return p.stdout.strip()

        def put(work, name, text):
            with open(os.path.join(work, name), "w") as f:
                f.write(text)
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, HOME=d, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
            work, bare = os.path.join(d, "w"), os.path.join(d, "mirror", "insyncalan__bifrost-2.0.git")
            os.makedirs(work)
            git("init", "-q", "-b", "main", cwd=work, env=env)
            put(work, "keep.py", "keep one\nkeep two\n")
            git("add", "-A", cwd=work, env=env)
            git("commit", "-qm", "base", cwd=work, env=env)
            git("checkout", "-q", "-b", "feat", cwd=work, env=env)
            put(work, "feat.py", "feature first version of the file\n")
            git("add", "-A", cwd=work, env=env)
            git("commit", "-qm", "failed", cwd=work, env=env)
            failed = git("rev-parse", "HEAD", cwd=work, env=env)
            git("checkout", "-q", "main", cwd=work, env=env)
            put(work, "later.py", "a file that only main got, with its own text\n")
            git("add", "-A", cwd=work, env=env)
            git("commit", "-qm", "main moved", cwd=work, env=env)
            tip = git("rev-parse", "HEAD", cwd=work, env=env)
            git("checkout", "-q", "feat", cwd=work, env=env)
            git("merge", "-q", "--no-edit", "main", cwd=work, env=env)      # the fix merges main into the branch ...
            put(work, "feat.py", "feature second version of the file, fixed\n")      # ... and changes one PR file
            git("add", "-A", cwd=work, env=env)
            git("commit", "-qm", "fixed", cwd=work, env=env)
            fixed = git("rev-parse", "HEAD", cwd=work, env=env)
            git("clone", "-q", "--bare", work, bare, env=env)
            git("--git-dir=" + bare, "update-ref", "refs/mirror/heads/main", tip, env=env)
            dn = lambda a, b, dots=2: rework_extra.default_diff_names(a, b, git_dir=bare, dots=dots)      # noqa: E731
            mt = lambda: rework_extra.default_main_tip(git_dir=bare)      # noqa: E731
            self.assertEqual(sorted(dn(failed, fixed)), ["feat.py", "later.py"])      # the old two-dot list: main's file is in it
            job = {"pr": 7, "failed_head": failed, "fixed_head": fixed}
            rd = lambda n: {"body": "honesty: %s\nnamed_tests: %s\naffected_tests: %s\n" % ((fixed,) * 3), "head_sha": fixed}      # noqa: E731
            e = rework_extra.extra_entry(rd, dn, mt, "T", job)["extra"]
            self.assertEqual(e["fix_files"], ["feat.py"])      # 1 file
            ev = rework.submit("T", failed, fixed, e["pr_files"], e["fix_files"], {n: fixed for n in rework_extra.NAMES}, fixed)
            self.assertNotIn("file not in the PR", str(ev))      # 0 refusals for the main files
            self.assertNotIn("later.py", str(ev))

    def test_a_fix_without_a_merge_is_unchanged(self):
        dn, tip = fakes(["a.py", "b.py"], ["a.py", "b.py", "c.py"], ["a.py", "c.py"])
        self.assertEqual(rework_extra.extra_entry(reader, dn, tip, "T", JOB)["extra"]["fix_files"], ["a.py", "c.py"])      # the two-dot list as before
        dn, tip = fakes(["a.py", "b.py"], ["a.py"], ["b.py"])      # the fix put b.py back to main's text: it is still a PR file of the failed head
        self.assertEqual(rework_extra.extra_entry(reader, dn, tip, "T", JOB)["extra"]["fix_files"], ["b.py"])

    def test_an_unfetchable_sha_is_not_checked(self):
        def nc(*a, **k):
            raise rework_extra.NotChecked("sha not in the mirror")
        dn_ok, tip = fakes(["a.py"], ["a.py"], ["a.py"])
        dn_fixed_missing = lambda a, b, dots=2: nc() if (dots == 3 and b == FIXED) else dn_ok(a, b, dots)      # noqa: E731
        e = rework_extra.extra_entry(reader, dn_fixed_missing, tip, "T", JOB)
        self.assertNotIn("extra", e)
        self.assertEqual(len(e["not_checked"]), 1)      # 1 NOT CHECKED line, no empty list
        self.assertTrue(e["not_checked"][0].startswith("fix_files:"), e)
        for bad_tip in (nc, lambda: "zz"):
            e = rework_extra.extra_entry(reader, dn_ok, bad_tip, "T", JOB)
            self.assertNotIn("extra", e)
        dn_only_main = lambda a, b, dots=2: ["later.py"] if dots == 2 else ["a.py"]      # noqa: E731
        e = rework_extra.extra_entry(reader, dn_only_main, tip, "T", JOB)      # a fix list of only main's files is an empty list: NOT CHECKED, never []
        self.assertNotIn("extra", e)
        self.assertTrue(any(w.startswith("fix_files:") for w in e["not_checked"]), e)

    def test_honesty_check_passes_on_the_branch(self):
        for path in (__file__, os.path.join(ROOT, "tools", "rework_extra.py")):
            with open(path) as f:
                body = "\n".join(l for l in f.read().splitlines() if not l.lstrip().startswith("#"))
            self.assertIsNone(re.search(r"@unittest\.(skip|expectedFailure)|\bskipTest\(|\bxfail\b", body), path)
        with open(__file__) as f:
            self.assertEqual(len(re.findall(r"(?m)^    def test_", f.read())), 5)


if __name__ == "__main__":
    unittest.main()
