"""Row 1824 (C15, stage 2): the writer reads the COLLECTOR's MERGED event (the shape collector._ev makes) and drives merge_event. Real ledger; shadow first. MERGED_EXTERNAL is not read here (another row adds the table row)."""
import datetime
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import db, ledger, merge_event as me  # noqa: E402

SHA = "a" * 40
T = "2026-11-30T21:42:41+04:00"
TS = int(datetime.datetime.fromisoformat(T).timestamp())


def col(pr=7, sha=SHA, by="mergify[bot]", ticket="1819", outside=False, name="MERGED", time=T):
    return dict(event_id="github:pr:%d:merged:%s" % (pr, sha), source="github", source_id="pr:%d:merged:%s" % (pr, sha), name=name, ticket=ticket, head_sha="h" * 40,
                actor=by, time=time, result="pass", evidence=sha, outside_pipeline=outside, pr=pr)


class CollectorMerged(unittest.TestCase):
    def test_a_collector_merged_event_becomes_the_ledger_envelope_in_shadow(self):
        r = me.drive_collector_merges([col()])
        e = r["events"][0]
        self.assertEqual((r["shadow"], r["writes"], e["ticket"], e["source_id"], e["ts"], e["actor"], e["event"]["type"]),
                         (True, 0, "1819", "pr:7:merged:" + SHA, TS, "mergify[bot]", "MERGED"))

    def test_other_events_are_ignored_and_counted(self):
        r = me.drive_collector_merges([col(name="HEAD_CHANGED"), col(name="PR_REVERTED"), col()])
        self.assertEqual((len(r["events"]), r["ignored"]), (1, 2))

    def test_no_ticket_or_an_unreadable_time_or_no_sha_is_not_checked_never_guessed(self):
        r = me.drive_collector_merges([col(ticket=None), col(pr=8, sha="b" * 40, time="soon"), col(pr=9, sha="c" * 40, ticket="5") | {"evidence": None}])
        self.assertEqual((r["events"], len(r["not_checked"])), ([], 3))

    def test_live_writes_through_the_ledger_once_and_a_second_run_writes_nothing(self):
        con = db.migrate(db.connect())
        for i, (t, x) in enumerate([("TICKET_CREATED", {}), ("READY_CHECK_PASSED", {"body_hash": "h"}), ("BUILD_ENTRY_CHECKED", {"result": "pass"}),
                                    ("BUILD_EXIT_CHECKED", {"result": "pass"}), ("QA_PASSED", {})]):
            ledger.submit(con, {"ticket": "1819", "source": "x", "source_id": "s%d" % i, "event": dict({"type": t}, **x), "actor": "a", "role": "GitHub", "ts": 10 + i}, 20)
        w = me.ledger_writer(con, TS)
        r = me.drive_collector_merges([col()], live=True, write=w)
        self.assertEqual((r["writes"], me.ledger_stage_of(con)("1819")), (1, "5"))
        done = set(r["checked"])
        self.assertEqual(me.drive_collector_merges([col()], live=True, write=w, done=done)["writes"], 0)

    def test_a_hand_merge_is_marked_and_the_dedup_id_is_the_collectors(self):
        e = me.drive_collector_merges([col(by="human", outside=True)])["events"][0]
        self.assertEqual((e["event"].get("hand_merge"), e["source_id"]), (True, "pr:7:merged:" + SHA))


if __name__ == "__main__":
    unittest.main()
