"""Row 2133: a new stage 0 ticket has no stage clock start (sweep.json stage 0 clock list is empty, so the sweep reads row["entered"]; intake never wrote it).
Red tests: new_row carries an int `entered` equal to ts; apply_creates writes it through guard.write(mode="create"); the real sweep gives no "no stage clock start" for such a row;
the pure planner tools/entered_backfill.py plan(rows) -> (planned, not_checked) lists the stage 0 rows that lack it and writes nothing. Fakes only: no sqlite, no network, nothing live."""
import asyncio
import copy
import importlib
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))
from bifrost import kv_intake, kv_ledger, sweep_runner  # noqa: E402
import sweep_tick  # noqa: E402
import sweep_events  # noqa: E402
import dume_create_fake  # noqa: E402

SWEEP = json.loads((ROOT / "engine" / "rules" / "sweep.json").read_text())
EV = {"ticket": "7", "time": "2026-12-01T04:00:00Z", "event_id": "e"}
TS = 1796097600
NOW = TS + 3600 * 5
NO_CLOCK = "no stage clock start"


class Guard:
    def __init__(self, raises=False):
        self.calls, self.raises = [], raises

    async def write(self, b, key, new, *, by, cmd, mode="update", **kw):
        if self.raises:
            raise AssertionError("the planner must not write")
        self.calls.append({"key": key, "mode": mode, "new": copy.deepcopy(new)})
        return 1


class Kvl:
    def __init__(self, store=None, raises=False):
        self.store, self.guard = store or {}, Guard(raises)
        self.b, self.log_path = None, None
        self.loop = asyncio.new_event_loop()
    def _run(self, c):
        return self.loop.run_until_complete(c)
    def get(self, t):
        return None
    def rows(self):
        return copy.deepcopy(self.store)


def row0(**more):
    r = kv_intake.new_row(EV, "t")
    r.pop("entered", None)      # a stage 0 row written before this fix
    r.update(more)
    return r


class NewRow(unittest.TestCase):
    def test_a_stage_0_row_gets_entered(self):
        r = kv_intake.new_row(EV, "t")
        self.assertIn("entered", r)
        self.assertIs(type(r["entered"]), int)
        self.assertEqual(r["entered"], r["ts"])
        self.assertEqual(r["entered"], TS)


class ApplyCreates(unittest.TestCase):
    def test_the_create_write_holds_entered(self):
        kvl = Kvl()
        kvl.get = lambda t: (kvl.guard.calls[-1]["new"], 1)      # row 2261: the create is read back
        res = kv_intake.apply_creates(kvl, [("7", EV)], lambda t: {"status": "done", "detail": {"_data": {t: {"title": "T", "number": int(t), "body": "x"}}}}, create=dume_create_fake.direct_create(kvl))
        self.assertEqual(res["created"], [("7", 1)], res)
        self.assertEqual(len(kvl.guard.calls), 1)
        self.assertEqual(kvl.guard.calls[0]["mode"], "create")
        self.assertEqual(kvl.guard.calls[0]["new"].get("entered"), TS)


class Sweep(unittest.TestCase):
    def test_sweep_counts_stage_0_from_entered(self):
        tk, notes = sweep_tick.tickets_from_rows({"7": kv_intake.new_row(EV, "t")})
        self.assertEqual(notes, [])
        rep = sweep_runner.run(tk, NOW, lambda n, t: {}, sweep=SWEEP)
        self.assertEqual([n for n in rep["not_checked"] if NO_CLOCK in n["why"]], [])
        self.assertEqual(rep["visits"], ["7"])


