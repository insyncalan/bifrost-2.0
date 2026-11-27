"""P8 D8 (found on the tower rehearsal 20:58): cut_plan.check_assets runs release/check_release_assets.py as a subprocess, and that file did
`from clark import updates` at import. The tower cut has no clark package on its path, so the check died with ModuleNotFoundError (exit 1) and the cut
said only "the draft stays". The old box-5 test hid it with a stub clark package. Signing is deferred (SIGNATURE_REQUIRED False): the module is not used.

LIMIT: stub `gh` only; no real GitHub call. The path holds no clark package (PYTHONPATH is an empty directory).
Run: cd engine && python3 -m unittest tests.test_p8_check_assets_no_clark"""
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "release"))
import cut_plan  # noqa: E402

DRAFT = ('[{"tag_name": "rehearsal-2", "name": "rehearsal-2", "draft": true, "prerelease": false, "body": "%s",'
         ' "published_at": null, "assets": [{"name": "clark-rehearsal-2-mac.zip", "size": 191, "created_at": "2026-11-27T08:00:00Z"}]}]' % ("a1" * 32))


class NoClark(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.d = Path(self.tmp.name)
        (d / "bin").mkdir()
        (d / "empty").mkdir()
        (d / "release.json").write_text(DRAFT)
        gh = d / "bin" / "gh"
        gh.write_text('#!/bin/sh\ncat "%s"\n' % (d / "release.json"))
        gh.chmod(gh.stat().st_mode | stat.S_IXUSR)
        self.env = {"PATH": str(d / "bin") + os.pathsep + os.environ["PATH"], "PYTHONPATH": str(d / "empty")}

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_asset_check_runs_and_passes_a_good_draft_with_no_clark_package_on_the_path(self):
        code, out = cut_plan.check_assets("rehearsal-2", "owner/repo", self.env)
        self.assertEqual(code, 0, out)
        self.assertNotIn("ModuleNotFoundError", out)

    def test_a_bad_draft_still_fails_without_the_clark_package(self):
        (self.d / "release.json").write_text(DRAFT.replace("rehearsal-2", "v1.3.20").replace("clark-v1.3.20-mac.zip", "wrong.zip"))
        code, out = cut_plan.check_assets("v1.3.20", "owner/repo", self.env)
        self.assertEqual(code, 1, out)
        self.assertNotIn("ModuleNotFoundError", out)                         # a real finding, not an import crash

    def test_with_signing_required_and_no_clark_package_it_is_exit_2_not_checked_never_a_pass(self):
        code_src = ("import sys; sys.path.insert(0, %r); import check_release_assets as c; c.SIGNATURE_REQUIRED = True; "
                    "sys.exit(c.main(['--draft', '--repo', 'owner/repo', 'rehearsal-2']))" % str(ROOT / "release"))
        run = subprocess.run([sys.executable, "-c", code_src], capture_output=True, text=True, env={**os.environ, **self.env})
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertIn("not checked", (run.stdout + run.stderr).lower())
        self.assertNotIn("Traceback", run.stderr)


if __name__ == "__main__":
    unittest.main()
