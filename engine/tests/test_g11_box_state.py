"""Row 2048 (G11): tools/box_state.py reads Prometheus on the tower (HTTP GET only) and writes ONE JSON state file of box health. Offline: a fake Prometheus on 127.0.0.1 (a thread), a temp dir.
AP1 GET only to the one URL; AP2 dry writes nothing, --write one file; AP3 atomic write, a failure keeps the old file; AP4 six keys per box, a read time per value; AP5 the three values are computed right;
AP6 a silent box is up:false NOT CHECKED with no old value; AP7 Prometheus down = every box NOT CHECKED, exit 2, file untouched; AP8 --print-cron prints and installs nothing."""
import ast
import io
import json
import os
import re
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import box_state as bs  # noqa: E402

NOW = 1_800_000_000.0
BOXES = ("tower", "creaite-stark")
KEYS = {"up", "load_per_core", "mem_free_pct", "disk_free_pct", "heartbeat_age_s", "read_time"}


def sample(inst, val, ts=NOW - 5):
    return {"metric": {"instance": inst + ":9100"}, "value": [ts, str(val)]}


def fixture(**over):
    """The answers by metric name. tower: load1 2.0 on 4 cpus, mem 25 of 100 GiB, disk 30 of 120 GiB (root). creaite-stark: up."""
    f = {"up": [sample("tower", 1), sample("creaite-stark", 1)],
         "node_load1": [sample("tower", 2.0), sample("creaite-stark", 1.0)],
         "cpus": [sample("tower", 4), sample("creaite-stark", 8)],
         "node_memory_MemAvailable_bytes": [sample("tower", 25 * 2**30), sample("creaite-stark", 16 * 2**30)],
         "node_memory_MemTotal_bytes": [sample("tower", 100 * 2**30), sample("creaite-stark", 32 * 2**30)],
         "node_filesystem_avail_bytes": [sample("tower", 30 * 2**30), sample("creaite-stark", 50 * 2**30)],
         "node_filesystem_size_bytes": [sample("tower", 120 * 2**30), sample("creaite-stark", 200 * 2**30)]}
    f.update(over)
    return f


