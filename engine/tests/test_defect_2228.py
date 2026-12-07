"""Row 2228 (Bifrost 2.0 defect, plan row N10): there is no daily file that lists the day's escalations and stuck rows. tools/daily_digest.py writes ONE read-only file per Dubai day,
OUT/retro-feed/<YYYY-MM-DD>.md. Reproduced on main 88a9b9d5: tools/daily_digest.py does not exist, so every test below fails there (ModuleNotFoundError).
Stubs and temp folders only: a sqlite outbox made here, a stub KV object, a stub sweep.json. No real KV, no real ~/wo/state, no network, no send."""
import ast
import datetime
import errno
import hashlib
import importlib
import io
import json
import os
import re
import sqlite3
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
DAY = "2026-12-07"


def rd(path, mode="r"):
    with open(path, mode, **({} if "b" in mode else {"encoding": "utf-8"})) as f:
        return f.read()


def wr(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def dd():
    return importlib.import_module("daily_digest")


def ts(day, hh, mm=0, ss=0):
    y, m, d = (int(x) for x in day.split("-"))
    return int(datetime.datetime(y, m, d, hh, mm, ss, tzinfo=DUBAI).timestamp())


NOW = ts(DAY, 10, 0)       # 10:00 Dubai on DAY

SWEEP = {"rungs": [
    {"stage": 1, "hour": {"every": 1, "from": 0}},
    {"stage": 2, "hour": 0}, {"stage": 2, "hour": 1}, {"stage": 2, "hour": 5},
    {"stage": 3, "hour": 0}, {"stage": 3, "hour": 2}, {"stage": 3, "hour": 3},
]}


class StubKV:
    """rows() / failed_lines() / close() only: any other attribute (a move, a put, a set) fails the test."""
    def __init__(self, rows, failed=()):
        self._rows, self._failed, self.calls = rows, list(failed), []

    def rows(self):
        self.calls.append("rows")
        if isinstance(self._rows, Exception):
            raise self._rows
        return self._rows

    def failed_lines(self):
        return list(self._failed)

    def close(self):
        self.calls.append("close")

    def __getattr__(self, name):
        raise AssertionError("the digest touched the KV through %s" % name)


def row(stage, entered, **kw):
    r = {"stage": stage, "stage_numbering": 2, "entered": entered, "ts": entered}
    r.update(kw)
    return r


def make_outbox(path, entries, check=True):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE outbox (id INTEGER PRIMARY KEY AUTOINCREMENT, ticket TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL%s, idem_key TEXT NOT NULL UNIQUE, "
                "status TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0, created_ts INTEGER NOT NULL, updated_ts INTEGER NOT NULL DEFAULT 0)" % (" CHECK (json_valid(payload))" if check else ""))
    for i, (ticket, kind, payload, when, status, attempts) in enumerate(entries):
        con.execute("INSERT INTO outbox (ticket, kind, payload, idem_key, status, attempts, created_ts) VALUES (?,?,?,?,?,?,?)",
                    (ticket, kind, payload if isinstance(payload, str) else json.dumps(payload), "k%d" % i, status, attempts, when))
    con.commit()
    con.close()


def esc_entry(ticket, reason, when, kind="NOTIFY_ESCALATION"):
    return (ticket, kind, {"to": "Jarvis", "lead": None, "reason": reason}, when, "sent", 1)


def five_entries(day=DAY):
    return [esc_entry("101", "no owner after 2 h", ts(day, 8)), esc_entry("102", "build stopped", ts(day, 9)), esc_entry("103", "qa timeout", ts(day, 9, 30)),
            ("104", "NOTIFY_NOLEAD", {"reason": "no lead for the row"}, ts(day, 7), "pending", 0),
            ("105", "NOTIFY", {"lead": "Cap", "reason": "send to Cap failed"}, ts(day, 6), "pending", 2)]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = self.tmp.name
        self.out = os.path.join(self.t, "out")
        os.mkdir(self.out)
        self.outbox = os.path.join(self.t, "outbox.db")
        self.sweep = os.path.join(self.t, "sweep.json")
        with open(self.sweep, "w") as f:
            json.dump(SWEEP, f)

    def run_dd(self, argv=None, rows=None, now=NOW, kv=None, outbox=True, extra=()):
        a = ["--out", self.out, "--sweep", self.sweep] + (["--outbox", self.outbox] if outbox else []) + list(extra)
        kvl = kv if kv is not None else StubKV({} if rows is None else rows)
        o, e = io.StringIO(), io.StringIO()
        with redirect_stdout(o), redirect_stderr(e):
            rc = dd().main(argv if argv is not None else a, clock=lambda: now, kv_open=lambda: kvl)
        self.out_text, self.err_text = o.getvalue(), e.getvalue()
        return rc

    def day_file(self, day=DAY):
        with open(os.path.join(self.out, "retro-feed", day + ".md"), encoding="utf-8") as f:
            return f.read()


class Test2228(Base):
    def test_one_file_per_dubai_day_and_a_rerun_is_the_same_file(self):
        make_outbox(self.outbox, five_entries())
        self.assertEqual(self.run_dd(rows={"1": row(2, NOW - 3600)}), 0, self.out_text)
        self.assertEqual(os.listdir(self.out), ["retro-feed"])
        self.assertEqual(os.listdir(os.path.join(self.out, "retro-feed")), [DAY + ".md"])
        first = self.day_file()
        self.assertEqual(self.run_dd(rows={"1": row(2, NOW - 3600)}), 0)
        self.assertEqual(os.listdir(os.path.join(self.out, "retro-feed")), [DAY + ".md"])
        self.assertEqual(self.day_file(), first)
        # atomic: the data is written to a temp file in the same folder, then renamed over the day file
        real = os.replace
        seen = []
        with mock.patch.object(dd().os, "replace", side_effect=lambda s, d: (seen.append((s, d)), real(s, d))[1]):
            self.run_dd(rows={})
        self.assertEqual(len(seen), 1)
        self.assertEqual(os.path.dirname(seen[0][0]), os.path.dirname(seen[0][1]))
        self.assertNotEqual(seen[0][0], seen[0][1])

    def test_the_file_lists_the_days_escalations_with_a_count_line(self):
        make_outbox(self.outbox, five_entries())
        self.assertEqual(self.run_dd(), 0, self.out_text)
        text = self.day_file()
        items = [l for l in text.split("\n## Stuck rows")[0].split("\n") if l.startswith("- ")]
        self.assertEqual(len(items), 5, text)
        for t, why in (("101", "no owner after 2 h"), ("102", "build stopped"), ("103", "qa timeout"), ("104", "no lead for the row"), ("105", "send to Cap failed")):
            self.assertEqual(sum(1 for l in items if "ticket %s " % t in l and why in l), 1, (t, text))
        self.assertEqual(sum(1 for l in items if "(failed send)" in l), 1)
        counts = [l for l in text.split("\n") if l.startswith("count:")]
        self.assertEqual(counts, ["count: escalations=5 stuck=0 not_checked=0"])

    def test_stuck_rows_are_listed_and_a_missing_entry_time_is_not_checked(self):
        make_outbox(self.outbox, [])
        rows = {"1": row(2, NOW - 7 * 3600),            # Build limit 5 h: 7 h = stuck
                "2": row(3, NOW - 4 * 3600),            # QA limit 3 h: 4 h = stuck
                "3": row(2, NOW - 2 * 3600),            # inside its hour
                "4": {"stage": 2, "stage_numbering": 2, "ts": NOW - 99 * 3600},      # no entered: ts is never used
                "5": row(2, NOW - 5 * 3600)}            # exactly the hour is not over it
        self.assertEqual(self.run_dd(rows=rows), 2)
        text = self.day_file()
        stuck = [l for l in text.split("## Stuck rows")[1].split("## Count")[0].split("\n") if l.startswith("- ticket")]
        self.assertEqual(len(stuck), 2, text)
        self.assertTrue(any("ticket 1 " in l and "stage 2" in l and "7 h" in l for l in stuck), stuck)
        self.assertTrue(any("ticket 2 " in l and "stage 3" in l and "4 h" in l for l in stuck), stuck)
        nc = [l for l in text.split("## NOT CHECKED")[1].split("\n") if l.startswith("- NOT CHECKED")]
        self.assertEqual(len(nc), 1, text)
        self.assertIn("ticket 4", nc[0])
        self.assertIn("entered", nc[0])
        self.assertIn("count: escalations=0 stuck=2 not_checked=1", text)

    def test_the_script_is_read_only_and_sends_nothing(self):
        src = rd(os.path.join(ROOT, "tools", "daily_digest.py"))
        tree = ast.parse(src)
        mods = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                mods |= {a.name.split(".")[0] for a in n.names}
                mods |= {a.name for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                mods.add((n.module or "").split(".")[0])
                mods |= {a.name for a in n.names}
        for bad in ("subprocess", "back_move", "notifier", "requests", "urllib", "http", "socket", "github", "gh", "ledger", "db", "move"):
            self.assertNotIn(bad, mods, bad)
        for pat in (r"kv_ledger\.move", r"\.move\(", r"back_move", r"notifier", r"subprocess", r"set_p_rank", r"\.put\(", r"\.update\(", r"\.create\(", r"INSERT|UPDATE |DELETE|DROP |CREATE TABLE"):
            self.assertIsNone(re.search(pat, src.split('"""', 2)[2]), pat)
        make_outbox(self.outbox, five_entries())
        before = (hashlib.sha256(rd(self.outbox, "rb")).hexdigest(), os.stat(self.outbox).st_mtime_ns)
        kv = StubKV({"1": row(2, NOW - 9 * 3600)})
        self.assertEqual(self.run_dd(kv=kv), 0)
        self.assertEqual(kv.calls, ["rows", "close"])      # the stub raises on any other attribute: 0 writes
        self.assertEqual(before, (hashlib.sha256(rd(self.outbox, "rb")).hexdigest(), os.stat(self.outbox).st_mtime_ns))
        self.assertEqual(sorted(os.listdir(self.t)), ["out", "outbox.db", "sweep.json"])      # no journal, no wal, nothing else created
        self.assertEqual(os.listdir(self.out), ["retro-feed"])

    def test_an_unreadable_source_is_not_checked_rc_2_never_clean(self):
        # each source alone
        make_outbox(self.outbox, five_entries())
        self.assertEqual(self.run_dd(kv=StubKV(RuntimeError("boom"))), 2)
        t = self.day_file()
        self.assertIn("NOT CHECKED: KV", t)
        self.assertNotIn("none (KV and sweep.json checked)", t)
        self.assertEqual(self.run_dd(), 0)
        wr(self.sweep, "{not json")
        self.assertEqual(self.run_dd(), 2)
        t = self.day_file()
        self.assertIn("NOT CHECKED: sweep.json", t)
        self.assertNotIn("none (KV and sweep.json checked)", t)
        # outbox: a file that is no database
        wr(self.outbox, "this is not a sqlite file at all, just text" * 50)
        wr(self.sweep, json.dumps(SWEEP))
        self.assertEqual(self.run_dd(), 2)
        t = self.day_file()
        self.assertIn("NOT CHECKED: outbox", t)
        self.assertNotIn("none (outbox checked)", t)
        # a missing outbox file and no --outbox
        os.unlink(self.outbox)
        self.assertEqual(self.run_dd(), 2)
        self.assertEqual(self.run_dd(outbox=False), 2)
        # all three at once: 3 sources, 3 NOT CHECKED lines (+ the one that says the stuck check had no hours), file still written
        wr(self.sweep, "[]")
        self.assertEqual(self.run_dd(kv=StubKV(RuntimeError("boom"))), 2)
        t = self.day_file()
        nc = [l for l in t.split("## NOT CHECKED")[1].split("\n") if l.startswith("- NOT CHECKED")]
        self.assertTrue(any("outbox" in l for l in nc) and any("KV" in l for l in nc) and any("sweep.json" in l for l in nc), nc)
        self.assertEqual(len(nc), 3, nc)      # KV could not be read, so the "no rung hours" line does not come on top
        # a KV that cannot be opened at all
        wr(self.sweep, json.dumps(SWEEP))
        self.assertEqual(self._run_with_kv_none(), 2)
        self.assertIn("NOT CHECKED: KV", self.day_file())

    def _run_with_kv_none(self):
        o = io.StringIO()
        with redirect_stdout(o), redirect_stderr(io.StringIO()):
            return dd().main(["--out", self.out, "--sweep", self.sweep], clock=lambda: NOW, kv_open=lambda: None)

    def test_a_failed_write_keeps_the_old_file(self):
        make_outbox(self.outbox, five_entries())
        self.assertEqual(self.run_dd(), 0)
        folder = os.path.join(self.out, "retro-feed")
        old = rd(os.path.join(folder, DAY + ".md"), "rb")
        make_outbox(os.path.join(self.t, "o2.db"), [esc_entry("999", "a different line", ts(DAY, 8))])
        other = ["--out", self.out, "--sweep", self.sweep, "--outbox", os.path.join(self.t, "o2.db")]
        path = os.path.join(folder, DAY + ".md")
        for name, err in (("fsync", OSError(errno.ENOSPC, "No space left on device")), ("replace", OSError(errno.EROFS, "Read-only file system"))):
            with mock.patch.object(dd().os, name, side_effect=err):
                self.assertEqual(self.run_dd(argv=other), 2, name)
            self.assertIn(path, self.out_text)
            self.assertEqual(rd(path, "rb"), old, name)
            self.assertEqual(os.listdir(folder), [DAY + ".md"], name)
        if os.geteuid() != 0:      # a really read-only folder
            os.chmod(folder, 0o500)
            try:
                self.assertEqual(self.run_dd(argv=other), 2)
            finally:
                os.chmod(folder, 0o700)
            self.assertEqual(rd(path, "rb"), old)
            self.assertEqual(os.listdir(folder), [DAY + ".md"])

    def test_hostile_input_is_escaped_or_not_checked_without_a_crash(self):
        evil = ["x\n## INJECTED heading", " # also", "\x85# nel", "r\r# cr"]
        entries = [esc_entry("7\n# Evil ticket", "reason\n## Another heading\n- fake line", ts(DAY, 8)),
                   esc_entry("8", "R" * 100000, ts(DAY, 8, 5)),
                   ("9", "NOTIFY_ESCALATION", "this is not json {", ts(DAY, 8, 10), "sent", 1)]
        entries += [esc_entry("10", e, ts(DAY, 9)) for e in evil]
        make_outbox(self.outbox, entries, check=False)
        self.assertEqual(self.run_dd(), 2)        # the non-JSON payload is NOT CHECKED
        self.assertNotIn("Traceback", self.out_text + self.err_text)
        text = self.day_file()
        self.assertLessEqual(max(len(l) for l in text.split("\n")), 1000)
        heads = [l for l in text.split("\n") if l.startswith("#")]
        self.assertEqual(heads, ["# Daily digest %s (Dubai)" % DAY, "## Escalations of the day", "## Stuck rows", "## Count", "## NOT CHECKED"])
        for l in text.split("\n"):
            self.assertTrue(l == "" or l.startswith(("#", "- ", "count:")), repr(l))
        self.assertEqual(len(text.splitlines()), len(text.split("\n")) - 1)      # no unicode line break hides a line
        self.assertIn("outbox row", text)
        self.assertIn("payload is not a JSON object", text)
        # --out that is a symlink to another place, and --out that is a file: refused, nothing written outside
        elsewhere = os.path.join(self.t, "elsewhere")
        os.mkdir(elsewhere)
        link = os.path.join(self.t, "link")
        os.symlink(elsewhere, link)
        for bad in (link, os.path.join(self.t, "afile")):
            if not os.path.exists(bad):
                wr(bad, "keep")
            o = io.StringIO()
            with redirect_stdout(o), redirect_stderr(io.StringIO()):
                rc = dd().main(["--out", bad, "--sweep", self.sweep, "--outbox", self.outbox], clock=lambda: NOW, kv_open=lambda: StubKV({}))
            self.assertEqual(rc, 2, bad)
            self.assertNotIn("Traceback", o.getvalue())
        self.assertEqual(os.listdir(elsewhere), [])
        self.assertEqual(rd(os.path.join(self.t, "afile")), "keep")
        # retro-feed itself a symlink to another place: refused too
        out2 = os.path.join(self.t, "out2")
        os.mkdir(out2)
        os.symlink(elsewhere, os.path.join(out2, "retro-feed"))
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            rc = dd().main(["--out", out2, "--sweep", self.sweep, "--outbox", self.outbox], clock=lambda: NOW, kv_open=lambda: StubKV({}))
        self.assertEqual(rc, 2)
        self.assertEqual(os.listdir(elsewhere), [])
        # an empty --out
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(dd().main(["--out", "", "--sweep", self.sweep, "--outbox", self.outbox], clock=lambda: NOW, kv_open=lambda: StubKV({})), 2)

    def test_the_day_is_dubai_and_no_line_of_the_next_day_is_listed(self):
        nxt = "2026-12-08"
        make_outbox(self.outbox, [esc_entry("201", "late on day D", ts(DAY, 23, 30)), esc_entry("202", "early on next day", ts(nxt, 0, 30)),
                                  esc_entry("203", "last second of the day before", ts(DAY, 0, 0) - 1), esc_entry("204", "first second of day D", ts(DAY, 0, 0)),
                                  esc_entry("205", "first second of next day", ts(nxt, 0, 0))])
        # 23:30 Dubai is 19:30 UTC on the same date, 00:30 Dubai is 20:30 UTC of the day before: the day is Dubai, not UTC
        self.assertEqual(datetime.datetime.fromtimestamp(ts(nxt, 0, 30), datetime.timezone.utc).strftime("%Y-%m-%d"), DAY)
        self.assertEqual(self.run_dd(now=ts(nxt, 10)), 0)      # no --day, 10:00 on D+1: the file of D+1
        self.assertEqual(os.listdir(os.path.join(self.out, "retro-feed")), [nxt + ".md"])
        t = self.day_file(nxt)
        self.assertIn("ticket 202 ", t)
        self.assertIn("ticket 205 ", t)
        self.assertNotIn("ticket 201 ", t)
        self.assertEqual(self.run_dd(extra=["--day", DAY]), 0)
        t = self.day_file(DAY)
        self.assertIn("ticket 201 ", t)
        self.assertIn("ticket 204 ", t)
        for n in ("202", "203", "205"):
            self.assertNotIn("ticket %s " % n, t)
        self.assertIn("count: escalations=2 ", t)
        # running at 02:00 Dubai on D+1 (before 04:00) with no --day gives the day just ended
        os.unlink(os.path.join(self.out, "retro-feed", DAY + ".md"))
        os.unlink(os.path.join(self.out, "retro-feed", nxt + ".md"))
        self.assertEqual(self.run_dd(now=ts(nxt, 2, 0)), 0)
        self.assertEqual(os.listdir(os.path.join(self.out, "retro-feed")), [DAY + ".md"])
        self.assertIn("ticket 201 ", self.day_file(DAY))
        # 04:00 sharp is the new day
        self.assertEqual(self.run_dd(now=ts(nxt, 4, 0)), 0)
        self.assertIn(nxt + ".md", os.listdir(os.path.join(self.out, "retro-feed")))
        # a bad --day is refused, not a crash
        self.assertEqual(self.run_dd(extra=["--day", "2026-13-40"]), 2)
        self.assertEqual(self.run_dd(extra=["--day", "../x"]), 2)

    def test_a_merged_or_released_row_is_never_stuck_with_the_real_sweep_json(self):
        real = os.path.join(ROOT, "engine", "rules", "sweep.json")
        hours, bad = dd().load_rung_hours(real)
        self.assertEqual(bad, [])
        self.assertEqual(hours.get("5"), 0)        # the real file gives Merged a limit of 0: that is the trap
        make_outbox(self.outbox, [])
        old = NOW - 500 * 3600
        rows = {"1": row(5, old), "2": row(6, old), "3": row(5, NOW - 1),
                "4": row(5, old - 1), "5": row(2, NOW - 7 * 3600)}
        self.assertEqual(self.run_dd(rows=rows, extra=["--sweep", real]), 0)
        text = self.day_file()
        stuck = [l for l in text.split("## Stuck rows")[1].split("## Count")[0].split("\n") if l.startswith("- ticket")]
        self.assertEqual(len(stuck), 1, text)
        self.assertIn("ticket 5 ", stuck[0])
        self.assertIn("count: escalations=0 stuck=1 not_checked=0", text)
        self.assertIn("4 rows at a stage with no rung hour", text)
        # the stage 0 clock is the only one sweep_runner takes from `entered`: stages 2 to 4 here lean on row 2207 (open) writing it on every move

    def test_a_terminal_stage_is_never_stuck_even_when_a_file_gives_it_hours(self):
        hours = {"5": 3, "6": 3, "2": 5}
        lines, unrated, bad = dd().stuck_rows({"1": row(5, NOW - 99 * 3600), "2": row(6, NOW - 99 * 3600), "3": row(2, NOW - 99 * 3600)}, hours, NOW)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("ticket 3 ", lines[0])
        self.assertEqual(unrated, 2)
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
