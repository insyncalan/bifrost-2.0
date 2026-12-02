"""Row 1949 (G11 follow-up of Row 1943): heartbeat.check reads the beat file in ONE streamed pass (memory bounded by the number of jobs, not by the size of the file), and heartbeat._too_deep is one linear character loop (faster than the regex scan of Row 1943, same answers). Good files give the same results, writes and exits as the list-based code (the oracle below)."""
import contextlib
import io
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import textwrap
import time
import tracemalloc
import unittest
from pathlib import Path
from unittest import mock

from bifrost import db, heartbeat, panel

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "heartbeat_check.py"
sys.path.insert(0, str(ROOT / "tools"))
import heartbeat_check  # noqa: E402

NOW = int(time.time())
JOBS = list(heartbeat.JOBS)


# ---- the code of main at 068e9a31 (Row 1943), copied as the oracle ----
_TOKEN = re.compile(r'["\\\[\]{}]')


def _oracle_too_deep(line):
    if line.count("[") + line.count("{") <= heartbeat.MAX_DEPTH:
        return False
    depth, in_str, skip = 0, False, -1
    for m in _TOKEN.finditer(line):
        i = m.start()
        if i == skip:
            continue
        c = m.group()
        if in_str:
            if c == "\\":
                skip = i + 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c in "[{":
            depth += 1
            if depth > heartbeat.MAX_DEPTH:
                return True
        elif c in "]}":
            depth = max(depth - 1, 0)
    return False


def _oracle_check(path, now, jobs, notify, record=True):
    beats, lines = heartbeat.last(path, now), heartbeat._lines(path)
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


def beat(job="feed_events", ts=NOW - 5):
    return json.dumps({"job": job, "ts": ts, "result": "ok"}, allow_nan=True) + "\n"


def random_file(rnd):
    rows, newest = [], {}
    for _ in range(rnd.randint(1, 60)):
        k, job = rnd.random(), rnd.choice(JOBS + ["other", "é"])
        if k < 0.55:
            ts = rnd.choice([rnd.randint(0, NOW + 250), NOW - rnd.randint(0, 200000), rnd.random() * NOW, NOW - 100])
            newest[job] = max(newest.get(job, 0), ts)
            rows.append(json.dumps({"job": job, "ts": ts, "result": rnd.choice(["ok", "fail"])}))
        elif k < 0.75:
            since = newest.get(job, 5) if rnd.random() < 0.5 else rnd.randint(0, NOW)
            rows.append(json.dumps({"kind": "escalation", "job": job, "since": since, "ts": NOW}))
        elif k < 0.85:
            rows.append(rnd.choice(["not json {", "", "   ", '{"job": "a", "ts":']))
        elif k < 0.95:
            rows.append(rnd.choice(["5", '"x"', "null", "[1, 2]", "true", "[]"]))
        else:
            rows.append(json.dumps({"ts": NOW, "result": "ok"}))
    return "\n".join(rows) + ("\n" if rnd.random() < 0.8 else "")


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.path = self.dir / "beats.jsonl"
        self.copy = self.dir / "copy.jsonl"

    def put(self, data):
        self.path.write_bytes(data if isinstance(data, bytes) else data.encode())


class Memory(Base):
    def run_py(self, code):
        r = subprocess.run([sys.executable, "-c", textwrap.dedent(code)], capture_output=True, text=True, timeout=600, env=dict(os.environ, PYTHONPATH=str(ROOT / "engine")))
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        return r.stdout.strip()

    def test_check_peak_rss_on_2m_lines_is_under_100_mb(self):
        now = NOW
        with open(self.path, "w") as f:
            f.write(beat("feed_events", now - 100000))
            for _ in range(2000000):
                f.write('{"job":"a","ts":%d}\n' % now)
        self.assertLess(self.path.stat().st_size, heartbeat.MAX_BYTES)
        out = self.run_py("""
            import resource, sys
            from bifrost import heartbeat
            before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            m = heartbeat.check(%r, %d, heartbeat.JOBS, lambda to, t: None, record=False)
            after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            print((after - before) // 1024, m)
        """ % (str(self.path), now))
        mb, missing = out.split(" ", 1)
        self.assertEqual(missing, "['feed_events']")
        self.assertLess(int(mb), 100, out)

    def test_panel_builds_no_list_of_lines(self):
        with open(self.path, "w") as f:
            for i in range(200000):
                f.write('{"job":"%s","ts":%d,"result":"ok"}\n' % (JOBS[i % len(JOBS)], NOW - 100 + i % 50))
        boom = mock.Mock(side_effect=AssertionError("a list of lines was built"))
        con = db.migrate(db.connect())
        with mock.patch.object(heartbeat, "_lines", boom), mock.patch.object(heartbeat, "read", boom):
            tracemalloc.start()
            try:
                rows = panel.pipeline_rows(self.path)
                _, peak = tracemalloc.get_traced_memory()
                self.assertLess(peak, 8 * 1024 * 1024, peak)
                tracemalloc.reset_peak()
                page = panel.pipeline_page(self.path, con)
                _, peak2 = tracemalloc.get_traced_memory()
                self.assertLess(peak2, 8 * 1024 * 1024, peak2)
            finally:
                tracemalloc.stop()
        self.assertEqual(len(rows), len(heartbeat.JOBS))
        self.assertTrue(page)


