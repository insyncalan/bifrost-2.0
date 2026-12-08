"""Row 2243: the stored-diff reader (engine/bifrost/pr_ranges.py) and file_clash comparing the changed ranges of an open pull request. Plain dicts and strings: no git, no network, no live store."""
import os
import socket
import subprocess
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import pr_ranges  # noqa: E402
from bifrost.entry_check import entry_check  # noqa: E402

A, B = "engine/bifrost/a.py", "engine/bifrost/b.py"
HEAD = "a" * 40


def block(name, hunks, old=None):
    t = "diff --git a/%s b/%s\nindex 1..2 100644\n--- a/%s\n+++ b/%s\n" % (old or name, name, old or name, name)
    return t + "".join(hunks)


H1 = "@@ -10,3 +10,4 @@ def f():\n ctx\n-old\n+new1\n+new2\n ctx2\n"      # new lines 11-12
H2 = "@@ -50,2 +51,2 @@\n ctx\n-x\n+y\n"      # new line 52
H3 = "@@ -5,2 +5,3 @@\n a\n+added\n b\n"      # new line 6
GOOD = block(A, [H1, H2]) + block(B, [H3])


def doc(body=GOOD, files=(A, B), **kw):
    d = {"body": body, "comments": [{"filename": f, "status": "modified", "has_patch": True} for f in files], "head_sha": HEAD, "fetched_at": "2026-12-07T10:00:00Z", "pr_updated_at": "2026-12-07T09:00:00Z", "truncated": False}
    d.update(kw)
    return d


def facts(mine, other, **kw):
    f = {"ticket": "1", "files": mine, "busy": [], "open_pr_files": {"9": other}}
    f.update(kw)
    return f


def clash(f):
    return [x for x in entry_check(f)["failing"] if x["check"] == "file_clash"]


def entry(d, files=(A, B), head=HEAD):
    return pr_ranges.with_ranges({"pr": 5, "files": list(files)}, lambda: d, head)


