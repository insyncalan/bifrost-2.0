"""Row 2394: the cron intake line (feed_events --kv --apply --live-flag --floor, with --board-items as docs/feed-events-install.md now says) creates a stage 0 row for a board card in Backlog that has no row, with no floor and no env flag. The installed line lacked --board-items, so the sweep never ran. Fakes and tmp dirs only."""
import contextlib
import io
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import test_g11_feed_intake as base  # noqa: E402
import dume_create_fake  # noqa: E402
import feed_events as fe  # noqa: E402
from test_defect_2371 import card  # noqa: E402

NEW_KEYS = ("stage", "title", "by", "owner")


class CronIntake(base.Env):
    def setUp(self):
        super().setUp()
        self.flag = os.path.join(self.d.name, "live.flag")
        with open(self.flag, "w") as f:
            f.write("live\n")
        self.board = os.path.join(os.path.dirname(os.path.abspath(self.state)), "items.json")
        self.sent = []
        os.environ.pop(fe.KILL_ENV, None)      # no env flag, as in the cron

    def tick(self, cards, write_board=True):
        if write_board:
            with open(self.board, "w") as f:
                json.dump({"items": cards}, f)
        with open(self.state, "w") as f:
            json.dump({"last_id": 1}, f)
        inner = dume_create_fake.wrap(self.send_ok, self.kvl)

        def spy(op, *a, **k):
            if op == "ledger.create":
                self.sent.append(str(k["target"] if "target" in k else a[1]))
            return inner(op, *a, **k)
        args = ["--kv", "--apply", "--state-file", self.state, "--live-flag", self.flag, "--floor", "2196", "--board-items", self.board]      # the documented cron line: a floor, a flag file, --board-items
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = fe.main(args, fetch=self.fetch_of([]), send=spy, store_reader=lambda t: None)
        return rc, out.getvalue()

    def test_card_without_row_gets_row_no_floor_no_env(self):      # AP1
        rc, out = self.tick([card(2389)])
        self.assertEqual(self.sent, ["2389"], out)
        self.assertIn("2389", self.store)
        self.assertIn("feed backlog cards=1 created=1", out)

    def test_cards_above_and_below_old_floor_both_enter(self):      # AP2
        rc, out = self.tick([card(2393), card(2100)])
        self.assertEqual(sorted(self.sent), ["2100", "2393"], out)
        self.assertEqual(sorted(self.store), ["2100", "2393"])

    def test_created_row_read_back_equals_replay(self):      # AP3: the same row the backlog sweep (the replay's create path) writes: stage 0, title, src, by
        rc, out = self.tick([card(2390, title="Real title %s")])
        row = self.store["2390"]
        self.assertEqual((row["stage"], row["title"], row["by"]), (0, "Real title 2390", "feed-intake"))
        self.assertEqual(row.get("src"), "https://github.com/insyncalan/clark-plan/issues/2390")
        self.assertNotIn("NOT CHECKED: ticket 2390", out)      # the read-back found no difference

    def test_existing_row_not_touched(self):
        self.store["2391"] = {"row": 2391, "stage": 3, "title": "x"}
        rc, out = self.tick([card(2391), card(2392)])
        self.assertEqual(self.sent, ["2392"], out)
        self.assertEqual(self.store["2391"]["stage"], 3)

    def test_second_tick_no_second_create(self):
        self.tick([card(2389)])
        self.tick([card(2389)])
        self.assertEqual(self.sent, ["2389"])

    def test_the_install_doc_cron_line_names_board_items(self):      # the installed line came from this doc: without the argument the sweep never runs
        doc = open(os.path.join(HERE, "..", "..", "docs", "feed-events-install.md")).read()
        line = [x for x in doc.splitlines() if x.startswith("    cd <bifrost checkout>") and "--live-flag" in x][0]
        self.assertIn("--board-items <STATE_DIR>/items.json", line)

    def test_without_board_items_the_sweep_does_not_run(self):      # the 18-12 failure, stated: no argument, no sweep, no row from the cron for a card the event path missed
        with open(self.state, "w") as f:
            json.dump({"last_id": 1}, f)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            fe.main(["--kv", "--apply", "--state-file", self.state, "--live-flag", self.flag, "--floor", "2196"], fetch=self.fetch_of([]), send=dume_create_fake.wrap(self.send_ok, self.kvl), store_reader=lambda t: None)
        self.assertEqual(self.store, {})
        self.assertNotIn("feed backlog", out.getvalue())


if __name__ == "__main__":
    unittest.main()
