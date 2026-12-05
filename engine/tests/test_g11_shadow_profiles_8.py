"""Row 2066 (G11): tools/shadow_report.py has a profile for 8 more jobs. Logs are fixtures in a temp folder, nothing real is read."""
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))

NOW = 1796300000.0
TS = "2026-12-03 10:05"
LOG = {"merge-tick": "merge-tick.out", "pickup-queue": "pickup-queue.out", "qa-tick": "qa-tick.out", "read-tick": "read-tick.out",
       "reentry-tick": "reentry-tick.out", "rework-notify": "rework-notify.out", "board-tick": "board-tick.out", "drift-hourly": "drift-hourly.out"}
KEY = {"merge-tick": "merge_tick_run", "pickup-queue": "pickup_queue_run", "qa-tick": "qa_tick", "read-tick": "read_tick",
       "reentry-tick": "reentry_tick", "rework-notify": "rework_notify_run", "board-tick": "board_tick", "drift-hourly": "drift_hourly"}
LINE_RE = re.compile(r"^shadow-report (\S+) runs=(\d+) clean_in_a_row=(\d+) not_checked=(\d+) last_run=(.+?) beat=(NOT CHECKED|\S+) switch=(on|off|typed in crontab: not read) ready for the owner switch: (yes|no)(; already live: the last run is not a shadow run)?$")

def tool():
    import shadow_report
    return shadow_report

def merge(exit_=0, written=0, sent=0):
    return "merge-tick-run %s poll=ok events=2 written=%s sweep_orders=0 sent=%s exit=%s" % (TS, written, sent, exit_)

def pickup(mode="dry", exit_=0):
    return "pickup-queue-run %s exit=%s mode=%s" % (TS, exit_, mode)

def qa(job, mode="dry", exit_=0):
    return "qa-tick-run %s job=%s mode=%s exit=%s lines=4" % (TS, job, mode, exit_)

def notify(mode="dry", nc=0, exit_=0):
    return "rework-notify-run %s mode=%s would=2 not_checked=%d exit=%s" % (TS, mode, nc, exit_)

def board(sent=0, nc=0, exit_=0):
    return "board-tick %s orders=3 sent=%d same=1 ahead=0 not_checked=%d deferred=0 exit=%s" % (TS, sent, nc, exit_)

def drift(nc=0, alerts=0, diffs=0):
    if nc is None:
        return "drift_hourly %s not_checked (the board could not be read)" % TS
    return "drift_hourly %s board=main diffs=%d stale=0 alerts=%d not_checked=%d" % (TS, diffs, alerts, nc)

GOOD = {"merge-tick": merge, "pickup-queue": pickup, "qa-tick": lambda: qa("qa_tick"), "read-tick": lambda: qa("read_tick"),
        "reentry-tick": lambda: qa("reentry_tick"), "rework-notify": notify, "board-tick": board, "drift-hourly": drift}

class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.sd = d.name
        os.mkdir(os.path.join(self.sd, "logs"))

    def one(self, tick, lines, *extra):
        with open(os.path.join(self.sd, "logs", LOG[tick]), "w") as f:
            f.write("\n".join(lines) + "\n")
        out = []
        rc = tool().main(["--state-dir", self.sd, "--tick", tick] + list(extra), out.append, NOW)
        self.assertEqual(rc, 0, out)
        hits = [x for x in out if x.startswith("shadow-report %s " % tick)]
        self.assertEqual(len(hits), 1, out)
        m = LINE_RE.match(hits[0])
        self.assertIsNotNone(m, hits[0])
        return m

    def ready(self, tick, lines):
        return self.one(tick, lines).group(8)

    def live(self, tick, lines):
        return "already live" in (self.one(tick, lines).group(9) or "")