class Producer(unittest.TestCase):
    def test_producer_writes_merged_for_stage_5(self):
        """Only what a recorded stage event proves: a stage 5 row whose log ends in stage 5 gets one MERGED entry at that event time. A stage 5 row with no stage event is NOT CHECKED (no time source is invented)."""
        row5 = {"row": 9, "stage": 5, "stage_numbering": 2, "ts": TS, "release": "", "owner": "", "pr": None, "hold": ""}
        evs = [{"ticket": "9", "to": 5, "ts": TS + 10, "actor": "x"}]
        entries, lines, _ = sweep_events.build({"9": row5, "10": dict(row5, row=10)}, evs, SWEEP)
        self.assertEqual(entries, [{"ticket": "9", "event": "MERGED", "ts": TS + 10}])
        self.assertEqual(lines, ["NOT CHECKED: ticket 10: no stage event"])

    def test_producer_writes_one_merged_each_for_rows_2099_and_2119(self):
        """AP4 exact value: two stage 5 rows (2099, 2119), each with a recorded stage 5 event, get 2 MERGED entries, one each."""
        row5 = {"stage": 5, "stage_numbering": 2, "ts": TS, "release": "", "owner": "", "pr": None, "hold": ""}
        rows = {"2099": dict(row5, row=2099), "2119": dict(row5, row=2119)}
        evs = [{"ticket": "2099", "to": 5, "ts": TS + 10, "actor": "x"}, {"ticket": "2119", "to": 5, "ts": TS + 20, "actor": "x"}]
        entries, lines, _ = sweep_events.build(rows, evs, SWEEP)
        self.assertEqual(sorted(entries, key=lambda e: e["ticket"]), [{"ticket": "2099", "event": "MERGED", "ts": TS + 10}, {"ticket": "2119", "event": "MERGED", "ts": TS + 20}])
        self.assertEqual(lines, [])


class Backfill(unittest.TestCase):
    def mod(self):
        return importlib.import_module("entered_backfill")

    def test_backfill_plans_entered_and_writes_nothing(self):
        rows = {"7": row0(), "8": row0(row=8, ts=TS + 60)}
        planned, nc = self.mod().plan(rows)
        self.assertEqual(sorted(planned, key=lambda p: p["ticket"]), [{"ticket": "7", "entered": TS}, {"ticket": "8", "entered": TS + 60}])
        self.assertEqual(nc, [])

    def test_backfill_plans_19_rows_and_writes_nothing(self):
        """AP3 exact value: 19 stage 0 rows with a recorded ts give 19 planned, 0 not checked, 0 writes."""
        kvl = Kvl({str(100 + i): row0(row=100 + i, ts=TS + i) for i in range(19)}, raises=True)
        planned, nc = self.mod().plan(kvl.rows())
        self.assertEqual(len(planned), 19)
        self.assertEqual(sorted(p["entered"] for p in planned), [TS + i for i in range(19)])
        self.assertEqual(nc, [])
        self.assertEqual(kvl.guard.calls, [])

    def test_no_recorded_entry_is_not_checked(self):
        bad = {"1": row0(), "2": row0(), "3": row0(), "4": row0()}
        del bad["1"]["ts"]
        bad["2"]["ts"] = True
        bad["3"]["ts"] = -5
        bad["4"]["ts"] = "1796097600"
        planned, nc = self.mod().plan(bad)
        self.assertEqual(planned, [])
        self.assertEqual(sorted(nc), sorted("NOT CHECKED: ticket %s: no recorded entry time" % t for t in bad))

    def test_rows_at_stage_1_and_2_are_ignored(self):
        rows = {"5": row0(stage=1), "6": row0(stage=2), "7": row0()}
        planned, nc = self.mod().plan(rows)
        self.assertEqual(planned, [{"ticket": "7", "entered": TS}])
        self.assertEqual(nc, [])

    def test_plan_writes_nothing(self):
        kvl = Kvl({"7": row0()}, raises=True)
        planned, nc = self.mod().plan(kvl.rows())
        self.assertEqual(planned, [{"ticket": "7", "entered": TS}])
        self.assertEqual(kvl.guard.calls, [])


if __name__ == "__main__":
    unittest.main()
