"""Item 8.2 (the builder's done contract of 26-11, section 8.2): the pipeline report shows PARTIAL x of y rows and stuck alerts.
readapi.pipeline_report(con) -> lines, and `python3 -m bifrost.cli report --db DB` prints them: per stage count (0-7) of the open rows, then each PARTIAL row
'ticket T: PARTIAL x of y (stage S)' (readapi.partial), then stuck alerts worst first (readapi.stuck), then open escalations (readapi.escalations).
The database is built by the real machine and CLI (test_readapi_8_1.populate) plus three rows: a merged partial row (stage 6), a closed row with a stuck alert,
and an open row with a stuck 'alert' older than every 'super' (so 'worst first' and 'oldest first' disagree); a row sent back from 5 to 4 twice (a back_to_4_from_5
escalation, beside populate()'s 'ready' one). The same lines are served at /api/pipeline through readapi.route (8.1: every read reachable through the API)."""
import contextlib
import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import cli, ledger, readapi  # noqa: E402
from test_readapi_8_1 import populate  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XE, XT  # noqa: E402

H3 = "c" * 40


def feed(con, ticket, t, tag):
    for i, (by, ev, ts) in enumerate(t.log):
        r = ledger.submit(con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": f"{tag}-{i}", "ts": ts}, XE)
        assert r["status"] == "accepted", r


def build(path):
    con = populate(path)
    t = XT(6, parts=(1, 2))                                                # merged, then the dropped part named twice (ruling g): stage 6, partial 1 of 1
    t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})
    for _ in range(2):
        t.do("FDE", {"kind": "PARTS_SET", "x": 1, "y": 1})
    feed(con, "2101", t, "m")
    t = XT(4)                                                              # a stuck alert, then closed
    t.do("Scheduler", {"kind": "STUCK_ALERT", "level": "alert", "stage": 4})
    t.do("Head", {"kind": "CLOSE", "close_kind": "withdrawn", "ref": "r", "reason": "r"})
    feed(con, "2102", t, "c")
    t = XT(2)                                                              # an 'alert' older than every 'super'
    t.do("Scheduler", {"kind": "STUCK_ALERT", "level": "alert", "stage": 2})
    feed(con, "2103", t, "a")
    feed(con, "2104", XT(4, parts=(2, 3)), "p")                            # a PARTIAL row below stage 5 (the line says its own stage)
    t = XT(6)                                                              # a push at 5 (back to 4), read again to 5, a second push: back_to_4_from_5 escalated
    t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 50})
    t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
    t.green(H2, (*REQ, "Scan"))
    t.do("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "reader-1", "points": list(POINTS)})
    t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
    t.do("CI", {"kind": "NEW_COMMIT", "head": H3, "size": 50})
    feed(con, "2105", t, "b")
    con.commit()
    return con


EXPECTED_STAGES = {0: 1, 1: 1, 2: 2, 3: 1, 4: 3, 5: 3, 6: 2, 7: 1}          # 2101 merged at 6; 2102 closed, not counted; 2103 at 2; 2104 and 2105 at 4


class Report(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = os.path.join(tempfile.mkdtemp(), "new.db")
        cls.con = build(cls.path)
        cls.ro = readapi.open_readonly(cls.path)
        cls.lines = readapi.pipeline_report(cls.ro)

    @classmethod
    def tearDownClass(cls):
        cls.ro.close()
        cls.con.close()

    def test_the_database_is_what_the_test_says(self):
        rows = {r["ticket"]: r for r in readapi.tickets(self.ro, limit=500)["tickets"]}
        self.assertEqual((rows["2101"]["stage"], rows["2101"]["partial"]["x"], rows["2101"]["partial"]["y"]), (6, 1, 1))
        self.assertEqual((rows["2102"]["closed"], rows["2102"]["stuck"]), ("withdrawn", "alert"))
        self.assertEqual((rows["2103"]["stage"], rows["2103"]["stuck"]), (2, "alert"))
        self.assertEqual(rows["2105"]["stage"], 4)

    def test_per_stage_counts_0_to_7_add_up_to_the_open_rows(self):
        self.assertEqual(self.lines[0], "pipeline report: 14 open rows (1 closed, not counted)")
        stage_lines = [x for x in self.lines if x.startswith("stage ")]
        self.assertEqual(stage_lines, ["stage %d %s: %d" % (i, readapi.STAGE_NAMES[i], EXPECTED_STAGES[i]) for i in range(8)])
        self.assertEqual(sum(int(x.rsplit(": ", 1)[1]) for x in stage_lines), 14)
        opened = [r for r in readapi.tickets(self.ro, limit=500)["tickets"] if not r["closed"]]
        self.assertEqual(len(opened), 14)

    def test_each_partial_row_once_with_x_of_y_and_never_a_merged_row(self):
        p = [x for x in self.lines if ": PARTIAL " in x]
        self.assertEqual(p, ["ticket 2100: PARTIAL 1 of 2 (stage 5)", "ticket 2104: PARTIAL 2 of 3 (stage 4)"])
        self.assertIn("PARTIAL rows: 2", self.lines)
        self.assertFalse([x for x in self.lines if x.startswith("ticket 2101:")], "a merged row (stage 6) never shows as PARTIAL")

    def test_stuck_alerts_worst_first_and_never_a_closed_row(self):
        s = [x for x in self.lines if ": STUCK " in x]
        self.assertEqual(s, ["ticket %s: STUCK %s at stage %d (%s) since %d" % (r["ticket"], r["stuck"], r["stage"], r["stage_name"], r["since"]) for r in readapi.stuck(self.ro)])
        levels = [x.split(": STUCK ")[1].split(" ")[0] for x in s]
        self.assertEqual(levels, ["super"] * 5 + ["alert"])
        self.assertEqual(s[-1], "ticket 2103: STUCK alert at stage 2 (Building) since 1700000240")
        self.assertIn("stuck alerts: 6", self.lines)
        self.assertFalse([x for x in self.lines if x.startswith("ticket 2102:")], "a closed row never shows as stuck")

    def test_open_escalations_last(self):
        e = [x for x in self.lines if ": ESCALATED " in x]
        self.assertEqual(len(e), len(readapi.escalations(self.ro)))
        self.assertEqual(len(e), 2)
        self.assertTrue(e[0].startswith("ticket 2001: ESCALATED ready, to "), e[0])
        self.assertEqual(e[1], "ticket 2105: ESCALATED back_to_4_from_5, to Head: the same row went back from Ready to merge to In reads twice (last: NEW_COMMIT)")
        self.assertEqual(self.lines[-2:], e)
        self.assertIn("open escalations: 2", self.lines)

    def test_the_sections_come_in_the_contract_order(self):
        at = self.lines.index
        self.assertLess(at("stage 7 Released: 1"), at("PARTIAL rows: 2"))
        self.assertLess(at("ticket 2100: PARTIAL 1 of 2 (stage 5)"), at("stuck alerts: 6"))
        self.assertLess(at("stuck alerts: 6"), at("open escalations: 2"))
        self.assertEqual(self.lines[-1][:len("ticket 2105: ESCALATED")], "ticket 2105: ESCALATED")

    def test_api_pipeline_serves_the_same_lines_through_route(self):
        self.assertEqual(readapi.route(self.ro, "/api/pipeline"), (200, {"lines": self.lines}))
        self.assertEqual(readapi.route(self.ro, "/api/pipeline/x")[0], 404)
        self.assertEqual(readapi.route(self.ro, "/api/pipeline?since=1")[0], 400)       # no filters
        self.assertIn("/api/pipeline", readapi.__doc__)


class Cli(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = os.path.join(tempfile.mkdtemp(), "new.db")
        build(cls.path).close()

    def md5(self):
        return hashlib.md5(Path(self.path).read_bytes()).hexdigest()

    def test_cli_report_prints_the_lines_and_writes_nothing(self):
        before = self.md5()
        got = subprocess.run([sys.executable, "-m", "bifrost.cli", "report", "--db", self.path], cwd=str(ROOT), capture_output=True, text=True, timeout=120,
                             env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(got.returncode, 0, got.stderr)
        with contextlib.closing(readapi.open_readonly(self.path)) as ro:
            want = readapi.pipeline_report(ro)
        self.assertEqual(got.stdout.splitlines(), want)
        self.assertIn("ticket 2100: PARTIAL 1 of 2 (stage 5)", want)
        self.assertEqual(self.md5(), before)

    def test_cli_report_in_process_same_lines(self):
        out = []
        self.assertEqual(cli.main(["report", "--db", self.path], out=out.append), 0)
        with contextlib.closing(readapi.open_readonly(self.path)) as ro:
            self.assertEqual(out, readapi.pipeline_report(ro))

    def test_no_database_is_exit_2_not_checked_and_makes_no_file(self):
        missing = os.path.join(tempfile.mkdtemp(), "none.db")
        out = []
        self.assertEqual(cli.main(["report", "--db", missing], out=out.append), 2)
        self.assertEqual(len(out), 1)
        self.assertIn("NOT CHECKED", out[0])
        self.assertFalse(os.path.exists(missing))

    def test_a_path_that_is_no_file_is_exit_2_without_waiting(self):
        fifo = os.path.join(tempfile.mkdtemp(), "fifo.db")                 # opening a FIFO to read waits for a writer without end
        os.mkfifo(fifo)
        got = subprocess.run([sys.executable, "-m", "bifrost.cli", "report", "--db", fifo], cwd=str(ROOT), capture_output=True, text=True, timeout=30,
                             env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(got.returncode, 2, got.stdout + got.stderr)
        self.assertIn("NOT CHECKED", got.stdout)

    def test_a_wrong_argument_is_refused(self):
        for argv in (["report", "--db"], ["report", "--db", self.path, "--apply"], ["report", "2001", "--db", self.path]):
            out = []
            self.assertEqual(cli.main(argv, out=out.append), 1, argv)
            self.assertTrue(out[0].startswith("REFUSED: "), out)


if __name__ == "__main__":
    unittest.main()
