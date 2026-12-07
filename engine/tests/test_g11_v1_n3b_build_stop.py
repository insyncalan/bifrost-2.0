"""Row NEW-N3b (G11 V1): tools/build_progress_tick.py --apply --db LEDGER --switch FILE writes BUILD_STOPPED through red_marker.send_back for a stage 2 ticket the step says to stop.
Without the switch file a person makes it stays REFUSED. The KV reader is an injected fake, the ledger is a temp sqlite file, the clock is a fake: no live KV, no GitHub, no wo.py, no crontab, no real clock.
LIMIT: whether a BUILD_STOPPED in the sqlite ledger moves the live KV row is NOT CHECKED. No test is skipped."""
import json
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import build_progress_tick  # noqa: E402
from bifrost import db, heartbeat, ledger  # noqa: E402
from tests import derived_pins as dp  # noqa: E402

DOC = os.path.join(ROOT, "docs", "build-progress-install.md")
TOOL = os.path.join(ROOT, "tools", "build_progress_tick.py")
NAMED = ["tests/t.py::A", "tests/t.py::B", "tests/t.py::C", "tests/t.py::D"]
ROWS = {"10": {"stage": 2, "stage_numbering": 2}, "20": {"stage": 2, "stage_numbering": 2}, "30": {"stage": 1, "stage_numbering": 2}, "40": {"stage": 2, "stage_numbering": 2}}
SINCE = 1_700_000_000
NOW = 1_700_050_000
REFUSED_SWITCH = "REFUSED: --apply needs the stop switch file (a person makes it): %s"


class FakeKV:
    """row 2136b: the KV the stop move reads and moves through back_move.run_kv (kvl.move); no live KV."""
    def get(self, t):
        return {"stage": 2, "stage_numbering": 2}, 1

    def move(self, *a, **k):
        return {}

    def close(self):
        pass


def entry(passing=3, hour=5, history=(3,), since=SINCE):
    e = {"named": NAMED, "results": {t: "pass" for t in NAMED[:passing]}, "hour": hour, "history": list(history), "branch": "team-x-10"}
    if since is not None:
        e["since"] = since
    return e


def read_text(path):
    with open(path) as f:
        return f.read()


def env(ticket, sid, typ, ts, **extra):
    return {"ticket": ticket, "source": "gh", "source_id": sid, "event": {"type": typ, **extra}, "actor": "builder-login", "role": "Builder", "ts": ts}


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.lines = []
        self.dbpath = os.path.join(self.dir, "ledger.sqlite")
        self.switch = os.path.join(self.dir, "stop.switch")
        with open(self.switch, "w") as f:
            f.write("on\n")

    def seed(self, *tickets):
        con = db.migrate(db.connect(self.dbpath))
        for t in tickets:
            for i, e in enumerate((env(t, t + "-1", "TICKET_CREATED", 1000), env(t, t + "-2", "READY_CHECK_PASSED", 1100, body_hash="h0"), env(t, t + "-3", "BUILD_ENTRY_CHECKED", 1200, result="pass"))):
                self.assertEqual(ledger.submit(con, e, writer="Builder")["status"], "accepted", (t, i))
        con.close()

    def results(self, obj, name="results.json"):
        p = os.path.join(self.dir, name)
        with open(p, "w") as f:
            json.dump(obj, f)
        return p

    def run_main(self, argv, rows=ROWS, reader=None):
        argv = list(argv) + ["--bundle-dir", os.path.join(self.dir, "state")]      # row 2136b: a stop also bundles the branch and moves the KV row 2 -> 1 (fakes here)
        return build_progress_tick.main(argv, reader=reader or (lambda: (rows, [])), out=self.lines.append, clock=lambda: NOW, runner=lambda argv: 0, kv_open=FakeKV)

    def apply(self, p, rows=ROWS):
        return self.run_main(["--results", p, "--apply", "--db", self.dbpath, "--switch", self.switch], rows=rows)

    def events(self, ticket=None):
        con = db.connect(self.dbpath)
        try:
            q = "SELECT ticket, kind, body FROM event_log WHERE kind = 'BUILD_STOPPED'" + (" AND ticket = ?" if ticket else "") + " ORDER BY ticket, seq"
            return [(r["ticket"], json.loads(r["body"])) for r in con.execute(q, (ticket,) if ticket else ())]
        finally:
            con.close()

    def orders(self):
        con = db.connect(self.dbpath)
        try:
            return con.execute("SELECT COUNT(*) FROM outbox WHERE kind = 'BOARD_SET' AND payload LIKE '%\"marker\"%'").fetchone()[0]
        finally:
            con.close()

    def all_count(self):
        con = db.connect(self.dbpath)
        try:
            return con.execute("SELECT (SELECT COUNT(*) FROM event_log) + (SELECT COUNT(*) FROM outbox)").fetchone()[0]
        finally:
            con.close()


