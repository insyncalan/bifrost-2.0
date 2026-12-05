"""Row 1825 part 2: step C of tools/keeper_off.py (--run) accepts a live bifrost_feed.py cron line as the feed, as --observe C does (the sqlite run-feed lines are retired). The feed log is not read then.
No live bifrost_feed.py line: step C is as before (both run-feed lines and an exit 0 log line). Stub envs only; nothing opens crontab, a log or the tower."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import keeper_off as k  # noqa: E402

LIVE = "3-58/5 * * * * flock -n b.lock python3 ~/bifrost-shadow-v2/bifrost_feed.py >>~/bifrost-shadow-v2/logs/bifrost-feed.out 2>&1"
OLD = ["3-58/5 * * * * flock -n f.lock ~/bifrost-shadow-v2/run-feed.sh >>f.out 2>&1",
       "3-58/5 * * * * sleep 30; flock -n g.lock ~/bifrost-shadow-v2/run-feed-clark.sh >>g.out 2>&1"]


class Env:
    def __init__(self, cron, last="run done exit 0"):
        self.cron, self.last, self.asked = cron, last, []

    def crontab(self):
        return self.cron

    def feed_last_line(self, which):
        self.asked.append(which)
        return self.last


class StepC(unittest.TestCase):
    def test_a_live_bifrost_feed_line_alone_is_ok_and_the_log_is_not_read(self):
        env = Env("\n".join(["#PAUSED x keeper.py once", LIVE]))
        r = k._c(env, {})
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["seen"], LIVE + "; feed log not read")
        self.assertEqual(env.asked, [])

    def test_the_result_matches_observe_c_for_the_same_crontab(self):
        cron = "\n".join(OLD + [LIVE])
        a, b = k._c(Env(cron), {}), k._o_c(Env(cron), {})
        self.assertEqual((a["status"], a["seen"]), (b["status"], b["seen"]))

    def test_a_commented_bifrost_feed_line_is_not_live_and_old_rules_apply(self):
        r = k._c(Env("# " + LIVE), {})
        self.assertEqual((r["status"], r["seen"]), ("not_checked", "feed line missing: run-feed.sh (clark-plan), run-feed-clark.sh (clark)"))

    def test_no_bifrost_feed_line_the_old_run_feed_check_is_unchanged(self):
        self.assertEqual(k._c(Env("\n".join(OLD)), {})["status"], "ok")
        env = Env("\n".join(OLD), last="boom")
        self.assertEqual(k._c(env, {})["status"], "not_checked")
        self.assertEqual(env.asked, ["clark-plan"])
        r = k._c(Env(OLD[0]), {})
        self.assertEqual((r["status"], r["seen"]), ("not_checked", "feed line missing: run-feed-clark.sh (clark)"))


if __name__ == "__main__":
    unittest.main()
