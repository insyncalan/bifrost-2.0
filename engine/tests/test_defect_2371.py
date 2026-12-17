"""Row 2371: every open Backlog board card with no ledger row gets a stage 0 row on every intake tick (feed_events --live-flag --board-items), no cursor, no floor.
Fakes and tmp dirs only; the create goes through the Dum-E ledger.create fake (requester feed-intake)."""
import contextlib
import io
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import test_g11_feed_intake as base
import dume_create_fake
import feed_events as fe

REPO = "insyncalan/clark-plan"


def card(n, status="0 backlog", state="open", repo=REPO, team=None, title="Title of %s"):
    c = {"number": n, "state": state, "repository": repo}
    if title:
        c["title"] = title % n
    d = {"status": status, "release": "", "content": c}
    if team is not None:
        d["team"] = team
    return d


class Sweep(base.Env):
    def setUp(self):
        super().setUp()
        self.flag = os.path.join(self.d.name, "live.flag")
        with open(self.flag, "w") as f:
            f.write("live\n")
        self.board = os.path.join(self.d.name, "items.json")
        self.sent = []

    def run_tick(self, cards, extra=(), fail=()):
        with open(self.board, "w") as f:
            json.dump({"items": cards}, f)
        with open(self.state, "w") as f:
            json.dump({"last_id": 1}, f)
        inner = dume_create_fake.wrap(self.send_ok, self.kvl)

        def spy(op, *a, **k):
            if op == "ledger.create":
                t = str(k["target"] if "target" in k else a[1])
                self.sent.append(t)
                if t in fail:
                    raise RuntimeError("boom")
            return inner(op, *a, **k)
        args = ["--kv", "--apply", "--state-file", self.state, "--live-flag", self.flag, "--floor", "2196", "--board-items", self.board, *extra]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = fe.main(args, fetch=self.fetch_of([]), send=spy, store_reader=lambda t: None)
        return rc, out.getvalue()

    def test_creates_a_stage_0_row_for_a_backlog_card_without_a_row(self):
        rc, out = self.run_tick([card(2301)])
        self.assertEqual(self.sent, ["2301"], out)
        row = self.store["2301"]
        self.assertEqual((row["stage"], row["title"], row["by"], row["owner"]), (0, "Title of 2301", "feed-intake", ""))
        self.assertIn("feed backlog cards=1 created=1 exists=0", out)
        self.assertEqual(self.kvl.guard.calls[0]["mode"], "create")

    def test_a_low_number_is_created_no_floor(self):
        rc, out = self.run_tick([card(1299), card(1366)])
        self.assertEqual(sorted(self.sent), ["1299", "1366"], out)
        self.assertIn("1299", self.store)

    def test_a_card_with_a_row_is_skipped_and_a_second_tick_writes_nothing(self):
        self.store["1415"] = {"row": 1415, "stage": 3, "title": "x"}
        rc, out = self.run_tick([card(1415), card(2343)])
        self.assertEqual(self.sent, ["2343"], out)
        self.assertEqual(self.store["1415"]["stage"], 3)
        self.run_tick([card(1415), card(2343)])
        self.assertEqual(self.sent, ["2343"])

    def test_closed_other_status_and_other_repo_cards_are_skipped(self):
        rc, out = self.run_tick([card(10, state="closed"), card(11, status="3 build"), card(12, repo="insyncalan/bifrost-2.0"), card(13)])
        self.assertEqual(self.sent, ["13"], out)
        self.assertIn("cards=1 created=1", out)

    def test_one_bad_card_does_not_fail_the_run(self):
        rc, out = self.run_tick(["junk", card(20), card(21), card(22), {"status": "0 backlog", "content": {"number": "x", "state": "open", "repository": REPO}}], fail=("21",))
        self.assertIn("20", self.store)
        self.assertIn("22", self.store)
        self.assertNotIn("21", self.store)
        self.assertEqual(rc, 0, out)
        self.assertTrue([l for l in out.splitlines() if l.startswith("NOT CHECKED: ticket 21")], out)
        self.assertIn("not_checked=3", out)

    def test_a_pull_request_card_in_backlog_gets_no_row_but_an_issue_card_does(self):
        pr = card(40)
        pr["content"]["type"] = "PullRequest"
        iss = card(41)
        iss["content"]["type"] = "Issue"
        rc, out = self.run_tick([pr, iss])
        self.assertEqual(self.sent, ["41"], out)
        self.assertNotIn("40", self.store)
        self.assertIn("cards=1 created=1", out)
        self.assertIn("skipped_non_issue=1", out)
        self.assertEqual(rc, 0, out)

    def test_a_pull_request_type_at_the_item_top_level_gets_no_row(self):
        pr = card(42)
        pr["type"] = "PullRequest"
        self.assertNotIn("type", pr["content"])
        iss = card(43)
        iss["type"] = "Issue"
        rc, out = self.run_tick([pr, iss])
        self.assertEqual(self.sent, ["43"], out)
        self.assertNotIn("42", self.store)
        self.assertIn("skipped_non_issue=1", out)
        self.assertEqual(rc, 0, out)

    def test_top_level_issue_with_no_content_type_still_creates(self):
        iss = card(44)
        iss["type"] = "Issue"
        self.assertNotIn("type", iss["content"])
        rc, out = self.run_tick([iss])
        self.assertEqual(self.sent, ["44"], out)
        self.assertNotIn("skipped_non_issue", out)
        self.assertEqual(rc, 0, out)

    def test_the_board_team_is_copied_lower_case_into_the_owner(self):
        from bifrost import kv_intake
        got = {}
        kv_intake.create_via_dume(lambda **k: got.update(k) or {"status": "done"}, "30", {"title": "t", "src": "s", "by": "feed-intake", "owner": "cap"}, "feed-intake", "r")
        self.assertEqual(got["payload"]["owner"], "cap")
        got.clear()
        kv_intake.create_via_dume(lambda **k: got.update(k) or {"status": "done"}, "31", {"title": "t", "src": "s", "by": "feed-intake", "owner": ""}, "feed-intake", "r")
        self.assertNotIn("owner", got["payload"])
        cards, nc = fe.backlog_cards([card(30, team="Cap"), card(31)])
        self.assertEqual((cards, nc), ([("30", "Title of 30", "cap"), ("31", "Title of 31", "")], []))

    def test_without_the_board_flag_the_event_path_is_unchanged(self):
        with open(self.state, "w") as f:
            json.dump({"last_id": 1}, f)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = fe.main(["--kv", "--apply", "--state-file", self.state, "--live-flag", self.flag, "--floor", "2196"], fetch=self.fetch_of([]), send=dume_create_fake.wrap(self.send_ok, self.kvl), store_reader=lambda t: None)
        self.assertEqual((rc, self.store), (0, {}))
        self.assertNotIn("feed backlog", out.getvalue())

    def test_an_unreadable_board_feed_is_one_not_checked_line_and_the_run_goes_on(self):
        self.run_tick([])
        os.remove(self.board)
        with open(self.state, "w") as f:
            json.dump({"last_id": 1}, f)
        o, e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            rc = fe.main(["--kv", "--apply", "--state-file", self.state, "--live-flag", self.flag, "--floor", "2196", "--board-items", self.board], fetch=self.fetch_of([]), send=dume_create_fake.wrap(self.send_ok, self.kvl), store_reader=lambda t: None)
        self.assertEqual(rc, 0)
        self.assertIn("NOT CHECKED: feed backlog: the board feed", o.getvalue())

    def aged_tick(self, age):
        """Write the board file, then run the sweep with a clock `age` seconds after its mtime."""
        with open(self.board, "w") as f:
            json.dump({"items": [card(2301)]}, f)
        m = os.stat(self.board).st_mtime
        with open(self.state, "w") as f:
            json.dump({"last_id": 1}, f)
        o, e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            rc = fe.main(["--kv", "--apply", "--state-file", self.state, "--live-flag", self.flag, "--floor", "2196", "--board-items", self.board], fetch=self.fetch_of([]), clock=lambda: m + age, send=dume_create_fake.wrap(self.send_ok, self.kvl), store_reader=lambda t: None)
        return rc, o.getvalue()

    def test_a_board_file_older_than_3_hours_creates_nothing_and_is_not_checked(self):
        rc, out = self.aged_tick(3 * 3600 + 3600)
        self.assertEqual((rc, self.store), (0, {}))
        self.assertIn("feed backlog NOT CHECKED: items.json is 4h old (>3h)", out)
        self.assertNotIn("created=", out)

    def test_a_board_file_younger_than_3_hours_still_creates(self):
        rc, out = self.aged_tick(3600)
        self.assertEqual(rc, 0)
        self.assertIn("2301", self.store)
        self.assertNotIn("items.json is", out)

    def test_the_boundary_exactly_3h_is_fresh_and_just_above_is_stale(self):
        # rule: age = clock - mtime; age <= 3h (10800 s) is fresh, age > 3h is stale
        rc, out = self.aged_tick(3 * 3600)
        self.assertIn("2301", self.store)
        self.assertNotIn("NOT CHECKED: items.json", out)
        self.store.clear()
        rc, out = self.aged_tick(3 * 3600 + 1)
        self.assertEqual((rc, self.store), (0, {}))
        self.assertIn("feed backlog NOT CHECKED: items.json is 3h old (>3h)", out)


if __name__ == "__main__":
    unittest.main()
