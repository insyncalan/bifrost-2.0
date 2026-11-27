"""P9a Dum-E collector core (docs/implementation-plan.md, P9a). Tests first, standard library only, no network, no token.
The collector turns recorded GitHub payloads (tests/fixtures/p9a_stream/*.json, webhook shape) into engine events and hands each to an `emit(event_dict)` sink
(the P1 store plugs in there later). Done list (plan P9a, Alan 26-11 23:44):
  (1) the fixture stream replayed twice -> identical event list; (2) a revert PR is linked to its row; (3) a force-push gives HEAD_CHANGED;
  (4) an older run result arriving late does not replace a newer one on the same head; (5) the same source id twice -> one event.
LIMIT: payloads are recorded webhook-shaped samples, not a live GitHub read; the sink is a list here (no ledger, no engine decision)."""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
FIX = HERE / "fixtures" / "p9a_stream"
H1 = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"
H2 = "b2c3d4e5f60718293a4b5c6d7e8f9012345678a1"


def stream():
    return [json.loads(p.read_text()) for p in sorted(FIX.glob("[0-9][0-9]_*.json"))]


def replay(items):
    from bifrost.collector import Collector
    out = []
    c = Collector(out.append)
    for it in items:
        c.ingest(it)
    return out, c


class Done1Identical(unittest.TestCase):
    def test_replay_twice_identical(self):
        a, _ = replay(stream())
        b, _ = replay(stream())
        self.assertTrue(a)
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))

    def test_same_collector_second_pass_adds_nothing(self):
        out, c = replay(stream())
        n = len(out)
        for it in stream():
            c.ingest(it)
        self.assertEqual(len(out), n)

    def test_expected_event_names_in_order(self):
        out, _ = replay(stream())
        self.assertEqual([e["name"] for e in out], [
            "READY_FOR_QA", "CI_RESULT", "MERGIFY_RESULT", "HEAD_CHANGED", "CI_RESULT", "CI_RESULT", "HEAD_CHANGED",
            "MERGED", "PR_REVERTED", "TAG_CREATED", "MERGED"])

    def test_event_fields(self):
        out, _ = replay(stream())
        for e in out:
            for k in ("event_id", "source", "source_id", "name", "ticket", "head_sha", "actor", "time", "result", "evidence", "outside_pipeline"):
                self.assertIn(k, e, (k, e["name"]))
            self.assertEqual(e["event_id"], e["source"] + ":" + e["source_id"])
            self.assertTrue(e["time"].endswith("+04:00"), e["time"])   # Dubai clock
        ready = out[0]
        self.assertEqual((ready["ticket"], ready["head_sha"], ready["actor"]), ("1712", H1, "clark-builder"))
        self.assertEqual(ready["time"], "2026-11-27T00:00:00+04:00")

    def test_ci_result_carries_run_id_and_finish_time(self):
        out, _ = replay(stream())
        ci = out[1]
        self.assertEqual((ci["run_id"], ci["check"], ci["result"], ci["head_sha"]), (8001, "tests", "pass", H1))
        self.assertEqual(ci["finished_at"], "2026-11-27T00:09:00+04:00")

    def test_mergify_result_is_its_own_event(self):
        out, _ = replay(stream())
        m = [e for e in out if e["name"] == "MERGIFY_RESULT"][0]
        self.assertEqual((m["result"], m["actor"]), ("pass", "mergify[bot]"))

    def test_hand_merge_and_tag_flags(self):
        out, _ = replay(stream())
        merges = [e for e in out if e["name"] == "MERGED"]
        self.assertEqual((merges[0]["ticket"], merges[0]["outside_pipeline"], merges[0]["evidence"]), ("1712", False, "c3d4e5f60718293a4b5c6d7e8f9012345678a1b2"))
        self.assertEqual((merges[1]["ticket"], merges[1]["outside_pipeline"], merges[1]["actor"]), ("1800", True, "alan-hand"))
        tag = [e for e in out if e["name"] == "TAG_CREATED"][0]
        self.assertEqual((tag["evidence"], tag["outside_pipeline"]), ("v1.3.2", False))


