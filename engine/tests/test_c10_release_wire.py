"""Row 1826, plan C10: the release tick (a gatherer that takes the dry-run cut report of the slot and feeds drive_release, dry only) and the driver gaps.
One class per gap. Nothing here writes; no caller sets live."""
import inspect
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import merge_event, merge_path, release_cut_tick as rct, release_driver  # noqa: E402
from bifrost.collector import Collector  # noqa: E402

TAG = "v1.3.5"
SHA = "a" * 40
WHEN = "2026-12-01T00:00:05+04:00"
CUT_TXT = "DAILY CUT (cut possible) last release v1.3.4 (abc12345) | 3 merged PRs since v1.3.4; 2 user-visible: #7, #9 | would cut v1.3.5: branch release-v1.3.5 and tag v1.3.5-rc1 on deadbeef | dry run: nothing created."
SKIP_TXT = "DAILY CUT (no cut) last release v1.3.4 (abc12345) | 2 merged PRs since v1.3.4; 0 user-visible:  | 0 user-visible, below this run's minimum 1: no cut now."
GATES = {"ubuntu": "pass", "macos": "pass", "published": False}


def tk(sha=SHA, stage=5):
    return {"stage": stage, "merge_sha": sha}


def chk(released=(), not_in_tag=()):
    return {"released": list(released), "not_in_tag": [{"ticket": t} for t in not_in_tag], "not_checked": []}


def cut(**kw):
    d = {"tag": TAG, "ubuntu": "pass", "macos": "pass", "published": False, "actor": "release-bot", "when": WHEN}
    d.update(kw)
    return d


class C101Gatherer(unittest.TestCase):
    def test_a_cut_report_gives_the_release_tag_and_the_gates(self):
        self.assertEqual(rct.cut_of_dry_run(CUT_TXT, GATES), {"state": "cut", "cut": {"tag": TAG, "ubuntu": "pass", "macos": "pass", "published": False}})

    def test_no_user_visible_item_is_a_skip_and_unreadable_reports_are_not_checked(self):
        self.assertEqual(rct.cut_of_dry_run(SKIP_TXT, GATES)["state"], "skip")
        for bad in (None, 5, b"x", "", "DAILY CUT (no cut) last release unknown | NOT CHECKED: release.list is not complete", "DAILY CUT (no cut) NO GREEN COMMIT in the newest 60",
                    "DAILY CUT (cut possible) no state/train.json: would cut, but no version line is set. REPORT ONLY."):
            self.assertEqual(rct.cut_of_dry_run(bad, GATES)["state"], "not_checked", bad)

    def test_gates_not_gathered_stay_not_read_and_hostile_gates_never_crash(self):
        for g in (None, {}, "x", 7, {"ubuntu": True, "macos": 1, "published": "yes"}):
            c = rct.cut_of_dry_run(CUT_TXT, g)["cut"]
            self.assertEqual((c["tag"], c["ubuntu"], c["macos"], c["published"]), (TAG, None, None, False), g)

    def test_the_tick_feeds_the_driver_dry_and_has_no_live_switch(self):
        self.assertNotIn("live", inspect.signature(rct.tick).parameters)
        r = rct.tick(CUT_TXT, GATES, {"1": tk()}, chk(released=["1"]), actor="release-bot", when=WHEN)
        self.assertEqual((r["shadow"], r["writes"], r["publish"]), (True, 0, {"tag": TAG}))
        self.assertEqual([e["ticket"] for e in r["events"]], ["1"])

    def test_hostile_tickets_and_check_are_not_checked_not_a_crash(self):
        for tickets in (None, "x", {"1": None}, {"1": {"stage": True, "merge_sha": SHA}}, {"1": {"stage": 5}}):
            for checked in (None, "x", {}):
                r = rct.tick(CUT_TXT, GATES, tickets, checked, actor="a", when=WHEN)
                self.assertEqual(r["events"], [], (tickets, checked))


