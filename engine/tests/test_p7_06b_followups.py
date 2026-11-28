"""P7-06b follow-up: tests for the two mutations the hostile reader found surviving.
(1) The (ticket, fixed_head) dedup in Collector._rework_fix (self.fixes) is EQUIVALENT to the dedup in Collector._put: the event id is
"rework-fix:<ticket stripped>:<head>", built from the very same pair the self.fixes key holds, and _put drops a repeated id (self.seen). Removing the self.fixes check therefore
changes no output; no test can tell the two apart, so this file pins the behaviour at the _rework_fix layer (one row however often, and however spelled, the same fix arrives).
(2) read_head is required: a record without a whole read_head is not emitted and takes no dedupe key (ruling 27-11), so a later whole record of the same fix is kept; github_lines.envelope also refuses it.
Offline. Run: cd engine && python3 -m unittest tests.test_p7_06b_followups"""
import json
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))

from bifrost import collector, github_lines, merge_path
from tests.test_p7_06b_collector import FILES, H, fix_item, pr_item
from tests.test_p7_dequeue import FIRST, QA, body, comment, draft_check, draft_pr
from tests.test_p7_checks_failed import REAL_2515

H2 = "c" * 40
PROOFS = {"honesty": H2, "named_tests": H2, "affected_tests": H2}


def payload(**kw):
    p = {"ticket": "9", "pr": 7, "fixed_head": H2, "fix_files": ["a.py"], "proofs": dict(PROOFS), "read_head": H2, "recorded_at": "2026-11-27T09:00:00Z"}
    p.update(kw)
    return p


def collector_with_out():
    out = []
    return collector.Collector(out.append), out


class DedupAtReworkFixLayer(unittest.TestCase):
    def test_1_same_fix_twice_is_one_row(self):
        c, out = collector_with_out()
        c._rework_fix(payload())
        c._rework_fix(payload())
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0]["name"], out[0]["ticket"], out[0]["fixed_head"]), ("REWORK_FIX_RECORDED", "9", H2))

    def test_2_same_fix_in_another_spelling_of_the_ticket_is_still_one_row(self):
        c, out = collector_with_out()
        for t in ("9", 9, " 9 "):
            c._rework_fix(payload(ticket=t))
        self.assertEqual(len(out), 1)

    def test_3_another_head_or_ticket_is_another_row(self):
        c, out = collector_with_out()
        c._rework_fix(payload())
        c._rework_fix(payload(fixed_head="d" * 40))
        c._rework_fix(payload(ticket="10"))
        self.assertEqual(len(out), 3)


class ReadHeadRequired(unittest.TestCase):
    def test_4_record_without_read_head_emits_nothing_and_the_envelope_refuses_it_anyway(self):
        c, out = collector_with_out()
        p = payload()
        del p["read_head"]
        c._rework_fix(p)
        self.assertEqual(out, [])                     # ruling 27-11: a record that is not whole is not emitted and takes no key
        line = dict(self._whole(), read_head=None)
        self.assertIsNone(github_lines.envelope(line))      # the envelope still refuses it (second wall)
        self.assertIsNotNone(github_lines.envelope(self._whole()))      # same record with read_head: accepted

    def test_5_read_head_that_is_not_a_sha_is_refused_too(self):
        for bad in (None, "", "abc", 123, "z" * 40):
            c, out = collector_with_out()
            c._rework_fix(payload(read_head=bad))
            self.assertEqual(out, [], bad)

    def test_6_a_record_that_is_not_whole_does_not_take_the_key_so_a_later_whole_one_is_kept(self):
        """ruling 27-11 20:50: the key is taken only when the record is whole; the same fix re-sent later WITH read_head reaches the ledger as ONE row."""
        c, out = collector_with_out()
        c._rework_fix(payload(read_head=None))
        self.assertEqual(out, [])
        c._rework_fix(payload())
        c._rework_fix(payload())
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["name"], "REWORK_FIX_RECORDED")
        self.assertIsNotNone(github_lines.envelope(out[0]))

    @staticmethod
    def _whole():
        c, out = collector_with_out()
        c._rework_fix(payload())
        return out[0]


def feed(items):
    c, out = collector_with_out()
    for i in items:
        c.ingest(i)
    return c, out


def red_check(rid=1, conclusion="failure"):
    return {"event": "check_run", "payload": {"sender": {"login": "mergify[bot]"}, "check_run": {"status": "completed", "head_sha": H, "name": "Tests passed", "id": rid, "conclusion": conclusion,
            "completed_at": "2026-11-27T09:00:00Z", "html_url": "https://example.test/run/%d" % rid, "app": {"slug": "mergify"}, "pull_requests": [{"number": 7}], "check_suite": {"head_branch": "row-9"}}}}


