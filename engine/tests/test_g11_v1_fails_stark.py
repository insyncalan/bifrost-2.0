"""Row 2315 (G11 V1 FAILs 2, 5, 8): the chain Backlog to Ready computed from the real heartbeat.JOBS, the two producers in JOBS with their cron,
and the release driver hand-off to an injected executor (dry unless live is exactly True; a stub only, no publish call exists here).
AP6 (the live hand-off to release_exec) waits for row 2314 part 3: its test is NOT written here."""
import re
import sys
import unittest
from pathlib import Path

from bifrost import heartbeat, release_driver

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

HOPS = ("feed_events", "board_read", "ready_fix_tick")      # the order a Backlog ticket passes: the feed sees it, the board read stores it, the fixer moves it to Ready
LIMIT = 420      # PM ruling (Romanoff 15:40, WO-M60740): at most 7 minutes = 420 s


def minutes_of(field):
    """The minutes (0..59) a cron minute field names: *, N, A-B, A-B/S, */S, comma lists."""
    out = set()
    for part in field.split(","):
        m = re.fullmatch(r"(\*|\d+|\d+-\d+)(?:/(\d+))?", part)
        if not m:
            raise ValueError("minute field not understood: %r" % field)
        rng, step = m.group(1), int(m.group(2) or 1)
        lo, hi = (0, 59) if rng == "*" else ((int(rng), int(rng)) if "-" not in rng else tuple(int(x) for x in rng.split("-")))
        out.update(range(lo, hi + 1, step))
    return sorted(out)


