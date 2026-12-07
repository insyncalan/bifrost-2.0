"""Row 1943 (G11 follow-up of Row 1916): the other readers of the heartbeat beat file (heartbeat.check, read, last, never_seen, panel.pipeline_rows and pipeline_page, tools/heartbeat_check.py) give NOT CHECKED on hostile data: never a traceback, a hang or a false "nothing missing". Good files read exactly as before (Differential, the old code is the oracle below)."""
import contextlib
import datetime
import io
import json
import os
import random
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from bifrost import db, heartbeat, panel

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "heartbeat_check.py"
sys.path.insert(0, str(ROOT / "tools"))
import heartbeat_check  # noqa: E402

NOW = int(time.time())
GOOD = json.dumps({"job": "feed_events", "ts": NOW - 5, "result": "ok"}) + "\n"


def line(job="feed_events", ts=NOW - 5):
    return json.dumps({"job": job, "ts": ts, "result": "ok"}, allow_nan=True) + "\n"


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.path = self.dir / "beats.jsonl"
        self.sent = []
        self.con = db.migrate(db.connect())      # a ledger with no red ticket (pipeline_page reads it)

    def put(self, data):
        self.path.write_bytes(data if isinstance(data, bytes) else data.encode())

    def notify(self, to, text):
        self.sent.append((tuple(to), text))

    def not_checked(self):
        """Every reader of the file gives NOT CHECKED (an exception of BeatsUnreadable), none a traceback."""
        with self.assertRaises(heartbeat.BeatsUnreadable):
            heartbeat.check(self.path, NOW, heartbeat.JOBS, self.notify, record=False)
        self.assertEqual(self.sent, [])
        rows = panel.pipeline_rows(self.path)
        self.assertEqual([r["job"] for r in rows], list(heartbeat.JOBS))
        self.assertTrue(all(r["last_ran"] == panel.NC and r["last_result"] == panel.NC for r in rows))

    def tool(self):
        r = subprocess.run([sys.executable, str(TOOL), "--file", str(self.path)], capture_output=True, text=True, timeout=30)
        return r


