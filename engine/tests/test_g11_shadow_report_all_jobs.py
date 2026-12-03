"""Row 2030 (G11): tools/shadow_report.py lists every live job: the 9 ticks and board_read, build_results, sweep_events, event_writers_tick, release_exec. Logs are fixtures in a temp folder, nothing real is read."""
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, HERE)

import test_g11_v1_shadow_report as old     # noqa: E402  (the run lines of the 9 ticks)

NOW = 1796300000.0
NEW = {"board-read": "board-read.out", "build-results": "build-results.out", "sweep-events": "sweep-events.out",
       "event-writers-tick": "event-writers-tick.out", "release-exec": "release-exec.out"}
BEAT = {"board-read": "board_read", "build-results": "build_results", "sweep-events": "sweep_events",
        "event-writers-tick": "event_writers_tick", "release-exec": "release_exec"}
ALL = old.TICKS + list(NEW)
MORE = ["merge-tick", "pickup-queue", "qa-tick", "read-tick", "reentry-tick", "rework-notify", "board-tick", "drift-hourly"]      # row 2066: no log in these tests, so each one is NOT CHECKED
LOGS = dict(old.LOGS, **NEW)
LINE_RE = re.compile(r"^shadow-report (\S+) runs=(\d+) clean_in_a_row=(\d+) not_checked=(\d+) last_run=(.+?) beat=(NOT CHECKED|\S+) switch=(on|off|typed in crontab: not read) ready for the owner switch: (yes|no)(; already live: the last run is not a shadow run)?$")

def tool():
    import shadow_report
    return shadow_report

def run_line(job, good=True, live=False):
    """One run line of the job as the tool prints it (the 9 ticks come from the old test file)."""
    if job in old.TICKS:
        return old.run_line(job, 10, 0, good=good, live=live)
    if job == "board-read":
        return "board-read items=12 cards=12 options=6 written=%s not_checked=%d" % ("items.json,board-options.json" if live else "-", 0 if good else 1)
    if job == "build-results":
        return "build_results tickets=3 entries=3 not_checked=%d written=%s" % (0 if good else 1, "/s/results.json" if live else "-")
    if job == "sweep-events":
        return "sweep_events tickets=3 entries=3 not_checked=%d written=%s" % (0 if good else 1, "/s/events.json" if live else "-")
    if job == "event-writers-tick":
        return "event_writers_tick live=%d round_limit=1 qa_timeout=0 not_written=%d" % (1 if live else 0, 0 if good else 1)
    if job == "release-exec":
        return "release-exec run requests=1 steps=2 ok=2 fail=%d not_checked=0 held=0 bad=0 mode=%s" % (0 if good else 1, "apply" if live else "dry")
    raise KeyError(job)

class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.sd = d.name
        self.logs = os.path.join(self.sd, "logs")
        os.mkdir(self.logs)

    def log(self, job, lines):
        with open(os.path.join(self.logs, LOGS[job]), "w") as f:
            f.write("\n".join(lines) + "\n")

    def go(self, *extra):
        out = []
        rc = tool().main(["--state-dir", self.sd] + list(extra), out.append, NOW)
        return rc, out

    def line_of(self, out, job):
        hits = [x for x in out if x.startswith("shadow-report %s " % job)]
        self.assertEqual(len(hits), 1, out)
        m = LINE_RE.match(hits[0])
        self.assertIsNotNone(m, hits[0])
        return m

    def one(self, job, lines):
        self.log(job, lines)
        rc, out = self.go("--tick", job)
        self.assertEqual(rc, 0, out)
        return self.line_of(out, job)