class Refusal(Base):
    def test_apply_without_db_is_refused_as_before(self):
        p = self.results({"10": entry()})
        before = sorted(os.listdir(self.dir))
        for extra in ([], ["--switch", self.switch]):
            self.lines.clear()
            rc = self.run_main(["--results", p, "--apply", *extra])
            self.assertEqual(rc, 2)
            self.assertEqual(self.lines, ["REFUSED: --apply writes nothing: no writer is named", "build-progress tickets=- not_checked=-"])
        self.assertIsNone(build_progress_tick.WRITER)
        self.assertEqual(sorted(os.listdir(self.dir)), before)

    def test_apply_needs_a_regular_switch_file(self):
        p = self.results({"10": entry()})
        link = os.path.join(self.dir, "link.switch")
        os.symlink(self.switch, link)
        fifo = os.path.join(self.dir, "fifo.switch")
        os.mkfifo(fifo)
        folder = os.path.join(self.dir, "folder.switch")
        os.mkdir(folder)
        missing = os.path.join(self.dir, "missing.switch")
        cases = [[], ["--switch", missing], ["--switch", folder], ["--switch", link], ["--switch", fifo]]
        for extra in cases:
            self.lines.clear()
            calls = []
            rc = self.run_main(["--results", p, "--apply", "--db", self.dbpath, *extra], reader=lambda: calls.append(1) or (ROWS, []))
            self.assertEqual(rc, 2, extra)
            want = REFUSED_SWITCH % (extra[1] if extra else "(none)")
            self.assertEqual(self.lines[0], want, extra)
            self.assertEqual(self.lines[-1], "build-progress tickets=- not_checked=-")
            self.assertEqual(calls, [], extra)
            self.assertFalse(os.path.lexists(self.dbpath), extra)      # the ledger was never opened


class Decide(Base):
    def test_decide_and_judge_agree(self):
        stop = build_progress_tick.decide(entry())
        self.assertEqual(stop["action"], "stop")
        self.assertEqual((stop["count"], stop["last"], stop["moved"]), (3, 3, False))
        self.assertEqual(build_progress_tick.judge(entry()), "no movement count 3 last 3")
        self.assertEqual(build_progress_tick.judge(entry(4, hour=2, history=(1,))), "movement count 4 last 1")
        self.assertEqual(build_progress_tick.decide(entry(4, hour=2, history=(1,)))["action"], "keep")
        self.assertEqual(build_progress_tick.judge(entry(2, hour=0, history=())), "baseline count 2")
        self.assertEqual(build_progress_tick.judge(entry(4, hour=0, history=())), "already done count 4")
        self.assertEqual(build_progress_tick.decide(entry(2, hour=0, history=()))["action"], "baseline")
        self.assertEqual(build_progress_tick.decide(entry(4, hour=0, history=()))["action"], "already_done")
        bad = [None, [], "x", {}, {"history": [1]}, dict(entry(), history="1"), dict(entry(), history=[True]), dict(entry(), hour=True), dict(entry(), hour=-1), dict(entry(), hour=1.5),
               dict(entry(), named=[1]), dict(entry(), results=None), dict(entry(), named=[]), dict(entry(), results=[])]
        for b in bad:
            with self.assertRaises(ValueError, msg=b):
                build_progress_tick.decide(b)
            with self.assertRaises(ValueError, msg=b):
                build_progress_tick.judge(b)


