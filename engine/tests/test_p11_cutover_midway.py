"""P11-15: what the cutover does when the gateway refuses a row while writing, after the whole list passed the checks. A pin of what the docstrings of
bifrost/cutover.py now state: the refusal is reported in `rejected` (and as one row of the table rejected, one more for every rerun), the rows before it AND
after it stay written, each row is its own write (no outer transaction), exit exactly 1, a second run completes the list.

The only input known to reach this, a title with a lone surrogate, is refused up front since P11-18 (test_a_lone_surrogate_title_is_refused_up_front), nothing
written. So the refusal here is made in three ways, none of them a stubbed append:
  - REAL, no patch: an event id used before by another ticket (IR-3: the event cutover:1803 is on ticket 9999);
  - REAL gateway built with decide= raising dume.Refused for one ticket (a decider refusal);
  - REAL gateway of which a concurrent writer takes the ticket first (the append answers 'conflict').
Only the tests of the two exit conditions (in_ledger == rows, rejected empty) and of rebuild_equals_live use a STUB, a Gateway subclass that lies: the two
guards cover each other for every real input, so no real input can tell them apart. Each test says which."""
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
T0 = 1795000000
BAD = "\ud800"
ROWS = [{"row": 1801 + n, "title": t} for n, t in enumerate(["First", "Second", "Third", "Fourth", "Fifth"])]
EVENTS = ["1801", "1802", "1804", "1805"]            # the written ones when 1803 is refused


class Base(unittest.TestCase):
    def setUp(self):
        from bifrost import cutover, dume
        self.cutover, self.dume = cutover, dume
        self.Real = dume.Gateway
        self.dir = tempfile.TemporaryDirectory(prefix="p11-mid-")
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "ledger.db")
        self.list = os.path.join(self.dir.name, "list.json")
        self.write_list(ROWS)

    def write_list(self, rows):
        Path(self.list).write_text(json.dumps(rows), encoding="utf-8")      # ascii escapes: a lone surrogate is written as \ud800

    def cli(self, *extra):
        out = io.StringIO()
        code = self.cutover.main([self.path, self.list, "--now", str(T0), *extra], out=out)
        return code, out.getvalue()

    def q(self, sql):
        con = sqlite3.connect("file:" + self.path + "?mode=ro", uri=True)
        try:
            return con.execute(sql).fetchall()
        finally:
            con.close()

    def cutover_tickets(self):
        return [r[0] for r in self.q("SELECT ticket FROM event_log WHERE source = 'cutover' AND ticket != '9999' ORDER BY id")]

    def rejected(self):
        return self.q("SELECT count(*) FROM rejected")[0][0]

    def preload_id_used_by_another_ticket(self):
        """The event id cutover:1803 is used on ticket 9999, with other content: the checks pass (1803 has no events of its own), the gateway refuses (IR-3)."""
        gw = self.Real(self.path, now=lambda: T0)
        try:
            res = gw.append({"ticket": "9999", "seq": 1, "source": "cutover", "source_id": "1803", "stage": 0, "actor": "cutover", "role": "Engine", "ts": T0,
                             "event": {"kind": "TICKET_CREATED", "active_sprint": True, "title": "elsewhere"}})
            self.assertEqual(res["status"], "accepted", res)
        finally:
            gw.close()

    def patched(self, factory):
        return mock.patch.object(self.cutover.dume, "Gateway", factory)

    def refusing_decider(self, ticket):
        fold = self.dume.fold

        def decide(state, env):
            if env["ticket"] == ticket:
                raise self.dume.Refused("the decider says no to " + ticket)
            return fold(state, env)
        return decide


class UpFront(Base):
    def test_a_lone_surrogate_title_is_refused_up_front(self):
        """P11-18: the title that used to be the refusal midway is now refused by the checks: exit 1, no ledger, nothing written, dry run or apply."""
        self.write_list([dict(r, title=BAD) if r["row"] == 1803 else r for r in ROWS])
        for extra in ((), ("--apply",)):
            code, text = self.cli(*extra)
            self.assertEqual(code, 1, text)
            self.assertIn("refused: 1803: the title cannot be stored", text)
            self.assertFalse(os.path.exists(self.path), "no ledger made")

    def test_the_whole_list_check_writes_nothing_for_a_repeated_row_either(self):
        self.write_list(ROWS + [{"row": 1801, "title": "again"}])
        got = self.cutover.run(self.path, json.loads(Path(self.list).read_text()), T0)
        self.assertEqual((got["created"], len(got["rejected"])), (0, 1))
        self.assertFalse(os.path.exists(self.path))


