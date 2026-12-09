"""Row 2243 gap (done-check NOT-COMPLETE on DoD-5 and DoD-7): the two forms of a binary patch the first PR did not run, and a failed read of the stored doc under no I/O with the old files still compared. Plain dicts: no git, no network, no live store."""
import os
import socket
import subprocess
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
import test_defect_2243 as t  # noqa: E402
from bifrost import pr_ranges  # noqa: E402

PNG = "img.png"
BIN_TEXT = "(no patch: binary file or too large for the API)"
BIN_GIT = "GIT binary patch\nliteral 4\nLcmZQz00000\n\nliteral 0\nHcmV?d00001\n\n"


class Gap(unittest.TestCase):
    def test_both_binary_forms_stay_whole_file_and_are_not_a_pass(self):      # DoD-5: AP5 binary
        for form, text, has_patch in (("no patch text", t.block(PNG, []) + BIN_TEXT + "\n", False), ("GIT binary patch block", t.block(PNG, []) + BIN_GIT, True)):
            d = t.doc(body=text, files=(PNG,))
            d["comments"][0]["has_patch"] = has_patch
            got = pr_ranges.parse_prdiff(d, t.HEAD)
            self.assertIsNone(got["why"], form)
            self.assertEqual((got["ranges"], sorted(got["whole"])), ({}, [PNG]), form)
            e, why = t.entry(d, files=(PNG,))
            self.assertIsNone(why, form)
            self.assertEqual(len(t.clash(t.facts([PNG + ":3-4"], e))), 1, form)      # a clash, not a pass

    def test_a_rename_with_no_hunks_lists_both_names_and_a_range_on_either_clashes(self):      # DoD-5: AP5 rename only
        body = t.block("new.py", [], old="old.py") + "similarity index 100%\nrename from old.py\nrename to new.py\n"
        d = t.doc(body=body, files=("new.py",))
        d["comments"][0].update(status="renamed", previous_filename="old.py")
        got = pr_ranges.parse_prdiff(d, t.HEAD)
        self.assertEqual((got["ranges"], sorted(got["whole"])), ({}, ["new.py", "old.py"]))      # 0 ranges, 2 names whole-file
        e, _ = t.entry(d, files=("new.py",))
        for name in ("new.py", "old.py"):
            self.assertEqual(len(t.clash(t.facts([name + ":1-1"], e))), 1, name)
        self.assertEqual(t.clash(t.facts(["other.py:1-1"], e)), [])      # a third file is not blocked

    def test_a_failed_read_does_no_io_keeps_the_old_files_and_still_clashes(self):      # DoD-7
        old = {"pr": 5, "files": [t.A, t.B]}

        def boom():
            raise OSError("store down")
        reads = [("raises", boom), ("None", lambda: None), ("str", lambda: "text"), ("list", lambda: []), ("int", lambda: 7)]
        with mock.patch.object(socket, "socket", side_effect=AssertionError("network")), mock.patch.object(subprocess, "Popen", side_effect=AssertionError("subprocess")), \
                mock.patch.object(subprocess, "run", side_effect=AssertionError("subprocess")), mock.patch("builtins.open", side_effect=AssertionError("file")):
            for name, read in reads:
                calls = []
                new, why = pr_ranges.with_ranges(dict(old), lambda r=read: calls.append(1) or r(), t.HEAD)
                self.assertEqual(new, old, name)      # old state, no "ranges" invented
                self.assertNotIn("ranges", new, name)
                self.assertEqual(calls, [1], name)      # one read, no retry, no queued request
                self.assertTrue(why.startswith("not checked: "), name)
                self.assertEqual(len(t.clash(t.facts([t.A + ":20-30"], new))), 1, name)      # open_pr_files keeps the file names: the whole-file compare still blocks


if __name__ == "__main__":
    unittest.main()