class Hardening(Base):
    def test_bad_utf8_is_not_checked_not_a_traceback(self):
        self.put(GOOD.encode() + b"\xff\n")
        self.not_checked()
        self.put(os.urandom(5000) + b"\n" + GOOD.encode())
        with self.assertRaises(heartbeat.BeatsUnreadable):
            heartbeat.read(self.path)

    def test_list_or_object_job_is_not_checked(self):
        for job in ([1], {"a": 1}):
            self.put(GOOD + json.dumps({"job": job, "ts": NOW - 1, "result": "ok"}) + "\n")
            self.not_checked()
            for fn in (heartbeat.read, heartbeat.last):
                with self.assertRaises(heartbeat.BeatsUnreadable):
                    fn(self.path)

    def test_deep_nesting_is_not_checked_not_recursion_error(self):
        # strictly NOT CHECKED on every Python build: the depth rule (heartbeat.MAX_DEPTH) decides before json is called
        for data in (b"[" * 3000000 + b"\n" + GOOD.encode(), b"[" * 3000000 + b"\n", b'{"job":"feed_events","ts":' + b"[" * 100000 + b"}\n", b'{"a":' * 100000 + b"\n", GOOD.encode() + b"[" * 101 + b"\n"):
            self.put(data)
            t0 = time.time()
            self.not_checked()
            self.assertLess(time.time() - t0, 5)

    def test_the_depth_rule_counts_only_brackets_outside_strings(self):
        deep_ok = [b"[" * 100 + b"]" * 100, b"[" * 100, b'{"job":"feed_events","ts":%d,"result":"ok","x":"' % (NOW - 5) + b"[" * 1000 + b'"}',
                   b'{"job":"feed_events","ts":%d,"result":"ok","x":"\\"' % (NOW - 5) + b"[" * 200 + b'"}', b'{"job":"feed_events","ts":%d,"result":"ok","x":"\xc3\xa9 \\"' % (NOW - 5) + b"{" * 300 + b'"}']
        for data in deep_ok:
            self.put(GOOD.encode() + data + b"\n")
            self.assertEqual(heartbeat.check(self.path, NOW, heartbeat.JOBS, self.notify, record=False), [], data[:30])
            self.assertEqual(len(panel.pipeline_rows(self.path)), len(heartbeat.JOBS))
        self.put(GOOD.encode() + b"[" * 100 + b"]" * 100 + b"[" * 100 + b"\n")      # balanced runs: the depth never passes 100
        self.assertIn("feed_events", heartbeat.last(self.path))
        self.put(GOOD.encode() + b'{"x":"\\\\"' + b"[" * 101 + b"}\n")      # an escaped backslash closes the string: 101 deep outside it
        self.not_checked()
        self.put(GOOD.encode() + b"[" * 101 + b"\n")
        self.not_checked()
        self.put(GOOD.encode() + b'{"kind":"escalation","job":"x","since":1,"ts":1,"y":' + b"[" * 101 + b"}\n")      # an escalation line is checked too
        self.not_checked()

    def test_fifo_and_directory_are_not_checked_without_a_hang(self):
        fifo = self.dir / "fifo"
        os.mkfifo(fifo)
        for p in (fifo, self.dir / "adir"):
            if p.name == "adir":
                p.mkdir()
            self.path = p
            t0 = time.time()
            self.not_checked()
            self.assertLess(time.time() - t0, 5)
        self.path = self.dir / "missing.jsonl"      # a missing file stays "no beats"
        self.assertEqual(heartbeat.check(self.path, NOW, heartbeat.JOBS, self.notify, record=False), [])
        self.assertEqual(heartbeat.last(self.path), {})
        self.assertEqual(heartbeat.read(self.path), [])

    def test_non_finite_negative_future_ts_is_not_checked(self):
        bad = ["NaN", "Infinity", "-Infinity", "-1", str(NOW + 1000), "true", '"5"', "1e30", "null"]
        for ts in bad:
            for pos in (0, 1, 2):
                rows = [line("merge_tick_run"), line("cut_run"), line("rework_tick")]
                rows.insert(pos, '{"job": "feed_events", "ts": %s, "result": "ok"}\n' % ts)
                self.put("".join(rows))
                with self.subTest(ts=ts, pos=pos):
                    self.not_checked()
        self.put(line("merge_tick_run") + '{"job": "feed_events", "result": "ok"}\n')      # no ts
        self.not_checked()
        self.put(line("merge_tick_run") + line("feed_events", NOW + 301))      # exactly 301 s ahead (the panel clock moves on, so it is checked with an explicit now)
        with self.assertRaises(heartbeat.BeatsUnreadable):
            heartbeat.check(self.path, NOW, heartbeat.JOBS, self.notify, record=False)
        self.put(line("feed_events", 0) + line("feed_events", NOW + 299))      # 0 and a little ahead are beats
        self.assertEqual(heartbeat.check(self.path, NOW, {"feed_events": 60}, self.notify, record=False), [])

    def test_a_line_that_is_not_an_object_is_skipped_as_today(self):
        self.put("5\n" + '"x"\n' + "null\n" + "[1, 2]\n" + "true\n" + "not json {\n" + "\n" + line("feed_events", NOW - 1000))
        self.assertEqual(heartbeat.last(self.path)["feed_events"]["ts"], NOW - 1000)
        self.assertEqual(len(heartbeat.read(self.path)), 1)
        self.assertEqual(heartbeat.check(self.path, NOW, {"feed_events": 60}, self.notify, record=False), ["feed_events"])

    def test_panel_rows_are_not_checked_for_a_bad_file_never_an_exception(self):
        hostile = [GOOD.encode() + b"\xff\n", GOOD.encode() + b'{"job":[1],"ts":1}\n', b"[" * 3000000 + b"\n", b'{"job":"feed_events","ts":1e30}\n',
                   b'{"job":"feed_events","ts":"5"}\n', b'{"job":"feed_events"}\n', b'{"job":"feed_events","ts":NaN}\n', b'{"job":"feed_events","ts":%d}\n' % (NOW + 1000)]
        for data in hostile:
            self.put(data)
            rows = panel.pipeline_rows(self.path)
            self.assertEqual(len(rows), len(heartbeat.JOBS))
            self.assertTrue(all(r["last_ran"] == panel.NC and r["last_result"] == panel.NC and r["scheduled_dubai"] == panel.NC for r in rows), data[:30])
            self.assertEqual([r["job"] for r in panel.pipeline_page(self.path, self.con)["jobs"]], list(heartbeat.JOBS))
        fifo = self.dir / "f"
        os.mkfifo(fifo)
        self.assertEqual(len(panel.pipeline_rows(fifo)), len(heartbeat.JOBS))
        self.assertEqual(len(panel.pipeline_rows(self.dir)), len(heartbeat.JOBS))
        self.put(line("feed_events", NOW - 60))      # a good file: rows as today
        r = panel.pipeline_rows(self.path)[0]
        self.assertEqual((r["job"], r["last_result"]), ("feed_events", "ok"))
        self.assertNotEqual(r["last_ran"], panel.NC)

    def test_tool_exits_2_not_checked_for_a_bad_file(self):
        fifo = self.dir / "fifo"
        os.mkfifo(fifo)
        cases = [GOOD.encode() + b"\xff\n", GOOD.encode() + b'{"job":[1],"ts":1}\n', b"[" * 3000000 + b"\n" + GOOD.encode(), fifo, self.dir,
                 GOOD.encode() + b'{"job":"cut_run","ts":NaN}\n', GOOD.encode() + b'{"job":"cut_run","ts":1e30}\n']
        for c in cases:
            if isinstance(c, bytes):
                self.path = self.dir / "bad.jsonl"
                self.put(c)
            else:
                self.path = c
            r = self.tool()
            self.assertNotIn("Traceback", r.stderr)
            self.assertEqual((r.returncode, r.stdout.strip()), (2, "heartbeat_check NOT CHECKED: heartbeat file unreadable"), (str(c)[:40], r.stderr[-200:]))
        self.path = self.dir / "good.jsonl"      # exit 1 only for a real missing job, 0 for a good file
        self.put("".join(line(j, int(time.time()) - 5) for j in heartbeat.JOBS))
        r = self.tool()
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "heartbeat_check missing=0 never_seen=0"))
        self.put("".join(line(j, int(time.time()) - 5 if j != "feed_events" else int(time.time()) - 5000) for j in heartbeat.JOBS))
        self.assertEqual(self.tool().returncode, 1)