class Dry(Base):
    def test_dry_says_would_write_and_writes_nothing(self):
        p = self.results({"10": entry(hour=5), "20": entry(4, hour=2, history=(1,)), "40": entry(hour=6)})
        before = sorted(os.listdir(self.dir))
        for extra in ([], ["--db", self.dbpath, "--switch", self.switch]):
            self.lines.clear()
            rc = self.run_main(["--results", p, *extra])
            self.assertEqual(rc, 0)
            b = os.path.join(self.dir, "state", "build-stop-%s-%d.bundle" % ("%s", SINCE))
            mv = "KV stage 2 -> 1 (back_move.run_kv, guarded)"
            self.assertEqual(self.lines, ["ticket 10 no movement count 3 last 3", "would write: ticket 10 BUILD_STOPPED hour 5", "would bundle: ticket 10 " + b % "10", "would move: ticket 10 " + mv,
                                          "ticket 20 movement count 4 last 1", "ticket 40 no movement count 3 last 3", "would write: ticket 40 BUILD_STOPPED hour 6",
                                          "would bundle: ticket 40 " + b % "40", "would move: ticket 40 " + mv, "build-progress tickets=3 not_checked=0"])
        self.assertEqual(sorted(os.listdir(self.dir)), before)
        self.assertFalse(os.path.lexists(self.dbpath))


