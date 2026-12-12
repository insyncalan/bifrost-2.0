"""Row 2331 (from row 2317 DoD-7): tools/ready_fix_tick.py --row TICKET sweeps only the named tickets, so a live test on one row cannot touch another. Fakes only, built on the Rig of test_g11_ready_fix_tick."""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_g11_ready_fix_tick import Rig, STAMPED, clean_env  # noqa: E402


def rig3(owner9="owner-c"):
    """rows 7 (from the Rig), 8 and 9, all stage 1 with a broken-hash body that needs a fix"""
    r = Rig(STAMPED)
    for t, own in (("8", "owner-b"), ("9", owner9)):
        r.items.b.d[t] = ({"stage": 1, "stage_numbering": 2, "owner": own, "ready_hash": "old"}, 1)
        r.hist.b.d[t] = ({"body": STAMPED, "comments": [], "state": "open", "fetched_at": 1}, 1)
    return r


def would(out):
    return sorted({x.split()[2].rstrip(":") for x in out if x.startswith("WOULD")})


class RowFilter(unittest.TestCase):
    def test_apply_with_row_touches_only_that_row(self):
        r = rig3()
        with clean_env():
            rc, out = r.run(["--kv", "--apply", "--state", r.state_file(), "--row", "9"])
        self.assertEqual({str(c[2]) for c in r.dume.gets}, {"9"})                # issue.get asked for row 9 only
        self.assertEqual({str(c[2]) for c in r.dume.calls if len(c) > 2} - {"9"}, set())
        self.assertEqual((r.items.b.d["7"][0]["ready_hash"], r.items.b.d["8"][0]["ready_hash"]), ("old", "old"))      # rows 7 and 8 untouched
        self.assertNotEqual(r.items.b.d["9"][0]["ready_hash"], "old")            # row 9 fixed

    def test_dry_run_with_row_lists_only_that_row_and_without_it_every_row(self):
        with clean_env():
            rc, out = rig3().run(["--kv", "--row", "8"])
            self.assertEqual(would(out), ["8"], out)
            rc, out = rig3().run(["--kv"])
            self.assertEqual(would(out), ["7", "8", "9"], out)                   # no --row: unchanged

    def test_row_can_be_given_twice(self):
        with clean_env():
            rc, out = rig3().run(["--kv", "--row", "7", "--row", "9"])
        self.assertEqual(would(out), ["7", "9"], out)

    def test_unknown_row_is_not_checked_exit_1(self):
        with clean_env():
            rc, out = rig3().run(["--kv", "--row", "99"])
        self.assertEqual(rc, 1)
        self.assertEqual(len([x for x in out if "ticket 99" in x and x.startswith("NOT CHECKED")]), 1, out)

    def test_non_numeric_row_is_refused(self):
        opened = []
        with clean_env(), self.assertRaises(SystemExit) as cm:
            rig3().run(["--kv", "--row", "7x"], opener=lambda: opened.append(1))
        self.assertEqual((cm.exception.code, opened), (2, []))

    def test_an_owner_less_row_with_row_is_not_sent_a_job(self):
        r = rig3(owner9=None)
        with clean_env():
            rc, out = r.run(["--kv", "--apply", "--state", r.state_file(), "--row", "9"])
        self.assertEqual((r.sent, r.dume.calls, r.kv_writes()), ([], [], []))    # nobody to send a job to, no fix, no move to Ready
        self.assertEqual(rc, 1)
        self.assertIn("not_checked: 9 no lead named, the job has nobody to go to", out)


if __name__ == "__main__":
    unittest.main()