class Calls(Base):
    def counted(self, fn):
        real, n = json.loads, [0]

        def loads(*a, **k):
            n[0] += 1
            return real(*a, **k)
        with mock.patch.object(heartbeat.json, "loads", loads):
            fn()
        return n[0]

    def test_check_parses_each_line_once(self):
        self.put("".join(beat(JOBS[i % len(JOBS)], NOW - 100 + i % 50) for i in range(50000)))
        n = self.counted(lambda: heartbeat.check(self.path, NOW, heartbeat.JOBS, lambda to, t: None, record=False))
        self.assertLessEqual(n, 50000)
        n = self.counted(lambda: heartbeat.never_seen(self.path, heartbeat.JOBS))
        self.assertLessEqual(n, 50000)


class Differential(Base):
    def test_250_random_good_files_old_and_new_are_equal(self):
        rnd = random.Random(1949)
        for n in range(250):
            text = random_file(rnd)
            now = NOW + rnd.choice([0, 100, 5000, 400000])
            self.put(text)
            self.copy.write_text(text)
            with self.subTest(n=n):
                a, b = [], []
                for record in (False, True):
                    ra = heartbeat.check(self.path, now, heartbeat.JOBS, lambda to, t: a.append((list(to), t)), record=record)
                    rb = _oracle_check(self.copy, now, heartbeat.JOBS, lambda to, t: b.append((list(to), t)), record=record)
                    self.assertEqual(ra, rb)
                self.assertEqual(a, b)
                self.assertEqual(self.path.read_bytes(), self.copy.read_bytes())
                self.assertEqual(heartbeat.last(self.path, now), heartbeat.last(self.copy, now))
                self.assertEqual(heartbeat.never_seen(self.path, heartbeat.JOBS), heartbeat.never_seen(self.copy, heartbeat.JOBS))
                self.assertEqual(heartbeat.read(self.path), heartbeat.read(self.copy))
                self.assertEqual(panel.pipeline_rows(self.path), panel.pipeline_rows(self.copy))

    def run_tool(self, path, now, notify, oracle):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            if oracle:
                with mock.patch.object(heartbeat, "check", _oracle_check):
                    rc = heartbeat_check.main(["--file", str(path)], now=now, notify=notify)
            else:
                rc = heartbeat_check.main(["--file", str(path)], now=now, notify=notify)
        return rc, buf.getvalue()

    def test_250_random_good_files_tool_output_and_exit_are_equal(self):
        rnd = random.Random(19491)
        for n in range(250):
            text = random_file(rnd).rstrip("\n") + "\n"      # an appended escalation line needs the last line closed (as today)
            now = NOW + rnd.choice([0, 100, 5000, 400000])
            self.put(text)
            self.copy.write_text(text)
            with self.subTest(n=n):
                self.assertEqual(self.run_tool(self.path, now, None, False), self.run_tool(self.copy, now, None, True))
                ca, cb = [], []
                ra = self.run_tool(self.path, now, lambda to, t: ca.append((list(to), t)), False)
                rb = self.run_tool(self.copy, now, lambda to, t: cb.append((list(to), t)), True)
                self.assertEqual((ra, ca), (rb, cb))
                self.assertEqual(self.path.read_bytes(), self.copy.read_bytes())
                again = []
                self.run_tool(self.path, now, lambda to, t: again.append(t), False)
                self.assertEqual(again, [])         # a written escalation is not raised twice