class Apply(Base):
    def test_stop_is_written_once_per_ticket_with_red_at_hour_5(self):
        self.seed("10", "20", "40")
        p = self.results({"10": entry(hour=5), "20": entry(4, hour=2, history=(1,)), "40": entry(hour=6)})
        rc = self.apply(p, {"10": {"stage": 2, "stage_numbering": 2}, "20": {"stage": 2, "stage_numbering": 2}, "40": {"stage": 2, "stage_numbering": 2}})
        self.assertEqual(rc, 0)
        b = os.path.join(self.dir, "state", "build-stop-%s-%d.bundle" % ("%s", SINCE))
        self.assertEqual(self.lines, ["build_progress_tick writer=ledger-event", "ticket 10 no movement count 3 last 3", "bundled: ticket 10 " + b % "10",
                                      "applied 10: KV stage 2 -> 1", "written: ticket 10 BUILD_STOPPED hour 5", "ticket 20 movement count 4 last 1", "ticket 40 no movement count 3 last 3",
                                      "bundled: ticket 40 " + b % "40", "applied 40: KV stage 2 -> 1", "written: ticket 40 BUILD_STOPPED hour 6", "build-progress tickets=3 not_checked=0"])
        ev = self.events()
        self.assertEqual([t for t, _ in ev], ["10", "40"])
        self.assertEqual(ev[0][1]["red"], {"hour": 5, "reason": "no movement: count 3, last 3"})
        self.assertNotIn("red", ev[1][1])
        self.assertEqual(self.orders(), 1)      # the BOARD_SET marker order exists for the hour 5 ticket only
        con = db.connect(self.dbpath)
        try:
            row = con.execute("SELECT ts, source_id FROM event_log WHERE ticket = '10' AND kind = 'BUILD_STOPPED'").fetchone()
        finally:
            con.close()
        self.assertEqual(row["ts"], SINCE)      # the window start, never the wall clock
        self.assertEqual(row["source_id"], "stop:10:5:%d" % SINCE)

    def test_a_second_run_writes_nothing_new(self):
        self.seed("10")
        p = self.results({"10": entry(hour=5)})
        one = {"10": {"stage": 2, "stage_numbering": 2}}
        self.assertEqual(self.apply(p, one), 0)
        n = self.all_count()
        self.lines.clear()
        self.assertEqual(self.apply(p, one), 0)
        self.assertEqual(self.lines[:3], ["build_progress_tick writer=ledger-event", "ticket 10 no movement count 3 last 3", "already written: ticket 10 BUILD_STOPPED hour 5"])
        self.assertIn("already written: ticket 10 BUILD_STOPPED hour 5", self.lines)
        self.assertEqual(self.all_count(), n)
        self.assertEqual(len(self.events()), 1)
        self.assertEqual(self.orders(), 1)

    def test_only_a_stop_is_written_and_a_refusal_is_not_checked(self):
        self.seed("10", "20", "40")
        rows = {"10": {"stage": 2, "stage_numbering": 2}, "20": {"stage": 2, "stage_numbering": 2}, "30": {"stage": 1, "stage_numbering": 2}, "40": {"stage": 2, "stage_numbering": 2}, "50": {"stage": 2, "stage_numbering": 2}, "60": {"stage": 2, "stage_numbering": 2}, "70": {"stage": 2, "stage_numbering": 2}, "80": {"stage": 2, "stage_numbering": 2}}
        p = self.results({"10": entry(hour=5),                                  # stop: written
                          "20": entry(4, hour=2, history=(1,)),                 # keep (moved)
                          "30": entry(hour=5),                                  # not at stage 2: never read
                          "40": entry(hour=5, since=None),                      # stop but no whole since
                          "50": entry(2, hour=0, history=()),                   # baseline
                          "60": entry(4, hour=0, history=()),                   # already done
                          "70": {"named": NAMED, "results": "x", "hour": 5, "history": [3], "since": SINCE}})      # not checked; 80 has no entry
        rc = self.apply(p, rows)
        self.assertEqual(rc, 2)
        self.assertEqual([t for t, _ in self.events()], ["10"])
        self.assertIn("written: ticket 10 BUILD_STOPPED hour 5", self.lines)
        self.assertEqual([l for l in self.lines if l.startswith("written")], ["written: ticket 10 BUILD_STOPPED hour 5"])
        for t in ("40", "70", "80"):
            self.assertTrue([l for l in self.lines if l.startswith("ticket %s NOT CHECKED" % t)], t)
        self.assertEqual(self.lines[-1], "build-progress tickets=7 not_checked=3")
        # a ticket the ledger does not know: the ledger refuses, NOT CHECKED with the reason, the others still handled
        self.lines.clear()
        p2 = self.results({"10": entry(hour=5), "99": entry(hour=5), "40": entry(hour=5)}, "r2.json")
        rc = self.run_main(["--results", p2, "--apply", "--db", self.dbpath, "--switch", self.switch], rows={"10": {"stage": 2, "stage_numbering": 2}, "99": {"stage": 2, "stage_numbering": 2}, "40": {"stage": 2, "stage_numbering": 2}})
        self.assertEqual(rc, 2)
        got = [l for l in self.lines if l.startswith("NOT CHECKED: ticket 99: the ledger refused BUILD_STOPPED (")]
        self.assertEqual(len(got), 1, self.lines)
        self.assertTrue(got[0].endswith(")"))
        self.assertIn("already written: ticket 10 BUILD_STOPPED hour 5", self.lines)
        self.assertIn("written: ticket 40 BUILD_STOPPED hour 5", self.lines)
        con = db.connect(self.dbpath)
        try:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM event_log WHERE ticket = '99' AND kind = 'BUILD_STOPPED'").fetchone()[0], 0)
        finally:
            con.close()


