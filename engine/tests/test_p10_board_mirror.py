"""P10 D7: the record of a board write. BOARD_MIRRORED is the fact "Dum-E's mirror wrote this board field of this ticket": body field (status or release), value, written_ts (whole seconds), the envelope's source says who.
The fold keeps the newest write per field in ticket_state (state.board); the board_status section of the views reads only that. A BOARD_SET order (drift.py) is an order, never a record.
No mirror executor, no board write, no network here: the record, the fold and the view only."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tower"))

T0 = 1_795_000_000


class Mirror(unittest.TestCase):
    def setUp(self):
        from bifrost import dume
        from bifrost import readapi
        import views_build
        self.dume, self.ra, self.vb = dume, readapi, views_build
        self.tmp = tempfile.TemporaryDirectory(prefix="p10m-")
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "ledger.db")
        self.gw = dume.Gateway(self.db, now=lambda: T0 + 10_000, backup=False, catch_up=False)
        self.addCleanup(self.gw.close)
        self.n = {}
        self.put("1", "TICKET_CREATED", stage=0, title="t")

    def put(self, ticket, kind, stage=None, ts=T0, expect="accepted", **body):
        self.n[ticket] = self.n.get(ticket, 0) + 1
        env = {"ticket": ticket, "seq": self.n[ticket], "source": "engine", "source_id": f"{ticket}-{self.n[ticket]}-{kind}", "event": dict(body, kind=kind), "actor": "dume-bot", "role": "Engine", "ts": ts}
        if stage is not None:
            env["stage"] = stage
        got = self.gw.append(env)
        if got["status"] != "accepted":
            self.n[ticket] -= 1
        self.assertEqual(got["status"], expect, got)
        return got

    def mirrored(self, ticket="1", field="status", value="2 Build", at=T0 + 100, **kw):
        return self.put(ticket, "BOARD_MIRRORED", ts=at + 1, field=field, value=value, written_ts=at, **kw)

    def board(self, ticket="1"):
        return (self.gw.state(ticket) or {}).get("board")

    def section(self, ticket="1"):
        panel = self.vb.build_panel(self.db, now=T0 + 500)
        return panel["tickets"][ticket]["sections"]["board_status"]


class BoardMirrored(Mirror):
    def test_a_result_fills_the_state_board_field_and_the_view_section(self):
        self.mirrored()
        self.assertEqual(self.board()["status"], {"value": "2 Build", "written_ts": T0 + 100, "source": "engine"})
        sec = self.section()
        self.assertEqual((sec["status"], sec["time"]), ("2 Build", self.dume.dubai(T0 + 100)))

    def test_status_and_release_are_kept_apart(self):
        self.mirrored(field="status", value="2 Build")
        self.mirrored(field="release", value="v1.2", at=T0 + 50)
        self.assertEqual({k: v["value"] for k, v in self.board().items()}, {"status": "2 Build", "release": "v1.2"})
        self.assertEqual(self.section()["release"], "v1.2")

    def test_a_board_set_order_alone_does_not_fill_board_status(self):
        self.put("1", "BOARD_SET", field="status", value="2 Build", key="k", board_status="2 Build")
        self.assertIsNone(self.board())
        self.assertEqual(self.section(), "not checked")

    def test_no_result_at_all_reads_not_checked(self):
        self.assertEqual(self.section(), "not checked")

    def test_an_unknown_field_is_refused(self):
        self.put("1", "BOARD_MIRRORED", ts=T0 + 5, expect="rejected", field="owner", value="x", written_ts=T0 + 4)
        self.assertIsNone(self.board())

    def test_a_result_for_a_ticket_that_does_not_exist_is_refused(self):
        self.put("999", "BOARD_MIRRORED", ts=T0 + 5, expect="rejected", field="status", value="2 Build", written_ts=T0 + 4)
        self.assertIsNone(self.gw.state("999"))

    def test_a_result_without_a_value_or_a_whole_time_is_refused(self):
        for bad in (dict(field="status", value="", written_ts=T0), dict(field="status", value="2 Build"), dict(field="status", value="2 Build", written_ts=1.5), dict(value="2 Build", written_ts=T0)):
            self.put("1", "BOARD_MIRRORED", ts=T0 + 5, expect="rejected", **bad)

    def test_an_older_result_does_not_overwrite_a_newer_one(self):
        self.mirrored(value="3 QA", at=T0 + 200)
        self.mirrored(value="2 Build", at=T0 + 100)                                   # arrives later, was written earlier: recorded in the log, not in the state
        self.assertEqual(self.board()["status"]["value"], "3 QA")
        self.assertEqual(len([e for e in self.ra.ledger_events(self.gw.con, "1") if e["kind"] == "BOARD_MIRRORED"]), 2)
        self.mirrored(value="4 Read", at=T0 + 300)                                     # a newer one does
        self.assertEqual(self.board()["status"]["value"], "4 Read")

    def test_two_results_written_in_the_same_second_the_later_recorded_one_is_kept(self):
        """Found in the read of the mirror executor: with `>` the state kept the first value, so the next run saw state != order and sent it again."""
        self.mirrored(value="2 Build", at=T0 + 100)
        self.mirrored(value="3 QA", at=T0 + 100)
        self.assertEqual(self.board()["status"], {"value": "3 QA", "written_ts": T0 + 100, "source": "engine"})
        live = self.gw.state("1")
        self.gw.rebuild()
        self.assertEqual(self.gw.state("1"), live)                                    # replay in event order gives the same kept value

    def test_replay_twice_gives_the_same_state(self):
        self.mirrored(value="3 QA", at=T0 + 200)
        self.mirrored(value="2 Build", at=T0 + 100)
        self.mirrored(field="release", value="v1.2", at=T0 + 150)
        live = self.gw.state("1")
        self.gw.rebuild()
        first = self.gw.state("1")
        self.gw.rebuild()
        self.assertEqual((first, self.gw.state("1"), self.gw.self_check()), (live, live, []))


if __name__ == "__main__":
    unittest.main()
