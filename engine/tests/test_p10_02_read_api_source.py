"""P10-02 'views built from the read API': pins of what holds on main. views_build reads the ledger ONLY through readapi accessors (open_readonly, ledger_states, ledger_events);
fed with those accessors' rows alone (a connection that refuses every SQL call) it builds the same release.json and panel.json as the build from the database file; it writes no board
field and no ledger row. There is no second builder variant: the one builder IS the read-API build (recorded as a GAP of the plan row text, not a missing feature)."""
import ast
import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tower"))
from tests.test_p10_views import make_ledger, T0  # noqa: E402


class Refusing:
    """a stand-in connection: any SQL call is a failure, close is counted."""
    closed = 0

    def execute(self, *a, **k):
        raise AssertionError("views_build ran SQL itself: %r" % (a,))
    executescript = executemany = cursor = execute

    def close(self):
        type(self).closed += 1


class ReadApiSource(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="p1002-")
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "ledger.db")
        make_ledger(self.db, 6)
        import views_build
        from bifrost import readapi
        self.vb, self.ra = views_build, readapi
        con = readapi.open_readonly(self.db)
        self.states, self.events = readapi.ledger_states(con), readapi.ledger_events(con)
        con.close()
        Refusing.closed = 0

    def fed(self, fn, *a, **k):
        """runs a builder with the read API replaced by the fixture rows and a connection that refuses SQL. -> (result, calls)"""
        calls = []
        with mock.patch.object(self.ra, "open_readonly", lambda p: calls.append(("open", p)) or Refusing()), \
                mock.patch.object(self.ra, "ledger_states", lambda c: calls.append("states") or [dict(s) for s in self.states]), \
                mock.patch.object(self.ra, "ledger_events", lambda c, t=None: calls.append("events") or [dict(e) for e in self.events]):
            return fn("fixture.db", *a, **k), calls

    def test_release_from_read_api_rows_equals_release_from_the_database(self):
        want = self.vb.build_release(self.db, now=T0)
        got, calls = self.fed(self.vb.build_release, now=T0)
        self.assertEqual(got, want)
        self.assertEqual(calls, [("open", "fixture.db"), "states", "events"])
        self.assertEqual(Refusing.closed, 1)

    def test_panel_from_read_api_rows_equals_panel_from_the_database(self):
        want = self.vb.build_panel(self.db, now=T0, required=("Tests passed",))
        got, calls = self.fed(self.vb.build_panel, now=T0, required=("Tests passed",))
        self.assertEqual(got, want)
        self.assertEqual(calls, [("open", "fixture.db"), "states", "events"])
        self.assertEqual(len(got["tickets"]), 6)
        self.assertEqual(got["required"], ["Tests passed"])

    def test_the_fixture_build_holds_the_values_the_events_name_not_only_equal_builds(self):
        got, _ = self.fed(self.vb.build_release, now=T0)
        rows = {r["id"]: r for v in got["rels"].values() for r in v}
        self.assertEqual(got["at"], T0)
        self.assertEqual((rows[3002]["pr"], rows[3002]["prs"], rows[3002]["title"], rows[3002]["owner"], rows[3002]["release"]), (4002, [4002], "Row 2 title", "lead-2", "1.2.0"))
        self.assertEqual((rows[3002]["gh_stage"], rows[3001]["gh_stage"], rows[3001]["pr"]), (3, None, ""))
        self.assertEqual(got["sources"]["3002"], {"release": "TICKET_CREATED", "pr": "PR_OPENED"})
        self.assertEqual(got["sources"]["3001"]["pr"], "not checked")

    def test_closed_is_stage_5_or_more_and_tagged_is_stage_6_exactly(self):
        self.states = [dict(s, stage=st) for s, st in zip(self.states[:4], (4, 5, 6, 7))]
        got, _ = self.fed(self.vb.build_release, now=T0)
        rows = {r["id"]: (r["closed"], r["tagged"]) for v in got["rels"].values() for r in v}
        self.assertEqual(rows, {3000: (False, False), 3001: (True, False), 3002: (True, True), 3003: (True, False)})

    def test_every_ticket_row_comes_from_a_ledger_states_row_and_nothing_else(self):
        self.states = self.states[:2]
        got, _ = self.fed(self.vb.build_release, now=T0)
        self.assertEqual(sorted(r["id"] for v in got["rels"].values() for r in v), [3000, 3001])

    def test_a_read_api_failure_is_not_checked_and_writes_no_file(self):
        out = os.path.join(self.tmp.name, "views")
        with mock.patch.object(self.ra, "ledger_events", side_effect=RuntimeError("boom")):
            with self.assertRaises(self.vb.NotChecked) as c:
                self.vb.build_all(self.db, out, now=T0)
        self.assertIn("ledger unreadable", str(c.exception))
        self.assertFalse(os.path.exists(os.path.join(out, "release.json")))
        self.assertFalse(os.path.exists(os.path.join(out, "panel.json")))

    def test_the_connection_is_closed_when_a_read_fails(self):
        with mock.patch.object(self.ra, "open_readonly", lambda p: Refusing()), \
                mock.patch.object(self.ra, "ledger_states", side_effect=RuntimeError("x")):
            with self.assertRaises(self.vb.NotChecked):
                self.vb.build_release(self.db, now=T0)
        self.assertEqual(Refusing.closed, 1)

    def test_the_database_is_opened_read_only_a_write_is_refused(self):
        con = self.ra.open_readonly(self.db)
        self.addCleanup(con.close)
        with self.assertRaises(Exception) as c:
            con.execute("DELETE FROM event_log")
        self.assertIn("readonly", str(c.exception).lower())

    def test_building_changes_no_ledger_byte_and_no_board_field(self):
        before = hashlib.sha256(Path(self.db).read_bytes()).hexdigest()
        out = os.path.join(self.tmp.name, "v")
        rel, pan = self.vb.build_all(self.db, out, now=T0)
        self.assertEqual(hashlib.sha256(Path(self.db).read_bytes()).hexdigest(), before)
        rows = [r for v in rel["rels"].values() for r in v]
        self.assertTrue(rows)
        self.assertTrue(all(r["status"] is None and r["in_project"] is False and r["src"] == "event_log" for r in rows))
        for t in pan["tickets"].values():
            self.assertEqual(t["sections"]["board_status"], "not checked")
        self.assertEqual(sorted(os.listdir(out)), ["panel.json", "release.json"])

    def test_views_build_holds_no_sql_and_no_database_module_of_its_own(self):
        src = (ENGINE / "tower" / "views_build.py").read_text()
        tree = ast.parse(src)
        mods = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                mods |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                mods.add((n.module or "").split(".")[0])
        self.assertNotIn("sqlite3", mods)
        self.assertIn("readapi", {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names})
        for w in ("SELECT ", "INSERT ", "UPDATE ", "DELETE ", "PRAGMA"):
            self.assertNotIn(w, src)

    def test_the_read_api_accessors_return_the_row_shape_the_builder_reads(self):
        self.assertEqual(set(self.states[0]), {"ticket", "seq", "stage", "sub_state", "work_state", "state", "since"})
        self.assertIsInstance(self.states[0]["state"], dict)
        self.assertEqual(set(self.events[0]), {"id", "ticket", "seq", "kind", "body", "stage", "head", "actor", "role", "ts", "time_dubai", "result", "evidence", "run_id", "finished_ts", "source"})
        self.assertIsInstance(self.events[0]["body"], dict)
        self.assertEqual([e["id"] for e in self.events], sorted(e["id"] for e in self.events))

    def test_two_events_of_one_ticket_keep_their_ledger_order_in_history_and_in_the_newest_value(self):
        """the builder groups events per ticket in the order the read API gives them (seq order): history lists the moves oldest first, and the PR shown is the newest event's."""
        extra = dict(next(e for e in self.events if e["ticket"] == "3002" and e["kind"] == "PR_OPENED"), id=10 ** 6, seq=6, stage=4, ts=T0 - 50, body={"kind": "PR_OPENED", "pr": 7777})
        self.events = self.events + [extra]
        rel, _ = self.fed(self.vb.build_release, now=T0)
        row = next(r for v in rel["rels"].values() for r in v if r["id"] == 3002)
        self.assertEqual((row["pr"], rel["sources"]["3002"]["pr"]), (7777, "PR_OPENED"))
        pan, _ = self.fed(self.vb.build_panel, now=T0, required=("Tests passed",))
        hist = pan["tickets"]["3002"]["sections"]["history"]
        self.assertEqual([h["seq"] for h in hist], [1, 2, 6])
        self.assertEqual([(h["from"], h["to"]) for h in hist][:2], [("(none)", "0 Backlog"), ("0 Backlog", "3 QA")])


if __name__ == "__main__":
    unittest.main()