class Defect2243(unittest.TestCase):
    def test_a_stored_diff_becomes_ranges_and_disjoint_ranges_do_not_clash(self):
        got = pr_ranges.parse_prdiff(doc(), HEAD)
        self.assertIsNone(got["why"])
        self.assertEqual(got["ranges"], {A: [(11, 12), (52, 52)], B: [(6, 6)]})
        self.assertEqual(got["whole"], {})
        e, why = entry(doc())
        self.assertIsNone(why)
        self.assertEqual(e["files"], [A, B])      # files stays beside ranges
        self.assertEqual(clash(facts([A + ":20-30"], e)), [])      # disjoint: 0 clashes
        bad = clash(facts([A + ":12-20"], e))      # overlapping: 1 clash naming row, file and overlap
        self.assertEqual(len(bad), 1)
        for s in ("9", A, "lines 12-12"):
            self.assertIn(s, bad[0]["why"])
        self.assertNotIn("hunks NOT CHECKED", bad[0]["why"])

    def test_a_missing_stale_truncated_or_unparsable_diff_is_not_checked(self):
        bad_docs = [
            (None, doc()),
            (doc(fetched_at="2026-12-07T08:00:00Z"), None),
            (doc(truncated=True), None),
            (doc(body="no diff here\n"), None),
        ]
        for d, _ in bad_docs:
            e, why = entry(d)
            self.assertTrue(why.startswith("not checked: "), why)
            self.assertNotIn("ranges", e)
            bad = clash(facts([A + ":20-30"], e))      # whole-file compare stays: the shared file is a clash
            self.assertEqual(len(bad), 1)
            self.assertIn("hunks NOT CHECKED", bad[0]["why"])
        e, why = entry(doc(), head="b" * 40)      # head_sha is not the PR head
        self.assertIn("stale", why)
        cut = doc(body=block(A, ["@@ -1,5 +1,5 @@\n a\n-b\n+c\n"]), files=(A,))      # a cut hunk: that file stays whole
        got = pr_ranges.parse_prdiff(cut, HEAD)
        self.assertEqual((got["ranges"], list(got["whole"])), ({}, [A]))
        e, _ = entry(cut, files=(A,))
        self.assertEqual(len(clash(facts([A + ":20-30"], e))), 1)

    def test_a_10_mb_diff_is_not_checked_and_not_parsed(self):
        big = "diff --git a/x b/x\n" + "+" * (10 * 1024 * 1024)
        with mock.patch.object(pr_ranges, "_hunks", side_effect=AssertionError("parsed")), mock.patch.object(pr_ranges, "_header", side_effect=AssertionError("parsed")):
            got = pr_ranges.parse_prdiff(doc(body=big), HEAD)
        self.assertIn("too large", got["why"])
        self.assertEqual((got["ranges"], got["whole"]), ({}, {}))

    def test_hostile_hunk_headers_are_not_checked(self):
        heads = ["@@ -1,99999999999999999999 +5,99999999999999999999 @@", "@@ -1,2 +-5,3 @@", "@@ -0,3 +1,3 @@", "@@ -9,1 +5,-3 @@", "@@ -1,5 +1,5 @@"]
        for h in heads:
            body = block(A, [h + "\n a\n-b\n+c\n"])      # the last one: counts 5, 3 lines follow
            got = pr_ranges.parse_prdiff(doc(body=body, files=(A,)), HEAD)
            self.assertEqual(got["ranges"], {}, h)
            self.assertIn(A, got["whole"], h)
            e, _ = entry(doc(body=body, files=(A,)), files=(A,))
            self.assertEqual(len(clash(facts([A + ":20-30"], e))), 1, h)

    def test_binary_and_rename_stay_whole_file(self):
        body = block("img.png", []) + "Binary files a/img.png and b/img.png differ\n" + block("new.py", [], old="old.py") + "rename from old.py\nrename to new.py\n"
        d = doc(body=body, files=("img.png", "new.py"))
        d["comments"][0]["has_patch"] = False
        d["comments"][1].update(status="renamed", previous_filename="old.py")
        got = pr_ranges.parse_prdiff(d, HEAD)
        self.assertEqual(got["ranges"], {})
        self.assertEqual(sorted(got["whole"]), ["img.png", "new.py", "old.py"])      # 3 names whole-file
        e, why = entry(d, files=("img.png", "new.py"))
        self.assertIsNone(why)
        for name in ("img.png", "new.py", "old.py"):
            self.assertEqual(len(clash(facts([name + ":3-4"], e))), 1, name)

    def test_non_str_input_is_not_checked_and_crlf_parses(self):
        for d in (None, 7, [], doc(body=7), doc(body=None), doc(comments="x"), doc(comments=[{"filename": 3}])):
            got = pr_ranges.parse_prdiff(d, HEAD)
            self.assertTrue(got["why"].startswith("not checked: "), d)
            self.assertEqual(got["ranges"], {})
        lf = pr_ranges.parse_prdiff(doc(), HEAD)
        self.assertEqual(pr_ranges.parse_prdiff(doc(body=GOOD.replace("\n", "\r\n")), HEAD), lf)
        self.assertEqual(pr_ranges.parse_prdiff(doc(body=GOOD.rstrip("\n")), HEAD), lf)      # no final newline

    def test_a_failed_read_keeps_the_old_state(self):
        old = {"pr": 5, "files": [A, B]}
        for read in (lambda: (_ for _ in ()).throw(OSError("x")), lambda: None, lambda: "text"):
            new, why = pr_ranges.with_ranges(dict(old), read, HEAD)
            self.assertEqual(new, old)
            self.assertTrue(why.startswith("not checked: "))
        self.assertEqual(old, {"pr": 5, "files": [A, B]})

    def test_an_unreadable_head_or_time_is_not_checked(self):
        """AP2: an unreadable time or head is NOT CHECKED, never a pass (the staleness test does not fail open)."""
        nopu = doc()
        del nopu["pr_updated_at"]
        nofa = doc()
        del nofa["fetched_at"]
        nohs = doc()
        del nohs["head_sha"]
        cases = [("pr_head None", doc(), None), ("pr_head not a str", doc(), 5), ("pr_updated_at missing", nopu, HEAD), ("pr_updated_at None", doc(pr_updated_at=None), HEAD),
                 ("pr_updated_at not a time", doc(pr_updated_at="soon"), HEAD), ("short date", doc(pr_updated_at="2026-12-8", fetched_at="2026-12-08T10:00:00Z"), HEAD),
                 ("fetched_at missing", nofa, HEAD), ("fetched_at None", doc(fetched_at=None), HEAD), ("fetched_at not a time", doc(fetched_at="2026-12-08"), HEAD),
                 ("head_sha missing", nohs, HEAD), ("head_sha None", doc(head_sha=None), HEAD)]
        for name, d, ph in cases:
            got = pr_ranges.parse_prdiff(d, ph)
            self.assertEqual((name, got["ranges"], got["whole"]), (name, {}, {}))
            self.assertTrue((got["why"] or "").startswith("not checked: "), name)
            e, why = pr_ranges.with_ranges({"pr": 5, "files": [A, B]}, lambda d=d: d, ph)
            self.assertTrue(why.startswith("not checked: "), name)
            self.assertNotIn("ranges", e)
            self.assertEqual(len(clash(facts([A + ":20-30"], e))), 1, name)      # whole-file compare stays
        self.assertIsNone(pr_ranges.parse_prdiff(doc(fetched_at="2026-12-07T09:00:00Z"), HEAD)["why"])      # equal times still read

    def test_the_reader_reads_the_stored_doc_only(self):
        with mock.patch.object(socket, "socket", side_effect=AssertionError("network")), mock.patch.object(subprocess, "Popen", side_effect=AssertionError("subprocess")), mock.patch.object(subprocess, "run", side_effect=AssertionError("subprocess")), \
                mock.patch("builtins.open", side_effect=AssertionError("file")):
            e, why = entry(doc())
        self.assertIsNone(why)
        self.assertIn(A, e["ranges"])


if __name__ == "__main__":
    unittest.main()