# ---- the old code, copied as the oracle (main at 6ee9d45) ----
def old_lines(path):
    try:
        with open(path) as f:
            out = []
            for x in f:
                try:
                    r = json.loads(x)
                except ValueError:
                    continue
                if isinstance(r, dict):
                    out.append(r)
            return out
    except OSError:
        return []


def old_read(path):
    return [r for r in old_lines(path) if r.get("kind") != "escalation"]


def old_last(path):
    out = {}
    for r in old_read(path):
        if r.get("job") and (r["job"] not in out or r["ts"] >= out[r["job"]]["ts"]):
            out[r["job"]] = r
    return out


def old_check(path, now, jobs, notify, record=True):
    beats, lines = old_last(path), old_lines(path)
    missing = []
    for job, iv in heartbeat.intervals(jobs).items():
        b = beats.get(job)
        if b is None or now - b["ts"] <= heartbeat.LATE_AFTER * iv:
            continue
        missing.append(job)
        if any(r.get("kind") == "escalation" and r.get("job") == job and r.get("since") == b["ts"] for r in lines):
            continue
        notify(list(heartbeat.RECIPIENTS), "heartbeat missing: %s last ran at ts %d, no heartbeat for %d s (limit %d s)" % (job, b["ts"], now - b["ts"], heartbeat.LATE_AFTER * iv))
        if record:
            with open(path, "a") as f:
                f.write(json.dumps({"kind": "escalation", "job": job, "since": b["ts"], "ts": now}, sort_keys=True) + "\n")
    return missing


def old_never_seen(path, jobs):
    have = old_last(path)
    return [j for j in heartbeat.intervals(jobs) if j not in have]