class Profiles(Base):
    def test_merge_tick_clean_at_exit_0_only(self):
        self.assertEqual(self.ready("merge-tick", [merge()] * 3), "yes")
        self.assertEqual(self.ready("merge-tick", [merge()] * 2 + [merge(1)]), "no")
        self.assertEqual(self.ready("merge-tick", [merge()] * 2 + [merge(2)]), "no")
        refuse = "merge-tick-run %s poll=- events=- written=- sweep_orders=- sent=- exit=2" % TS
        self.assertEqual(self.ready("merge-tick", [merge()] * 2 + [refuse]), "no")
        self.assertEqual(self.one("merge-tick", [merge()] * 2 + [refuse]).group(3), "0")

    def test_pickup_queue_dry_is_clean_write_is_live(self):
        self.assertEqual(self.ready("pickup-queue", [pickup()] * 3), "yes")
        self.assertEqual(self.ready("pickup-queue", [pickup()] * 2 + [pickup(exit_=2)]), "no")
        lines = [pickup()] * 3 + [pickup("write")]
        self.assertEqual(self.ready("pickup-queue", lines), "no")
        self.assertTrue(self.live("pickup-queue", lines))
        self.assertFalse(self.live("pickup-queue", [pickup()] * 3))

    def test_qa_read_reentry_profiles_filter_by_job(self):
        jobs = ("qa_tick", "read_tick", "reentry_tick")
        for tick, job in zip(("qa-tick", "read-tick", "reentry-tick"), jobs):
            other = [qa(j) for j in jobs if j != job]
            m = self.one(tick, [qa(job), other[0], qa(job), other[1], qa(job)])
            self.assertEqual((m.group(2), m.group(3), m.group(8)), ("3", "3", "yes"), tick)
            self.assertEqual(self.one(tick, other * 3).group(2), "0", tick)
            self.assertEqual(self.ready(tick, other * 3), "no", tick)
            self.assertEqual(self.ready(tick, [qa(job)] * 2 + [qa(job, exit_=2)]), "no", tick)
            self.assertEqual(self.ready(tick, [qa(job)] * 2 + [qa(job, mode="stopped")]), "no", tick)
            self.assertTrue(self.live(tick, [qa(job)] * 3 + [qa(job, mode="apply")]), tick)

    def test_rework_notify_clean_needs_dry_exit_0_not_checked_0(self):
        self.assertEqual(self.ready("rework-notify", [notify()] * 3), "yes")
        self.assertEqual(self.ready("rework-notify", [notify()] * 2 + [notify(exit_=2)]), "no")
        self.assertEqual(self.ready("rework-notify", [notify()] * 2 + [notify(nc=1)]), "no")
        self.assertEqual(self.ready("rework-notify", [notify()] * 2 + [notify("apply")]), "no")
        self.assertTrue(self.live("rework-notify", [notify()] * 3 + [notify("apply")]))

    def test_board_tick_clean_and_sent_is_live(self):
        self.assertEqual(self.ready("board-tick", [board()] * 3), "yes")
        self.assertEqual(self.ready("board-tick", [board()] * 2 + [board(exit_=2)]), "no")
        self.assertEqual(self.ready("board-tick", [board()] * 2 + [board(nc=1)]), "no")
        lines = [board()] * 3 + [board(sent=2)]
        self.assertEqual(self.ready("board-tick", lines), "no")
        self.assertTrue(self.live("board-tick", lines))
        self.assertFalse(self.live("board-tick", [board()] * 3))

    def test_drift_hourly_clean_at_not_checked_0(self):
        self.assertEqual(self.ready("drift-hourly", [drift()] * 3), "yes")
        self.assertEqual(self.ready("drift-hourly", [drift()] * 2 + [drift(1)]), "no")
        self.assertEqual(self.ready("drift-hourly", [drift()] * 2 + [drift(None)]), "no")
        self.assertEqual(self.one("drift-hourly", [drift()] * 2 + [drift(None)]).group(2), "3")
        self.assertFalse(self.live("drift-hourly", [drift()] * 3))

