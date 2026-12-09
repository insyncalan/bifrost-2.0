"""Row 2288: tools/build_results.py in the cron wires a live head_reader (no pr, row-N branch), names an unreadable head ("branch head not read: <why>"), tells an absent run folder
("no run started on that head", no entry, never count 0) from a missing head, and keeps a PR row as it was. No live KV, GitHub, Dum-E or crontab; temp dirs and fakes only."""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
import test_g11_v1_n3a_build_results as n3a  # noqa: E402
from test_g11_v1_n3a_build_results import GOOD, H8, HEAD, PR, SINCE  # noqa: E402
import build_results  # noqa: E402
import sweep_tick  # noqa: E402
from bifrost import head_source  # noqa: E402

NO_FOLDER = "no run started on that head"


def branch_row():
    return {"stage": 2, "stage_numbering": 2, "entered": 1, "pr": None, "gh_state": {}}


class LiveHead(n3a.Base):
    def go(self, rows, head_reader, extra=()):
        argv = ["--events", self.events_path, "--bodies", self.bodies_path, "--runs", self.runs] + list(extra)
        lines = []
        rc = build_results.main(argv, reader=lambda: (rows, []), clock=lambda: SINCE + 10, out=lines.append, head_reader=head_reader)
        return rc, lines

    def branch_junit(self):
        return self.junit(n3a.junit_text(GOOD, ref="row-10"), pr="row-10")

    def test_the_cron_entry_wires_the_live_head_reader(self):
        sentinel = lambda t, r=None: HEAD  # noqa: E731
        with mock.patch.object(head_source, "live_head_reader", return_value=sentinel), mock.patch.object(build_results, "_plain_main", return_value=0) as m:
            self.assertEqual(build_results.cron_main(["--print-cron"]), 0)
        self.assertEqual(m.call_args.kwargs.get("head_reader"), sentinel)
        with open(os.path.join(ROOT, "tools", "build_results.py")) as f:
            tail = f.read().split('if __name__ == "__main__":')[-1]
        self.assertIn("main = cron_main", tail)
        self.assertIn('heartbeat.run("build_results", main,', tail)
        # the live reader is the Dum-E read adapter, one commit.get read and no write op
        calls = []

        def client(op, repo, target, payload, requester, key, wait=90):
            calls.append((op, repo, target))
            return {"status": "done", "detail": {"sha": HEAD, "ref": "row-10"}}
        hr = head_source.live_head_reader("insyncalan/bifrost-2.0", client=client)
        self.assertEqual(hr("10", {}), HEAD)
        self.assertEqual(calls, [("commit.get", "insyncalan/bifrost-2.0", "row-10")])

    def test_an_unreadable_head_is_named_not_the_bare_words(self):
        none_reader = head_source.as_head_reader(lambda repo, br: {"status": "error", "detail": {}}, "r")

        def boom(t, r=None):
            raise OSError("x")
        for hr in (None, boom, lambda t, r=None: None, none_reader, lambda t, r=None: "abc"):
            rc, lines = self.go({"10": branch_row()}, hr)
            nc = self.not_checked(lines)
            self.assertEqual(rc, 2)
            self.assertEqual(len(nc), 1, lines)
            self.assertTrue(nc[0].startswith("NOT CHECKED: ticket 10: branch head not read: "), nc)
            self.assertNotIn("no pr or head on the row", nc[0])
            self.assertTrue(len(nc[0].split("branch head not read: ")[1]) > 3)
        rc, lines = self.go({"10": branch_row()}, none_reader)
        self.assertIn("Dum-E did not read row-10", self.not_checked(lines)[0])      # the reader's own reason is kept

    def test_a_row_with_head_and_junit_gets_an_entry(self):
        self.branch_junit()
        rc, lines = self.go({"10": branch_row()}, lambda t, r=None: HEAD, self.write_args())
        self.assertEqual(rc, 0, lines)
        self.assertTrue(lines[-1].startswith("build_results tickets=1 entries=1 not_checked=0 "), lines)
        e = self.made()["10"]
        self.assertEqual(e["head"], HEAD)
        self.assertEqual(set(e["results"].values()), {"pass"})
        self.assertIsNotNone(sweep_tick.default_gather({"10": branch_row()}, [], build_results=self.made())("build_progress", "10"))

    def test_a_missing_run_folder_is_told_apart_from_a_missing_head(self):
        rc, lines = self.go({"10": n3a.row()}, None, self.write_args())      # PR row, run folder absent
        self.assertEqual(rc, 2)
        self.assertEqual(len(self.not_checked(lines)), 1, lines)
        self.assertTrue(self.not_checked(lines)[0].startswith("NOT CHECKED: ticket 10: " + NO_FOLDER), lines)
        self.assertFalse(os.path.exists(self.out_path))
        rc, lines = self.go({"10": branch_row()}, lambda t, r=None: None, self.write_args())      # missing head
        reason = self.not_checked(lines)[0]
        self.assertIn("branch head not read", reason)
        self.assertNotIn(NO_FOLDER, reason)
        self.assertFalse(os.path.exists(self.out_path))

    def test_a_branch_only_row_with_no_run_folder_is_not_checked_not_count_0(self):
        rc, lines = self.go({"10": branch_row()}, lambda t, r=None: HEAD, self.write_args())
        self.assertEqual(rc, 2)
        self.assertEqual(len(self.not_checked(lines)), 1, lines)
        self.assertTrue(self.not_checked(lines)[0].startswith("NOT CHECKED: ticket 10: " + NO_FOLDER), lines)
        self.assertTrue(lines[-1].startswith("build_results tickets=1 entries=0 not_checked=1 "), lines)
        self.assertFalse(os.path.exists(self.out_path))      # no entry, so no count 0 file

    def test_a_pr_row_is_unchanged(self):
        self.junit(n3a.junit_text(GOOD))
        rc, lines = self.go({"10": n3a.row()}, None, self.write_args())
        self.assertEqual(rc, 0, lines)
        e = self.made()["10"]
        self.assertEqual(e["head"], HEAD)
        self.assertNotIn("branch", e)
        self.assertEqual(e["results"], {n3a.T1: "pass", n3a.T2: "pass", n3a.T3: "pass"})
        rc2, lines2 = self.go({"10": n3a.row()}, lambda t, r=None: "b" * 40)      # a reader is never asked for a row with a pr and a head
        self.assertEqual(rc2, 0, lines2)


if __name__ == "__main__":
    unittest.main()