class Hostile(Base):
    def run_file(self, path):
        self.lines.clear()
        rc = self.run_main(["--results", path, "--apply", "--db", self.dbpath, "--switch", self.switch], rows={"10": {"stage": 2, "stage_numbering": 2}})
        self.assertEqual(rc, 2, self.lines)
        self.assertEqual(self.lines[-1], "build-progress tickets=1 not_checked=1", self.lines)
        self.assertFalse([l for l in self.lines if "crashed" in l or "Traceback" in l], self.lines)
        self.assertEqual(self.events(), [])

    def test_hostile_results_and_since_are_not_checked(self):
        self.seed("10")
        good = self.results({"10": entry()})
        fifo = os.path.join(self.dir, "r.fifo")
        os.mkfifo(fifo)
        link = os.path.join(self.dir, "r.link")
        os.symlink(good, link)
        big = os.path.join(self.dir, "big.json")
        with open(big, "wb") as f:
            f.truncate(70 * 1024 * 1024)
        badutf = os.path.join(self.dir, "bad.json")
        with open(badutf, "wb") as f:
            f.write(b'{"10": "\xff\xfe"}')
        nan = os.path.join(self.dir, "nan.json")
        with open(nan, "w") as f:
            f.write('{"10": {"named": ["a"], "results": {"a": "pass"}, "hour": NaN, "history": [NaN], "since": NaN}}')
        deep = os.path.join(self.dir, "deep.json")
        with open(deep, "w") as f:
            f.write("[" * 100000)
        for p in (fifo, link, big, badutf, nan, deep):
            self.run_file(p)
        for since in (True, 1.5, -1, 10 ** 400, "1700000000", None, [SINCE], 0.0):
            e = entry()
            e["since"] = since
            if since is None:
                del e["since"]
            self.run_file(self.results({"10": e}, "s.json"))
        for h in (True, 1.5, 10 ** 400, "5"):
            e = entry()
            e["hour"] = h
            self.run_file(self.results({"10": e}, "h.json"))
        self.assertEqual(self.events(), [])
        for exc in (KeyboardInterrupt, SystemExit):
            def boom():
                raise exc()
            with self.assertRaises(exc):
                self.run_main(["--results", good], reader=boom)


class Jobs(unittest.TestCase):
    def test_jobs_key_and_the_heartbeat_wrapper(self):
        self.assertEqual(heartbeat.JOBS["build_progress_tick"], dict(interval=300, at="2-57/5 *", tz="UTC", schedule="every 5 minutes"))
        self.assertEqual(len(heartbeat.JOBS), dp.jobs_count())      # derived: no re-base when another row adds a job
        tail = read_text(TOOL).split('if __name__ == "__main__":')[-1]
        self.assertIn('sys.exit(heartbeat.run("build_progress_tick", main, os.environ.get("BIFROST_HEARTBEATS")))', tail)
        self.assertNotIn("sys.exit(main())", tail)
        self.assertTrue(re.search(r"from bifrost import heartbeat", tail))


class Doc(unittest.TestCase):
    def test_doc_names_the_switch_and_keeps_one_cron_line(self):
        text = read_text(DOC)
        self.assertEqual(text.count("\n## The stop switch\n"), 1)
        sec = text.split("\n## The stop switch\n")[1].split("\n## ")[0]
        self.assertIn("--apply --db LEDGER --switch FILE", sec)
        self.assertIn("a person", sec)
        self.assertIn("never carries", sec)
        self.assertIn("remove the file", sec)
        self.assertRegex(sec, r"NOT CHECKED")
        self.assertIn("KV", sec)
        cron = [l.strip() for l in text.splitlines() if re.match(r"\s*[\d*/,-]+\s+\*\s+\*\s+\*\s+\*\s", l)]
        self.assertEqual(len(cron), 1, cron)
        self.assertTrue(cron[0].startswith("*/5 * * * * "))
        self.assertIn("flock -n", cron[0])
        self.assertIn("timeout -k", cron[0])
        self.assertNotIn("--apply", cron[0])
        self.assertNotIn("--switch", cron[0])


if __name__ == "__main__":
    unittest.main()
