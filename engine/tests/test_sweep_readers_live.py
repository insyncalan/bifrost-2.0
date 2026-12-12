"""Row 2127: the producers the sweep readers consume are pinned end to end, with synthetic fixtures only (no live KV, no network, no clock, HOME is a temp dir).
AP1 junit.xml -> tools/build_results.py (--write) -> sweep_tick --build-results reads the hour, the named tests and the results.
AP3 a row whose qa[head8] was written by qa_record.make_apply on a stub KV is read by the sweep's checks reader (no qa still fails, with the reason).
AP5 an unreadable source is NOT CHECKED with its reason and never passes.
AP2 a build with no progress for 5 hours fails the hour-5 rung and queues the red marker (BUILD_STOPPED); at 4 hours it does not.
AP4 the merge_queue reader gives the stage and PR of a stage-4 row (fresh KV read); the stage-0 clock is the row's entered.
Not here: going live."""
import asyncio
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import build_results  # noqa: E402
import sweep_tick  # noqa: E402
from bifrost import qa_record, sweep_readers  # noqa: E402
from tests import kvfake_merge as fk  # noqa: E402

H = 3600
SINCE = 1_800_000_000
HEAD = "a" * 40
H8 = HEAD[:8]
PR = "804"
AT = "2026-11-30T01:00:00+00:00"
NEED = {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False}
BODY = "x\nDoD-1 | one | engine/tests/test_p_fix.py::A::test_one\nDoD-2 | two | engine/tests/test_p_fix.py::A::test_two\nDoD-3 | three | engine/tests/test_p_fix.py::A::test_three\n"
NAMED = ["tests/test_p_fix.py::test_one", "tests/test_p_fix.py::test_two", "tests/test_p_fix.py::test_three"]


class Guard:
    async def write(self, *a, **kw):
        raise AssertionError("the sweep wrote")


class Stub:
    """the KV the sweep opens: rows in, any write raises"""
    def __init__(self, rows):
        self.r, self.guard, self.b, self.by, self.log_path = rows, Guard(), object(), "sweep-tick", None

    def rows(self):
        return self.r

    def failed_lines(self):
        return []

    def get(self, t):
        return (self.r[t], 1) if t in self.r else None

    def _run(self, coro):
        return asyncio.run(coro)

    def close(self):
        pass


def junit(bad=()):
    cases = "".join('<testcase classname="test_p_fix.A" name="%s" time="0.001">%s</testcase>' % (n, '<failure message="m">t</failure>' if n in bad else "") for n in ("test_one", "test_two", "test_three"))
    return '<?xml version=\'1.0\' encoding=\'utf-8\'?>\n<testsuites head="%s" ref="%s"><testsuite name="test_p_fix">%s</testsuite></testsuites>' % (HEAD, PR, cases)


def qa_line(check, result="pass"):
    return {"check": check, "ticket": "1", "head": HEAD, "result": result, "run_id": 1, "finished_at": AT}


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        p = mock.patch.dict(os.environ, {"HOME": os.path.join(self.dir, "home")})
        p.start()
        self.addCleanup(p.stop)
        self.sd = os.path.join(self.dir, "state")
        self.runs = os.path.join(self.dir, "runs")
        os.makedirs(self.sd)
        os.makedirs(os.path.join(self.runs, "%s-%s" % (PR, H8)))
        self.lines = []

    def write(self, name, text, folder=None):
        with open(os.path.join(folder or self.sd, name), "w") as f:
            f.write(text)

    def sweep(self, rows, ticket, stage_event, hours, *extra):
        self.lines.clear()
        ev = {ticket: [{"ticket": ticket, "event": stage_event, "ts": SINCE, "entered": SINCE, "written": SINCE}]}
        rc = sweep_tick.main(["--state-dir", self.sd, "--verbose", *extra], opener=lambda by: Stub(rows), out=self.lines.append, now=SINCE + hours * H + 10, env={}, events=ev)
        return rc

    def ticket_row(self, **kw):
        return dict({"row": 1, "stage": 2, "stage_numbering": 2, "entered": 1, "title": "t", "pr": PR, "gh_state": {"head_sha": HEAD}}, **kw)


