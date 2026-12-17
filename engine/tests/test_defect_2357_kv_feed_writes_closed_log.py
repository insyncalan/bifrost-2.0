"""Row 2357 (Bifrost Defect): the --kv --apply polls of tools/feed_events.py (the open path and the live path, both move the cursor) write the plan issues closed by hand to closed-by-hand.jsonl with append_closed,
BEFORE the cursor moves. Dry runs write nothing. Fakes and tmp dirs only (the rig of test_g11_feed_intake); no GitHub, no live KV."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import test_g11_feed_intake as base  # noqa: E402
import feed_events as fe  # noqa: E402
from bifrost import drift  # noqa: E402

REPO = base.PLAN
KEYS = {"ticket", "actor", "time", "event_id", "evidence", "seen_ts"}


def closed(i, n, who="alan"):
    """an Events API item: the plan issue n closed by hand"""
    issue = {"number": n, "created_at": "2026-12-01T04:00:00Z", "updated_at": "2026-12-02T05:00:00Z", "closed_at": "2026-12-02T05:00:00Z", "html_url": "https://github.com/%s/issues/%s" % (REPO, n), "body": "b"}
    return {"id": str(i), "type": "IssuesEvent", "actor": {"login": who}, "repo": {"name": REPO}, "payload": {"action": "closed", "issue": issue}}


class Closed(base.Env):
    def setUp(self):
        super().setUp()
        self.log = os.path.join(self.d.name, "closed-by-hand.jsonl")
        self.flag = os.path.join(self.d.name, "live.flag")
        with open(self.flag, "w") as f:
            f.write("live\n")

    def run_path(self, path, items, extra=()):
        """one poll on the path ('open' = --kv --apply, 'live' = --kv --apply --live-flag), the cursor starting at 1 -> (rc, out)"""
        if path == "open":
            rc, out, _err = self.apply(items, extra=extra)
        else:
            with open(self.state, "w") as f:
                json.dump({"last_id": 1}, f)
            rc, out, _err = self.run_main(["--kv", "--apply", "--state-file", self.state, "--live-flag", self.flag, "--floor", "1", *extra], fetch=self.fetch_of(items), send=self.send_ok)
        return rc, out

    def cursor(self):
        with open(self.state) as f:
            return json.load(f)["last_id"]

    def lines(self, path=None):
        p = path or self.log
        return [json.loads(x) for x in self.text(p).splitlines()] if os.path.exists(p) else []

    @staticmethod
    def text(p):
        with open(p) as f:
            return f.read()

    def test_a_close_in_an_apply_poll_is_appended_to_the_closed_log(self):
        for path in ("open", "live"):
            if os.path.exists(self.log):
                os.remove(self.log)
            rc, out = self.run_path(path, [closed(2, 7)], ("--closed-log", self.log))
            got = self.lines()
            self.assertEqual((rc, len(got)), (0, 1), (path, out))      # 1 line
            self.assertEqual(set(got[0]), KEYS, path)      # 6 keys
            self.assertEqual((got[0]["ticket"], got[0]["actor"]), ("7", "alan"), path)
            self.assertEqual(self.cursor(), 2, path)      # written, then the cursor moved
            self.assertIn("closed_by_hand: 1 recorded", out, path)
        rc, out, _err = self.apply([closed(2, 7)], extra=("--closed-log", self.log))
        self.assertIn("closed_by_hand: ticket 7 (alan) for the closed log, recorded", out)      # the plan line says what happened in --apply

    def test_a_second_run_adds_no_line(self):
        for path in ("open", "live"):
            if os.path.exists(self.log):
                os.remove(self.log)
            self.run_path(path, [closed(2, 7)], ("--closed-log", self.log))
            before = self.text(self.log)
            self.run_path(path, [closed(2, 7)], ("--closed-log", self.log))      # the same event again (the cursor starts at 1 again)
            self.assertEqual(self.text(self.log), before, path)      # 0 new lines
        self.assertEqual(fe.append_closed(self.log, [{"ticket": "7", "event_id": self.lines()[0]["event_id"]}], 5), 0)      # the writer itself is unchanged: once per event_id

    def test_a_dry_run_writes_no_closed_log(self):
        self.put([dict(base.tc("7"), name="ISSUE_CLOSED", event_id="github:issue:7:closed")])
        rc, out, err = self.run_main(["--kv", "--events", self.ev, "--closed-log", self.log])
        self.assertEqual((rc, err), (0, ""), out)
        self.assertIn("closed_by_hand: ticket 7", out)
        self.assertIn("not written", out)
        self.assertEqual(sorted(os.listdir(self.d.name)), sorted(["ev.json", "live.flag"]))      # 0 bytes written, no file made
        self.assertFalse(os.path.exists(self.log))

    def test_the_path_default_and_the_not_set_refusal(self):
        for path in ("open", "live"):
            rl = os.path.join(self.d.name, "sub")
            os.makedirs(rl, exist_ok=True)
            default = os.path.join(rl, "closed-by-hand.jsonl")
            if os.path.exists(default):
                os.remove(default)
            rc, out = self.run_path(path, [closed(2, 7)], ("--run-log", os.path.join(rl, "run.log")))
            self.assertEqual((rc, len(self.lines(default)), self.cursor()), (0, 1, 2), (path, out))      # no --closed-log: next to --run-log
            rc, out = self.run_path(path, [closed(2, 7)])      # a close, neither path set
            self.assertEqual((rc, self.cursor()), (2, 1), (path, out))      # exit 2, cursor kept
            self.assertEqual([x for x in out.splitlines() if x.startswith("NOT CHECKED: closed log not set")], ["NOT CHECKED: closed log not set, 1 close(s) not recorded"], path)      # 1 line
            self.assertFalse(os.path.exists(self.log), path)
            rc, out = self.run_path(path, [base.opened(2, 8)])      # no close in the poll: no line, nothing written, the poll goes through
            self.assertNotIn("closed log", out, path)
            self.assertEqual((rc, self.cursor()), (0, 2), (path, out))

    def test_a_write_error_keeps_the_cursor(self):
        bad = os.path.join(self.d.name, "no-such-dir", "closed.jsonl")
        for path in ("open", "live"):
            rc, out = self.run_path(path, [closed(2, 7)], ("--closed-log", bad))
            self.assertEqual((rc, self.cursor()), (2, 1), (path, out))
            self.assertIn("NOT CHECKED: the closed log %s could not be written (FileNotFoundError), the cursor did not move" % bad, out.splitlines(), path)
            self.assertFalse(os.path.exists(bad), path)

    def test_drift_reads_back_what_the_feed_wrote(self):
        self.run_path("open", [closed(2, 7)], ("--closed-log", self.log))
        recs = drift.read_closed_log(self.log)
        self.assertEqual([r["ticket"] for r in recs], ["7"])      # 1 record, the ticket matches; read_closed_log is None only for a file it cannot read
        self.assertEqual(recs[0]["actor"], "alan")


if __name__ == "__main__":
    unittest.main()
