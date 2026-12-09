"""G11 V1 row NEW-N11c: the red marker gets a producer (tools/sweep_tick.py --board-outbox) and a sender (tools/board_apply.py --marker-field). Dry unless a person gives the flag. The report is the REAL sweep_runner.run over the real sweep.json. LIMIT: the board field, option ids and live Dum-E are NOT CHECKED (fake client)."""
import contextlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))
import board_apply as ba  # noqa: E402
import sweep_tick  # noqa: E402
from bifrost import board_writer, db, ledger, red_marker, sweep_flags, sweep_runner  # noqa: E402

H = 3600
SWEEP = sweep_runner.load()
NOW = 1000000
CLOCK = NOW - 5 * H - 10


def ticket(stage, clock_ts=100, names=None):
    names = SWEEP["clocks"][str(stage)] if names is None else names
    return {"stage": stage, "events": [{"event": names[0], "ts": clock_ts, "entered": clock_ts, "written": clock_ts}] if names else [], "entered": 0, "closed_by_hand": False}


def report(stage, hour, verdict=False, tid="101", gather=True):
    t = ticket(stage, 100)
    return {tid: t}, sweep_runner.run({tid: t}, 100 + hour * H + 10, (lambda n, tk: {"x": 1}) if gather else (lambda n, tk: None), lambda n, tk, d: verdict, sweep=SWEEP)


def red(ticket_id, rid, value="red", field="marker", kind="BOARD_SET"):
    return {"id": rid, "ticket": ticket_id, "kind": kind, "payload": {"field": field, "value": value}}


class Queue(unittest.TestCase):
    def test_queue_order_has_the_old_key_and_refuses_other_values(self):
        con = db.migrate(db.connect())
        red_marker.queue_order(con, "1796", "red", 7, 5)
        red_marker.queue_order(con, "1796", "clear", 8, 5)
        rows = [(r["idem_key"], json.loads(r["payload"]), r["kind"]) for r in con.execute("SELECT idem_key, payload, kind FROM outbox ORDER BY id")]
        self.assertEqual(rows, [("BOARD_SET:1796:marker:red:7", {"field": "marker", "value": "red"}, "BOARD_SET"), ("BOARD_SET:1796:marker:clear:8", {"field": "marker", "value": "clear"}, "BOARD_SET")])
        self.assertIs(red_marker.queue_order(con, "1796", "red", 7, 6), False)      # same key: no second row
        for bad in ("blue", "", "Red", None, 1, True):
            with self.assertRaises(ValueError):
                red_marker.queue_order(con, "1796", bad, 9, 5)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 2)


class Orders(unittest.TestCase):
    def test_build_stopped_gives_one_red_order_with_the_clock_as_seq(self):
        tickets, rep = report(2, 5)
        self.assertEqual([(i["result"], i["rung"]["action"]["fail"]["event"]) for i in rep["items"]], [("fail", "BUILD_STOPPED")])
        tickets["101"]["events"].append({"event": "QA_FAILED", "ts": 250, "entered": 250, "written": 250})      # the latest clock event is the seq
        tickets["101"]["events"].append({"event": "OTHER", "ts": 900, "entered": 900, "written": 900})
        orders, nc = sweep_flags.marker_orders(rep, tickets, [])
        self.assertEqual((orders, nc), ([{"ticket": "101", "value": "red", "seq": 250}], []))
        tickets["101"]["events"] = []
        orders, nc = sweep_flags.marker_orders(rep, tickets, [])
        self.assertEqual((orders, nc), ([], ["NOT CHECKED: ticket 101: no stage clock for the marker order"]))

    def test_no_other_rung_and_no_pass_makes_red(self):
        for stage, hour in ((2, 1), (3, 2), (3, 3), (4, 2), (4, 4), ("4R", 2), ("4R", 4), (5, 0)):
            tickets, rep = report(stage, hour)
            self.assertEqual([i["result"] for i in rep["items"]], ["fail"], (stage, hour))
            self.assertEqual(sweep_flags.marker_orders(rep, tickets, []), ([], []), (stage, hour))
        for verdict, gather in ((True, True), (None, True), (False, False)):      # pass, not checked (no verdict), not checked (not read)
            tickets, rep = report(2, 5, verdict=verdict, gather=gather)
            self.assertNotEqual([i["result"] for i in rep["items"]], ["fail"])
            self.assertEqual(sweep_flags.marker_orders(rep, tickets, []), ([], []))
        tickets, rep = report(2, 4)      # a log-only rung
        self.assertEqual(sweep_flags.marker_orders(rep, tickets, []), ([], []))

    def test_clear_only_for_a_red_ticket_that_left_build(self):
        tickets = {t: ticket(s) for t, s in (("101", 3), ("102", 2), ("103", 3), ("104", 4), ("105", 4), ("106", 3))}
        rows = [red("101", 3), red("102", 4), red("104", 5), red("104", 6, "clear"), red("105", 7), red("105", 8, "clear"), red("105", 12),
                red("106", 13, field="status"), red("999", 14), red("101", 2, kind="OTHER", value="clear")]
        rows[3]["payload"] = json.dumps(rows[3]["payload"])      # a json text payload is read too
        orders, nc = sweep_flags.marker_orders({"items": []}, tickets, rows)
        self.assertEqual(sorted((o["ticket"], o["value"], o["seq"]) for o in orders), [("101", "clear", 3), ("105", "clear", 12)])
        self.assertEqual(nc, [])


