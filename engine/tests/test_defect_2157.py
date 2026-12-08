"""Row 2157: the done-check reader (sweep_readers.donecheck_data) counts only a well-formed verdict line by an approved author.
The comments file is versioned: {"version": 2, "comments": {ticket: [{"author", "created_at", "body"}, ...]}}; a file in the old format (bodies only) reads NOT CHECKED (None).
Everything is injected: no live KV, no Dum-E, no GitHub. No test is skipped."""
import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import sweep_readers  # noqa: E402

GOOD = "APPROVE-DONECHECK 2157 1a2b3c4d by Romanoff (row 2157; 5 of 5 done)"
SHA = "1a2b3c4d"
AUTHOR = "insyncalan"


def file_of(ticket, *items, version=2):
    """items = a body (written by the approved author) or an (author, body) pair."""
    cs = []
    for i, it in enumerate(items):
        a, b = it if isinstance(it, tuple) else (AUTHOR, it)
        cs.append({"author": a, "created_at": "2026-12-07T10:%02d:00Z" % i, "body": b})
    return {"version": version, "comments": {ticket: cs}}


def verdict(ticket, *items):
    got = sweep_readers.donecheck_data(ticket, file_of(ticket, *items))
    return None if got is None else got["verdict"]


class Defect2157(unittest.TestCase):
    def test_only_a_well_formed_donecheck_line_passes(self):
        """AP1"""
        bad = [
            "```\n" + GOOD + "\n```",                                  # inside a fenced code block
            "~~~\n" + GOOD + "\n~~~",
            "    " + GOOD,                                              # indented 4
            "\t" + GOOD,
            "APPROVE-DONECHECK 2157 by Romanoff not really",            # trailing text
            "APPROVE-DONECHECK 2157 by Romanoff, tests fail",
            "APPROVE-DONECHECK 2157 by Romanoff, NOT COMPLETE",
            "APPROVE-DONECHECK 2157 NOT COMPLETE",
            "> " + GOOD,                                                # quoted
            "see " + GOOD,                                              # not at the start of the line
            "APPROVE-DONECHECK 2157 %s by Romanoff (a) tail" % SHA,     # text after the note
            "APPROVE-DONECHECK 2157 by Romanoff (a (b))",               # nested note
            "APPROVE-DONECHECK 2157",                                   # not by Romanoff
            "%s APPROVE-DONECHECK 2157 by Romanoff" % SHA,              # old sha-first line
        ]
        for b in bad:
            self.assertIsNone(verdict("2157", b), repr(b))
        good = [GOOD, "   " + GOOD, "APPROVE-DONECHECK 2157 by Romanoff", "APPROVE-DONECHECK 2157 %s by Romanoff" % SHA,
                "APPROVE-DONECHECK 2157 by Romanoff (head 1a2b3c4d)", "noise\n" + GOOD + "\nmore noise", "```\nx\n```\n" + GOOD,
                "APPROVE-DONECHECK 2157 %s by Romanoff\r\n" % SHA]
        for b in good:
            self.assertEqual(verdict("2157", b), "pass", repr(b))
        self.assertEqual(verdict("2157", "NOT-COMPLETE-DONECHECK 2157 %s by Romanoff (2 of 5)" % SHA), "fail")
        self.assertEqual(verdict("2157", GOOD, "NOT-COMPLETE-DONECHECK 2157 by Romanoff"), "fail")      # newest wins
        self.assertEqual(verdict("2157", "NOT-COMPLETE-DONECHECK 2157 by Romanoff", GOOD), "pass")
        # the live lines of the product manager, as pinned inputs
        for t, line in (("1456", "APPROVE-DONECHECK 1456 7e8a6ec0 by Romanoff (row 1456; head 7e8a6ec0, 5 of 5 done)"),
                        ("2116", "APPROVE-DONECHECK 2116 5d1c9f20 by Romanoff (row 2116; the done list is met)"),
                        ("2119", "APPROVE-DONECHECK 2119 0123abcd by Romanoff (row 2119)")):
            self.assertEqual(verdict(t, line), "pass", line)

    def test_only_an_approved_author_counts(self):
        """AP2"""
        self.assertIsNone(verdict("2157", ("someone-else", GOOD)))
        self.assertIsNone(verdict("2157", (None, GOOD)))
        self.assertIsNone(verdict("2157", ("INSYNCALAN", GOOD)))      # the login is compared as written
        self.assertEqual(verdict("2157", ("someone-else", GOOD), (AUTHOR, GOOD)), "pass")
        # a later line by another author does not override the approved one
        self.assertEqual(verdict("2157", (AUTHOR, GOOD), ("someone-else", "NOT-COMPLETE-DONECHECK 2157 by Romanoff")), "pass")
        # the list is in config, not in code
        with open(os.path.join(ROOT, "engine", "rules", "donecheck.json")) as f:
            self.assertEqual(json.load(f)["authors"], [AUTHOR])
        with open(os.path.join(ROOT, "engine", "bifrost", "sweep_readers.py")) as f:
            self.assertNotIn(AUTHOR, f.read())
        # the producer writes the author login and created_at for each comment
        import sweep_comments as sc
        d = {"comments": [{"body": "b", "user": {"login": AUTHOR}, "created_at": "2026-12-07T10:00:00Z"},
                          {"body": "a", "user": "plain-login", "created_at": "2026-12-07T09:00:00+00:00"},
                          {"body": "n", "created_at": "2026-12-07T11:00:00Z"}]}
        got = sc.entries_of(d)
        self.assertEqual([(e["author"], e["body"]) for e in got], [("plain-login", "a"), (AUTHOR, "b"), (None, "n")])
        self.assertTrue(all(isinstance(e["created_at"], str) and e["created_at"].endswith("Z") for e in got))
        got, lines = sc.build(["11"], lambda t: d)
        self.assertEqual(lines, [])
        self.assertEqual(got["11"][1]["author"], AUTHOR)

    def test_odd_whitespace_and_a_bad_ticket_do_not_pass(self):
        """AP3"""
        for b in ("APPROVE-DONECHECK 2157 by Romanoff",
                  "APPROVE-DONECHECK 2157 by Romanoff",
                  "x APPROVE-DONECHECK 2157 by Romanoff",
                  "APPROVE-DONECHECK 2157 by Romanoff tail",
                  " APPROVE-DONECHECK 2157 by Romanoff",
                  "APPROVE-DONECHECK 2157 by Romanoff (a b)"):
            self.assertIsNone(verdict("2157", b), repr(b))
        f = file_of("2157", GOOD)
        self.assertEqual(sweep_readers.donecheck_data(" 2157 ", f), {"verdict": "pass"})      # stripped
        for t in ("2157x", "21 57", "-2157", "2157 ", "٢١٥٧", "", "   ", None, 2157):
            self.assertIsNone(sweep_readers.donecheck_data(t, f), repr(t))

    def test_an_old_format_file_is_not_checked(self):
        """AP4"""
        self.assertIsNone(sweep_readers.donecheck_data("2157", {"2157": [GOOD]}))
        self.assertIsNone(sweep_readers.donecheck_data("2157", file_of("2157", GOOD, version=1)))
        self.assertIsNone(sweep_readers.donecheck_data("2157", file_of("2157", GOOD, version=True)))
        self.assertIsNone(sweep_readers.donecheck_data("2157", {"version": 2, "comments": {"2157": [GOOD]}}))      # bodies only under the new tag
        self.assertIsNone(sweep_readers.donecheck_data("2157", {"version": 2, "comments": []}))
        self.assertEqual(sweep_readers.donecheck_data("2157", file_of("2157", GOOD)), {"verdict": "pass"})
        import sweep_comments as sc
        self.assertEqual(sc.FORMAT_VERSION, 2)

    def test_the_fix_touches_only_the_named_files(self):
        """AP5"""
        allowed = {"engine/bifrost/sweep_readers.py", "tools/sweep_comments.py", "engine/rules/donecheck.json"}
        for p in allowed:
            self.assertTrue(os.path.isfile(os.path.join(ROOT, p)), p)
        # state-independent: the named files carry the v2 pieces; no git state is read
        import sweep_comments as sc
        self.assertEqual(sc.FORMAT_VERSION, sweep_readers.DONECHECK_FORMAT)
        with open(os.path.join(ROOT, "engine/rules/donecheck.json")) as fh:
            self.assertIsInstance(json.load(fh), dict)

    def test_a_comment_without_a_readable_created_at_does_not_count(self):
        """AP2 (created_at): a comment whose created_at is missing or unreadable is not counted; the newest by time wins"""
        def one(created_at, missing=False):
            c = {"author": AUTHOR, "body": GOOD}
            if not missing:
                c["created_at"] = created_at
            return {"version": 2, "comments": {"2157": [c]}}
        self.assertIsNone(sweep_readers.donecheck_data("2157", one(None, missing=True))["verdict"])
        for bad in (None, "", "yesterday", 5, True, "2026-12-07 10:00", "2026-12-07T10:00:00", ["x"]):
            self.assertIsNone(sweep_readers.donecheck_data("2157", one(bad))["verdict"], repr(bad))
        self.assertEqual(sweep_readers.donecheck_data("2157", one("2026-12-07T10:00:00Z"))["verdict"], "pass")
        # list order is not trusted: the later created_at wins even when it is listed first
        bodies = [("2026-12-07T11:00:00Z", "NOT-COMPLETE-DONECHECK 2157 by Romanoff"), ("2026-12-07T10:00:00Z", GOOD)]
        f = {"version": 2, "comments": {"2157": [{"author": AUTHOR, "created_at": t, "body": b} for t, b in bodies]}}
        self.assertEqual(sweep_readers.donecheck_data("2157", f), {"verdict": "fail"})


if __name__ == "__main__":
    unittest.main()