def old_rows(path, jobs=None):
    jobs = heartbeat.JOBS if jobs is None else jobs
    beats = old_last(path)
    rows = []
    for job, cfg in jobs.items():
        b = beats.get(job)
        ran = (datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=b["ts"]) + panel.DUBAI).strftime("%Y-%m-%d %H:%M") if b else panel.NC
        at = cfg.get("at") if isinstance(cfg, dict) and cfg.get("tz") == "UTC" else None
        rows.append(dict(job=job, last_ran=ran, last_result=b["result"] if b else panel.NC, scheduled_dubai=panel.dubai_hhmm(at) if at else panel.NC))
    return rows


def old_tool(path, now):
    out, calls = [], []
    sent = lambda to, text: calls.append((list(to), text))
    missing = old_check(path, now, heartbeat.JOBS, sent, record=False)
    never = old_never_seen(path, heartbeat.JOBS)
    out.append("heartbeat_check missing=%d never_seen=%d%s" % (len(missing), len(never), " (" + ",".join(missing) + ")" if missing else ""))
    return (1 if missing else 0), calls, out


def random_good_file(rnd):
    jobs = list(heartbeat.JOBS) + ["other", "x y", "é"]
    rows = []
    for _ in range(rnd.randint(1, 40)):
        k = rnd.random()
        job = rnd.choice(jobs)
        if k < 0.6:
            ts = rnd.choice([rnd.randint(0, NOW + 250), rnd.randint(NOW - 4000, NOW), NOW - rnd.randint(0, 200000), rnd.random() * NOW])
            rows.append(json.dumps({"job": job, "ts": ts, "result": rnd.choice(["ok", "fail"])}))
        elif k < 0.7:
            rows.append(json.dumps({"kind": "escalation", "job": job, "since": rnd.randint(0, NOW), "ts": rnd.randint(0, NOW)}))
        elif k < 0.8:
            rows.append(rnd.choice(["not json {", "", "   ", '{"job": "a", "ts":']))
        elif k < 0.9:
            rows.append(rnd.choice(["5", '"x"', "null", "[1, 2]", "true", "[]"]))
        else:
            rows.append(json.dumps({"ts": NOW, "result": "ok"}) if rnd.random() < 0.5 else json.dumps({"job": "", "ts": NOW}))
    return "\n".join(rows) + ("\n" if rnd.random() < 0.8 else "")


class Differential(Base):
    def test_200_random_good_files_old_and_new_readers_are_equal(self):
        rnd = random.Random(1943)
        for n in range(200):
            text = random_good_file(rnd)
            self.put(text)
            now = NOW + rnd.choice([0, 100, 5000])
            with self.subTest(n=n):
                self.assertEqual(heartbeat.read(self.path), old_read(self.path))
                self.assertEqual(heartbeat.last(self.path), old_last(self.path))
                self.assertEqual(heartbeat._lines(self.path), old_lines(self.path))
                self.assertEqual(heartbeat.never_seen(self.path, heartbeat.JOBS), old_never_seen(self.path, heartbeat.JOBS))
                self.assertEqual([{k: r[k] for k in ("job", "last_ran", "last_result", "scheduled_dubai")} for r in panel.pipeline_rows(self.path)], old_rows(self.path))
                a, b = [], []
                self.assertEqual(heartbeat.check(self.path, now, heartbeat.JOBS, lambda to, t: a.append((list(to), t)), record=False),
                                 old_check(self.path, now, heartbeat.JOBS, lambda to, t: b.append((list(to), t)), record=False))
                self.assertEqual(a, b)
                # the written escalation lines: the same bytes appended
                copy = self.dir / "copy.jsonl"
                copy.write_text(text)
                old_check(self.path, now, heartbeat.JOBS, lambda to, t: None, record=True)
                heartbeat.check(copy, now, heartbeat.JOBS, lambda to, t: None, record=True)
                self.assertEqual(copy.read_bytes(), self.path.read_bytes())
                # the tool: same exit and same output
                self.put(text)
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = heartbeat_check.main(["--file", str(self.path)], now=now)
                orc, calls, out = old_tool(self.path, now)
                self.assertEqual(rc, orc)
                self.assertEqual(buf.getvalue().splitlines()[-1], out[-1])
                self.assertEqual(buf.getvalue().count("would escalate"), len(calls))


if __name__ == "__main__":
    unittest.main()