class Done2RevertLinked(unittest.TestCase):
    def test_revert_linked_to_row_of_reverted_pr(self):
        out, _ = replay(stream())
        r = [e for e in out if e["name"] == "PR_REVERTED"][0]
        self.assertEqual(r["ticket"], "1712")
        self.assertEqual(r["reverted_pr"], 101)
        self.assertEqual(r["revert_pr"], 130)
        self.assertIn("pull/130", r["evidence"])

    def test_revert_of_unseen_pr_falls_back_to_its_own_branch_name(self):
        from bifrost.collector import Collector
        out = []
        c = Collector(out.append)
        c.ingest(json.loads((FIX / "unlinked_revert.json").read_text()))
        self.assertEqual([(e["name"], e["ticket"], e["reverted_pr"]) for e in out], [("PR_REVERTED", "1650", 77)])

    def test_unmatched_revert_is_recorded_with_no_ticket_not_dropped(self):
        from bifrost.collector import Collector
        item = json.loads((FIX / "unlinked_revert.json").read_text())
        pl = item["payload"]["pull_request"]
        pl["head"]["ref"], pl["title"] = "revert-77", 'Revert "something"'
        out = []
        Collector(out.append).ingest(item)
        self.assertEqual([(e["name"], e["ticket"]) for e in out], [("PR_REVERTED", None)])


class Done3ForcePush(unittest.TestCase):
    def test_force_push_gives_head_changed(self):
        out, _ = replay(stream())
        hc = [e for e in out if e["name"] == "HEAD_CHANGED"]
        self.assertEqual(len(hc), 2)
        f = hc[0]
        self.assertEqual((f["ticket"], f["head_sha"], f["previous_head"], f["forced"], f["outside_pipeline"]), ("1712", H2, H1, True, True))

    def test_plain_push_is_head_changed_not_flagged(self):
        out, _ = replay(stream())
        p = [e for e in out if e["name"] == "HEAD_CHANGED"][1]
        self.assertEqual((p["forced"], p["outside_pipeline"], p["ticket"]), (False, False, "1712"))

    def test_push_to_main_is_not_a_head_change(self):
        from bifrost.collector import Collector
        item = json.loads((FIX / "06_push.json").read_text())
        item["payload"]["ref"] = "refs/heads/main"
        out = []
        Collector(out.append).ingest(item)
        self.assertEqual(out, [])


class PushTagAndDeleteGaps(unittest.TestCase):
    """P9a-02 gaps. Each test PINS PRESENT behaviour of Collector._push (not a new ruling)."""
    def _push(self, ref, after, **extra):
        from bifrost.collector import Collector
        item = json.loads((FIX / "06_push.json").read_text())
        item["payload"].update(ref=ref, after=after, **extra)
        out = []
        Collector(out.append).ingest(item)
        return out

    def test_tag_delete_is_ignored(self):
        """Pins present behaviour: a tag push with deleted=true gives no event."""
        self.assertEqual(self._push("refs/tags/v1.3.2", "0" * 40, deleted=True), [])

    def test_branch_delete_is_ignored(self):
        """Pins present behaviour: a branch push with deleted=true gives no event."""
        self.assertEqual(self._push("refs/heads/row-1712-x", "0" * 40, deleted=True), [])

    def test_forced_or_moved_tag_is_a_second_tag_created(self):
        """Pins present behaviour: an existing tag moved (forced) to a new sha gives a new TAG_CREATED keyed by tag and sha; the forced flag is not read."""
        from bifrost.collector import Collector
        item = json.loads((FIX / "06_push.json").read_text())
        out = []
        c = Collector(out.append)
        for after, forced in ((H1, False), (H2, True), (H2, True)):
            item["payload"].update(ref="refs/tags/v1.3.2", after=after, forced=forced)
            c.ingest(json.loads(json.dumps(item)))
        self.assertEqual([(e["name"], e["head_sha"], e["evidence"]) for e in out], [("TAG_CREATED", H1, "v1.3.2"), ("TAG_CREATED", H2, "v1.3.2")])
        self.assertNotIn("forced", out[1])


