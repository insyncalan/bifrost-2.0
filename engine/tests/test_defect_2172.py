"""Row 2172 (Bifrost defect): tools/build_results.py --write kept a stale results file forever (a ticket that left stage 2 or lost its junit left its old entry, build_data still said stop, the cron looked healthy).
AP1 a ticket without a fresh result is dropped and the file is rewritten ({} when none); AP2 a run that cannot write prints a STALE line (file age by mtime, old hour); AP3 --out and --history on the same path is refused;
AP4 by_hour keys at or after the current hour are pruned and the key count is capped (MAX_HOURS = 2000, the builder's choice, Romanoff PM 07-12).
AP5 (which files change) is NOT a test: the PR body lists them (Romanoff 04:26, no git-diff scope test); the cron line is crontab and is not tested.
Fixtures are those of test_g11_v1_n3a_build_results: temp dirs, an injected KV reader, no live KV, GitHub or Dum-E."""
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_g11_v1_n3a_build_results import Base, GOOD, HOUR, SINCE, junit_text, build_results  # noqa: E402


class Defect2172(Base):
    def stale_run(self):
        """the since+5h run with a junit file, then the junit folder is gone and the run is at since+30h"""
        self.junit(junit_text(GOOD))
        rc, lines = self.run_tool(self.write_args(), now=SINCE + 5 * HOUR)
        self.assertEqual(rc, 0, lines)
        self.assertEqual(self.made()["10"]["hour"], 5)
        os.unlink(os.path.join(self.runs, "804-aaaaaaaa", "junit.xml"))

    def test_a_ticket_without_a_fresh_result_is_dropped(self):      # AP1
        self.stale_run()
        rc, lines = self.run_tool(self.write_args(), now=SINCE + 30 * HOUR)
        self.assertEqual(rc, 2, lines)
        self.assertEqual(lines[-1], "build_results tickets=1 entries=0 not_checked=1 written=%s" % self.out_path)
        self.assertEqual(self.made(), {})
        rc, lines = self.run_tool(self.write_args(), rows={}, now=SINCE + 31 * HOUR)      # no ticket at stage 2 at all
        self.assertEqual((rc, self.made()), (0, {}), lines)
        # a dry run still writes nothing, and a first run with no file writes no file
        self.junit(junit_text(GOOD), head="b" * 40)      # (a different head: still no fresh result for the row's head)
        stamp = os.stat(self.out_path).st_mtime_ns
        self.assertEqual(self.run_tool(["--out", self.out_path, "--history", self.hist_path], now=SINCE + 32 * HOUR)[0], 2)
        self.assertEqual((self.made(), os.stat(self.out_path).st_mtime_ns), ({}, stamp))
        os.unlink(self.out_path)
        rc, lines = self.run_tool(self.write_args(), rows={}, now=SINCE + 33 * HOUR)
        self.assertEqual((rc, os.path.exists(self.out_path)), (0, False), lines)

    def test_a_run_that_cannot_write_prints_a_stale_line(self):      # AP2
        self.stale_run()
        os.utime(self.out_path, (SINCE, SINCE))
        now = SINCE + 30 * HOUR
        with mock.patch.object(build_results.os, "replace", side_effect=OSError("disk")):
            rc, lines = self.run_tool(self.write_args(), now=now)
        want = "STALE: %s was not rewritten, it is %d s old (mtime), old hour 5" % (self.out_path, now - SINCE)
        self.assertEqual(rc, 2, lines)
        self.assertEqual([x for x in lines if x.startswith("STALE")], [want], lines)
        self.assertEqual(self.made()["10"]["hour"], 5)      # the file stays as it was
        bad = os.path.join(self.dir, "events-missing.json")      # an unread input is the other way a run cannot write
        rc, lines = self.run_tool(self.write_args() + ["--events", bad], now=now)
        self.assertEqual(rc, 2, lines)
        self.assertEqual([x for x in lines if x.startswith("STALE")], [want], lines)
        rc, lines = self.run_tool(["--out", self.out_path, "--history", self.hist_path, "--events", bad], now=now)      # dry: no STALE line
        self.assertEqual([x for x in lines if x.startswith("STALE")], [], lines)

    def test_out_and_history_cannot_be_the_same_path(self):      # AP3
        self.junit(junit_text(GOOD))
        before = sorted(os.listdir(self.dir))
        for write in ([], ["--write"]):
            rc, lines = self.run_tool(["--out", self.out_path, "--history", self.out_path] + write)
            self.assertEqual(rc, 2, lines)
            self.assertEqual(lines[0], "NOT CHECKED: REFUSED, --out and --history are the same path (%s), nothing written" % self.out_path)
            self.assertEqual(lines[-1], "build_results tickets=- entries=- not_checked=- written=-")
            self.assertEqual(sorted(os.listdir(self.dir)), before)
        link = os.path.join(self.dir, "link.json")      # the same file by another name is the same path
        os.symlink(self.out_path, link)
        rc, lines = self.run_tool(["--out", self.out_path, "--history", link, "--write"])
        self.assertEqual(rc, 2, lines)
        self.assertEqual(sorted(os.listdir(self.dir)), sorted(before + ["link.json"]))

    def test_by_hour_keys_are_pruned_and_capped(self):      # AP4
        cap = build_results.MAX_HOURS
        self.assertEqual(cap, 2000)
        by = {str(h): 1 for h in range(cap + 200)}
        by["99999999999999999999"] = 1      # not an hour
        old = {"10": {"since": SINCE, "by_hour": by}}
        hist, new = build_results.next_history(old, "10", SINCE, 5000, 3)
        keys = sorted(int(k) for k in new["by_hour"])
        self.assertEqual(len(keys), cap)
        self.assertEqual((keys[0], keys[-1]), (201, 5000), keys[:2])      # the 1999 newest old hours and the current one
        self.assertEqual(new["by_hour"]["5000"], 3)
        self.assertEqual(len(hist), cap - 1)
        hist, new = build_results.next_history({"10": {"since": SINCE, "by_hour": {"3": 1, "5": 2, "7": 9, "8": 9}}}, "10", SINCE, 5, 4)
        self.assertEqual((hist, new["by_hour"]), ([1], {"3": 1, "5": 4}))      # 5, 7 and 8 are at or after hour 5: dropped, then hour 5 is set


if __name__ == "__main__":
    unittest.main()
