"""Row 2288: tools/build_results.py gets its head from a live head reader in the cron entry, names an unreadable head, tells an absent run folder from a missing head, and names its
junit producer behind the load gate. Fakes only: no live KV, GitHub, Dum-E or crontab; temp dirs."""
import os
import re
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_g11_v1_n3a_build_results as n3a  # noqa: E402
from test_g11_v1_n3a_build_results import HEAD, SINCE, GOOD, row  # noqa: E402
import build_results  # noqa: E402

BRANCH_ROW = {"stage": 2, "stage_numbering": 2, "entered": 1, "pr": None, "branch": "row-10"}


class Live(n3a.Base):
    def head_run(self, head_reader, rows=None):
        lines = []
        rc = build_results.main(["--events", self.events_path, "--bodies", self.bodies_path, "--runs", self.runs],
                                reader=lambda: ({"10": BRANCH_ROW} if rows is None else rows, []), clock=lambda: SINCE + 10, out=lines.append, head_reader=head_reader)
        return rc, lines

    def test_the_cron_entry_wires_the_live_head_reader(self):
        import runpy
        from bifrost import heartbeat
        seen = []

        def fake_run(job, fn, path, *a, **k):
            seen.append((job, fn))
            return 0
        with mock.patch.object(heartbeat, "run", fake_run), self.assertRaises(SystemExit):
            runpy.run_path(n3a.TOOL, run_name="__main__")      # the cron entry, run as the cron runs the file
        self.assertEqual([j for j, _ in seen], ["build_results"])
        self.assertTrue(callable(seen[0][1].keywords["head_reader"]))
        # the live reader reads through the Dum-E commit.get fake, the head is the branch head and nothing from the KV row
        calls = []

        def client(op, repo, target, payload, requester, key, wait=0):
            calls.append((op, target))
            return {"status": "done", "detail": {"sha": HEAD, "ref": "row-10"}}
        import head_source as tool
        from bifrost import head_source as hs
        with mock.patch.object(tool, "live_reader", return_value=hs.dume_reader(client)):
            reader = build_results.live_head_reader()
        self.assertEqual(reader("10", BRANCH_ROW), HEAD)
        self.assertEqual(calls, [("commit.get", "row-10")])

    def test_an_unreadable_head_is_named_not_the_bare_words(self):
        import head_source as tool
        with mock.patch.object(tool, "live_reader", return_value=lambda repo, branch: {"status": "error", "detail": {}}):
            reader = build_results.live_head_reader()
        rc, lines = self.head_run(reader)
        nc = self.not_checked(lines)
        self.assertEqual(rc, 2)
        self.assertEqual(len(nc), 1, lines)
        self.assertTrue(nc[0].startswith("NOT CHECKED: ticket 10: branch head not read: "), nc)
        self.assertIn("row-10", nc[0])
        self.assertNotIn("no pr or head on the row", nc[0])
        rc, lines = self.head_run(None)      # no reader wired: named too
        self.assertEqual(self.not_checked(lines), ["NOT CHECKED: ticket 10: branch head not read: no head reader wired"])
        def boom(t, r):
            raise KeyError("x")
        self.assertEqual(self.not_checked(self.head_run(boom)[1]), ["NOT CHECKED: ticket 10: branch head not read: KeyError"])

    def test_the_junit_folder_producer_is_named_and_load_gated(self):
        cmd = build_results.producer_command("/py", "/chk", "/r/RUNS", "/clone", "10", HEAD, "/n.txt")
        self.assertEqual(cmd[:5], ["bash", "/chk/tools/qa_server/loadgate.sh", "-p", "70", "--"])
        self.assertIn("/chk/tools/qa_server/qa_junit.py", cmd)
        self.assertEqual(cmd[cmd.index("--out") + 1], "/r/RUNS/row-10-%s/junit.xml" % HEAD[:8])
        self.assertEqual(cmd[cmd.index("--ref") + 1], "row-10")
        for bad in (("../1", HEAD), ("10", "abc"), ("10", None)):
            with self.assertRaises(ValueError):
                build_results.producer_command("/py", "/chk", "/r", "/c", bad[0], bad[1], "/n")
        for name in (build_results.PRODUCER, build_results.LOADGATE):
            self.assertTrue(os.path.isfile(os.path.join(n3a.ROOT, name)), name)
        self.assertEqual(build_results.LOAD_PCT, 70)

    def test_a_row_with_head_and_junit_gets_an_entry(self):
        self.junit(n3a.junit_text(GOOD, ref="row-10"), pr="row-10")
        rc, lines = self.head_run(lambda t, r: HEAD)
        self.assertEqual(rc, 0, lines)
        self.assertEqual(lines[-1], "build_results tickets=1 entries=1 not_checked=0 written=-")
        lines = []
        rc = build_results.main(["--events", self.events_path, "--bodies", self.bodies_path, "--runs", self.runs] + self.write_args(),
                                reader=lambda: ({"10": BRANCH_ROW}, []), clock=lambda: SINCE + 10, out=lines.append, head_reader=lambda t, r: HEAD)
        self.assertEqual(rc, 0, lines)
        ent = self.made()["10"]
        self.assertEqual(ent["head"], HEAD)
        self.assertEqual(sorted(ent["results"].values()), ["pass"] * 3)

    def test_a_missing_run_folder_is_told_apart_from_a_missing_head(self):
        rc, lines = self.run_tool()      # a PR row, runs dir exists, run folder absent
        no_run = self.not_checked(lines)
        self.assertEqual(no_run, ["NOT CHECKED: ticket 10: no run started on that head: no junit.xml in the QA run folder %s-%s" % (n3a.PR, n3a.H8)])
        no_head = self.not_checked(self.head_run(None)[1])
        self.assertEqual(len(no_head), 1)
        self.assertNotEqual(no_run[0].split(": ", 2)[2], no_head[0].split(": ", 2)[2])
        self.assertIn("no run started on that head", no_run[0])
        self.assertIn("branch head not read", no_head[0])
        self.assertTrue(issubclass(build_results.NoRunFolder, build_results.Cannot))

    def test_a_branch_only_row_with_no_run_folder_is_not_checked_not_count_0(self):
        # PM ruling 10:40: a branch-only row (row-N, no pr) whose run folder is absent is NOT CHECKED "no run started on that head", no entry, never an entry with count 0
        lines = []
        rc = build_results.main(["--events", self.events_path, "--bodies", self.bodies_path, "--runs", self.runs] + self.write_args(),
                                reader=lambda: ({"10": BRANCH_ROW}, []), clock=lambda: SINCE + 10, out=lines.append, head_reader=lambda t, r: HEAD)
        self.assertEqual(rc, 2, lines)
        self.assertEqual(self.not_checked(lines), ["NOT CHECKED: ticket 10: no run started on that head: no junit.xml in the QA run folder row-10-%s" % HEAD[:8]])
        self.assertIn("entries=0 not_checked=1", lines[-1])
        self.assertFalse(os.path.exists(self.out_path), "an entry (count 0) was written for a run that never started")

    def test_a_pr_row_is_unchanged(self):
        self.junit(n3a.junit_text(GOOD))
        rc, lines = self.run_tool()
        self.assertEqual(rc, 0, lines)
        self.assertEqual(lines, ["build_results tickets=1 entries=1 not_checked=0 written=-"])
        rc, lines = self.run_tool(self.write_args())
        self.assertEqual(rc, 0, lines)
        ent = self.made()["10"]
        self.assertEqual(ent["head"], HEAD)
        self.assertEqual(ent["results"], {n3a.T1: "pass", n3a.T2: "pass", n3a.T3: "pass"})
        self.assertNotIn("branch", ent)      # the PR entry has no branch key, as on main


if __name__ == "__main__":
    unittest.main()