class FilesRealSequences(unittest.TestCase):
    """Parker's list for #140 (330534c5): one test per survivor, the real read -> event sequence, never a hand-built event."""

    def test_10_gap_read_with_files_then_failing_mergify_check_gives_merge_failed_with_files(self):
        # kills: collector _check _put without **self._files_of(n) (the red path dropped pr_files)
        _, out = feed([pr_item(FILES, dirty=False), red_check()])
        red = [e for e in out if e["name"] == "MERGIFY_RESULT"][0]
        self.assertEqual((red["pr_files"], red["evidence"], red["actor"]), (FILES, "https://example.test/run/1", "mergify[bot]"))
        self.assertEqual([(x["reason"], x["pr_files"]) for x in merge_path.engine_events(out)], [("red", FILES)])

    def test_11_red_check_run_without_a_pr_has_no_files_and_green_has_none(self):
        # kills: collector _check 'n and' dropped; 'res == fail' widened
        item = red_check()
        item["payload"]["check_run"]["pull_requests"] = []
        _, out = feed([pr_item(FILES, dirty=False), item])
        self.assertNotIn("pr_files", out[-1])
        self.assertNotIn("files_request", out[-1])
        _, out = feed([pr_item(FILES, dirty=False), red_check(2, "success")])
        self.assertNotIn("pr_files", out[-1])

    def test_12_an_empty_file_list_read_is_kept_as_empty_not_not_read(self):
        # kills: collector _files_of 'f is not None' -> 'f'; _pr 'files is not None' -> 'files'
        _, out = feed([pr_item([], dirty=False), pr_item(None)])
        c = [l for l in out if l["name"] == "MERGE_CONFLICT"][0]
        self.assertEqual(c["pr_files"], [])
        self.assertNotIn("files_request", c)
        self.assertEqual(github_lines.envelope(c)["event"]["pr_files"], [])

    def test_13_a_read_with_files_but_no_pr_number_stores_nothing(self):
        # kills: collector _pr 'n and files is not None' -> 'files is not None'
        item = pr_item(FILES, dirty=False)
        del item["payload"]["pull_request"]["number"]
        c, _ = feed([item])
        self.assertEqual(c.pr_files, {})
        self.assertEqual(c.state()["pr_files"], {})

    def test_14_dequeue_line_carries_the_files_read_earlier_and_a_request_when_none(self):
        # kills: collector _comment _put without **self._files_of(n)
        _, out = feed([pr_item(FILES, dirty=False), comment(body(REAL_2515))])
        d = [e for e in out if e["name"] == "MERGE_DEQUEUED"][0]
        self.assertEqual((d["pr_files"], d["dequeue_code"], d["dequeue_checks"], d["evidence"]), (FILES, "CHECKS_FAILED", REAL_2515["dequeue_reason"]["checks"], "https://example.test/7#c1"))
        self.assertEqual([(x["reason"], x["pr_files"]) for x in merge_path.engine_events(out) if x["type"] == "MERGE_FAILED"], [("red", FILES)])
        _, out = feed([pr_item(None, dirty=False), comment(body(REAL_2515))])
        d = [e for e in out if e["name"] == "MERGE_DEQUEUED"][0]
        self.assertEqual((d["pr_files"], d["files_request"]), (None, "pulls/7/files"))

    def test_15_interrupted_dequeue_with_a_failed_draft_check_carries_the_files(self):
        # kills: merge_path.py interrupted-window MERGE_FAILED without e.get("pr_files")
        _, out = feed([pr_item(FILES, dirty=False), draft_pr(), draft_check(), comment(body(FIRST))])
        self.assertEqual([(x["reason"], x["pr_files"]) for x in merge_path.engine_events(out) if x["type"] == "MERGE_FAILED"], [("red", FILES)])

    def test_16_merge_failed_copies_the_list(self):
        # kills: merge_path.merge_failed list(pr_files) -> pr_files
        files = ["a.py"]
        ev = merge_path.merge_failed(H, "red", "9", files)
        files.append("late.py")
        self.assertEqual(ev["pr_files"], ["a.py"])
        self.assertIsNot(ev["pr_files"], files)

    def test_17_conflict_line_becomes_merge_failed_conflict_with_the_files(self):
        # kills: merge_path.py MERGE_CONFLICT branch without e.get("pr_files") (and reason / ticket swaps)
        _, out = feed([pr_item(FILES)])
        got = merge_path.engine_events(out)
        self.assertEqual([(x["type"], x["reason"], x["ticket"], x["head_sha"], x["pr_files"]) for x in got], [("MERGE_FAILED", "conflict", "9", H, FILES)])

    def test_18_red_mergify_check_gives_ticket_and_reason_red(self):
        # kills: merge_path.py:83 reason / ticket mutants
        _, out = feed([pr_item(FILES, dirty=False), red_check()])
        self.assertEqual([(x["reason"], x["ticket"], x["head_sha"]) for x in merge_path.engine_events(out)], [("red", "9", H)])

    def test_19_conflict_pr_files_in_the_ledger_body_go_through_shaped(self):
        # kills: github_lines MERGE_CONFLICT pr_files not through collector.shaped
        _, out = feed([pr_item(FILES)])
        line = [l for l in out if l["name"] == "MERGE_CONFLICT"][0]
        for bad in ("a.py", ["a.py", ""], ["a.py", 3], {"a": 1}):
            self.assertIsNone(github_lines.envelope(dict(line, pr_files=bad))["event"]["pr_files"], bad)
        self.assertEqual(github_lines.envelope(dict(line, pr_files=["a.py"]))["event"]["pr_files"], ["a.py"])

    def test_20_rework_fix_line_result_actor_and_default_actor(self):
        # kills: collector _rework_fix result 'pass' -> 'fail'; 'p.get(actor) or dume-bot' default dropped
        _, out = feed([fix_item()])
        self.assertEqual((out[0]["result"], out[0]["actor"]), ("pass", "dume-bot"))
        _, out = feed([fix_item(actor="delegate")])
        self.assertEqual(out[0]["actor"], "delegate")

    def test_21_rework_fix_envelope_needs_a_whole_pr(self):
        # kills: github_lines REWORK_FIX_RECORDED guard 'not _whole(line.get(pr))' dropped
        _, out = feed([fix_item()])
        self.assertIsNotNone(github_lines.envelope(out[0]))
        for bad in (None, "7", 0, -1, True):
            self.assertIsNone(github_lines.envelope(dict(out[0], pr=bad)), bad)