class Prom:
    """A fake Prometheus: serves f (metric -> result list) and records every request (method, path, query, Host)."""
    def __init__(self, f, status=200, raw=None):
        self.f, self.seen, outer = f, [], self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _do(self, method):
                from urllib.parse import urlparse, parse_qs
                u = urlparse(self.path)
                q = parse_qs(u.query).get("query", [""])[0]
                outer.seen.append((method, u.path, q, self.headers.get("Host")))
                key = "cpus" if "node_cpu_seconds_total" in q else next((k for k in outer.f if k != "cpus" and k in q or (k == "up" and q.startswith("up{"))), None)
                body = raw if raw is not None else json.dumps({"status": "success", "data": {"resultType": "vector", "result": outer.f.get(key, [])}}).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self._do("GET")

            def do_POST(self):
                self._do("POST")
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.srv.server_address[1]
        threading.Thread(target=lambda: self.srv.serve_forever(0.02), daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.boxes = os.path.join(self.d.name, "boxes.txt")
        Path(self.boxes).write_text("# the boxes\n" + "\n".join(BOXES) + "\n")
        self.state = os.path.join(self.d.name, "state", "box-state.json")
        os.makedirs(os.path.dirname(self.state))
        self.out = []

    def prom(self, f=None, **kw):
        p = Prom(f or fixture(), **kw)
        self.addCleanup(p.close)
        return p

    def run_tool(self, p, *extra, url=None):
        self.out.clear()
        code = bs.main(["--prom", url if url is not None else p.url, "--boxes", self.boxes, "--state", self.state] + list(extra), now=NOW, out=self.out.append)
        return code

    def files(self):
        return sorted(os.listdir(os.path.dirname(self.state)))

    def loaded(self):
        return json.loads(Path(self.state).read_text())


class Reads(Base):
    def test_reads_only_prometheus_with_get(self):
        p = self.prom()
        self.assertEqual(self.run_tool(p, "--write"), 0)
        self.assertTrue(p.seen)
        self.assertEqual({m for m, *_ in p.seen}, {"GET"})
        self.assertEqual({path for _, path, *_ in p.seen}, {"/api/v1/query"})
        self.assertEqual({h for *_, h in p.seen}, {p.url.split("//")[1]})
        src = (ROOT / "tools" / "box_state.py").read_text()
        tree = ast.parse(src)
        imported = {n.names[0].name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import)} | {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertFalse(imported & {"subprocess", "socket", "requests", "paramiko", "ftplib", "smtplib"}, imported)
        self.assertNotRegex(src, r"(?i)\bPOST\b|\bPUT\b|\bDELETE\b|\bssh\b")

    def test_a_url_that_is_not_http_is_refused(self):
        for bad in ("file:///etc/passwd", "ftp://127.0.0.1", "127.0.0.1:9090", "http://", ""):
            code = self.run_tool(None, url=bad)
            self.assertEqual(code, 2, bad)
            self.assertEqual(self.files(), [], bad)
            self.assertTrue(self.out and self.out[0].startswith("REFUSED: --prom"), self.out)


class Dry(Base):
    def test_dry_prints_and_writes_nothing(self):
        p = self.prom()
        self.assertEqual(self.run_tool(p), 0)
        self.assertEqual(self.files(), [])
        text = "\n".join(self.out)
        json.loads(text[: text.rindex("box-state ")])      # the state JSON is printed first, then the summary line
        self.assertRegex(self.out[-1], r"^box-state \d{4}-\d\d-\d\d \d\d:\d\d:\d\d mode=dry boxes=2 up=2 not_checked=0 written=-$")

    def test_write_writes_exactly_one_file(self):
        p = self.prom()
        self.assertEqual(self.run_tool(p, "--write"), 0)
        self.assertEqual(self.files(), ["box-state.json"])
        self.assertRegex(self.out[-1], r"mode=write boxes=2 up=2 not_checked=0 written=%s$" % re.escape(self.state))
        self.assertEqual(oct(os.stat(self.state).st_mode & 0o777), "0o644")


class Atomic(Base):
    def test_write_is_atomic_and_a_failure_keeps_the_old_file(self):
        p = self.prom()
        Path(self.state).write_text('{"old": true}')
        with mock.patch("os.replace", side_effect=OSError("disk full")):
            code = self.run_tool(p, "--write")
        self.assertEqual(code, 2)
        self.assertEqual(Path(self.state).read_text(), '{"old": true}')
        self.assertEqual(self.files(), ["box-state.json"])      # no temp file left behind
        self.assertTrue(any(x.startswith("NOT CHECKED: state file ") for x in self.out), self.out)
        self.assertRegex(self.out[-1], r"written=-$")
        with mock.patch("os.replace", wraps=os.replace) as rep:      # the good path: a temp file in the same folder, then os.replace onto the target
            self.assertEqual(self.run_tool(p, "--write"), 0)
        (src, dst), _ = rep.call_args
        self.assertEqual((os.path.dirname(src), dst), (os.path.dirname(self.state), self.state))
        self.assertNotEqual(src, dst)
        self.assertIn("boxes", self.loaded())


class Values(Base):
    def test_each_box_has_all_values_each_with_a_read_time(self):
        p = self.prom()
        self.run_tool(p, "--write")
        st = self.loaded()
        self.assertEqual(set(st["boxes"]), set(BOXES))
        for name, b in st["boxes"].items():
            self.assertEqual(set(b), KEYS, name)
            for k in KEYS - {"read_time"}:
                self.assertEqual(set(b[k]) - {"not_checked"}, {"value", "read_time"}, (name, k))
                self.assertRegex(b[k]["read_time"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+04:00$")
            self.assertRegex(b["read_time"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+04:00$")

    def test_load_memory_and_disk_values_are_computed_right(self):
        p = self.prom()
        self.run_tool(p, "--write")
        t, s = self.loaded()["boxes"]["tower"], self.loaded()["boxes"]["creaite-stark"]
        self.assertEqual((t["load_per_core"]["value"], t["mem_free_pct"]["value"], t["disk_free_pct"]["value"]), (0.5, 25.0, 25.0))
        self.assertEqual((s["load_per_core"]["value"], s["mem_free_pct"]["value"], s["disk_free_pct"]["value"]), (0.125, 50.0, 25.0))
        self.assertEqual((t["up"]["value"], t["heartbeat_age_s"]["value"]), (True, 5))

    def test_the_boxes_file_is_checked_before_names_reach_a_query(self):
        for bad in ('x"}|up{a="', "a b", "a|b", "", "../x", "a" * 70):
            Path(self.boxes).write_text(bad + "\n")
            p = self.prom()
            self.assertEqual(self.run_tool(p, "--write"), 2, repr(bad))
            self.assertEqual((p.seen, self.files()), ([], []), repr(bad))
            self.assertTrue(self.out[0].startswith("REFUSED: --boxes"), self.out)
        Path(self.boxes).write_text("")
        self.assertEqual(self.run_tool(self.prom()), 2)
        self.assertTrue(self.out[0].startswith("REFUSED: --boxes"), self.out)


class Silent(Base):
    def test_a_silent_box_is_up_false_not_checked_with_no_old_value(self):
        f = fixture(up=[sample("tower", 1), sample("creaite-stark", 0)])
        self.run_tool(self.prom(f), "--write")
        b = self.loaded()["boxes"]["creaite-stark"]
        self.assertIs(b["up"]["value"], False)
        self.assertIn("up 0", b["up"]["not_checked"])
        self.assertEqual([b[k]["value"] for k in ("load_per_core", "mem_free_pct", "disk_free_pct", "heartbeat_age_s")], [None] * 4)
        self.assertEqual(sum(x.startswith("NOT CHECKED: box creaite-stark: ") for x in self.out), 1, self.out)
        self.assertRegex(self.out[-1], r"boxes=2 up=1 not_checked=1 ")

    def test_no_sample_and_an_old_sample_are_the_same(self):
        for name, ups in (("none", [sample("tower", 1)]), ("old46s", [sample("tower", 1), sample("creaite-stark", 1, ts=NOW - 46)])):
            self.run_tool(self.prom(fixture(up=ups)), "--write")
            b = self.loaded()["boxes"]["creaite-stark"]
            self.assertIs(b["up"]["value"], False, name)
            self.assertEqual(b["load_per_core"]["value"], None, name)
            self.assertEqual(sum(x.startswith("NOT CHECKED: box creaite-stark: ") for x in self.out), 1, (name, self.out))
        self.run_tool(self.prom(fixture(up=[sample("tower", 1), sample("creaite-stark", 1, ts=NOW - 45)])), "--write")      # exactly 45 s is still fresh
        self.assertIs(self.loaded()["boxes"]["creaite-stark"]["up"]["value"], True)

    def test_a_missing_value_is_null_never_an_old_number(self):
        f = fixture(node_load1=[sample("tower", 2.0)])      # creaite-stark has no load sample
        self.run_tool(self.prom(f), "--write")
        b = self.loaded()["boxes"]["creaite-stark"]
        self.assertEqual((b["load_per_core"]["value"], b["load_per_core"]["read_time"]), (None, None))
        self.assertEqual(b["mem_free_pct"]["value"], 50.0)


class Down(Base):
    def down(self, **kw):
        p = self.prom(**kw)
        Path(self.state).write_text('{"old": true}')
        return p

    def test_prometheus_down_is_not_checked_and_keeps_the_file(self):
        p = self.prom()
        url = p.url
        p.close()      # nothing listens on this port now
        Path(self.state).write_text('{"old": true}')
        code = self.run_tool(None, "--write", url=url)
        self.assertEqual(code, 2)
        self.assertEqual(Path(self.state).read_text(), '{"old": true}')
        self.assertEqual(self.files(), ["box-state.json"])
        self.assertEqual(sum(x.startswith("NOT CHECKED: box ") for x in self.out), 2, self.out)
        self.assertRegex(self.out[-1], r"mode=write boxes=2 up=0 not_checked=2 written=-$")

    def test_an_unreadable_answer_is_the_same(self):
        for kw in ({"status": 500}, {"raw": b"not json"}, {"raw": b'{"status": "error"}'}, {"raw": b'{"status":"success","data":{"result":"x"}}'}, {"raw": b"[]"}):
            p = self.down(**kw)
            self.assertEqual(self.run_tool(p, "--write"), 2, kw)
            self.assertEqual(Path(self.state).read_text(), '{"old": true}', kw)
            self.assertEqual(self.files(), ["box-state.json"], kw)
            self.assertEqual(sum(x.startswith("NOT CHECKED: box ") for x in self.out), 2, (kw, self.out))

    def test_a_dry_run_with_prometheus_down_also_exits_2(self):
        p = self.prom(status=500)
        self.assertEqual(self.run_tool(p), 2)
        self.assertEqual(self.files(), [])


class Hostile(Base):
    """Row 2048, hostile read: impossible numbers, future stamps, odd answers, two series, a redirect, a user:password URL, a long boxes file."""
    def tower(self, **over):
        self.run_tool(self.prom(fixture(**over)), "--write")
        return self.loaded()["boxes"]["tower"]

    def test_impossible_numbers_are_null_not_readings(self):
        b = self.tower(node_memory_MemAvailable_bytes=[sample("tower", 5000 * 2**30)], node_filesystem_avail_bytes=[sample("tower", -9)], node_load1=[sample("tower", -3)])
        for k in ("mem_free_pct", "disk_free_pct", "load_per_core"):
            self.assertEqual(b[k], {"value": None, "read_time": None}, k)
        self.assertIs(b["up"]["value"], True)

    def test_a_future_stamp_is_not_fresh_and_a_huge_one_is_no_traceback(self):
        for ts in (NOW + 1e6, 1e30):
            b = self.tower(up=[sample("tower", 1, ts), sample("creaite-stark", 1)])
            self.assertIs(b["up"]["value"], False, ts)
            self.assertIn("not_checked", b["up"])
        b = self.tower(node_load1=[sample("tower", 2.0, NOW + 100000)])
        self.assertIsNone(b["load_per_core"]["value"])

    def test_a_bool_is_not_a_number(self):
        b = self.tower(node_load1=[{"metric": {"instance": "tower:9100"}, "value": [NOW - 5, True]}])
        self.assertIsNone(b["load_per_core"]["value"])

    def test_two_series_for_one_box_are_never_guessed(self):
        two = [dict(sample("tower", 2.0), metric={"instance": "tower:9100", "a": "x"}), dict(sample("tower", 40), metric={"instance": "tower:9100", "a": "y"})]
        self.assertIsNone(self.tower(node_load1=two)["load_per_core"]["value"])
        ups = [dict(sample("tower", 1), metric={"instance": "tower:9100", "job": "a"}), dict(sample("tower", 0), metric={"instance": "tower:9100", "job": "b"})]
        b = self.tower(up=ups)
        self.assertIs(b["up"]["value"], False)
        self.assertIn("more than one", b["up"]["not_checked"])

    def test_a_label_that_is_a_list_is_skipped_not_a_traceback(self):
        b = self.tower(node_load1=[{"metric": {"instance": "tower:9100", "a": [1]}, "value": [NOW - 5, "2"]}])
        self.assertIsNone(b["load_per_core"]["value"])

    def test_a_redirect_is_not_followed(self):
        good = self.prom()
        import http.server

        class R(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", good.url + self.path)
                self.end_headers()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), R)
        threading.Thread(target=lambda: srv.serve_forever(0.02), daemon=True).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close()))
        self.assertEqual(self.run_tool(None, url="http://127.0.0.1:%d" % srv.server_address[1]), 2)
        self.assertEqual(good.seen, [])

    def test_a_url_with_a_password_or_a_bad_form_is_refused_without_echo(self):
        for bad in ("http://%s%s127.0.0.1:9" % ("bob" + chr(58) + "SECRET", chr(64)), "http://[::1", "http://127.0.0.1:99999"):
            self.assertEqual(self.run_tool(None, url=bad), 2, bad)
            self.assertTrue(self.out and self.out[0].startswith("REFUSED: --prom"), bad)
            self.assertNotIn("SECRET", " ".join(self.out))
            self.assertEqual(self.files(), [])

    def test_a_boxes_file_over_64k_is_refused_not_cut(self):
        Path(self.boxes).write_text("\n".join("box%05d" % i for i in range(8000)) + "\n")
        self.assertEqual(self.run_tool(None, url="http://127.0.0.1:9"), 2)
        self.assertTrue(self.out[0].startswith("REFUSED: --boxes"), self.out)


class BoxesFile(Base):
    """Row 2048 follow-up (Hawkeye READ 852): the --boxes file is read safely: a deeply nested list is REFUSED rc 2, a FIFO or other non-regular file is REFUSED and never blocks."""
    def refused(self, why):
        self.assertEqual(self.code, 2, why)
        self.assertTrue(self.out and self.out[0].startswith("REFUSED: --boxes %s" % self.boxes), (why, self.out))
        self.assertEqual(len(self.out), 1)
        self.assertEqual(self.files(), [])

    def test_a_deeply_nested_json_list_is_refused_not_a_traceback(self):
        Path(self.boxes).write_text("[" * 65000)
        self.code = self.run_tool(None, url="http://127.0.0.1:9")
        self.refused("65000 [")
        Path(self.boxes).write_text('[' * 3000 + ']' * 3000)
        self.code = self.run_tool(None, url="http://127.0.0.1:9")
        self.refused("3000 nested")

    def test_a_fifo_is_refused_and_never_blocks(self):
        os.remove(self.boxes)
        os.mkfifo(self.boxes)
        res = []
        t = threading.Thread(target=lambda: res.append(self.run_tool(None, url="http://127.0.0.1:9")), daemon=True)
        t.start()
        t.join(5)
        if t.is_alive():      # the old code blocks in open(): free it so the test ends
            fd = os.open(self.boxes, os.O_WRONLY | os.O_NONBLOCK)
            os.close(fd)
            t.join(5)
            self.fail("--boxes FIFO blocked in open()")
        self.code = res[0]
        self.refused("fifo")

    def test_a_directory_and_a_device_are_refused(self):
        for path in (self.d.name, "/dev/null"):
            self.boxes = path
            self.code = self.run_tool(None, url="http://127.0.0.1:9")
            self.assertEqual(self.code, 2, path)
            self.assertTrue(self.out[0].startswith("REFUSED: --boxes"), (path, self.out))

    def test_a_symlink_to_a_regular_boxes_file_still_works(self):
        link = os.path.join(self.d.name, "boxes.link")
        os.symlink(self.boxes, link)
        self.boxes = link
        self.assertEqual(self.run_tool(self.prom()), 0)


class Cron(Base):
    def test_print_cron_is_every_five_minutes_and_installs_nothing(self):
        before = self.files()
        with mock.patch("subprocess.run", side_effect=AssertionError("installs nothing")), mock.patch("os.system", side_effect=AssertionError("installs nothing")):
            code = bs.main(["--print-cron", "--prom", "http://127.0.0.1:9090", "--boxes", self.boxes, "--state", self.state], now=NOW, out=self.out.append)
        self.assertEqual(code, 0)
        self.assertEqual(len(self.out), 2, self.out)
        self.assertTrue(self.out[0].startswith("# "), self.out)
        self.assertRegex(self.out[1], r"^\*/5 \* \* \* \* flock -n \S+ timeout -k 10 120 \S+ \S*box_state\.py ")
        for need in ("--write", "--state " + self.state, "--boxes " + self.boxes, "--prom http://127.0.0.1:9090", ">>", "2>&1"):
            self.assertIn(need, self.out[1])
        self.assertEqual(self.files(), before)
        self.assertFalse(os.path.exists(self.state))


class Doc(unittest.TestCase):
    def test_the_install_doc_names_the_words_and_the_limits(self):
        doc = (ROOT / "docs" / "box-state-install.md").read_text()
        for need in ("NOT CHECKED: box <name>: <why>", "box-state <ts Dubai> mode=<dry|write> boxes=<n> up=<n> not_checked=<n> written=<path or ->", "--print-cron", "127.0.0.1:9090", "45 s", "NOT CHECKED: state file <path>: <why>"):
            self.assertIn(need, doc)


if __name__ == "__main__":
    unittest.main()