class Shapes(Base):
    def test_odd_escalation_lines_match_the_old_lookup(self):
        old_ts = NOW - 100000
        odd = [{"kind": "escalation", "job": ["feed_events"], "since": old_ts}, {"kind": "escalation", "job": {"a": 1}, "since": old_ts},
               {"kind": "escalation", "job": "feed_events", "since": [old_ts]}, '{"kind":"escalation","job":"feed_events","since":NaN}',
               {"kind": "escalation", "job": "feed_events", "since": True}, {"kind": "escalation", "job": "feed_events", "since": str(old_ts)}]
        for o in odd:
            self.put(beat("feed_events", old_ts) + (o if isinstance(o, str) else json.dumps(o)) + "\n")
            self.copy.write_bytes(self.path.read_bytes())
            a, b = [], []
            ra = heartbeat.check(self.path, NOW, heartbeat.JOBS, lambda to, t: a.append(t), record=False)
            rb = _oracle_check(self.copy, NOW, heartbeat.JOBS, lambda to, t: b.append(t), record=False)
            self.assertEqual((ra, a), (rb, b))
            self.assertIn("feed_events", ra)
            self.assertEqual(len(a), 1)             # none of them matches: the job is escalated

    def test_hostile_files_are_still_not_checked_through_the_stream(self):
        fifo = self.dir / "fifo"
        os.mkfifo(fifo)
        cases = {"utf8": self.path, "list job": self.path, "deep": self.path, "badts": self.path, "fifo": fifo}
        data = {"utf8": beat() + "\n\xff", "list job": beat() + '{"job":["a"],"ts":1}\n', "deep": beat() + "[" * 3000000 + "\n", "badts": beat() + '{"job":"feed_events","ts":"x"}\n'}
        for k, p in cases.items():
            if k != "fifo":
                self.put(data[k].encode("latin-1") if k == "utf8" else data[k])
            with self.subTest(k):
                with self.assertRaises(heartbeat.BeatsUnreadable):
                    heartbeat.check(p, NOW, heartbeat.JOBS, lambda to, t: None, record=False)
                r = subprocess.run([sys.executable, str(TOOL), "--file", str(p)], capture_output=True, text=True, timeout=60)
                self.assertEqual(r.returncode, 2)
                self.assertNotIn("Traceback", r.stderr + r.stdout)


class Contract(Base):
    def test_lines_and_read_still_return_lists(self):
        self.assertEqual((heartbeat._lines(self.dir / "none"), heartbeat.read(self.dir / "none")), ([], []))
        self.put("")
        self.assertEqual((heartbeat._lines(self.path), heartbeat.read(self.path)), ([], []))
        rnd = random.Random(7)
        for _ in range(3):
            self.put(random_file(rnd))
            for fn in (heartbeat._lines, heartbeat.read):
                self.assertIs(type(fn(self.path)), list)
            self.assertEqual(heartbeat._lines(self.path), list(heartbeat._scan(self.path, True)))
            self.assertEqual(heartbeat.read(self.path), list(heartbeat._scan(self.path)))


class DepthLoop(unittest.TestCase):
    def test_depth_loop_equals_the_oracle_on_fuzzed_lines_and_the_boundary(self):
        rnd = random.Random(1949)
        alpha = ['[', '{', ']', '}', '"', '\\', 'a', ' ', ':', ',', 'é']
        weights = [8, 8, 4, 4, 3, 3, 2, 1, 1, 1, 1]
        disagree, deep = 0, 0
        for _ in range(4000):
            line = "".join(rnd.choices(alpha, weights, k=rnd.randint(100, 700)))
            a, b = heartbeat._too_deep(line), _oracle_too_deep(line)
            deep += a
            disagree += a != b
        self.assertEqual(disagree, 0)
        self.assertTrue(0 < deep < 4000, deep)
        for n in (99, 100, 101, 102):
            for fmt in ("%s", '{"x":%s}', '"%s', '{"x":"%s"}', '\\%s', '"\\"%s"'):
                for op in ("[", "{"):
                    line = fmt % (op * n) + ("]" * 3)
                    self.assertEqual(heartbeat._too_deep(line), _oracle_too_deep(line), line[:20])
        self.assertFalse(heartbeat._too_deep("[" * 100 + "]" * 100 + "[" * 100))
        self.assertTrue(heartbeat._too_deep("[" * 101))
        self.assertTrue(heartbeat._too_deep('{"x":"\\\\"' + "[" * 101 + "}"))        # an escaped backslash closes the string
        self.assertFalse(heartbeat._too_deep('{"x":"\\"' + "[" * 300 + '"}'))         # an escaped quote does not
        self.assertFalse(heartbeat._too_deep("\\" * 5 + "[" * 100))                    # a backslash outside a string means nothing
        self.assertTrue(heartbeat._too_deep("\\" * 5 + "[" * 101))
        self.assertFalse(heartbeat._too_deep('"' + "[" * 500))                         # an unterminated string runs to the end

    def test_dense_shapes_stay_under_10_s_per_5_mb(self):
        shapes = ["[]" * 2500000, "{[" * 2500000, '"[]' * 1666666, '\\"[' * 1666666, '"\\"' * 1666666, "[" * 5000000, "[]" * 50 + "]" * 5000000, ('{"a":[1,2],"b":"x"}' * 300 + "\n") * 900]
        for s in shapes:
            t0 = time.time()
            r = heartbeat._too_deep(s)
            self.assertLess(time.time() - t0, 10, s[:12])
            self.assertIsInstance(r, bool)