H3 = "d" * 40


class StateRoundTrip(unittest.TestCase):
    """One assert per surviving mutant of Collector.state / load_state."""

    @staticmethod
    def _filled():
        c, _ = feed([pr_item(FILES, dirty=False), fix_item()])
        c.pr_head[7] = H
        c.draft_of[8] = 7
        return c

    def test_22_state_keeps_the_pr_files_and_the_recorded_fixes(self):
        # kills: state() without "fixes"; state() "pr_files" -> {}
        st = self._filled().state()
        self.assertEqual(st["pr_files"], {7: FILES})
        self.assertEqual(st["fixes"], [("9", H2)])

    def test_23_load_state_restores_pr_files_and_fixes_from_a_saved_json(self):
        # kills: load_state without the pr_files restore; without the fixes restore; int(k) -> k (a saved json has text keys)
        saved = json.loads(json.dumps(self._filled().state()))
        self.assertEqual(saved["pr_files"], {"7": FILES})
        c2, _ = collector_with_out()
        c2.load_state(saved)
        self.assertEqual(c2.pr_files, {7: FILES})
        self.assertEqual(c2.fixes, {("9", H2)})
        self.assertEqual(c2.pr_head, {7: H})
        self.assertEqual(c2.draft_of, {8: 7})
        self.assertEqual(c2.state()["fixes"], [("9", H2)])

    def test_24a_state_lists_the_fixes_in_order_and_copies_pr_files(self):
        c = self._filled()
        for t in ("10", "2", "3", "4", "5", "6", "7", "8"):
            c._rework_fix(payload(ticket=t))
        self.assertEqual(c.state()["fixes"], [(t, H2) for t in ("10", "2", "3", "4", "5", "6", "7", "8", "9")])
        self.assertIsNot(c.state()["pr_files"], c.pr_files)

    def test_24_a_restored_collector_takes_a_conflict_with_the_files_it_was_given(self):
        saved = json.loads(json.dumps(self._filled().state()))
        c2, out = collector_with_out()
        c2.load_state(saved)
        c2.ingest(pr_item(None, head=H3))
        self.assertEqual([e["pr_files"] for e in out if e["name"] == "MERGE_CONFLICT"], [FILES])