class MidwayReal(Base):
    """The refusal is the gateway's own, nothing stubbed."""

    def test_an_event_id_used_by_another_ticket_is_refused_midway_rows_before_and_after_stay_written(self):
        self.preload_id_used_by_another_ticket()
        code, text = self.cli("--apply")
        self.assertEqual(code, 1, text)                                       # exactly 1: not 0, not 2, not a traceback
        self.assertIn("refused: 1803:", text)
        self.assertIn("IR-3", text)
        self.assertIn("4 in the ledger (4 created, 0 there before)", text)
        self.assertIn("rebuild equals live: yes", text)
        self.assertEqual(self.cutover_tickets(), EVENTS)                       # before AND after the refusal: no break, no rollback
        self.assertEqual(self.rejected(), 1)
        self.assertLess(text.index("refused: 1803:"), text.index("4 in the ledger"), "the refusal line comes before the summary")

    def test_refusal_is_in_the_run_result(self):
        self.preload_id_used_by_another_ticket()
        got = self.cutover.run(self.path, ROWS, T0)
        self.assertEqual((got["rows"], got["created"], got["duplicate"], got["in_ledger"]), (5, 4, 0, 4))
        self.assertEqual([t for t, _ in got["rejected"]], ["1803"])
        self.assertTrue(got["rejected"][0][1])
        self.assertTrue(got["rebuild_equals_live"])

    def test_a_rerun_is_safe_for_events_but_adds_one_row_to_the_rejected_table_each_time(self):
        self.preload_id_used_by_another_ticket()
        self.assertEqual(self.cli("--apply")[0], 1)
        for n in (2, 3):
            code, text = self.cli("--apply")
            self.assertEqual(code, 1, text)
            self.assertIn("4 in the ledger (0 created, 4 there before)", text)
            self.assertEqual(self.cutover_tickets(), EVENTS)                   # no event twice
            self.assertEqual(self.rejected(), n)                               # but the refusal is listed again

    def test_dry_run_does_not_see_a_midway_refusal_and_writes_nothing(self):
        self.preload_id_used_by_another_ticket()
        before = (self.q("SELECT count(*) FROM event_log"), self.rejected())
        code, text = self.cli()
        self.assertEqual(code, 0, text)
        self.assertEqual((self.q("SELECT count(*) FROM event_log"), self.rejected()), before)


class MidwayRealGateway(Base):
    """A real Gateway, built the way cutover.run builds it, with a decider that refuses, or a concurrent writer."""

    def factory_with(self, **kw):
        Real = self.Real
        return lambda path, now: Real(path, now=now, **kw)

    def test_a_decider_refusal_midway_then_a_second_run_with_the_decider_gone_completes_the_list(self):
        with self.patched(self.factory_with(decide=self.refusing_decider("1803"))):
            code, text = self.cli("--apply")
        self.assertEqual(code, 1, text)
        self.assertIn("refused: 1803: the decider says no to 1803", text)
        self.assertEqual(self.cutover_tickets(), EVENTS)
        self.assertEqual(self.rejected(), 1)
        code, text = self.cli("--apply")                                       # the cause is gone
        self.assertEqual(code, 0, text)
        self.assertIn("5 rows in the list, 5 in the ledger (1 created, 4 there before)", text)
        self.assertEqual(sorted(self.cutover_tickets()), ["1801", "1802", "1803", "1804", "1805"])
        self.assertEqual(self.rejected(), 1, "a completing run adds no rejected row")

    def test_refusal_at_row_2_of_3_still_writes_row_3(self):
        rows = ROWS[:3]
        with self.patched(self.factory_with(decide=self.refusing_decider("1802"))):
            got = self.cutover.run(self.path, rows, T0)
        self.assertEqual((got["created"], [t for t, _ in got["rejected"]], got["in_ledger"]), (2, ["1802"], 2))
        self.assertEqual(self.cutover_tickets(), ["1801", "1803"])

    def test_a_concurrent_writer_that_takes_the_ticket_first_gives_a_conflict_that_is_reported_not_counted(self):
        Real = self.Real
        path, test = self.path, self

        class Racing(Real):
            def append(self, env):
                if env["ticket"] == "1803":
                    other = Real(path, now=lambda: T0)
                    try:
                        other.append(dict(env, source="other", source_id="x", seq=1))
                    finally:
                        other.close()
                return super().append(env)

        with self.patched(lambda p, now: Racing(p, now=now)):
            code, text = self.cli("--apply")
        self.assertEqual(code, 1, text)
        self.assertIn("refused: 1803:", text)
        self.assertIn("4 in the ledger (4 created, 0 there before)", text)    # a conflict is not a created row
        self.assertEqual(self.cutover_tickets(), EVENTS)

    def test_the_gateway_is_closed_after_a_refusal_and_after_an_error(self):
        made = []
        Real = self.Real

        def factory(p, now):
            made.append(Real(p, now=now, decide=self.refusing_decider("1803")))
            return made[-1]
        with self.patched(factory):
            self.cutover.run(self.path, ROWS, T0)
        self.assertEqual(len(made), 1)
        self.assertIsNone(made[0].con, "closed")

        def unavailable(state, env):
            if env["ticket"] == "1804":
                raise self.dume.Unavailable("no engine")                       # not caught by cutover: a traceback, rows before stay written (current behaviour)
            return self.dume.fold(state, env)
        with self.patched(lambda p, now: made.append(Real(p, now=now, decide=unavailable)) or made[-1]):
            with self.assertRaises(self.dume.Unavailable):
                self.cutover.run(os.path.join(self.dir.name, "second.db"), ROWS, T0)
        self.assertIsNone(made[-1].con, "closed")


