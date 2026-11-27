"""P7-06 collector follow-up (owner ruling 27-11 19:31). (1) MERGE_FAILED carries pr_files and head_sha: the collector keeps the PR's file list when a read gave it (pull_request.pr_files),
puts it on the conflict / dequeue lines, and merge_path.merge_failed and the ledger's MERGE_FAILED body write it. A fact with no file list is None (not read) and the collector records a
files_request on the line ("pulls/N/files"): a read to add, never a live call. (2) A recorded fix (event "rework_fix": ticket, pr, fixed_head, fix_files, proofs, read_head) becomes one
REWORK_FIX_RECORDED ledger event per (ticket, fixed_head); end to end the rework submit step turns it into REWORK_SUBMITTED with no hand-made field.
Offline. Run: cd engine && python3 -m unittest tests.test_p7_06b_collector"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))

from bifrost import collector, github_lines, merge_path

T0 = int(datetime(2026, 11, 27, 9, 5, tzinfo=timezone.utc).timestamp())      # just after the fix facts recorded_at
H, H2 = "b" * 40, "c" * 40
FILES = ["a.py", "b.py"]
PROOFS = {"honesty": H2, "named_tests": H2, "affected_tests": H2}


def pr_item(files=None, head=H, labels=("queue",), dirty=True):
    pr = {"number": 7, "state": "open", "mergeable_state": "dirty" if dirty else "clean", "head": {"sha": head, "ref": "row-9"}, "title": "Row 9", "updated_at": "2026-11-27T08:30:00Z",
          "html_url": "https://example.test/7", "labels": [{"name": l} for l in labels]}
    if files is not None:
        pr["pr_files"] = files
    return {"event": "pull_request", "payload": {"action": "synchronize", "sender": {"login": "x"}, "pull_request": pr}}


def fix_item(**kw):
    p = {"ticket": "9", "pr": 7, "fixed_head": H2, "fix_files": ["a.py"], "proofs": dict(PROOFS), "read_head": H2, "recorded_at": "2026-11-27T09:00:00Z"}
    p.update(kw)
    return {"event": "rework_fix", "payload": p}


def collect(items):
    out = []
    c = collector.Collector(out.append)
    for i in items:
        c.ingest(i)
    return out


class MergeFailedFiles(unittest.TestCase):
    def test_1_merge_failed_carries_pr_files_and_head(self):
        self.assertEqual(merge_path.merge_failed(H, "red", "9", FILES), {"type": "MERGE_FAILED", "head_sha": H, "reason": "red", "ticket": "9", "pr_files": FILES})
        self.assertIsNone(merge_path.merge_failed(H, "red", "9")["pr_files"])      # not read is None, never []

    def test_2_conflict_line_carries_the_files_and_the_ledger_body_has_them(self):
        lines = collect([pr_item(FILES)])
        c = [l for l in lines if l["name"] == "MERGE_CONFLICT"][0]
        self.assertEqual(c["pr_files"], FILES)
        env = github_lines.envelope(c)
        self.assertEqual((env["event"]["kind"], env["event"]["head_sha"], env["event"]["pr_files"]), ("MERGE_FAILED", H, FILES))
        self.assertNotIn("files_request", c)

    def test_3_no_file_list_is_a_recorded_request_once(self):
        lines = collect([pr_item(), pr_item()])
        c = [l for l in lines if l["name"] == "MERGE_CONFLICT"][0]
        self.assertIsNone(c["pr_files"])
        self.assertIsNone(github_lines.envelope(c)["event"]["pr_files"])
        self.assertEqual((c["pr"], c["files_request"]), (7, "pulls/7/files"))      # the recorded request: the read to add
        self.assertEqual(len([l for l in lines if l["name"] == "MERGE_CONFLICT"]), 1)

    def test_4_red_engine_event_gets_files_from_the_collector_line(self):
        ev = {"name": "MERGIFY_RESULT", "check": "Tests passed", "result": "fail", "head_sha": H, "ticket": "9", "pr_files": FILES}
        self.assertEqual([e["pr_files"] for e in merge_path.engine_events([ev])], [FILES])

    def test_5_files_read_earlier_are_kept_for_a_later_fact(self):
        lines = collect([pr_item(FILES, dirty=False), pr_item(None)])      # first read gave the files, the later one (conflict) did not
        self.assertEqual([l["pr_files"] for l in lines if l["name"] == "MERGE_CONFLICT"], [FILES])


    def test_5b_red_check_run_carries_the_files_like_the_conflict_line(self):
        def chk(conc, rid):
            return {"event": "check_run", "payload": {"check_run": {"status": "completed", "head_sha": H, "name": "Tests passed", "id": rid, "conclusion": conc, "completed_at": "2026-11-27T09:00:00Z",
                    "app": {"slug": "mergify"}, "pull_requests": [{"number": 7}], "check_suite": {"head_branch": "row-9"}}}}
        lines = collect([pr_item(FILES, dirty=False), chk("failure", 1)])
        red = [l for l in lines if l["name"] == "MERGIFY_RESULT"][0]
        self.assertEqual(red["pr_files"], FILES)
        self.assertEqual([e["pr_files"] for e in merge_path.engine_events(lines)], [FILES])      # the red MERGE_FAILED has them end to end
        lines = collect([pr_item(None, dirty=False), chk("failure", 2)])
        red = [l for l in lines if l["name"] == "MERGIFY_RESULT"][0]
        self.assertEqual((red["pr_files"], red["files_request"]), (None, "pulls/7/files"))
        lines = collect([pr_item(FILES, dirty=False), chk("success", 3)])
        self.assertNotIn("pr_files", [l for l in lines if l["name"] == "MERGIFY_RESULT"][0])      # a green run is not a failure line: no files on it


class ReworkFix(unittest.TestCase):
    def test_6_fix_becomes_one_event_per_ticket_and_head(self):
        lines = collect([fix_item(), fix_item(), fix_item(fixed_head=H)])
        self.assertEqual([(l["name"], l["ticket"], l["fixed_head"]) for l in lines], [("REWORK_FIX_RECORDED", "9", H2), ("REWORK_FIX_RECORDED", "9", H)])
        env = github_lines.envelope(lines[0])
        self.assertEqual(env["event"], {"kind": "REWORK_FIX_RECORDED", "pr": 7, "fixed_head": H2, "fix_files": ["a.py"], "proofs": PROOFS, "read_head": H2})
        self.assertEqual(env["source_id"], "rework-fix:9:%s" % H2)

    def test_7_a_fact_that_is_not_whole_is_not_recorded(self):
        for bad in (dict(ticket=None), dict(fixed_head="abc"), dict(fix_files="a.py"), dict(proofs=None), dict(recorded_at=None)):
            out = collect([fix_item(**bad)])
            self.assertEqual([github_lines.envelope(l) for l in out], [None] * len(out), bad)

    def test_8_a_proof_that_is_not_a_sha_is_none(self):
        out = collect([fix_item(proofs={"honesty": H2, "named_tests": "x", "affected_tests": None})])
        self.assertEqual(github_lines.envelope(out[0])["event"]["proofs"], {"honesty": H2, "named_tests": None, "affected_tests": None})


class EndToEnd(unittest.TestCase):
    def test_9_collector_events_to_rework_submitted_with_no_hand_made_field(self):
        from bifrost import dume, sweep, tick
        with tempfile.TemporaryDirectory(prefix="p7-06b-") as d:
            path, repo = os.path.join(d, "ledger.db"), os.path.join(d, "repo")
            os.mkdir(repo)
            gw = dume.Gateway(path, now=lambda: T0)
            try:
                got = gw.append({"ticket": "9", "seq": 1, "source": "engine", "source_id": "9-0", "event": {"kind": "TICKET_CREATED", "ticket": "9"}, "stage": 0, "actor": "dume-bot", "role": "Engine", "ts": T0})
                self.assertEqual(got["status"], "accepted", got)
                for line in collect([pr_item(FILES), fix_item()]):
                    env = github_lines.envelope(line)
                    if env is None:
                        continue
                    env["seq"] = gw.last_seq("9") + 1
                    got = gw.append(env)
                    self.assertEqual(got["status"], "accepted", got)
            finally:
                gw.close()
            import sqlite3
            wcon = sqlite3.connect(path)     # the gate: the ticket is active, stage 4, Rework (as the step requires)
            try:
                st = json.loads(wcon.execute("SELECT state FROM ticket_state WHERE ticket = '9'").fetchone()[0])
                st.update(stage=4, sub_state="rework", work_state="active")
                wcon.execute("UPDATE ticket_state SET stage = 4, sub_state = 'rework', work_state = 'active', state = ? WHERE ticket = '9'", (json.dumps(st),))
                wcon.commit()
            finally:
                wcon.close()
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                tick.main([path, "--now", str(T0 + 7200), "--repo", repo, "--bundles", os.path.join(d, "bundles")])
            con = sweep.open_read_only(path)
            try:
                got = [json.loads(b) for (b,) in con.execute("SELECT body FROM event_log WHERE kind = 'REWORK_SUBMITTED'")]
            finally:
                con.close()
            self.assertEqual([(e["result"], e["reasons"], e["head_sha"], e["failed_head"]) for e in got], [("pass", [], H2, H)])


if __name__ == "__main__":
    unittest.main()