class ReworkFixRefusals(unittest.TestCase):
    """One assert per surviving mutant of Collector._rework_fix and github_lines.envelope (REWORK_FIX_RECORDED)."""

    def test_25_a_fixed_head_that_is_not_a_sha_is_not_emitted_and_takes_no_key(self):
        # kills: _rework_fix without "not head"
        for bad in (None, "", "abc", 123, "z" * 40):
            c, out = collector_with_out()
            c._rework_fix(payload(fixed_head=bad))
            self.assertEqual((out, c.fixes), ([], set()), bad)

    def test_26_a_ticket_that_is_empty_or_blank_or_not_text_is_not_emitted(self):
        # kills: _rework_fix without the ticket-empty check (not str(t).strip()); type(t) guard
        for bad in ("", " ", "  \t", None, 1.5, ["9"], True):
            c, out = collector_with_out()
            c._rework_fix(payload(ticket=bad))
            self.assertEqual((out, c.fixes), ([], set()), bad)

    def test_27_the_ticket_is_stripped_in_the_key_the_line_and_the_id(self):
        # kills: the ticket .strip() (key, ticket field or source_id)
        c, out = collector_with_out()
        c._rework_fix(payload(ticket=" 9 "))
        self.assertEqual(c.fixes, {("9", H2)})
        self.assertEqual((out[0]["ticket"], out[0]["source_id"]), ("9", "rework-fix:9:" + H2))
        c._rework_fix(payload(ticket="9"))
        self.assertEqual(len(out), 1)

    def test_28_envelope_read_head_is_the_read_head_not_the_fixed_head(self):
        # kills: github_lines envelope read_head=read -> head
        c, out = collector_with_out()
        c._rework_fix(payload(read_head=H3))
        ev = github_lines.envelope(out[0])["event"]
        self.assertEqual((ev["fixed_head"], ev["read_head"]), (H2, H3))
        self.assertEqual(ev, {"kind": "REWORK_FIX_RECORDED", "pr": 7, "fixed_head": H2, "fix_files": ["a.py"], "proofs": dict(PROOFS), "read_head": H3})

    def test_29_envelope_refuses_a_fixed_head_that_is_not_a_sha(self):
        # kills: github_lines envelope guard without "not head"; without "not read"; proofs / fix_files guards
        c, out = collector_with_out()
        c._rework_fix(payload())
        line = out[0]
        self.assertIsNotNone(github_lines.envelope(line))
        for bad in (None, "", "abc", 123, "z" * 40):
            self.assertIsNone(github_lines.envelope(dict(line, fixed_head=bad)), bad)
            self.assertIsNone(github_lines.envelope(dict(line, read_head=bad)), bad)
        self.assertIsNone(github_lines.envelope(dict(line, proofs=None)))
        self.assertIsNone(github_lines.envelope(dict(line, fix_files=None)))


class SurvivorPins(unittest.TestCase):
    def test_30_merge_failed_keeps_an_empty_file_list_and_none_means_not_read(self):
        # kills: merge_path.merge_failed "list(pr_files) if isinstance(pr_files, list) else None" -> "if pr_files else None" (an empty list read as not read)
        want = {"type": "MERGE_FAILED", "head_sha": H, "reason": "red", "ticket": "9"}
        self.assertEqual(merge_path.merge_failed(H, "red", "9", pr_files=[]), dict(want, pr_files=[]))
        self.assertEqual(merge_path.merge_failed(H, "red", "9", pr_files=None), dict(want, pr_files=None))
        self.assertEqual(merge_path.merge_failed(H, "red", "9"), dict(want, pr_files=None))

    def test_31_rework_fix_accepts_an_int_ticket_and_refuses_bool_and_float(self):
        # kills: collector._rework_fix "type(t) not in (str, int)" -> isinstance (bool accepted) / float added / int dropped
        c, out = collector_with_out()
        c._rework_fix(payload(ticket=9))
        self.assertEqual([(o["ticket"], o["source_id"]) for o in out], [("9", "rework-fix:9:" + H2)])
        self.assertEqual(c.fixes, {("9", H2)})
        for bad in (True, False, 9.0):
            c, out = collector_with_out()
            c._rework_fix(payload(ticket=bad))
            self.assertEqual((out, c.fixes), ([], set()), bad)

    def test_32_fix_record_without_recorded_at_has_time_none(self):
        # kills: collector._rework_fix time "... if p.get('recorded_at') else None" -> a default time
        for kw in (dict(recorded_at=None), dict(recorded_at="")):
            c, out = collector_with_out()
            c._rework_fix(payload(**kw))
            self.assertEqual(len(out), 1)
            self.assertIsNone(out[0]["time"])
        c, out = collector_with_out()
        p = payload()
        del p["recorded_at"]
        c._rework_fix(p)
        self.assertEqual(len(out), 1)
        self.assertIsNone(out[0]["time"])
        self.assertEqual((out[0]["actor"], out[0]["result"], out[0]["head_sha"]), ("dume-bot", "pass", H2))


if __name__ == "__main__":
    unittest.main()