class AP1(Base):
    def test_build_progress_reads_hours_since_last_progress(self):
        self.write("junit.xml", junit(bad=("test_three",)), os.path.join(self.runs, "%s-%s" % (PR, H8)))
        self.write("sweep-events.json", json.dumps([{"ticket": "10", "event": "BUILD_ENTRY_CHECKED", "ts": SINCE, "entered": SINCE, "written": SINCE}]))
        self.write("bodies.json", json.dumps({"10": BODY}))
        out = []
        rc = build_results.main(["--events", os.path.join(self.sd, "sweep-events.json"), "--bodies", os.path.join(self.sd, "bodies.json"), "--runs", self.runs,
                                 "--history", os.path.join(self.sd, "build-history.json"), "--out", os.path.join(self.sd, "build-results.json"), "--write"],
                                reader=lambda: ({"10": self.ticket_row()}, []), clock=lambda: SINCE + 2 * H + 10, out=out.append)
        self.assertEqual((rc, out[-1].split(" written=")[0]), (0, "build_results tickets=1 entries=1 not_checked=0"), out)
        with open(os.path.join(self.sd, "build-results.json")) as f:
            made = json.load(f)
        ent = made["10"]
        self.assertEqual((ent["hour"], ent["since"], ent["named"]), (2, SINCE, NAMED))
        self.assertEqual(ent["results"], {NAMED[0]: "pass", NAMED[1]: "pass", NAMED[2]: "fail"})
        # the sweep reads that very file: hour 2 of the clock, 2 of 3 named tests passing
        rc = self.sweep({"10": self.ticket_row()}, "10", "BUILD_ENTRY_CHECKED", 2)
        self.assertIn("sweep gather 10 build_progress count=2 last=-", self.lines)
        self.assertIn("sweep 10 stage 2 hour 2 rung build_progress pass", self.lines)
        self.assertFalse(any(l.startswith("NOT CHECKED: --build-results") for l in self.lines), self.lines)


class AP2(Base):
    def stale(self, hour):
        ent = {"named": NAMED, "results": {NAMED[0]: "pass"}, "hour": hour, "history": [1], "since": SINCE, "head": HEAD}
        self.write("build-results.json", json.dumps({"10": ent}))

    def test_five_hours_without_progress_fires_build_stopped(self):
        row = self.ticket_row()
        self.stale(5)
        self.sweep({"10": row}, "10", "BUILD_ENTRY_CHECKED", 5)
        self.assertIn("sweep 10 stage 2 hour 5 rung build_progress fail", self.lines)
        self.assertEqual([l for l in self.lines if l.startswith("sweep marker would queue")], ["sweep marker would queue red 10"])
        # 4 hours with the same count: the hour-4 rung only measures, no stop and no marker
        self.stale(4)
        self.sweep({"10": row}, "10", "BUILD_ENTRY_CHECKED", 4)
        self.assertIn("sweep 10 stage 2 hour 4 rung build_progress pass", self.lines)
        self.assertEqual([l for l in self.lines if l.startswith("sweep marker would queue")], [])


class AP4(Base):
    def test_merge_queue_and_stage_0_clock_readers_read_their_sources(self):
        r4 = {"row": 1, "stage": 4, "stage_numbering": 2, "entered": 1, "title": "t", "gh_state": {"pr": int(PR)}}
        self.sweep({"1": r4}, "1", "QA_PASSED", 2)
        self.assertIn("sweep gather 1 merge_queue stage=4 pr=%s queue: queue state not read: no queue reader" % PR, self.lines)
        self.assertIn("sweep 1 stage 4 hour 2 rung merge_queue fail", self.lines)
        # the fresh KV read decides: the row left stage 4 between the two reads, the rung passes
        self.lines.clear()
        ev = {"1": [{"ticket": "1", "event": "QA_PASSED", "ts": SINCE, "entered": SINCE, "written": SINCE}]}
        rows = {"1": r4}
        kv = Stub(rows)
        kv.get = lambda t: (dict(r4, stage=5), 1)
        sweep_tick.main(["--state-dir", self.sd, "--verbose"], opener=lambda by: kv, out=self.lines.append, now=SINCE + 2 * H + 10, env={}, events=ev)
        self.assertIn("sweep 1 stage 4 hour 2 rung merge_queue pass", self.lines)
        # stage 0: the clock is the row's entered; 2 hours after it the hour-2 rung is judged, a row with no entered is NOT CHECKED with that reason
        r0 = {"row": 2, "stage": 0, "stage_numbering": 2, "entered": SINCE, "title": "t"}
        self.lines.clear()
        sweep_tick.main(["--state-dir", self.sd, "--verbose"], opener=lambda by: Stub({"2": r0}), out=self.lines.append, now=SINCE + 2 * H + 10, env={}, events={})
        self.assertTrue(any(l.startswith("sweep 2 stage 0 hour 2 rung intake_check") for l in self.lines), self.lines)
        r0n = {k: v for k, v in r0.items() if k != "entered"}
        self.lines.clear()
        rc = sweep_tick.main(["--state-dir", self.sd, "--verbose"], opener=lambda by: Stub({"2": r0n}), out=self.lines.append, now=SINCE + 2 * H + 10, env={}, events={})
        self.assertEqual(rc, 2)
        self.assertTrue(any(l.startswith("NOT CHECKED: ticket 2") and "no clock" in l for l in self.lines), self.lines)
        self.assertFalse(any(l.startswith("sweep 2 stage 0") and l.endswith(" pass") for l in self.lines), self.lines)