class Done4LateOlderRun(unittest.TestCase):
    def test_older_run_arriving_late_does_not_replace_newer(self):
        out, c = replay(stream())
        cur = c.current_checks(H2)
        self.assertEqual((cur["tests"]["run_id"], cur["tests"]["result"]), (8004, "fail"))
        late = [e for e in out if e["name"] == "CI_RESULT" and e["run_id"] == 8003][0]
        self.assertTrue(late["stale"])
        newer = [e for e in out if e["name"] == "CI_RESULT" and e["run_id"] == 8004][0]
        self.assertFalse(newer["stale"])

    def test_newer_run_replaces_older_when_it_arrives_second(self):
        items = stream()
        i3 = [i for i in items if i["payload"].get("check_run", {}).get("id") == 8003][0]
        i4 = [i for i in items if i["payload"].get("check_run", {}).get("id") == 8004][0]
        out, c = replay([i3, i4])
        self.assertEqual(c.current_checks(H2)["tests"]["run_id"], 8004)
        self.assertEqual([e["stale"] for e in out], [False, False])

    def test_cancelled_run_is_not_checked_and_keeps_the_earlier_result(self):
        items = stream()
        i1 = [i for i in items if i["payload"].get("check_run", {}).get("id") == 8001][0]
        c3 = json.loads(json.dumps(i1))
        cr = c3["payload"]["check_run"]
        cr.update(id=8010, conclusion="cancelled", completed_at="2026-11-26T20:50:00Z")
        out, c = replay([i1, c3])
        self.assertEqual(out[1]["result"], "not checked")
        self.assertEqual((c.current_checks(H1)["tests"]["run_id"], c.current_checks(H1)["tests"]["result"]), (8001, "pass"))

    def test_other_head_is_independent(self):
        out, c = replay(stream())
        self.assertEqual(c.current_checks(H1)["tests"]["run_id"], 8001)


class Done5SameSourceIdOnce(unittest.TestCase):
    def test_duplicate_delivery_gives_one_event(self):
        items = stream()
        ids = [i["payload"]["check_run"]["id"] for i in items if "check_run" in i["payload"]]
        self.assertEqual(ids.count(8001), 2)   # the fixture really delivers it twice
        out, _ = replay(items)
        self.assertEqual(len([e for e in out if e.get("run_id") == 8001]), 1)
        sids = [e["event_id"] for e in out]
        self.assertEqual(len(sids), len(set(sids)))

    def test_different_delivery_id_same_fact_is_one_event(self):
        items = stream()
        a = json.loads(json.dumps(items[2]))
        a["delivery"] = "another-delivery"
        out, _ = replay([items[2], a])
        self.assertEqual(len(out), 1)

    def test_ready_for_review_again_after_back_to_draft_is_a_second_event(self):
        items = stream()
        draft = json.loads(json.dumps(items[1]))
        draft["payload"]["action"] = "converted_to_draft"
        again = json.loads(json.dumps(items[1]))
        again["payload"]["pull_request"]["updated_at"] = "2026-11-26T20:40:00Z"
        out, _ = replay([items[0], items[1], draft, again])
        self.assertEqual([e["name"] for e in out], ["READY_FOR_QA", "READY_FOR_QA"])
        self.assertNotEqual(out[0]["event_id"], out[1]["event_id"])

    def test_same_ready_fact_live_and_catch_up_with_different_updated_at_is_one_event(self):
        items = stream()
        live = items[1]
        late = json.loads(json.dumps(live))
        late["payload"]["pull_request"]["updated_at"] = "2026-11-26T23:15:00Z"   # a later REST read of the same PR
        out, c = replay([items[0], live])
        c.catch_up(lambda since: [late])
        self.assertEqual([e["name"] for e in out], ["READY_FOR_QA"])
        # and when the ready time is named (timeline event), it is the key and the event time
        a, b = json.loads(json.dumps(live)), json.loads(json.dumps(live))
        a["payload"]["pull_request"]["ready_for_review_at"] = b["payload"]["pull_request"]["ready_for_review_at"] = "2026-11-26T20:00:00Z"
        b["payload"]["pull_request"]["updated_at"] = "2026-11-27T01:00:00Z"
        out2, _ = replay([a, b])
        self.assertEqual(len(out2), 1)
        self.assertEqual(out2[0]["time"], "2026-11-27T00:00:00+04:00")


class DubaiStamps(unittest.TestCase):
    def test_z_and_offset_forms_give_the_same_dubai_time(self):
        from bifrost.collector import dubai
        want = "2026-11-27T00:00:00+04:00"
        for t in ("2026-11-26T20:00:00Z", "2026-11-26T20:00:00+00:00", "2026-11-27T00:00:00+04:00", "2026-11-26T20:00:00.000Z"):
            self.assertEqual(dubai(t), want, t)
        self.assertIsNone(dubai(None))


