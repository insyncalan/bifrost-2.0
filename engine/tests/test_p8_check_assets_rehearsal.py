"""P8 D8: a NAMED rehearsal tag (rehearsal-<name>) is checked like a release, not skipped. Found 27-11 21:00: `check_release_assets.py --draft rehearsal-2`
skipped the tag because its version did not parse (`_ver(tag) is None`) and printed "Every published release has its download attached." for a draft
it never looked at. Rules for a rehearsal tag: the zip clark-<tag>-mac.zip is attached and not empty; the release text holds a 64-hex SHA-256; when GitHub
gives the zip's digest it is that one; the zip was attached before the release was published. No Beta/title rules (they are for 0.x), no .sig. A rehearsal tag
that is NOT named is never scanned (a stray rehearsal draft cannot block a real release). A tag that is neither a version nor rehearsal-<name> is still skipped.

LIMIT: stub `gh` only; no real GitHub call; no clark package on the path.
Run: cd engine && python3 -m unittest tests.test_p8_check_assets_rehearsal"""
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "release"))
import cut_plan  # noqa: E402

DIG = "3470e892" + "ab" * 28            # 64 hex


def release(tag="rehearsal-2", draft=True, body=None, assets=None, published=None):
    body = ("To check the download is whole, compare with: " + DIG) if body is None else body
    assets = [{"name": "clark-%s-mac.zip" % tag, "size": 191, "created_at": "2026-11-27T08:00:00Z", "digest": "sha256:" + DIG}] if assets is None else assets
    return {"tag_name": tag, "name": tag, "draft": draft, "prerelease": False, "body": body, "published_at": published, "assets": assets}


class Rehearsal(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.d = Path(self.tmp.name)
        (d / "bin").mkdir()
        (d / "empty").mkdir()
        gh = d / "bin" / "gh"
        gh.write_text('#!/bin/sh\ncat "%s"\n' % (d / "release.json"))
        gh.chmod(gh.stat().st_mode | stat.S_IXUSR)
        self.env = {"PATH": str(d / "bin") + os.pathsep + os.environ["PATH"], "PYTHONPATH": str(d / "empty")}

    def tearDown(self):
        self.tmp.cleanup()

    def run_check(self, releases, tag="rehearsal-2"):
        (self.d / "release.json").write_text(json.dumps(releases))
        return cut_plan.check_assets(tag, "owner/repo", self.env)

    def test_a_good_rehearsal_draft_passes(self):
        code, out = self.run_check([release()])
        self.assertEqual(code, 0, out)

    def test_a_rehearsal_draft_with_the_wrong_zip_name_fails_and_names_it(self):
        code, out = self.run_check([release(assets=[{"name": "wrong.zip", "size": 191, "created_at": "2026-11-27T08:00:00Z"}])])
        self.assertEqual(code, 1, out)
        self.assertIn("clark-rehearsal-2-mac.zip", out)

    def test_an_empty_rehearsal_zip_fails(self):
        code, out = self.run_check([release(assets=[{"name": "clark-rehearsal-2-mac.zip", "size": 0, "created_at": "2026-11-27T08:00:00Z"}])])
        self.assertEqual(code, 1, out)
        self.assertIn("empty", out)

    def test_a_rehearsal_draft_text_with_no_sha256_fails(self):
        code, out = self.run_check([release(body="no digest here")])
        self.assertEqual(code, 1, out)
        self.assertIn("no SHA-256", out)

    def test_a_rehearsal_draft_text_digest_that_is_not_githubs_digest_fails(self):
        code, out = self.run_check([release(body="digest: " + "cd" * 32)])
        self.assertEqual(code, 1, out)
        self.assertIn("not the zip's", out)

    def test_a_zip_attached_after_the_rehearsal_release_was_published_fails(self):
        code, out = self.run_check([release(draft=False, published="2026-11-27T07:00:00Z")])
        self.assertEqual(code, 1, out)
        self.assertIn("attached after", out)

    def test_a_named_rehearsal_tag_with_no_release_fails(self):
        code, out = self.run_check([release(tag="rehearsal-3")])
        self.assertEqual(code, 1, out)
        self.assertIn("No published release named rehearsal-2", out)

    def test_a_rehearsal_draft_that_is_not_named_is_never_scanned(self):
        code, out = self.run_check([release(tag="rehearsal-9", body="no digest"), release(tag="v1.3.0", draft=False, published="2026-11-27T09:00:00Z",
                                    body="a1" * 32, assets=[{"name": "clark-1.3.0-mac.zip", "size": 5, "created_at": "2026-11-27T08:00:00Z"}])], tag="v1.3.0")
        self.assertEqual(code, 0, out)

    def test_a_letter_named_rehearsal_tag_is_checked_not_skipped(self):
        """A letter-named tag is checked, not skipped: the name part is letters and digits, not only a number."""
        code, out = self.run_check([release(tag="rehearsal-abc", body="no digest")], tag="rehearsal-abc")
        self.assertEqual(code, 1, out)
        self.assertIn("no SHA-256", out)
        self.assertEqual(self.run_check([release(tag="rehearsal-abc")], tag="rehearsal-abc")[0], 0)

    def test_a_scan_of_all_releases_never_looks_at_a_rehearsal_draft(self):
        import check_release_assets as cra
        self.assertEqual(cra.problems([release(tag="rehearsal-9", body="no digest")], tags=None, draft=True), [])
        self.assertEqual(cra.problems([release(tag="rehearsal-9", body="no digest")], tags=None, draft=False), [])
        self.assertTrue(cra.problems([release(tag="rehearsal-9", body="no digest")], tags={"rehearsal-9"}, draft=True))

    def test_a_named_tag_that_is_neither_a_version_nor_a_rehearsal_is_not_checked_as_a_pass(self):
        code, out = self.run_check([release(tag="nightly-1", body="no digest")], tag="nightly-1")
        self.assertEqual(code, 1, out)
        self.assertIn("not checked", out.lower())


if __name__ == "__main__":
    unittest.main()