class AP3(Base):
    def test_cut_and_checks_readers_read_their_sources(self):
        k = fk.kvl({"1": {"row": 1, "stage": 3, "sub_state": "qa", "stage_numbering": 2, "entered": 1, "title": "t", "gh_state": {"head_sha": HEAD}}})
        order = {"ticket": "1", "need": dict(NEED), "lines": [qa_line("test_honesty"), qa_line("ci")]}
        outcomes = []
        qa_record.make_apply(k, SINCE, outcomes)("1", order, None)
        self.assertEqual((outcomes[0]["applied"], outcomes[0]["stored"], outcomes[0]["moved_to"]), (True, 2, None))
        written = k.bucket.row("1")
        self.assertEqual(sorted(l["check"] for l in written["qa"][H8]), ["ci", "test_honesty"])
        self.assertEqual(sweep_readers.checks_data(written), {"head": HEAD, "results": {"test_honesty": "pass", "ci": "pass"}})
        self.sweep({"1": written}, "1", "BUILD_EXIT_CHECKED", 2)
        self.assertIn("sweep gather 1 checks head=%s results=2" % H8, self.lines)
        rung = [l for l in self.lines if l.startswith("sweep 1 stage 3 hour 2 rung")]
        self.assertEqual(len(rung), 1, self.lines)
        self.assertTrue(rung[0].endswith(" fail"), rung)       # scope has no result yet: read as owed (fail), not as a pass
        # no qa written yet: the reader gives no results and the rung fails with that reason
        bare = {"row": 1, "stage": 3, "sub_state": "qa", "stage_numbering": 2, "entered": 1, "title": "t", "gh_state": {"head_sha": HEAD}}
        self.sweep({"1": bare}, "1", "BUILD_EXIT_CHECKED", 2)
        self.assertIn("sweep gather 1 checks head=%s results=0" % H8, self.lines)
        rung = [l for l in self.lines if l.startswith("sweep 1 stage 3 hour 2 rung")]
        self.assertTrue(len(rung) == 1 and rung[0].endswith(" fail"), self.lines)


class AP5(Base):
    def test_an_unreadable_source_is_not_checked_with_the_reason(self):
        # build-results.json that is not json
        self.write("build-results.json", "{not json")
        self.sweep({"10": self.ticket_row()}, "10", "BUILD_ENTRY_CHECKED", 2)
        why = [l for l in self.lines if l.startswith("NOT CHECKED: --build-results ")]
        self.assertEqual(len(why), 1, self.lines)
        self.assertIn("JSONDecodeError", why[0])
        self.assertTrue(any("rung build_progress not checked" in l for l in self.lines), self.lines)
        self.assertNotIn("sweep 10 stage 2 hour 2 rung build_progress pass", self.lines)
        # a junit.xml that is missing: the producer leaves the ticket out with its reason and writes nothing
        self.write("sweep-events.json", json.dumps([{"ticket": "10", "event": "BUILD_ENTRY_CHECKED", "ts": SINCE, "entered": SINCE, "written": SINCE}]))
        self.write("bodies.json", json.dumps({"10": BODY}))
        out = []
        rc = build_results.main(["--events", os.path.join(self.sd, "sweep-events.json"), "--bodies", os.path.join(self.sd, "bodies.json"), "--runs", os.path.join(self.dir, "no-runs"),
                                 "--history", os.path.join(self.sd, "h.json"), "--out", os.path.join(self.sd, "r.json"), "--write"],
                                reader=lambda: ({"10": self.ticket_row()}, []), clock=lambda: SINCE + 2 * H, out=out.append)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: ticket 10: no run started on that head: no junit.xml in the QA run folder %s-%s" % (PR, H8), out)
        self.assertIn("entries=0 not_checked=1 written=-", out[-1])
        self.assertFalse(os.path.exists(os.path.join(self.sd, "r.json")))
        # a QA row whose qa source cannot be read (no head, or a qa field of the wrong shape) is not checked, never a pass
        for name, r in (("no head", {"row": 1, "stage": 3, "stage_numbering": 2, "entered": 1, "title": "t"}),
                        ("bad qa", {"row": 1, "stage": 3, "stage_numbering": 2, "entered": 1, "title": "t", "gh_state": {"head_sha": HEAD}, "qa": [1]})):
            self.sweep({"1": r}, "1", "BUILD_EXIT_CHECKED", 2)
            self.assertTrue(any("rung checks not checked" in l for l in self.lines), (name, self.lines))
            self.assertIn("NOT CHECKED: ticket 1: gather checks was not read: reason not known", self.lines, name)
            self.assertFalse(any(l.startswith("sweep 1 stage 3") and l.endswith(" pass") for l in self.lines), name)


if __name__ == "__main__":
    unittest.main()
