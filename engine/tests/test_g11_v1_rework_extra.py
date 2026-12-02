"""Row 1982 part (b): the PROOFS reader of the rework --extra file (tools/rework_extra.py). Fakes only: no live dume, KV, GitHub or clock.
Part (a) (the files, the atomic out-file write and the summary line) is NOT in this part: test_reads_only_the_dume_store_and_writes_atomically pins only the read side here."""
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import rework_extra  # noqa: E402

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
        self.assertIn("named_tests", self.nc(GOOD.replace("named_tests: " + HEAD, "named_tests: " + OTHER)))      # not the fixed head
        self.assertIn("duplicate", self.nc(GOOD + "affected_tests: %s\n" % OTHER).lower())
        self.assertIn("honesty", self.nc(GOOD.replace("honesty:", "Honesty:")))      # names are case-sensitive
        self.assertIn("fixed head", self.nc(GOOD, OTHER[:10]))

    def test_an_unread_source_is_not_checked(self):
        def entry(reader):
            return rework_extra.proofs_entry(reader, "T1", 7, HEAD)
        ok = entry(lambda repo_pr: stored())
        self.assertEqual(ok, {"ticket": "T1", "proofs": FULL})
        for reader in (raiser, lambda *a: "text", lambda *a: None, lambda *a: [stored()], lambda *a: {"head_sha": HEAD},
                       lambda *a: stored(body=None), lambda *a: stored(body=5), lambda *a: stored(head=OTHER), lambda *a: stored(head=None),
                       lambda *a: stored(body="no lines")):
            e = entry(reader)
            self.assertEqual(set(e), {"ticket", "not_checked"}, e)
            self.assertTrue(e["not_checked"] and all(isinstance(w, str) and w for w in e["not_checked"]), e)
        self.assertIn("stale", entry(lambda *a: stored(head=OTHER))["not_checked"][0])
        self.assertIn("not wired", rework_extra.proofs_entry(rework_extra.default_reader, "T1", 7, HEAD)["not_checked"][0])
        self.assertIn("not text", self.nc(None))
        self.assertIn("not text", self.nc(b"honesty"))

    def test_reads_only_the_dume_store_and_writes_atomically(self):
        # Part (b) pins the read side only; the atomic out-file write and the summary line are part (a) and are NOT here.
        with open(SRC) as f:
            src = f.read()
        self.assertNotRegex(src, r"(?m)^\s*(import|from)\s+(subprocess|requests|urllib|http|socket|shutil|os)\b")
        self.assertNotRegex(src, r"subprocess|requests\.|urllib|\bgh\s|\bgh\b\(|os\.system|Popen|\bopen\(")
        calls = []

        def reader(repo_pr):
            calls.append(repo_pr)
            return stored()
        rework_extra.proofs_entry(reader, "T1", 7, HEAD)
        self.assertEqual(calls, [7])

    def test_honesty_check_passes_on_the_branch(self):
        names = sorted(n for n in dir(Extra) if n.startswith("test_"))
        self.assertEqual(names, ["test_an_unread_source_is_not_checked", "test_honesty_check_passes_on_the_branch",
                                 "test_proofs_come_from_the_pr_body_lines_on_the_fixed_head", "test_reads_only_the_dume_store_and_writes_atomically"])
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