class RestCatchUpAdapter(unittest.TestCase):
    def rest_pr(self, **kw):
        pr = json.loads((FIX / "02_pull_request.json").read_text())["payload"]["pull_request"]
        pr.update(kw)
        return pr

    def test_open_ready_pr_read_invents_no_action_and_no_ready_event(self):
        from bifrost.collector import Collector, rest_pr_item
        item = rest_pr_item(self.rest_pr())
        self.assertIsNone(item["payload"]["action"])
        out = []
        Collector(out.append).ingest(item)
        self.assertEqual(out, [])

    def test_merged_pr_read_is_closed_and_gives_the_same_merge_event_as_live(self):
        from bifrost.collector import Collector, rest_pr_item
        live = stream()[9]
        pr = live["payload"]["pull_request"]
        out_live, _ = replay([stream()[0], live])
        out = []
        c = Collector(out.append)
        c.ingest(stream()[0])
        c.ingest(rest_pr_item(json.loads(json.dumps(pr))))
        self.assertEqual(out[-1]["name"], "MERGED")
        self.assertEqual(out[-1]["event_id"], out_live[-1]["event_id"])

    def test_adapter_does_not_touch_its_input(self):
        from bifrost.collector import rest_pr_item
        pr = self.rest_pr()
        before = json.dumps(pr, sort_keys=True)
        rest_pr_item(pr)
        self.assertEqual(json.dumps(pr, sort_keys=True), before)


class SinkAndCatchUp(unittest.TestCase):
    def test_sink_is_only_a_callable(self):
        from bifrost.collector import Collector
        got = []
        c = Collector(lambda e: got.append(e["name"]))
        c.ingest(stream()[1])
        self.assertEqual(got, ["READY_FOR_QA"])

    def test_unknown_event_and_in_progress_check_are_ignored_not_errors(self):
        from bifrost.collector import Collector
        out = []
        c = Collector(out.append)
        c.ingest({"event": "star", "delivery": "x", "payload": {}})
        item = json.loads((FIX / "03_check_run.json").read_text())
        item["payload"]["check_run"]["status"] = "in_progress"
        item["payload"]["check_run"]["conclusion"] = None
        c.ingest(item)
        self.assertEqual(out, [])

    def test_catch_up_after_live_adds_nothing(self):
        from bifrost.collector import Collector
        out = []
        c = Collector(out.append)
        for it in stream():
            c.ingest(it)
        n = len(out)
        seen = []
        c.catch_up(lambda since: (seen.append(since) or stream()), since="2026-11-26T19:00:00Z")
        self.assertEqual((len(out), seen), (n, ["2026-11-26T19:00:00Z"]))

    def test_catch_up_takes_in_what_live_missed(self):
        from bifrost.collector import Collector
        out = []
        c = Collector(out.append)
        for it in stream()[:5]:
            c.ingest(it)
        c.catch_up(lambda since: stream())
        full, _ = replay(stream())
        self.assertEqual(json.dumps(out, sort_keys=True), json.dumps(full, sort_keys=True))


class EtagPoller(unittest.TestCase):
    def test_304_returns_none_and_sends_if_none_match(self):
        from bifrost.collector import EtagPoller
        calls = []

        def transport(path, headers):
            calls.append((path, dict(headers)))
            if headers.get("If-None-Match") == '"e1"':
                return 304, '"e1"', None
            return 200, '"e1"', [{"id": 1}]
        p = EtagPoller(transport)
        self.assertEqual(p.get("/repos/x/y/events"), [{"id": 1}])
        self.assertIsNone(p.get("/repos/x/y/events"))
        self.assertEqual([("If-None-Match" in h) for _, h in calls], [False, True])
        self.assertEqual(p.state(), {"/repos/x/y/events": '"e1"'})

    def test_transport_error_is_not_checked_not_no_change(self):
        from bifrost.collector import EtagPoller, NotChecked

        def transport(path, headers):
            raise OSError("down")
        with self.assertRaises(NotChecked):
            EtagPoller(transport).get("/x")

    def test_no_token_in_requests_made_by_the_poller(self):
        from bifrost.collector import EtagPoller
        seen = []
        EtagPoller(lambda p, h: (seen.append(h) or (200, "e", []))).get("/x")
        self.assertNotIn("Authorization", seen[0])   # auth is the transport's job, the poller never holds a credential


if __name__ == "__main__":
    unittest.main()
