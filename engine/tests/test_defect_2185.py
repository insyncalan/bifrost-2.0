"""Row 2185: release_tick_run takes a stale or malformed cut as fresh, box_state overwrites its file with null boxes, release_exec has no limit.
Offline: the subprocess call and the clock are handed in, a fake Prometheus on 127.0.0.1, fake readers; nothing real is started."""
import datetime
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import box_state as bs  # noqa: E402
import release_exec  # noqa: E402
import release_tick_run as rtr  # noqa: E402
from bifrost import release_exec as rx  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
NOW = datetime.datetime(2026, 12, 2, 12, 20, tzinfo=DUBAI)
GOOD_CUT = {"tag": "v2.0.1", "ubuntu": "pass", "macos": "pass", "published": False, "skipped": False, "actor": "bot", "when": "2026-12-02T00:00:07+04:00"}
DRY = "release_cut kv dry-run tag=v2.0.1 writes=0 events=1 requests=0 publish=none filings=0 alerts=0 not_checked=0 kv_not_checked=0"
APPLIED = "release_cut kv applied tag=v2.0.1 writes=1 moves=1 sent=0 requests=0 events=1 publish=none filings=0 alerts=0 not_checked=0 kv_not_checked=0"


class Fake:
    def __init__(self, answer):
        self.calls, self.answer = [], answer

    def __call__(self, argv, timeout, env):
        self.calls.append(argv)
        return self.answer


