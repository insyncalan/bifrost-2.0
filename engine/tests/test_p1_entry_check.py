"""P1 (plan R4, ticket 1803): the entry-facts gatherer reads the four facts of the ticket itself (named tests, lint, the REVIEW stamp on the exact body hash, files already on main) and the entry check
fails each missing one with its own reason. The gatherer's facts.json goes straight into entry_check: a fact not gathered would read "not checked", so each test also shows the good case does not fail."""
import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest

from bifrost import entry_check, entry_facts as ef, ready

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@x"]
OLD_TEST = "engine/tests/test_old.py"
NEW_TEST = "engine/tests/test_p1_new.py"


def sh(*a, cwd):
    return subprocess.run(list(a), cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def body(size="S", test="engine/tests/test_p1_new.py::T::t%d"):
    cases = "\n".join("%d. case %d (NEW) | test: %s" % (i, i, test % i if "%d" in test else test) for i in range(1, 6))
    return "Ticket text with `engine/bifrost/a.py`.\n\n## Five items\nSize: %s\nSplit: one piece\nRisk: data\nTest cases:\n%s\n" % (size, cases)


class Facts(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.repo = os.path.join(self.d, "w")
        sh("git", "init", "-q", "-b", "main", self.repo, cwd=self.d)
        for p in ("engine/bifrost/a.py", OLD_TEST):
            os.makedirs(os.path.dirname(os.path.join(self.repo, p)), exist_ok=True)
            open(os.path.join(self.repo, p), "w").write("x = 1\n")
        sh("git", "add", ".", cwd=self.repo)
        sh(*GIT, "commit", "-qm", "m", cwd=self.repo)
        sh("git", "update-ref", "refs/remotes/origin/main", "HEAD", cwd=self.repo)
        self.out = os.path.join(self.d, "out")

    def check(self, text, stamp="own"):
        """Gather the facts of ticket 1803 from `text` (stamp: "own" = a stamp on the body's own hash, None = no stamp for the ticket, else the hash the stamp names), then run the entry check."""
        bodies = os.path.join(self.d, "bodies.json")
        stamps = os.path.join(self.d, "stamps.json")
        json.dump({"1803": text}, open(bodies, "w"))
        json.dump({} if stamp is None else {"1803": ready.five_items_hash(text) if stamp == "own" else stamp}, open(stamps, "w"))
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            ef.main(["--repo", self.repo, "--ledger", os.path.join(self.d, "none.sqlite"), "--ticket", "1803", "--out", self.out, "--ts", "30-11-2026 10:00",
                     "--bodies", bodies, "--stamps", stamps])
        facts = json.load(open(os.path.join(self.out, "1803", "facts.json")))
        got = entry_check.entry_check(facts)
        self.got = got
        return {x["check"]: x["why"] for x in got["failing"]}

    def test_missing_named_tests_fail_entry_with_their_own_reason(self):
        self.assertEqual(self.check(body(test="no name given")).get("named_tests"), "the ticket names no tests")
        self.assertNotIn("named_tests", self.check(body()))

    def test_failing_lint_fails_entry_with_its_own_reason(self):
        self.assertEqual(self.check(body(size="XXL")).get("lint"), "the ready lint failed: SIZE")
        self.assertNotIn("lint", self.check(body()))

    def test_a_stale_stamp_fails_entry_with_its_own_reason(self):
        self.assertEqual(self.check(body(), stamp="0" * 64).get("review_stamp"), "the REVIEW stamp is stale (the body changed after it)")
        self.assertEqual(self.check(body(), stamp=None).get("review_stamp"), "no REVIEW stamp")
        self.assertNotIn("review_stamp", self.check(body()))

    def test_files_already_on_main_fail_entry_with_their_own_reason(self):
        self.assertEqual(self.check(body(test=OLD_TEST + "::T::t")).get("files_on_main"), "already on main: " + OLD_TEST)
        self.assertNotIn("files_on_main", self.check(body()))

    def test_a_ticket_with_all_four_facts_good_passes_entry(self):
        """The four facts of 1803 (lint, named tests, stamp on the exact hash, files not on main) are all good: none of them is in the failing list. The other checks of the entry (pickup, claim, queue, clash) need facts this gatherer does not read here, so they stay failing and are not part of this test."""
        failing = self.check(body())
        for fact in ("lint", "named_tests", "review_stamp", "files_on_main"):
            self.assertNotIn(fact, failing)
        self.assertEqual(entry_check.digest_lines("1803", self.got), [])

    def test_digest_line_for_each_blocking_fact_is_exact(self):
        want = "ENTRY BLOCKED 1803: %s not checked or failed"
        self.check(body(test="no name given"))
        self.assertEqual(entry_check.digest_lines("1803", self.got), [want % "lint", want % "named tests"])    # the ready lint also fails a case with no test name
        self.check(body(size="XXL"))
        self.assertEqual(entry_check.digest_lines("1803", self.got), [want % "lint"])
        self.check(body(), stamp="0" * 64)
        self.assertEqual(entry_check.digest_lines("1803", self.got), [want % "stamp on exact hash"])
        self.check(body(test=OLD_TEST + "::T::t"))
        self.assertEqual(entry_check.digest_lines("1803", self.got), [want % "files on main"])

    def test_a_passing_entry_yields_no_digest_line(self):
        self.check(body())
        self.assertEqual(entry_check.digest_lines("1803", self.got), [])


if __name__ == "__main__":
    unittest.main()
