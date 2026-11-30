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


def col(pr=7, sha=SHA, by="mergify[bot]", ticket="1819", outside=False, name="MERGED", time=T, head="h" * 40):
    return dict(event_id="github:pr:%d:merged:%s" % (pr, sha), source="github", source_id="pr:%d:merged:%s" % (pr, sha), name=name, ticket=ticket, head_sha=head,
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


HEAD = "e" * 40


def ci(name="Tests passed", result="pass", head=HEAD, time="2026-11-30T21:40:00+04:00"):
    return dict(event_id="github:check_run:1", source="github", source_id="check_run:1", name="CI_RESULT", ticket="1819", head_sha=head, actor="github-actions[bot]",
                time=time, result=result, evidence="u", outside_pipeline=False, check=name, run_id=1)


class GhStateFacts(unittest.TestCase):
    """Hawkeye 01:34: per merged ticket {pr, merged_at, head_sha, merge_sha, checks} for the gh_state writer (bifrost #596). Nothing guessed."""
    KEYS = ("pr", "merged_at", "head_sha", "merge_sha", "checks")

    def facts(self, cols):
        return me.drive_collector_merges(cols)["events"][0]["event"]["gh_state_facts"]

    def test_full_event_gives_all_five_fields(self):
        f = self.facts([ci("Scan", time="2026-11-30T21:41:00+04:00"), ci(), col(head=HEAD)])
        iso = datetime.datetime.fromtimestamp(TS, datetime.timezone.utc).isoformat().replace("+00:00", "Z")
        self.assertEqual(f, dict(pr=7, merged_at=iso, head_sha=HEAD, merge_sha=SHA,
                                 checks=[["Tests passed", "success", TS - 161], ["Scan", "success", TS - 101]]))

    def test_event_of_collector_carries_the_fields(self):
        e = me.event_of_collector(col(head=HEAD))
        self.assertEqual((e["head_sha"], e["merge_sha"], e["checks"]), (HEAD, SHA, None))

    def test_no_check_runs_is_not_checked_never_guessed(self):
        f = self.facts([col(head=HEAD), ci(head="z" * 40)])
        self.assertIsNone(f["checks"])

    def test_non_pass_result_is_not_called_a_conclusion_we_do_not_have(self):
        f = self.facts([ci(result="fail"), col(head=HEAD)])
        self.assertEqual(f["checks"][0][1], "fail")

    def test_short_or_missing_head_sha_is_refused_none(self):
        for bad in ("abc1234", None, "g" * 40, "h" * 39):
            c = col(head=HEAD); c["head_sha"] = bad
            self.assertIsNone(me.event_of_collector(c)["head_sha"], bad)
            self.assertIsNone(self.facts([c])["head_sha"])

    def test_short_merge_sha_is_refused_none_in_facts(self):
        e = me.event_of_collector(col(sha="abc1234"))
        self.assertIsNone(e["merge_sha"])

    def test_unreadable_time_gives_no_merged_at(self):
        self.assertIsNone(me.event_of_collector(col(time="soon"))["merged_at"])

    def test_existing_keys_unchanged(self):
        e = me.event_of_collector(col(head=HEAD))
        self.assertEqual((e["pr"], e["sha"], e["ts"], e["title"], e["ticket"]), (7, SHA, TS, None, "1819"))


if __name__ == "__main__":
    unittest.main()