class Runner(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.sd = self._t.name
        self.lines = []

    def go(self, cut=GOOD_CUT, answer=(0, APPLIED), apply=True, age_days=0):
        path = os.path.join(self.sd, "cut.json")
        with open(path, "w") as f:
            json.dump(cut, f)
        if age_days:
            old = NOW.timestamp() - age_days * 86400
            os.utime(path, (old, old))
        flag = os.path.join(self.sd, "release-tick.apply")
        if apply:
            open(flag, "w").close()
        elif os.path.exists(flag):
            os.remove(flag)
        fake = Fake(answer)
        self.lines.clear()
        rc = rtr.main(["--state-dir", self.sd, "--repo-dir", "/x/co"], run=fake, now=NOW, out=self.lines.append)
        return rc, fake

    def test_a_stale_or_malformed_cut_is_not_checked(self):
        stubs = [dict(GOOD_CUT, when="1999-01-01"), dict(GOOD_CUT, when="x"), dict(GOOD_CUT, when="2026-12-02T00:00:07"), dict(GOOD_CUT, when="1999-01-01T00:00:00+00:00")]
        for cut in stubs:
            rc, fake = self.go(cut)
            self.assertEqual((rc, fake.calls), (2, []), cut["when"])
            self.assertTrue(any(ln.startswith("NOT CHECKED: ") for ln in self.lines), self.lines)
        rc, fake = self.go(GOOD_CUT, age_days=400)      # a fresh when in a file that is 400 days old
        self.assertEqual((rc, fake.calls), (2, []))
        self.assertTrue(any(ln.startswith("NOT CHECKED: ") for ln in self.lines), self.lines)
        rc, fake = self.go(dict(GOOD_CUT, when="2026-12-02T00:00:07+04:00"), age_days=3)      # 3 days old file
        self.assertEqual((rc, fake.calls), (2, []))

    def test_apply_needs_a_parsed_summary_and_a_clean_tag(self):
        for text in ("", "writes=0 kv_not_checked=0 not_checked=0", "release_cut kv applied tag=v2.0.1 not_checked=0 kv_not_checked=0"):
            rc, fake = self.go(answer=(0, text))
            self.assertEqual(rc, 2, text)
            self.assertTrue(any(ln.startswith("NOT CHECKED: ") for ln in self.lines), self.lines)
            self.assertIn("writes=-", self.lines[-1])
        rc, _ = self.go(answer=(0, "writes=0 kv_not_checked=0 not_checked=0"), apply=False)      # the forged line in a dry run is not clean
        self.assertIn("clean=no", self.lines[-1])
        for tag in ("v01.2.3", "v1.02.3", "v1.2.03"):
            self.assertIsNone(rtr_tag(tag), tag)
            self.assertFalse(rx.valid_tag(tag), tag)
        self.assertTrue(rx.valid_tag("v1.20.30") and rx.valid_tag("v0.0.0"))

    def test_a_valid_cut_is_planned_as_today_2185(self):
        rc, fake = self.go(answer=(0, APPLIED))
        self.assertEqual((rc, len(fake.calls)), (0, 1))
        self.assertIn("--apply", fake.calls[0])
        self.assertEqual(self.lines[-1], "release-tick-run 2026-12-02 12:20 mode=apply exit=0 writes=1 kv_not_checked=0 clean=-")
        rc, fake = self.go(answer=(0, DRY), apply=False)
        self.assertEqual(self.lines[-1], "release-tick-run 2026-12-02 12:20 mode=dry exit=0 writes=0 kv_not_checked=0 clean=yes")
        rc, fake = self.go(cut={"skipped": True, "published": False, "actor": "x", "when": "x"}, answer=(0, APPLIED))      # a skipped cut needs no read time
        self.assertEqual((rc, len(fake.calls)), (0, 1))

    def test_fifo_dir_and_future_when_are_refused_without_blocking_2185(self):
        cut = os.path.join(self.sd, "cut.json")
        open(os.path.join(self.sd, "release-tick.apply"), "w").close()
        for kind in ("fifo", "dir"):
            if os.path.lexists(cut):
                os.remove(cut) if not os.path.isdir(cut) else os.rmdir(cut)
            os.mkfifo(cut) if kind == "fifo" else os.mkdir(cut)
            fake, lines, res = Fake((0, APPLIED)), [], []
            th = threading.Thread(target=lambda: res.append(rtr.main(["--state-dir", self.sd, "--repo-dir", "/x/co"], run=fake, now=NOW, out=lines.append)), daemon=True)
            th.start()
            th.join(5)
            if th.is_alive():      # a blocked open: free it so the thread and the test end
                fd = os.open(cut, os.O_WRONLY | os.O_NONBLOCK)
                os.close(fd)
                th.join(5)
            self.assertEqual((res, fake.calls, lines[0]), ([2], [], "not run: the cut file is not readable"), kind)
        os.rmdir(cut)
        ok_t = (NOW + datetime.timedelta(seconds=300)).isoformat()
        bad_t = (NOW + datetime.timedelta(seconds=301)).isoformat()
        rc, fake = self.go(dict(GOOD_CUT, when=ok_t))
        self.assertEqual((rc, len(fake.calls)), (0, 1))      # +300 s is inside the skew
        rc, fake = self.go(dict(GOOD_CUT, when=bad_t))
        self.assertEqual((rc, fake.calls), (2, []))      # +301 s is refused
        self.assertTrue(any("in the future" in ln for ln in self.lines), self.lines)

    def test_a_cut_that_is_not_a_small_json_object_is_refused_2185(self):
        path = os.path.join(self.sd, "cut.json")
        open(os.path.join(self.sd, "release-tick.apply"), "w").close()
        texts = ["[1, 2]", "42", "null", "[" * 5000 + "]" * 5000, json.dumps(dict(GOOD_CUT, pad="x" * rtr.MAX_CUT_BYTES))]
        for text in texts:
            Path(path).write_text(text)
            fake, lines = Fake((0, APPLIED)), []
            rc = rtr.main(["--state-dir", self.sd, "--repo-dir", "/x/co"], run=fake, now=NOW, out=lines.append)
            self.assertEqual((rc, fake.calls), (2, []), text[:20])
            self.assertTrue(any(ln.startswith("NOT CHECKED: ") for ln in lines), lines)
        rc, fake = self.go(dict(GOOD_CUT, skipped="true", when="x"))      # a string is not the skipped flag
        self.assertEqual((rc, fake.calls), (2, []))


def rtr_tag(tag):
    import release_tick
    return release_tick.CUT_TAG.fullmatch(tag)


def vec(inst, val):
    return {"metric": {"instance": inst + ":9100"}, "value": [time.time(), str(val)]}


class Prom:
    def __init__(self, f=None, slow=None):
        outer = self
        self.f, self.slow = f or {}, slow

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if outer.slow:
                    self.send_response(200)
                    self.send_header("Content-Length", "100000")
                    self.end_headers()
                    try:
                        for _ in range(outer.slow):
                            self.wfile.write(b" ")
                            self.wfile.flush()
                            time.sleep(0.4)
                    except OSError:
                        pass
                    return
                body = json.dumps({"status": "success", "data": {"resultType": "vector", "result": []}}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.srv.server_address[1]
        threading.Thread(target=lambda: self.srv.serve_forever(0.02), daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class BoxState(unittest.TestCase):
    def test_box_state_keeps_the_old_file_and_has_a_total_deadline(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        boxes, state = os.path.join(d.name, "boxes.txt"), os.path.join(d.name, "box-state.json")
        Path(boxes).write_text("tower\ncreaite-stark\n")
        Path(state).write_text('{"old": true}\n')
        p = Prom()
        self.addCleanup(p.close)
        out = []
        rc = bs.main(["--prom", p.url, "--boxes", boxes, "--state", state, "--write"], now=time.time(), out=out.append)      # empty vectors
        self.assertEqual((rc, Path(state).read_text()), (2, '{"old": true}\n'), out)
        self.assertTrue(any(ln.startswith("NOT CHECKED: box tower") for ln in out), out)
        self.assertIn("written=-", out[-1])
        self.assertEqual(sorted(os.listdir(d.name)), ["box-state.json", "boxes.txt"])
        s = Prom(slow=30)      # one byte every 0.4 s, 12 s in all, a 100000 byte answer
        self.addCleanup(s.close)
        t0 = time.monotonic()
        old, bs.DEADLINE_S = bs.DEADLINE_S, 1.5
        try:
            with self.assertRaises(bs.Down):
                bs.get_vector(s.url, "up")
        finally:
            bs.DEADLINE_S = old
        self.assertLess(time.monotonic() - t0, 4)


class Exec(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.sd = self._t.name

    def send(self, tags):
        with open(os.path.join(self.sd, "release-send.jsonl"), "w") as f:
            for t in tags:
                f.write(json.dumps({"kind": "publish", "tag": t}) + "\n")
        with open(os.path.join(self.sd, "cut.json"), "w") as f:
            json.dump(dict(GOOD_CUT, tag=tags[-1]), f)

    def run_exec(self, reader, now=None):
        out = []
        rc = release_exec.main(["--state-dir", self.sd], reader=reader, assets=lambda t: (0, ""), out=out.append, now=now or 5)
        return rc, out

    def test_cap_boundary_10_tags_all_planned_11_tags_newest_10_2185(self):
        reader = lambda op, target, payload: {"releases": [], "count": 0, "complete": True}
        for n, older in ((release_exec.MAX_TAGS, 0), (release_exec.MAX_TAGS + 1, 1)):
            tags = ["v1.0.%d" % i for i in range(n)]
            self.send(tags)
            rc, out = self.run_exec(reader)
            planned = {ln.split()[1] for ln in out if ln.startswith("release-exec v")}
            self.assertEqual(planned, set(tags[older:]), n)
            self.assertEqual(any("older tags not planned" in ln for ln in out), bool(older), out)
            if older:
                self.assertTrue(any(ln.startswith("NOT CHECKED: 1 older tags not planned") for ln in out), out)

    def test_release_exec_has_a_time_limit_and_a_replan_cap(self):
        calls = []

        def reader(op, target, payload):
            calls.append(payload)
            return {"releases": [], "count": 0, "complete": True}
        tags = ["v1.0.%d" % i for i in range(release_exec.MAX_TAGS + 5)]
        self.send(tags)
        rc, out = self.run_exec(reader)
        planned = {ln.split()[1] for ln in out if ln.startswith("release-exec v")}
        self.assertEqual(planned, set(tags[5:]))      # the newest MAX_TAGS are planned, the 5 oldest are left out
        self.assertEqual(rc, 2)
        self.assertTrue(any(ln.startswith("NOT CHECKED: 5 older tags not planned") for ln in out), out)
        self.assertEqual(len(calls), 1)      # the cut names only the newest tag; the others stop at step 2
        calls.clear()
        self.send(tags[-1:])
        clock = iter(range(0, 10 ** 6, 1000))      # every look at the clock is 1000 s later: the budget is gone before the first read
        real = release_exec.time.monotonic
        release_exec.time.monotonic = lambda: next(clock)
        try:
            rc, out = self.run_exec(reader)
        finally:
            release_exec.time.monotonic = real
        self.assertEqual((rc, calls), (2, []))
        self.assertTrue(any("overall time limit" in ln for ln in out), out)


if __name__ == "__main__":
    unittest.main()
