"""Row 2056: drift_hourly's board-vs-ledger Release compare treats the board's planning labels ("Active Sprint", "Backlog - <name>") on a ticket that is not Released as no release, like the ledger.
A ticket at stage 6 (Released) is still compared with its tag. Pure: kv_hourly over fixtures; nothing is opened, nothing is written."""
import copy
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import drift_hourly as dh  # noqa: E402

LABELS = ["Active Sprint", "Backlog - Tauri Port", "Backlog - Windows porting release", "Backlog - Tech Debt - Priority", "Backlog - Low", "Backlog - Multi User Solution", "Backlog - MacOS Defects", "Backlog"]


def row(stage, **kw):
    return dict({"stage": stage, "stage_numbering": 2}, **kw)


def ready(rel):
    return {"status": "1 Ready for Build", "release": rel}


def releases(out):
    return [(d["ticket"], d["ledger"], d["board"]) for d in out["diffs"] if d["kind"] == "release_fix"]


class PlanningLabels(unittest.TestCase):
    def test_every_planning_label_on_an_unreleased_ticket_is_no_difference_and_no_alert(self):
        rows = {str(i + 1): row(1) for i in range(len(LABELS))}
        board = {str(i + 1): ready(lab) for i, lab in enumerate(LABELS)}
        out = dh.kv_hourly(rows, board)
        self.assertEqual((out["board"], out["diffs"], out["alerts"]), ("checked", [], []))

    def test_a_real_release_tag_on_an_unreleased_ticket_is_still_an_alert(self):
        out = dh.kv_hourly({"1": row(1), "2": row(1)}, {"1": ready("1.2"), "2": ready("v1.2")})
        self.assertEqual(releases(out), [("1", None, "1.2"), ("2", None, "1.2")])
        self.assertEqual(len(out["alerts"]), 2)

    def test_a_merged_ticket_wants_its_ledger_release_on_the_board_alan_06_12(self):
        rows = {"1": row(5, release="1.6"), "2": row(5, release="1.6"), "3": row(5, release="1.6"), "4": row(5)}
        m = {"status": "5 Merged"}
        board = {"1": dict(m, release="v1.6 Bifrost 2.0"), "2": dict(m, release="1.6"), "3": dict(m, release="Active Sprint"), "4": dict(m, release="Active Sprint")}
        out = dh.kv_hourly(rows, board)
        self.assertEqual(releases(out), [("3", "1.6", "Active Sprint")])
        self.assertEqual(len(out["alerts"]), 1)

    def test_a_released_ticket_not_on_the_board_is_an_archived_card_and_gives_no_alert_alan_06_12(self):
        rows = {"1": row(6, release="1.5.1"), "2": row(6, release="1.5.1"), "3": row(2)}
        board = {"2": {"status": "5 Merged", "release": "1.5.1"}}
        out = dh.kv_hourly(rows, board)
        self.assertEqual(sorted(d["ticket"] for d in out["diffs"] if d["kind"] == "fix"), ["2", "3"])
        self.assertEqual(len(out["alerts"]), 2)

    def test_a_merged_row_with_ledger_release_none_accepts_a_planning_label_alan_06_12(self):
        rows = {"1": row(5, release="none"), "2": row(5, release="1.6")}
        board = {"1": {"status": "5 Merged", "release": "Active Sprint"}, "2": {"status": "5 Merged", "release": "v1.6 Bifrost 2.0"}}
        out = dh.kv_hourly(rows, board)
        self.assertEqual(out["alerts"], [])

    def test_a_label_is_only_an_exact_label(self):
        for lab in ("Active Sprint 2", "active sprint", "Backlogged", "Backlog-Low", "v1.x", "Backlog -"):
            out = dh.kv_hourly({"1": row(1)}, {"1": ready(lab)})
            self.assertEqual(len(out["alerts"]), 1, lab)

    def test_a_released_ticket_is_still_compared_with_its_tag(self):
        rows = {"1": row(6, release="v1.2"), "2": row(6, release="v1.2"), "3": row(6, release="v1.2")}
        board = {"1": {"status": "6 Released", "release": "1.2"}, "2": {"status": "6 Released", "release": "Active Sprint"}, "3": {"status": "6 Released", "release": "Backlog - Low"}}
        out = dh.kv_hourly(rows, board)
        self.assertEqual(releases(out), [("2", "1.2", "Active Sprint"), ("3", "1.2", "Backlog - Low")])
        self.assertEqual(len(out["alerts"]), 2)

    def test_a_status_difference_still_alerts_next_to_a_label(self):
        out = dh.kv_hourly({"1": row(1)}, {"1": {"status": "0 Backlog", "release": "Active Sprint"}})
        self.assertEqual([d["kind"] for d in out["diffs"]], ["fix"])
        self.assertEqual(len(out["alerts"]), 1)
        self.assertIn("Status", out["alerts"][0]["why"])

    def test_the_mix_gives_only_the_real_alerts_and_the_board_input_is_not_changed(self):
        rows = {"1": row(1), "2": row(1), "3": row(1), "4": row(6, release="v1.3")}
        board = {"1": ready("Active Sprint"), "2": ready("Backlog - Tauri Port"), "3": ready("1.3"), "4": {"status": "6 Released", "release": "1.3"}}
        before = copy.deepcopy(board)
        out = dh.kv_hourly(rows, board)
        self.assertEqual(releases(out), [("3", None, "1.3")])
        self.assertEqual(len(out["alerts"]), 1)
        self.assertEqual(board, before)

    def test_a_label_with_spaces_around_it_counts_and_an_unreadable_release_is_still_not_checked(self):
        out = dh.kv_hourly({"1": row(1), "2": row(1)}, {"1": ready("  Active Sprint "), "2": ready(5)})
        self.assertEqual(out["alerts"], [])
        self.assertTrue(any("ticket 2: the board entry has no readable Release" in ln for ln in out["not_checked"]), out["not_checked"])


if __name__ == "__main__":
    unittest.main()
