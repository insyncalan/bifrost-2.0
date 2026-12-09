"""Row 2297, the checks read: the tower's cron runs with PATH=/usr/bin:/bin, the Dum-E CLI is the shim ~/bin/dume, so gh_facts_collect.DumeClient (:91-92 `["dume"] + args`) raised
FileNotFoundError(2, ..., 'dume') for every row (rows 2124 2138 2181 2182 2202 2204 2221 2233 2277 2280). The wrapper puts $HOME/bin on PATH; a read that still cannot start `dume` is
one NOT CHECKED line naming it, for that ticket only. Stub tools in a tmp dir; no live Dum-E."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from tests import kvfake_merge as fk  # noqa: E402
from tests.test_defect_2198 import feed_of, rec  # noqa: E402
from tests.test_defect_2249 import Base  # noqa: E402
import merged_gh_state as mg  # noqa: E402
import merged_to_5 as m5  # noqa: E402


class AP3(Base):
    def test_a_missing_checks_file_is_not_checked_for_that_ticket_only(self):
        rows = {t: dict(row=int(t), stage=2, pr=100 + int(t), title="t", owner="o", stage_numbering=2) for t in ("1", "2")}
        k = fk.kvl(rows)
        prs, _wf = m5.feed_to_prs(feed_of({str(100 + i): rec(checks=None, title="Row %d" % i) for i in (1, 2)}))

        class C:
            def checks(self, sha):
                raise FileNotFoundError(2, "No such file or directory", "dume")
        failing = mg.dume_checks_reader(C())
        calls = []

        def reader(head):      # the first row's read hits the missing file, the second row's read is fine
            calls.append(head)
            return failing(head) if len(calls) == 1 else ([["Bifrost CI", "success", 1], ["Scan", "success", 2]], None)
        lines, nc, w = mg.run(k, {t: k.bucket.row(t) for t in k.bucket.d}, prs, apply=False, reader=reader)
        bad = [x for x in lines if x.startswith("NOT CHECKED")]
        self.assertEqual(len(bad), 1, lines)      # 1 NOT CHECKED line with the file name, no traceback
        self.assertIn("FileNotFoundError: dume", bad[0])
        self.assertIn("ticket 1", bad[0])
        self.assertEqual((nc, w), (1, 1))      # the other row still ran
        self.assertTrue(any(x.startswith("WOULD WRITE ticket 2") for x in lines), lines)

    def test_the_real_call_shape_names_what_was_tried_when_dume_is_missing(self):
        """root cause of the tower's FileNotFoundError: DumeClient (tools/gh_facts_collect.py) started the bare program `dume`; with a PATH that lacks it, Popen raised FileNotFoundError(2, ..., 'dume'). It now looks in $DUME_BIN, $HOME/bin/dume, PATH and, when none exists, names them."""
        import gh_facts_collect as gfc
        home = os.path.join(self.d, "emptyhome")
        os.makedirs(home)
        with mock.patch.dict(os.environ, {"PATH": os.path.join(self.d, "nowhere"), "HOME": home}, clear=False):
            os.environ.pop("DUME_BIN", None)
            why = mg.dume_checks_reader(gfc.DumeClient())("a" * 40)
        self.assertEqual(why[0], None)
        self.assertIn("FileNotFoundError: dume (tried %s" % os.path.join(home, "bin", "dume"), why[1])

    def test_dume_is_found_by_env_var_then_home_bin_then_path(self):
        import gh_facts_collect as gfc
        home = os.path.join(self.d, "h")
        os.makedirs(os.path.join(home, "bin"))
        shim, other = os.path.join(home, "bin", "dume"), os.path.join(self.d, "mydume")
        for f in (shim, other):
            Path(f).write_text("#!/bin/sh\nexit 0\n")
            os.chmod(f, 0o755)
        with mock.patch.dict(os.environ, {"HOME": home, "PATH": "/nowhere"}):
            os.environ.pop("DUME_BIN", None)
            self.assertEqual(gfc.dume_bin(), shim)      # no PATH needed
            os.environ["DUME_BIN"] = other
            self.assertEqual(gfc.dume_bin(), other)      # the env var wins
        with mock.patch.dict(os.environ, {"HOME": os.path.join(self.d, "none"), "PATH": os.path.dirname(other)}):
            os.environ.pop("DUME_BIN", None)
            os.rename(other, os.path.join(self.d, "dume"))
            with mock.patch.dict(os.environ, {"PATH": self.d}):
                self.assertEqual(gfc.dume_bin(), os.path.join(self.d, "dume"))      # then PATH

    def test_the_cron_wrapper_finds_the_dume_shim_in_home_bin(self):
        """the tower's cron PATH is /usr/bin:/bin; `dume` is the shim ~/bin/dume. Without HOME/bin on PATH the checks read raised FileNotFoundError: 'dume' for every row."""
        home = os.path.join(self.d, "home")
        os.makedirs(os.path.join(home, "bin"))
        shim = os.path.join(home, "bin", "dume")
        Path(shim).write_text("#!/bin/sh\nexit 0\n")
        os.chmod(shim, 0o755)
        seen = os.path.join(self.d, "which.txt")
        gst = os.path.join(self.stubs, "gstate_which.py")
        Path(gst).write_text("import shutil\nopen(%r, 'w').write(str(shutil.which('dume')))\n" % seen)
        rc, o, e = self.run_wrapper(PR_MERGED_GSTATE=gst, HOME=home, PATH="/usr/bin:/bin")
        self.assertEqual(rc, 0, o + e)
        self.assertEqual(Path(seen).read_text(), shim)


if __name__ == "__main__":
    unittest.main()