class C102BoardAndClose(unittest.TestCase):
    def test_a_released_ticket_carries_board_and_close_requests_after_the_event(self):
        r = release_driver.drive_release({"1": tk()}, cut(), chk(released=["1"]))
        self.assertEqual([(s["kind"], s.get("field"), s.get("value")) for s in r["requests"]],
                         [("board", "release", TAG), ("board", "status", "6 Released"), ("issue_close", None, None)])
        self.assertTrue(all(s["ticket"] == "1" for s in r["requests"]))
        self.assertEqual(r["requests"][2]["tag"], TAG)
        self.assertIn(TAG, r["requests"][2]["comment"])
        self.assertEqual(r["writes"], 0)

    def test_a_failed_ticket_and_a_failed_event_write_have_no_requests(self):
        self.assertEqual(release_driver.drive_release({"1": tk()}, cut(), chk(not_in_tag=["1"]))["requests"], [])
        w = []

        def write(item):
            if item["kind"] == "event":
                raise OSError("down")
            w.append(item)
        r = release_driver.drive_release({"1": tk()}, cut(), chk(released=["1"]), live=True, write=write)
        self.assertEqual(r["requests"], [])
        self.assertEqual([i["kind"] for i in w], ["publish"])


class C103Dedupe(unittest.TestCase):
    def test_the_second_sweep_has_no_publish_filing_or_alert(self):
        a = release_driver.drive_release({"1": tk()}, cut(macos="fail"), chk(released=["1"]))
        self.assertEqual((a["publish"], len(a["filings"])), ({"tag": TAG}, 1))
        b = release_driver.drive_release({"1": tk()}, cut(macos="fail"), chk(released=["1"]), decided=a["decided"])
        self.assertEqual((b["publish"], b["filings"], b["alerts"]), (None, [], []))
        c = release_driver.drive_release({}, cut(ubuntu="fail"), chk())
        self.assertEqual(len(c["alerts"]), 1)
        d = release_driver.drive_release({}, cut(ubuntu="fail"), chk(), decided=c["decided"])
        self.assertEqual(d["alerts"], [])

    def test_another_tag_is_not_deduped_and_a_failed_write_is_taken_again(self):
        a = release_driver.drive_release({"1": tk()}, cut(macos="fail"), chk(released=["1"]))
        b = release_driver.drive_release({"1": tk()}, cut(macos="fail", tag="v1.3.6"), chk(released=["1"]), decided=a["decided"])
        self.assertEqual(b["publish"], {"tag": "v1.3.6"})

        def write(item):
            raise OSError("down")
        f = release_driver.drive_release({"1": tk()}, cut(), chk(released=["1"]), live=True, write=write)
        self.assertEqual((f["publish"], f["decided"]), (None, []))

    def test_hostile_decided_is_ignored_not_a_crash(self):
        for dec in (None, 5, "x", [None], [("publish",)], [[]]):
            try:
                r = release_driver.drive_release({"1": tk()}, cut(), chk(released=["1"]), decided=dec)
            except Exception as e:      # noqa: BLE001
                self.fail("%r crashed: %r" % (dec, e))
            self.assertEqual(r["publish"], {"tag": TAG}, dec)

    def test_the_tick_carries_decided_between_sweeps(self):
        a = rct.tick(CUT_TXT, GATES, {"1": tk()}, chk(released=["1"]), actor="a", when=WHEN)
        b = rct.tick(CUT_TXT, GATES, {"1": tk()}, chk(released=["1"]), actor="a", when=WHEN, decided=a["decided"])
        self.assertEqual((a["publish"], b["publish"]), ({"tag": TAG}, None))


class C104SkipNotMissed(unittest.TestCase):
    def test_a_skip_is_not_a_missed_cut(self):
        r = rct.tick(SKIP_TXT, GATES, {"1": tk()}, chk(released=["1"]), actor="a", when=WHEN)
        self.assertEqual((r["alerts"], r["events"], r["publish"], r["skipped"]), ([], [], None, True))
        self.assertEqual(r["not_checked"], [])

    def test_a_report_not_read_is_still_a_missed_cut_and_not_checked(self):
        r = rct.tick("DAILY CUT (no cut) | NOT CHECKED: commit.list is incomplete", GATES, {}, chk(), actor="a", when=WHEN)
        self.assertEqual([a["kind"] for a in r["alerts"]], ["cut_missed"])
        self.assertEqual(len(r["not_checked"]), 1)
        self.assertFalse(r["skipped"])

    def test_the_driver_skipped_flag_is_exactly_true_only(self):
        for sk in (1, "yes", None, 0):
            r = release_driver.drive_release({}, None, None, skipped=sk)
            self.assertEqual([a["kind"] for a in r["alerts"]], ["cut_missed"], sk)
        r = release_driver.drive_release({}, None, None, skipped=True)
        self.assertEqual((r["alerts"], r["skipped"]), ([], True))