class Honesty(Base):
    """Row 2066 follow-up: an alert or a send is never a clean run."""
    def test_drift_hourly_alert_line_is_not_clean(self):
        bad = "drift_hourly %s board=main diffs=2 stale=0 alerts=1 not_checked=0" % TS
        self.assertEqual(self.ready("drift-hourly", [bad] * 3), "no")
        self.assertEqual(self.one("drift-hourly", [bad] * 3).group(3), "0")
        self.assertEqual(self.ready("drift-hourly", [drift()] * 2 + [bad]), "no")
        self.assertEqual(self.ready("drift-hourly", [drift(alerts=1)] * 3), "no")
        self.assertEqual(self.ready("drift-hourly", [drift()] * 3 + [drift(alerts=1)]), "no")
        self.assertEqual(self.ready("drift-hourly", [drift()] * 3), "yes")

    def test_drift_hourly_missing_or_bad_alerts_or_exit_is_not_clean(self):
        noalerts = "drift_hourly %s board=main diffs=0 stale=0 not_checked=0" % TS
        self.assertEqual(self.ready("drift-hourly", [noalerts] * 3), "no")
        self.assertEqual(self.ready("drift-hourly", [drift() + " exit=1"] * 3), "no")
        self.assertEqual(self.ready("drift-hourly", [drift() + " exit=0"] * 3), "yes")

    def test_merge_tick_send_or_write_is_not_clean_and_is_live(self):
        for bad in (merge(sent=2), merge(written=3), merge(written=1, sent=1)):
            self.assertEqual(self.ready("merge-tick", [bad] * 3), "no", bad)
            self.assertTrue(self.live("merge-tick", [merge()] * 3 + [bad]), bad)
        self.assertEqual(self.ready("merge-tick", [merge()] * 2 + [merge(sent=1)]), "no")
        self.assertEqual(self.ready("merge-tick", [merge()] * 3 + [merge(written=1)]), "no")
        self.assertFalse(self.live("merge-tick", [merge()] * 3))

    def test_merge_tick_missing_or_unreadable_counters_are_not_clean(self):
        for bad in ("merge-tick-run %s poll=ok events=2 sweep_orders=0 exit=0" % TS,
                    "merge-tick-run %s poll=ok events=2 written=- sweep_orders=- sent=- exit=0" % TS,
                    "merge-tick-run %s poll=ok events=2 written=0 sweep_orders=0 sent=x exit=0" % TS):
            self.assertEqual(self.ready("merge-tick", [bad] * 3), "no", bad)

class Count(Base):
    def test_22_profiles_keys_in_jobs_and_doc_says_22(self):
        from bifrost import heartbeat
        sr = tool()
        self.assertEqual(len(sr.PROFILES), 22)
        self.assertEqual(len(set(sr.NAMES)), 22)
        by = {p[0]: p for p in sr.PROFILES}
        for tick, key in KEY.items():
            self.assertEqual(by[tick][3], key)
            self.assertIn(key, heartbeat.JOBS)
            self.assertEqual(by[tick][1], LOG[tick])
        self.assertEqual(by["merge-tick"][2], "merge-tick-run")
        self.assertEqual(by["pickup-queue"][2], "pickup-queue-run")
        self.assertEqual({by[t][2] for t in ("qa-tick", "read-tick", "reentry-tick")}, {"qa-tick-run"})
        self.assertEqual(by["rework-notify"][2], "rework-notify-run")
        self.assertEqual(by["board-tick"][2], "board-tick")
        self.assertEqual(by["drift-hourly"][2], "drift_hourly")
        for tick in KEY:                                    # --tick accepts every new name
            out = []
            self.assertEqual(sr.main(["--state-dir", self.sd, "--tick", tick], out.append, NOW), 0, tick)
        with open(os.path.join(ROOT, "docs", "bifrost-go-live.md"), encoding="utf-8") as f:
            gate = f.read().split("## Install order", 1)[1]
        self.assertIn("22 ticks", gate)
        covered, not_covered = gate.split("Not covered:", 1)
        for p in sr.PROFILES:
            self.assertIn(p[3], covered, p[0])
        for key in KEY.values():
            self.assertNotIn("`%s`" % key, not_covered.split("\n", 1)[0], key)
        rest = [j for j in heartbeat.JOBS if j not in [p[3] for p in sr.PROFILES]]
        for j in rest:
            self.assertIn(j, not_covered, j)

if __name__ == "__main__":
    unittest.main()