class AllJobs(Base):
    def test_every_job_has_a_line(self):
        for j in ALL:
            self.log(j, [old.run_line(j, h) if j in old.TICKS else run_line(j) for h in (8, 9, 10)])      # release-tick needs 3 different hours
        rc, out = self.go()
        self.assertEqual(rc, 0, out)
        lines = [x for x in out if x.startswith("shadow-report ") and "ticks=" not in x]
        self.assertEqual([x.split()[1] for x in lines], ALL + MORE)
        for j in ALL:
            m = self.line_of(out, j)
            self.assertEqual((m.group(2), m.group(3), m.group(4)), ("3", "3", "0"), j)
        self.assertEqual(out[-1], "shadow-report ticks=%d ready=%d not_ready=%d not_checked=%d" % (len(ALL) + len(MORE), len(ALL), len(MORE), len(MORE)))
        self.assertEqual(len(ALL), 14)
        self.assertEqual(sorted(tool().NAMES), sorted(ALL + MORE))
        # the heartbeat key of each new job is the key in engine/bifrost/heartbeat.py JOBS
        from bifrost import heartbeat
        for j, k in BEAT.items():
            self.assertIn(k, heartbeat.JOBS, j)
            beats = os.path.join(self.sd, "beats.jsonl")
            with open(beats, "w") as f:
                f.write('{"job": "%s", "ts": %s, "result": "ok"}\n' % (k, NOW - 120))
            rc, out = self.go("--tick", j, "--beats", beats)
            self.assertEqual(self.line_of(out, j).group(6), "ok(2m)", j)

    def test_ready_needs_three_clean_in_a_row(self):
        for j in NEW:
            self.assertEqual(self.one(j, [run_line(j)] * 3).group(8), "yes", j)
            self.assertEqual(self.one(j, [run_line(j)] * 2).group(8), "no", j)
            self.assertEqual(self.one(j, [run_line(j, good=False)] + [run_line(j)] * 2).group(8), "no", j)
            self.assertEqual(self.one(j, [run_line(j)] * 3 + [run_line(j, good=False)]).group(8), "no", j)
            # 3 runs but a NOT CHECKED line in the block of one: no
            m = self.one(j, [run_line(j), "NOT CHECKED: something", run_line(j), run_line(j)])
            self.assertEqual((m.group(3), m.group(4), m.group(8)), ("1", "1", "no"), j)
            # a REFUSED or Traceback line in a block: not clean
            for bad in ("REFUSED: x", "Traceback (most recent call last):"):
                self.assertEqual(self.one(j, [run_line(j), run_line(j), bad, run_line(j)]).group(8), "no", (j, bad))
            # a live last run is never yes
            self.log(j, [run_line(j)] * 3 + [run_line(j, live=True)])
            rc, out = self.go("--tick", j)
            self.assertTrue(out[0].endswith("ready for the owner switch: no; already live: the last run is not a shadow run"), (j, out[0]))
            # a line of another job or a busy line is no run
            self.assertEqual(self.one(j, [run_line(j), run_line("queue-tick"), run_line(j), run_line(j)]).group(2), "3", j)

    def test_no_log_is_not_checked(self):
        for j in ALL:
            rc, out = self.go("--tick", j)
            self.assertEqual(rc, 0, out)
            m = self.line_of(out, j)
            self.assertEqual((m.group(2), m.group(8)), ("0", "no"), j)
            self.assertEqual([x for x in out if x.startswith("NOT CHECKED: %s: " % j)], ["NOT CHECKED: %s: log not found" % j])
            self.assertEqual(out[-1], "shadow-report ticks=1 ready=0 not_ready=1 not_checked=1")
        rc, out = self.go()
        self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED: ")]), len(ALL) + len(MORE))
        self.assertFalse([x for x in out if x.endswith("ready for the owner switch: yes")])

    def test_hostile_run_lines_are_not_clean(self):
        for j in NEW:
            # a run line with no readable fields is a run that is not clean, never yes
            first = run_line(j).split(" ")[0] if j != "release-exec" else "release-exec run"
            m = self.one(j, [first + " garbage"] * 3)
            self.assertEqual((m.group(3), m.group(8)), ("0", "no"), j)

if __name__ == "__main__":
    unittest.main()