def _merged_pr(ticket, pr, sha):
    ev = {"pr": pr, "sha": sha, "merged_by": "merge-bot", "ts": 1796000000, "outside_pipeline": False, "title": None}
    return merge_event.build_envelope(ev, {"ticket": ticket}, ticket)


class C106RealMergeShape(unittest.TestCase):
    def test_a_real_merged_envelope_and_queue_output_give_a_stage_5_ticket_with_a_40_hex_sha(self):
        envs = [_merged_pr("11", 101, "b" * 40), _merged_pr("12", 102, "c" * 40)]
        queue = merge_path.run_queue([101, 102], lambda g: 102 not in g)
        self.assertEqual([e["type"] for e in queue["events"]], ["MERGED", "MERGE_FAILED"])
        tickets = rct.tickets_of_merges(envs, queue)
        self.assertEqual(tickets, {"11": {"stage": 5, "merge_sha": "b" * 40}})
        r = rct.tick(CUT_TXT, GATES, tickets, chk(released=["11"]), actor="a", when=WHEN)
        self.assertEqual([e["ticket"] for e in r["events"]], ["11"])

    def test_without_the_queue_output_every_merged_envelope_counts(self):
        t = rct.tickets_of_merges([_merged_pr("11", 101, "b" * 40)], None)
        self.assertEqual(t["11"], {"stage": 5, "merge_sha": "b" * 40})

    def test_a_short_or_missing_sha_gives_no_event_and_is_not_checked(self):
        tickets = rct.tickets_of_merges([_merged_pr("11", 101, "abc")], None)
        self.assertEqual(tickets["11"]["merge_sha"], None)
        r = rct.tick(CUT_TXT, dict(GATES, published=True), tickets, chk(released=["11"]), actor="a", when=WHEN)
        self.assertEqual(r["events"], [])
        self.assertEqual([n["ticket"] for n in r["not_checked"]], ["11"])

    def test_hostile_envelopes_and_queue_are_ignored_not_a_crash(self):
        for envs in (None, "x", [None], [{}], [{"ticket": "1", "event": None}], [{"ticket": 5, "event": {"type": "MERGED", "sha": "a" * 40, "pr": True}}]):
            for q in (None, "x", {}, {"events": None}, {"events": [None, {"type": "MERGED", "pr": True}]}):
                self.assertIsInstance(rct.tickets_of_merges(envs, q), dict)


class C107EventShape(unittest.TestCase):
    def test_the_driver_event_carries_the_item_the_collector_takes(self):
        r = release_driver.drive_release({"1": tk(), "2": tk()}, cut(), chk(released=["1"], not_in_tag=["2"]))
        names = {}
        for e in r["events"]:
            evs = Collector().ingest(e["item"])
            self.assertEqual(len(evs), 1)
            names[e["ticket"]] = (evs[0]["name"], evs[0]["ticket"], evs[0].get("tag"))
        self.assertEqual(names, {"1": ("RELEASE_CHECK_PASSED", "1", TAG), "2": ("RELEASE_CHECK_FAILED", "2", TAG)})

    def test_the_bare_event_alone_gives_the_collector_nothing(self):
        r = release_driver.drive_release({"1": tk()}, cut(), chk(released=["1"]))
        self.assertEqual(Collector().ingest(r["events"][0]["event"]), [])

    def test_the_written_item_has_the_collector_item(self):
        got = []
        release_driver.drive_release({"1": tk()}, cut(), chk(released=["1"]), live=True, write=got.append)
        ev = [g for g in got if g["kind"] == "event"][0]
        self.assertEqual(ev["item"]["event"], "release_check")
        self.assertEqual(ev["item"]["payload"]["ticket"], "1")

    def test_no_time_gives_item_none_not_a_crash(self):
        for kw in ({"when": None}, {"when": 5}, {"when": ""}):
            r = release_driver.drive_release({"1": tk()}, cut(**kw), chk(released=["1"]))
            self.assertEqual(len(r["events"]), 1)
            self.assertIsNone(r["events"][0]["item"], kw)


