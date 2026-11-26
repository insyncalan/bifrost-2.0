"""25-11 13:02 and 13:12, the Head (M21058 (2), M21066 (2)): a tag observed on a native row that has a release is that release's tag: release 1.3.3 takes v1.3.3 and no other (release 1.3.3 with v9.9.9 reached Released). An imported row, a row with no release and a withdrawal: as before (R7, Q20). READING: a release that is no version of three numbers
('none', '1.3') cannot be compared: as before. A door check: an old log folds. LIMIT: a release set or changed after the tag was told is not compared again."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_closed_again_25_11 import Con  # noqa: E402
from test_f18_25_11 import L  # noqa: E402
from xhelpers import H1, XE, XT  # noqa: E402

DONE = {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40}


def row(release, step=7):
    t = XT(step)
    if release is not None:
        t.do("Head", {"kind": "RELEASE_SET", "release": release})
    t.refused("Product Manager", dict(DONE))
    return t


def tag(t, name, by="CI"):
    return t.refused(by, {"kind": "TAG_OBSERVED", "name": name})


class Native(unittest.TestCase):
    def test_only_the_release_s_own_tag(self):
        for release in ("1.3.3",):
            for name in ("v9.9.9", "v1.3.4", "v1.3.30", "v1.3.3-rc1", "1.3.3", "v1.3", "V1.3.3", "v1.3.3\n", "v01.3.3"):
                t = row(release)
                self.assertIn("release 1.3.3", tag(t, name) or "", (release, name))
                self.assertIsNone(t.s["tag"])
                self.assertEqual(t.stage, 6)
            t = row(release)
            self.assertIsNone(tag(t, "v1.3.3"), release)
            self.assertIsNone(t.refused("Head", {"kind": "TAG_CHECK", "passed": True}))
            self.assertEqual((t.stage, t.s["blocked_by"]), (7, None))

    def test_no_release_or_one_that_is_no_version(self):
        for release in (None, "none", "1.3", "14", "1.3.3.1"):
            t = row(release)
            self.assertIsNone(tag(t, "v9.9.9"), release)

    def test_a_second_tag_and_the_exact_tag_rule(self):
        t = row("1.3.3")
        tag(t, "v1.3.3")
        self.assertIsNotNone(tag(t, "v1.3.4"))
        self.assertEqual(t.s["tag"]["name"], "v1.3.3")
        for name in ("xv1.3.3", "v1.3.3x", "1.3.3", "v1.3.3 "):                                        # what an exact tag is (core.mjs EXACT_TAG), on a row with no release
            u = row(None)
            tag(u, name)
            self.assertEqual((u.s["tag"]["exact"], u.stage), (False, 6), name)
        u = row(None)
        tag(u, "v1.3.3")
        self.assertTrue(u.s["tag"]["exact"])

    def test_an_old_log_folds_and_live_is_rebuilt(self):
        t = row("1.3.3")
        self.assertEqual(XE.decide(t._st, "CI", {"kind": "TAG_OBSERVED", "name": "v9.9.9"}, t.ts + 60, fold=True)["context"]["tag"]["name"], "v9.9.9")
        u = L(7)
        for by, ev in (("Head", {"kind": "RELEASE_SET", "release": "1.3.3"}), ("Product Manager", DONE), ("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.3"})):
            self.assertIsNone(u.do(by, dict(ev)))
        self.assertTrue(u.rebuilt_equal())


class Others(unittest.TestCase):
    def test_an_imported_row_and_its_withdrawal_as_before(self):
        c = Con()                                                                                      # imported, release 1.3.3
        c.do("Product Manager", {"kind": "DONE_APPROVAL_WITHDRAWN"}).do("CI", {"kind": "TAG_OBSERVED", "name": "v1.4.0"}).do("Head", {"kind": "TAG_CHECK", "passed": True})
        self.assertEqual((c.s["stage"], c.s["tag"]["name"]), (7, "v1.4.0"))


if __name__ == "__main__":
    unittest.main()