def next_run(minutes, after):
    """Seconds (an hour-periodic schedule) of the first run strictly after `after`; runs start at the minute."""
    base = (after // 3600) * 3600
    for h in (0, 3600):
        for m in minutes:
            t = base + h + m * 60
            if t > after:
                return t
    raise AssertionError("no run")


def worst_case(jobs=None, hops=HOPS):
    """The longest wait in seconds from a ticket entering Backlog (any second of the hour) to the last hop's run, each hop taking only what
    the previous hop produced (a run in the same minute does not count: its read came before the write). Run time of the tools is not counted."""
    jobs = heartbeat.JOBS if jobs is None else jobs
    mins = [minutes_of(jobs[h]["at"].split()[0]) for h in hops]
    worst = 0
    for t0 in range(0, 3600):
        t = t0
        for m in mins:
            t = next_run(m, t)
        worst = max(worst, t - t0)
    return worst


class Chain(unittest.TestCase):
    def test_the_helper_on_a_known_chain(self):
        jobs = {"a": {"at": "* *"}, "b": {"at": "0-55/5 *"}, "c": {"at": "1-56/5 *"}}
        self.assertEqual(worst_case(jobs, ("a", "b", "c")), 60 + 300 + 60)

    def test_backlog_to_ready_worst_case_is_7_minutes_from_jobs(self):
        got = worst_case()
        naive = sum(heartbeat.JOBS[h]["interval"] for h in HOPS)
        self.assertLessEqual(got, LIMIT, "computed worst case Backlog to Ready from JOBS %s: %d s (sum of the hop intervals: %d s); the target is %d s"
                             % (" -> ".join(HOPS), got, naive, LIMIT))


class Producers(unittest.TestCase):
    def test_exit_facts_run_is_in_jobs(self):
        self.assertEqual(heartbeat.JOBS.get("exit_facts_run"), dict(interval=3600, at="9 *", tz="UTC", schedule="hourly at minute 9"))

    def test_sweep_comments_is_in_jobs(self):
        self.assertEqual(heartbeat.JOBS.get("sweep_comments"), dict(interval=3600, at="41 *", tz="UTC", schedule="hourly at minute 41"))

    def test_the_two_tools_print_the_cron_of_their_jobs_entry(self):
        import exit_facts_run
        import sweep_comments
        lines = []
        rc = exit_facts_run.main(["--print-cron", "--checkout", "/x/co", "--python", "/x/py"], out=lines.append)
        self.assertEqual((rc, lines), (0, [heartbeat.cron_line("exit_facts_run", "/x/co", "/x/py")]))
        self.assertEqual(" ".join(lines[0].split()[:5]), heartbeat.JOBS["exit_facts_run"]["at"] + " * * *")
        lines = []
        rc = sweep_comments.main(["--print-cron", "--state-dir", "/s", "--checkout", "/x/co"], out=lines.append)
        cron = [x for x in lines if not x.startswith("#")]
        self.assertEqual((rc, len(cron)), (0, 1))
        self.assertEqual(" ".join(cron[0].split()[:5]), heartbeat.JOBS["sweep_comments"]["at"] + " * * *")


TAG = "v2.0.1"
SHA = "c" * 40
CUT = {"tag": TAG, "ubuntu": "pass", "macos": "pass", "published": False}
CHK = {"released": ["1"], "not_in_tag": [], "not_checked": [], "notes": [], "events": []}


class Executor:
    def __init__(self):
        self.calls = []

    def __call__(self, request):
        self.calls.append(request)


def drive(live, cut=CUT, executor=None, write=lambda item: None):
    return release_driver.drive_release({"1": {"stage": 5, "merge_sha": SHA}}, cut, CHK, live=live, write=write, executor=executor)


class HandOff(unittest.TestCase):
    def test_the_hand_off_is_dry_unless_live(self):
        for live in (False, None, 1, "yes", 0, "True", [True]):
            ex = Executor()
            rep = drive(live, executor=ex)
            self.assertEqual(ex.calls, [], "live=%r" % (live,))
            self.assertTrue(rep["shadow"])
        ex = Executor()
        release_driver.drive_release({"1": {"stage": 5, "merge_sha": SHA}}, CUT, CHK, executor=ex)      # live not given: SHADOW stays the default
        self.assertEqual(ex.calls, [])

    def test_live_with_green_gates_hands_off_once_and_red_gates_hand_nothing(self):
        ex = Executor()
        rep = drive(True, executor=ex)
        self.assertEqual(ex.calls, [{"tag": TAG}])
        self.assertEqual(rep["handoff"], 1)
        ex = Executor()
        drive(True, cut=dict(CUT, ubuntu="fail"), executor=ex)
        self.assertEqual(ex.calls, [])
        ex = Executor()
        drive(True, cut=dict(CUT, published=True), executor=ex)      # already published: nothing to hand off
        self.assertEqual(ex.calls, [])

    def test_no_executor_is_the_old_report_and_a_failing_executor_is_not_checked(self):
        self.assertNotIn("handoff", drive(True))
        def boom(request):
            raise OSError("down")
        rep = drive(True, executor=boom)
        self.assertEqual(rep["handoff"], 0)
        self.assertTrue(any("hand-off" in x["why"] for x in rep["not_checked"]))

    def test_a_failed_publish_write_hands_nothing(self):
        ex = Executor()
        def bad(item):
            if item["kind"] == "publish":
                raise OSError("down")
        drive(True, executor=ex, write=bad)
        self.assertEqual(ex.calls, [])


    def test_release_driver_hands_the_request_to_the_executor_on_green_gates(self):
        """Row 2315 AP6, stub executor only: the real publish op (release_exec, row 2314 part 3) does not exist yet, so this pins what the driver does with an injected stub:
        green gates (Ubuntu pass, in-tag check gathered with a released ticket, not yet published) = 1 hand-off of {"tag": TAG}; any gate not green = 0 hand-offs.
        A macOS failure or not-run shard never blocks (it is filed), so it still hands off 1."""
        ex = Executor()
        drive(True, executor=ex)
        self.assertEqual(ex.calls, [{"tag": TAG}])
        for macos in ("fail", None):
            ex = Executor()
            drive(True, cut=dict(CUT, macos=macos), executor=ex)
            self.assertEqual(len(ex.calls), 1, "macos=%r never blocks" % (macos,))
        tickets = {"1": {"stage": 5, "merge_sha": SHA}}
        red = [
            ("ubuntu fail", dict(CUT, ubuntu="fail"), CHK),
            ("ubuntu not read", {k: v for k, v in CUT.items() if k != "ubuntu"}, CHK),
            ("no cut result", None, CHK),
            ("in-tag check not gathered", CUT, None),
            ("ticket not in the tag", CUT, dict(CHK, released=[], not_in_tag=[{"ticket": "1"}])),
            ("already published", dict(CUT, published=True), CHK),
        ]
        for name, cut, chk in red:
            ex = Executor()
            release_driver.drive_release(tickets, cut, chk, live=True, write=lambda item: None, executor=ex)
            self.assertEqual(ex.calls, [], name)


if __name__ == "__main__":
    unittest.main()
