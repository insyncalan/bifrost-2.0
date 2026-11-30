"""Row 1824 (C14/C15): the ticket panel shows the PR number and the merge sha, read from the event body; a missing value is None, never a guess."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import db, panel  # noqa: E402
from test_w8_1_panel_events import add, HEAD  # noqa: E402

SHA = "b" * 40


class PanelPrSha(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())

    def rows(self, t="9"):
        return panel.ticket_panel(self.con, t)

    def test_merged_shows_pr_and_merge_sha(self):
        add(self.con, "9", "MERGED", head=HEAD, result="pass", body={"type": "MERGED", "pr": 555, "evidence": SHA})
        r = self.rows()[0]
        self.assertEqual((r["pr"], r["merge_sha"]), (555, SHA))

    def test_ready_for_qa_and_ci_show_pr_but_no_merge_sha(self):
        add(self.con, "9", "READY_FOR_QA", head=HEAD, body={"pr": 12, "evidence": "https://github.com/x/y/pull/12"})
        add(self.con, "9", "CI_RESULT", head=HEAD, result="pass", body={"pr": 12, "evidence": "https://github.com/x/y/actions/runs/1"})
        for r in self.rows():
            self.assertEqual((r["pr"], r["merge_sha"]), (12, None))

    def test_body_without_them_gives_none(self):
        add(self.con, "9", "TICKET_CREATED")
        add(self.con, "9", "MERGED", head=HEAD, body={"type": "MERGED"})
        for r in self.rows():
            self.assertEqual((r["pr"], r["merge_sha"]), (None, None))

    def test_malformed_values_and_bodies_never_raise(self):
        base = dict(kind="MERGED", head=HEAD, result="pass", time_dubai="28-11-2026 10:00")
        bodies = ["{not json", "[1,2]", "null", None, json.dumps({"pr": "12", "evidence": 5}), json.dumps({"pr": True, "evidence": {"a": 1}}),
                  json.dumps({"pr": -3, "evidence": ""}), json.dumps({"pr": 4, "evidence": "abc"}), {"pr": 7, "evidence": SHA}]
        rows = panel.build_events([dict(base, body=b) for b in bodies])
        self.assertEqual([(r["pr"], r["merge_sha"]) for r in rows], [(None, None)] * 4 + [(None, None)] * 3 + [(4, None), (7, SHA)])
        self.assertTrue(all(r["event"] == "MERGED" and r["result"] == "pass" for r in rows))

    def test_old_keys_unchanged(self):
        add(self.con, "9", "MERGED", head=HEAD, result="pass", body={"pr": 1, "evidence": SHA})
        r = self.rows()[0]
        self.assertEqual((r["event"], r["head"], r["result"], r["time"]), ("MERGED", HEAD, "pass", "28-11-2026 10:00"))
        self.assertEqual(self.rows("none"), "no events")

    def test_not_a_record_row_is_unchanged(self):
        self.assertEqual(panel.build_events([None]), [dict(event="not checked", head=None, result="not checked", time=None)])


if __name__ == "__main__":
    unittest.main()