class ExitConditions(Base):
    """STUB tests: a Gateway subclass that lies, because no real input tells these guards apart (see the module docstring)."""

    def stub(self, **methods):
        Real = self.Real
        Sub = type("Stub", (Real,), methods)
        return self.patched(lambda p, now: Sub(p, now=now))

    def test_stub_a_refusal_for_a_row_that_is_nevertheless_counted_in_the_ledger_is_still_exit_1(self):
        Real = self.Real

        def append(self, env):
            res = Real.append(self, env)
            return {"status": "rejected", "reason": "stub says no"} if env["ticket"] == "1803" else res       # written AND refused: in_ledger == rows
        with self.stub(append=append):
            code, text = self.cli("--apply")
        self.assertEqual(code, 1, text)
        self.assertIn("5 in the ledger", text)
        self.assertIn("refused: 1803: stub says no", text)

    def test_stub_fewer_rows_in_the_ledger_than_in_the_list_with_no_refusal_is_exit_1(self):
        Real = self.Real

        def append(self, env):
            return {"status": "accepted", "seq": 1, "stage": 0} if env["ticket"] == "1803" else Real.append(self, env)     # says accepted, writes nothing
        with self.stub(append=append):
            code, text = self.cli("--apply")
        self.assertEqual(code, 1, text)
        self.assertIn("4 in the ledger (5 created, 0 there before)", text)
        self.assertNotIn("refused:", text)

    def test_stub_a_rebuild_that_differs_from_live_is_exit_1_and_says_no(self):
        with self.stub(self_check=lambda self: ["stub difference"]):
            code, text = self.cli("--apply")
        self.assertEqual(code, 1, text)
        self.assertIn("rebuild equals live: NO", text)


class CannotBeRun(Base):
    def test_a_ledger_file_that_is_not_a_database_is_exit_2_with_the_cannot_be_run_text(self):
        Path(self.path).write_bytes(b"this is not a database " * 200)
        for extra in ((), ("--apply",)):
            code, text = self.cli(*extra)
            self.assertEqual(code, 2, text)
            self.assertIn("cutover cannot be run:", text)

    def test_a_second_complete_run_adds_nothing_and_is_exit_0(self):
        self.assertEqual(self.cli("--apply")[0], 0)
        before = self.q("SELECT count(*) FROM event_log")[0][0]
        code, text = self.cli("--apply")
        self.assertEqual(code, 0, text)
        self.assertIn("5 rows in the list, 5 in the ledger (0 created, 5 there before)", text)
        self.assertEqual((self.q("SELECT count(*) FROM event_log")[0][0], self.rejected()), (before, 0))


if __name__ == "__main__":
    unittest.main()