class Fake:
    """A KV stand-in with rows only."""
    def __init__(self, rows):
        self.r = rows
        self.calls = []

    def rows(self):
        return self.r

    def failed_lines(self):
        return []

    def close(self):
        pass


def row(stage):
    return {"stage": stage, "stage_numbering": 2, "entered": 1, "title": "t"}


def outbox_open(orig):
    """Row 2190 (ruled): --board-outbox only makes or opens its file with --apply. These tests are about the outbox file itself, so the gate is held open for the marker step only; the KV stays the stub. The dry rule has its own test (test_defect_2190)."""
    def run(a, *rest):
        was = a.apply
        a.apply = True
        try:
            return orig(a, *rest)
        finally:
            a.apply = was
    return run


class Base(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.sd = td.name
        self.sub = os.path.join(self.sd, "state")
        os.mkdir(self.sub)
        open(os.path.join(self.sub, "closed-by-hand.jsonl"), "w").close()      # the feed's list (row 2166): a missing one is NOT CHECKED
        self.box = os.path.join(self.sd, "box.db")
        self.lines = []

    def go(self, rows, *extra, env=None, now=NOW, events=None):
        self.lines = []
        self.kv = Fake(rows)
        ev = events if events is not None else {t: [{"event": SWEEP["clocks"][str(r["stage"])][0], "ts": CLOCK, "entered": CLOCK, "written": CLOCK}] for t, r in rows.items() if SWEEP["clocks"].get(str(r["stage"]))}
        with mock.patch.object(sweep_tick, "_markers", outbox_open(sweep_tick._markers)):
            return sweep_tick.main(["--state-dir", self.sub, *extra], opener=lambda by: self.kv, out=self.lines.append, gather=lambda n, t: {"x": 1}, verify=lambda n, t, d: False if n == "movement" else True, now=now, env=env if env is not None else {}, events=ev)

    def keys(self, path=None):
        con = sqlite3.connect(path or self.box)
        try:
            return [(k, json.loads(p), s) for k, p, s in con.execute("SELECT idem_key, payload, status FROM outbox ORDER BY id")]
        finally:
            con.close()


class Tool(Base):
    def test_dry_prints_would_queue_and_the_flag_queues_into_the_file_only(self):
        rc = self.go({"101": row(2)})
        self.assertIn("sweep marker would queue red 101", self.lines)
        self.assertLess(self.lines.index("sweep marker would queue red 101"), [i for i, l in enumerate(self.lines) if l.startswith("sweep tick visits=")][0])
        self.assertEqual(sorted(os.listdir(self.sub)), ["closed-by-hand.jsonl", "sweep-tick.lock"])      # no file opened or made (the fixture file is listed)
        self.assertEqual(rc, 0)
        self.assertFalse(any(l.startswith("sweep markers ") for l in self.lines))
        rc = self.go({"101": row(2)}, "--board-outbox", self.box)
        self.assertEqual(rc, 0)
        self.assertIn("sweep markers orders=1 queued=1 shadow=True", self.lines)
        self.assertNotIn("sweep marker would queue red 101", self.lines)
        self.assertEqual(self.keys(), [("BOARD_SET:101:marker:red:%d" % CLOCK, {"field": "marker", "value": "red"}, "pending")])
        self.assertEqual(sweep_tick.ALLOWED, frozenset())
        # kill switch (read first): the flag queues nothing, the file is not made
        os.remove(self.box)
        for env in ({"BIFROST_SWEEP_OFF": "1"}, None):
            if env is None:
                Path(self.sub, "sweep-tick.off").write_text("")
            self.go({"101": row(2)}, "--board-outbox", self.box, env=env)
            self.assertIn("sweep markers orders=1 queued=0 shadow=True", self.lines)
            self.assertFalse(os.path.exists(self.box))
        os.remove(os.path.join(self.sub, "sweep-tick.off"))
        # the ticket leaves Build: ONE clear with the seq of the red row
        self.go({"101": row(2)}, "--board-outbox", self.box)
        rc = self.go({"101": row(3)}, "--board-outbox", self.box)
        self.assertEqual(rc, 0)
        self.assertIn("sweep markers orders=1 queued=1 shadow=True", self.lines)
        self.assertEqual([k for k, _p, _s in self.keys()], ["BOARD_SET:101:marker:red:%d" % CLOCK, "BOARD_SET:101:marker:clear:1"])
        self.go({"101": row(3)}, "--board-outbox", self.box)
        self.assertEqual(len(self.keys()), 2)

    def test_a_rerun_queues_nothing_new_and_a_failed_queue_is_listed(self):
        rows = {"101": row(2), "102": row(2)}
        self.go(rows, "--board-outbox", self.box)
        self.assertIn("sweep markers orders=2 queued=2 shadow=True", self.lines)
        rc = self.go(rows, "--board-outbox", self.box)
        self.assertEqual(rc, 0)
        self.assertIn("sweep markers orders=2 queued=0 shadow=True", self.lines)
        self.assertEqual(len(self.keys()), 2)
        os.remove(self.box)
        real = red_marker.queue_order

        def flaky(con, t, value, seq, now):
            if t == "101":
                raise sqlite3.OperationalError("database is locked")
            return real(con, t, value, seq, now)
        with mock.patch.object(red_marker, "queue_order", flaky):
            rc = self.go(rows, "--board-outbox", self.box)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: ticket 101: marker order not queued (database is locked)", self.lines)
        self.assertIn("sweep markers orders=2 queued=1 shadow=True", self.lines)
        self.assertEqual([k for k, _p, _s in self.keys()], ["BOARD_SET:102:marker:red:%d" % CLOCK])
        with mock.patch.object(red_marker, "queue_order", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.go(rows, "--board-outbox", self.box)


class Board(Base):
    def setUp(self):
        super().setUp()
        self.items = os.path.join(self.sd, "items.json")
        Path(self.items).write_text(json.dumps([{"id": "PVTI_101", "type": "Issue", "content": {"repository": "insyncalan/clark-plan", "number": 101}}]))
        self.opts = os.path.join(self.sd, "o.json")
        Path(self.opts).write_text(json.dumps({"marker": {"red": "opt_red", "clear": "opt_clear"}}))
        self.calls = []

    def client(self, op, pl, key):
        self.calls.append((op, pl, key))
        return {"status": "done"}

    def apply(self, path, *extra):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = ba.main(["--db", path, "--board-json", self.items, "--status-field", "11", "--release-field", "12", *extra], client=self.client)
        return rc, out.getvalue().strip(), err.getvalue()

    def ledger_file(self, *orders):
        path = os.path.join(self.sd, "ledger.db")
        con = db.migrate(db.connect(path))
        for i, (t, v) in enumerate(orders):
            red_marker.queue_order(con, t, v, i + 1, 5)
        con.close()
        return path

    def test_marker_field_sends_one_call_per_order_and_none_without_apply(self):
        path = self.ledger_file(("101", "red"))
        rc, text, _ = self.apply(path, "--marker-field", "21", "--options", self.opts)      # dry
        self.assertEqual((rc, self.calls), (0, []))
        self.assertIn("pending=1", text)
        rc, text, err = self.apply(path, "--options", self.opts, "--apply")      # no marker field: refused with its reason, as today
        self.assertEqual((rc, self.calls), (2, []))
        self.assertIn("no field id for marker", err)
        path = self.ledger_file(("101", "red"))
        rc, text, _ = self.apply(path, "--marker-field", "21", "--options", self.opts, "--apply")
        self.assertEqual(rc, 0)
        self.assertIn("sent=1 failed=0", text)
        self.assertEqual(self.calls, [("project.field.set", board_writer.payload("PVTI_101", 21, "opt_red"), "BOARD_SET:101:marker:red:1")])
        self.apply(path, "--marker-field", "21", "--options", self.opts, "--apply")
        self.assertEqual(len(self.calls), 1)      # a sent row is not sent again
        self.calls.clear()
        path = os.path.join(self.sd, "l2.db")
        con = db.migrate(db.connect(path))
        red_marker.queue_order(con, "101", "red", 1, 5)
        con.close()
        Path(self.opts).write_text(json.dumps({"marker": {"clear": "opt_clear"}}))
        rc, text, err = self.apply(path, "--marker-field", "21", "--options", self.opts, "--apply")
        self.assertEqual((rc, self.calls), (2, []))
        self.assertIn("no option id for marker red", err)

    def test_an_outbox_only_file_is_read_and_updated_by_board_apply(self):
        self.go({"101": row(2)}, "--board-outbox", self.box)
        self.assertEqual(len(self.keys()), 1)
        rc, text, _ = self.apply(self.box, "--marker-field", "21", "--options", self.opts)
        self.assertEqual((rc, self.calls), (0, []))
        self.assertIn("pending=1", text)
        self.assertEqual(self.keys()[0][2], "pending")
        rc, text, _ = self.apply(self.box, "--marker-field", "21", "--options", self.opts, "--apply")
        self.assertEqual(rc, 0)
        self.assertIn("sent=1", text)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.keys()[0][2], "sent")


class Hostile(Base):
    def one_line(self, path):
        rc = self.go({"101": row(2)}, "--board-outbox", path)
        nc = [l for l in self.lines if l.startswith("NOT CHECKED: --board-outbox ")]
        self.assertEqual(rc, 2, path)
        self.assertEqual(len(nc), 1, (path, self.lines))
        self.assertEqual([l for l in self.lines if l.startswith("NOT CHECKED")], nc)
        self.assertFalse(any("Traceback" in l for l in self.lines))

    def test_bad_paths_and_bad_values_are_one_line_never_a_traceback(self):
        d = os.path.join(self.sd, "adir")
        os.mkdir(d)
        fifo = os.path.join(self.sd, "fifo")
        os.mkfifo(fifo)
        good = os.path.join(self.sd, "good.db")
        sqlite3.connect(good).execute("CREATE TABLE x (a)").connection.close()
        link = os.path.join(self.sd, "link.db")
        os.symlink(good, link)
        text = os.path.join(self.sd, "text.db")
        Path(text).write_text("this is not a database " * 100)
        big = os.path.join(self.sd, "big.db")
        with open(big, "wb") as f:
            f.truncate(70 * 1024 * 1024)
        locked = os.path.join(self.sd, "locked.db")
        con = sqlite3.connect(locked, isolation_level=None)
        con.execute("CREATE TABLE x (a)")
        con.execute("BEGIN EXCLUSIVE")
        self.addCleanup(con.close)
        for p in (d, fifo, link, text, os.path.join(self.sd, "nope", "x.db"), big, locked):
            res = []
            t = threading.Thread(target=lambda p=p: res.append(self.one_line(p)), daemon=True)
            t.start()
            t.join(30)
            self.assertFalse(t.is_alive(), "blocked on %s" % p)
            self.assertEqual(res, [None], p)
        self.assertEqual(sqlite3.connect(good).execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0], 1)      # the symlink target is untouched
        # bad values: no order and ONE NOT CHECKED line each
        tickets, rep = report(2, 5)
        for bad in (-1, 10 ** 15, True, float("nan"), "100"):
            tk = {"101": dict(tickets["101"], events=[{"event": "BUILD_ENTRY_CHECKED", "ts": bad, "entered": bad, "written": bad}])}
            orders, nc = sweep_flags.marker_orders(rep, tk, [])
            self.assertEqual(orders, [], bad)
            self.assertEqual(len(nc), 1, bad)
            self.assertTrue(nc[0].startswith("NOT CHECKED: ticket 101: "), bad)
        for tid in ("10x", "", "-1", " 1", "1\n2"):
            rp = {"items": [dict(rep["items"][0], ticket=tid)]}
            orders, nc = sweep_flags.marker_orders(rp, {tid: tickets["101"]}, [])
            self.assertEqual((orders, len(nc)), ([], 1), tid)
        for junk in ("x", None, 5, []):
            orders, nc = sweep_flags.marker_orders({"items": [junk]}, tickets, [])
            self.assertEqual((orders, len(nc)), ([], 1), junk)
        orders, nc = sweep_flags.marker_orders({"items": []}, tickets, ["x", None, red("101", 1), {"id": "a", "ticket": "101", "payload": "{bad"}])
        self.assertEqual((orders, len(nc)), ([], 3), "junk outbox rows")
        for exc in (KeyboardInterrupt, SystemExit):
            class Boom:
                def __iter__(self):
                    raise exc()
            with self.assertRaises(exc):
                sweep_flags.marker_orders(rep, {"101": dict(tickets["101"], events=Boom())}, [])


class Doc(unittest.TestCase):
    def test_cron_and_docs_name_the_flag_and_pins_hold(self):
        lines = []
        sweep_tick.main(["--print-cron", "--state-dir", "/s", "--checkout", "/c"], out=lines.append)
        self.assertEqual(len(lines), 2)
        self.assertTrue(all("--board-outbox" not in l and "--apply" not in l for l in lines))
        sw = (ROOT / "docs" / "sweep-tick-install.md").read_text()
        self.assertEqual(sw.count("a person rules the switch to live"), 1)
        for w in ("--board-outbox", "sweep marker would queue", "sweep markers orders=", "BOARD_SET:", "marker:red", "marker:clear", "left Build"):
            self.assertIn(w, sw)
        ap = (ROOT / "docs" / "board-apply-install.md").read_text()
        for w in ("--marker-field", "marker", "red", "clear", "option", "NOT CHECKED", "no field id for marker"):
            self.assertIn(w, ap)
        self.assertIn("--board-outbox", " ".join(sweep_tick.__doc__.split()))


if __name__ == "__main__":
    unittest.main()
