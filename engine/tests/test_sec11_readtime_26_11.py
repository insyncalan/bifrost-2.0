"""Plan box 3.2 (docs/bifrost-2.0-build-plan-24-11.md:84): 'Stage 1: every 4 h count tickets in build per FDE (target 10, range 10 to 15); the Head fills the gap from stage 1.'
Rulings, verbatim:
  Wanda 26-11 09:04 (WO-M22883): "SEC11 ruled A (box owner): roster applied at the sweep and stored in the event, as built; old reports do not change when
  the roster does. Lang moves D3/C1 to this. Provisional with SEC11."
  Wanda 26-11 09:12 (WO-M22920): "My ruling on Lang's open point: under SEC11 A a read-time fdes= adds no names to a stored line (the sweep applies the roster);
  change that. Provisional with SEC11."
Before (3068242): scheduler.stored_balance_line(ticket, event, fdes) and report_lines(con, ..., fdes) named an FDE of fdes= missing from the stored count as 0.
Here: the line is the stored count only; fdes= at the read adds nothing (the parameter is kept and ignored). Box 3.2 stays unticked. Scratch database only."""
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, scheduler  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

H = 3600


def put(con, name, t):
    for by, ev, ts in t.log:
        ledger.submit(con, {"ticket": name, "event": ev, "signed_by": by, "order_ref": f"{name}-{ts}", "ts": ts}, XE)


def building(who):
    t = XT(1)
    t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": who, "points_hash": t.s["body_hash"]})
    return t


def names(text):
    m = re.search(r"\(target \d+, range \d+ to \d+\): (.*); \d+ in stage 1:", text)
    assert m, text
    if m.group(1) == "no FDE has a row in build":
        return []
    return [p.split(" ", 1)[0] for p in m.group(1).split(", ")]


class Pure(unittest.TestCase):
    EV = {"kind": "BALANCE_COUNT", "count": {"per_fde": {"cap": 1, "banner": 0}, "waiting_in_stage_1": 2, "target": 10, "range": [10, 15]}}

    def test_readtime_fdes_names_exactly_what_the_event_stored(self):
        got = scheduler.stored_balance_line("T1", self.EV, fdes=["fde-x"])
        self.assertEqual(names(got), ["banner", "cap"], got)
        self.assertNotIn("fde-x", got)

    def test_readtime_fdes_gives_the_line_of_no_list(self):
        self.assertEqual(scheduler.stored_balance_line("T1", self.EV, fdes=["fde-x", "cap"]), scheduler.stored_balance_line("T1", self.EV))

    def test_readtime_fdes_on_an_empty_stored_count_names_nobody(self):
        ev = {"kind": "BALANCE_COUNT", "count": {"per_fde": {}, "waiting_in_stage_1": 1, "target": 10, "range": [10, 15]}}
        got = scheduler.stored_balance_line("T1", ev, fdes=["fde-x"])
        self.assertEqual(got, "ticket T1: waiting in stage 1 for a builder (build balance count): in build per FDE (target 10, range 10 to 15): "
                              "no FDE has a row in build; 1 in stage 1: no FDE below target")


class Report(unittest.TestCase):
    def setUp(self):
        self.con = con = db.migrate(db.connect())
        put(con, "B1", building("cap"))
        t1 = XT(1)
        put(con, "T1", t1)
        scheduler.run_once(con, t1.s["stage_since"] + 4 * H, XE)

    def stored(self):
        (raw,), = self.con.execute("SELECT event FROM events WHERE ticket='T1' AND signed_by='Scheduler' AND event LIKE '%BALANCE_COUNT%'").fetchall()
        return json.loads(raw)["count"]["per_fde"]

    def by_seq(self, **kw):
        return {s: x for s, tk, x in scheduler.report_lines(self.con, **kw) if tk == "T1" and "build balance" in x}

    def test_readtime_report_lines_with_fdes_names_exactly_what_the_event_stored(self):
        got = self.by_seq(fdes=["fde-x"])
        self.assertEqual(len(got), 1, got)
        (line,) = got.values()
        self.assertEqual(names(line), sorted(self.stored()), line)
        self.assertNotIn("fde-x", line)

    def test_readtime_report_lines_with_fdes_is_the_report_with_no_list(self):
        self.assertEqual(self.by_seq(fdes=["fde-x", "fde-y"]), self.by_seq())


if __name__ == "__main__":
    unittest.main()