class C108Gate(unittest.TestCase):
    """Events, board/close requests and the publish need ubuntu == pass AND the in-tag check gathered; otherwise only the alert and NOT CHECKED."""

    def test_no_in_tag_check_means_no_publish_nothing_decided_and_not_checked(self):
        rep = release_driver.drive_release({"1": tk()}, cut(), None)
        self.assertEqual((rep["publish"], rep["events"], rep["requests"], rep["decided"], rep["filings"]), (None, [], [], [], []))
        self.assertTrue(rep["not_checked"])

    def test_a_failed_ubuntu_gate_gives_no_event_and_no_request_for_a_released_ticket(self):
        for bad in ("fail", None, "not run"):
            rep = release_driver.drive_release({"1": tk()}, cut(ubuntu=bad), chk(released=["1"]))
            self.assertEqual((rep["events"], rep["requests"], rep["publish"], rep["checked"]), ([], [], None, []), bad)
            self.assertEqual([a["kind"] for a in rep["alerts"]], ["cut_failed"], bad)

    def test_a_failed_ubuntu_gate_gives_no_failed_event_either(self):
        rep = release_driver.drive_release({"1": tk()}, cut(ubuntu="fail"), chk(not_in_tag=["1"]))
        self.assertEqual((rep["events"], rep["listed"], rep["requests"]), ([], [], []))

    def test_both_gates_open_still_gives_the_event_and_requests(self):
        rep = release_driver.drive_release({"1": tk()}, cut(), chk(released=["1"]))
        self.assertEqual((len(rep["events"]), len(rep["requests"]), rep["publish"]), (1, 3, {"tag": TAG}))


class DriverHostile(unittest.TestCase):
    def test_a_stage_5_ticket_without_a_40_hex_sha_is_not_checked(self):
        for sha in (None, "", "abc", 5, True, "g" * 40):
            r = release_driver.drive_release({"1": tk(sha)}, cut(published=True), chk(released=["1"]))
            self.assertEqual(r["events"], [], sha)
            self.assertEqual([n["ticket"] for n in r["not_checked"]], ["1"], sha)


class C109Verified(unittest.TestCase):
    """Row 1872: the publish (and the macOS filing that rides with it) is asked only when every stage-5 ticket of the cut has an in-tag result AND at least one is released."""

    def _none_asked(self, rep, text):
        self.assertEqual((rep["publish"], rep["filings"], rep["decided"]), (None, [], []))
        lines = [n["why"] for n in rep["not_checked"] if n["ticket"] is None]
        self.assertEqual(lines, ["NOT CHECKED: no publish asked: " + text])

    def test_a_check_with_no_result_for_any_ticket_asks_no_publish(self):
        rep = release_driver.drive_release({"1": tk(), "2": tk()}, cut(macos="fail"), chk())
        self._none_asked(rep, "2 of 2 tickets have no in-tag result")
        self.assertEqual(rep["events"], [])

    def test_one_ticket_without_a_result_stops_the_publish(self):
        rep = release_driver.drive_release({"1": tk(), "2": tk(), "3": tk()}, cut(), chk(released=["1"], not_in_tag=["2"]))
        self._none_asked(rep, "1 of 3 tickets have no in-tag result")
        self.assertEqual(len(rep["events"]), 2)       # the tickets with a result follow the Ubuntu gate unchanged

    def test_every_ticket_with_a_result_and_one_released_publishes_as_before(self):
        rep = release_driver.drive_release({"1": tk(), "2": tk()}, cut(macos="fail"), chk(released=["1"], not_in_tag=["2"]))
        self.assertEqual((rep["publish"], len(rep["filings"]), len(rep["events"]), len(rep["requests"])), ({"tag": TAG}, 1, 2, 3))
        self.assertEqual(rep["decided"], [("publish", TAG), ("filing", TAG)])

    def test_a_cut_with_no_merged_ticket_asks_no_publish(self):
        for tks in ({}, {"1": tk(stage=4)}):
            self._none_asked(release_driver.drive_release(tks, cut(), chk()), "no ticket of the cut is released")

    def test_all_tickets_not_in_the_tag_ask_no_publish(self):
        rep = release_driver.drive_release({"1": tk(), "2": tk()}, cut(), chk(not_in_tag=["1", "2"]))
        self._none_asked(rep, "no ticket of the cut is released")
        self.assertEqual(len(rep["events"]), 2)

    def test_tickets_without_a_merge_sha_only_not_checked_ask_no_publish(self):
        rep = release_driver.drive_release({"1": tk(None), "2": tk("abc")}, cut(), chk(released=["1", "2"]))
        self._none_asked(rep, "2 of 2 tickets have no in-tag result")


if __name__ == "__main__":
    unittest.main()
