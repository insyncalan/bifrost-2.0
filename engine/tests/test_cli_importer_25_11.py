"""25-11: the doors of the command line, the importer and the read API on input of another shape: an answer and an exit code (0 to 3), never a traceback, and nothing silent.
ledger-rewrite-plan 3.6: nothing silent. 3.7 (line 49): a failed read is recorded as "not checked". readapi: GET only, any other method is 405. Importer: a row that cannot be imported is REJECTED, never skipped silently;
dry run by default: it says what --apply will say.
LIMITS, each a decision no document names: a file saved under the old numbering is refused where it holds a stage that does not exist, its other rows are not (an old 7 reads as today's 7); a pin that is no object is
REJECTED with its reason since DECISIONS 36 (Jarvis 26-11 08:06; was: imported as the machine takes it and listed as a mismatch); a row OBJECT that names one of its fields twice keeps the last."""
import contextlib
import hashlib
import http.client
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import cli, db, ledger, readapi  # noqa: E402
from bifrost.xengine import XEngine, view  # noqa: E402
from xhelpers import XE  # noqa: E402

TS = 1_700_000_000
OLD_FILE = ROOT.parent / "data-out" / "import-1.3.db"
BASE = {"row": 9, "stage": 2, "title": "t", "owner": "cap", "release": "1.3.3", "src": "x"}


def fresh():
    return db.migrate(db.connect())


def sha(f):
    return hashlib.sha256(Path(f).read_bytes()).hexdigest()


def start(*argv, cwd):
    return subprocess.Popen([sys.executable, "-W", "ignore", "-m", *argv], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            env=dict(os.environ, PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1"))


def end(p, seconds):
    """-> (exit, first line, all of it) of a command that ends by itself; one that does not is killed and says so."""
    try:
        text = p.communicate(timeout=seconds)[0]
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate()
        return "did not end in %d s" % seconds, "", ""
    return p.returncode, text.split("\n")[0], text


def three_migrations(f):
    with contextlib.closing(db.connect(f)) as con:
        for m in sorted(db.MIGRATIONS.glob("*.sql"))[:3]:
            con.executescript(m.read_text())


class Dies:
    """A machine that stops at the n-th question."""

    def __init__(self, at, error):
        self.at, self.n, self.error, self.versions = at, 0, error, XE.versions

    def ask(self, what, *a, **k):
        self.n += 1
        if self.n == self.at:
            raise self.error
        return what(*a, **k)

    def decide(self, *a, **k):
        return self.ask(XE.decide, *a, **k)

    def derive(self, *a, **k):
        return self.ask(XE.derive, *a, **k)


def ticket(con, row="1500"):
    r = ledger.submit(con, {"ticket": row, "event": {"kind": "CREATED", "hash": "v1", "points": ["AP1"], "author_actor": "pm"}, "signed_by": "Head", "order_ref": "o1", "ts": 100}, XE)
    assert r["status"] == "accepted", r
    return con


class Tmp(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)

    def file(self, name, text):
        (self.dir / name).write_text(text)
        return str(self.dir / name)


class Cli(Tmp):
    def setUp(self):
        super().setUp()
        self.con = ticket(fresh())

    def run_(self, *argv, engine=XE):
        lines = []
        try:
            rc = cli.main(list(argv), con=self.con, engine=engine, out=lines.append, now=1000)
        except Exception as e:  # noqa: BLE001
            self.fail(f"a traceback, not an answer: {e!r}")
        return rc, "\n".join(lines)

    def setpr(self, n, data, *more):
        return self.run_("setpr", "1500", n, "--by", "w", "--why", "t", "--keeper", self.file("k.json", json.dumps(data)), *more)

    GOOD = {"title": "Row 1500: x"}


class DryRun(Tmp):
    """O3: a dry run of a command makes no file and changes none."""

    def run_(self, *argv, f="l.db", con=None):
        lines = []
        try:
            return cli.main(["own", "1500", "cap", "--by", "w", "--db", str(self.dir / f), *argv], con=con, engine=XE, out=lines.append, now=1000), "\n".join(lines)
        except Exception as e:  # noqa: BLE001
            self.fail(f"a traceback, not an answer: {e!r}")

    def there(self):
        return sorted(p.name for p in self.dir.iterdir())







class DeadWorker(Cli):
    """2 is the code of 'NOT CHECKED' (a machine that does not build at the start has it already)."""

    class Dies:
        versions = XE.versions

        def __init__(self, at, error):
            self.at, self.n, self.error = at, 0, error

        def decide(self, *a, **k):
            self.n += 1
            if self.n == self.at:
                raise self.error
            return XE.decide(*a, **k)



    def test_a_refusal_of_the_machine_is_still_1(self):
        self.assertEqual(self.run_("own", "1500", "nobody", "--by", "w")[0], 1)


class ReadApi(Tmp):
    def setUp(self):
        super().setUp()
        self.f = str(self.dir / "l.db")
        ticket(db.migrate(db.connect(self.f)))
        self.serve(self.f)

    def serve(self, f):
        srv = readapi.make_server(f)
        srv.handle_error = lambda *a: None
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.port = srv.server_address[1]

    def ask(self, method, path="/api/health"):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        with contextlib.closing(c):
            c.request(method, path)
            r = c.getresponse()
            return r.status, r.read(), r.getheader("Content-Type")

    def test_any_other_method_is_405(self):
        for m in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS", "TRACE", "PROPFIND", "get", "FOO"):
            with self.subTest(method=m):
                st, body, kind = self.ask(m)
                self.assertEqual((st, kind), (405, "application/json"), body)
                self.assertEqual(json.loads(body), {"ok": False, "error": "read only: GET is the only method"})
        self.assertEqual(self.ask("GET")[0], 200)

    def test_a_head_is_405_and_has_no_body(self):
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as s:
            s.sendall(b"HEAD /api/health HTTP/1.0\r\n\r\n")
            got = b""
            while chunk := s.recv(4096):
                got += chunk
        head, _, body = got.partition(b"\r\n\r\n")
        self.assertEqual((head.split(b" ")[1], body), (b"405", b""), got)
        self.assertIn(b"Cache-Control: no-store", head)

    def test_the_handler_is_otherwise_what_it_was(self):
        srv = readapi.make_server(self.f)
        self.addCleanup(srv.server_close)
        h = srv.RequestHandlerClass.__new__(srv.RequestHandlerClass)
        self.assertFalse(hasattr(h, "no_such_thing"))
        self.assertTrue(hasattr(h, "do_ANYTHING"))

    def test_a_number_is_plain_digits(self):
        con = readapi.open_readonly(self.f)
        for n in ("٣", "١٠", "²", "1_0", "+1", " 1", "1 ", "1\n", "1.0", "", "--1", "0x1"):
            for q in ("/api/tickets?limit=", "/api/tickets?limit=5&offset=", "/api/rejected?limit=", "/api/history/1500?since=", "/api/tickets?stage="):
                got = readapi.route(con, q + quote(n))
                if n == "":                                                                     # an empty value is named (O5)
                    self.assertEqual((got[0], "is empty" in got[1]["error"]), (400, True), (q, n))
                else:
                    self.assertEqual(got, (400, {"ok": False, "error": "bad request"}), (q, n))
        for q, n in (("/api/tickets?limit=1", 200), ("/api/tickets?limit=007&offset=0", 200), ("/api/tickets?limit=0", 400), ("/api/tickets?offset=-1", 400), ("/api/history/1500?since=0", 200),
                     ("/api/history/1500?since=" + str(2 ** 63 - 1), 200), ("/api/history/1500?since=" + str(2 ** 63), 400), ("/api/tickets?limit=" + "9" * 30, 200), ("/api/tickets?limit=" + "9" * 5000, 400),
                     ("/api/tickets?stage=0", 200), ("/api/tickets?stage=8", 400), ("/api/tickets?stage=-1", 400)):
            self.assertEqual(readapi.route(con, q)[0], n, q[:60])
        self.assertEqual((readapi.tickets(con, stage=0, limit=1)["total"], readapi.tickets(con, stage="1")["total"]), (1, 0))
        self.assertEqual(readapi.route(con, "/api/tickets?stage=0")[1]["total"], 1)

    def test_a_name_with_odd_letters_is_the_file_itself(self):
        """O4."""
        for name in ("a?b.db", "c#d.db", "e%20f.db", "g h.db"):
            f = self.dir / name
            shutil.copy(self.f, f)
            was = sorted(p.name for p in self.dir.iterdir())
            con = readapi.open_readonly(str(f))
            self.addCleanup(con.close)
            try:
                got = readapi.route(con, "/api/health")
            except sqlite3.Error as e:
                got = e
            self.assertEqual(sorted(p.name for p in self.dir.iterdir()), was)
            self.assertEqual(got, (200, {"ok": True, "tickets": 1, "events": 1, "rejected": 0, "last_seq": 1}))
            with self.assertRaises(sqlite3.OperationalError):
                con.execute("DELETE FROM events")
        with self.assertRaises(sqlite3.OperationalError):
            readapi.open_readonly(str(self.dir / "none?.db")).execute("SELECT 1 FROM events")
        self.assertFalse((self.dir / "none").exists() or (self.dir / "none?.db").exists())
        os.chdir(self.dir)
        self.addCleanup(os.chdir, str(ROOT))
        readapi.open_readonly("l.db").close()

    def test_a_filter_that_is_not_one_is_400_with_its_name(self):
        """O5."""
        con = readapi.open_readonly(self.f)
        self.addCleanup(con.close)
        no = lambda q, what: self.assertEqual(readapi.route(con, q), (400, {"ok": False, "error": what}), q)
        known = {"tickets": ("stage", "owner", "release", "blocked", "limit", "offset"), "history/1500": ("since",), "rejected": ("ticket", "limit")}
        for r in ("health", "ticket/1500", "tickets", "history/1500", "rejected", "stuck", "pinned", "held", "alarms", "escalations", "rule_changed", "gates", "partial", "sweep_paused", "no_progress"):
            self.assertEqual(readapi.route(con, "/api/" + r)[0], 200, r)
            for k in ("stages", "Stage", "stage ", "", "x" * 300, "since", "ticket", "limit", "offset", "stage", "owner", "release", "blocked"):
                if k not in known.get(r, ()):
                    no("/api/%s?%s=1" % (r, quote(k)), "filter '%s' is not known here" % k[:60])
            for k in known.get(r, ()):
                self.assertEqual(readapi.route(con, "/api/%s?%s=1" % (r, k))[0], 200, (r, k))
                for q in ("%s=1&%s=1", "%s=1&%s=", "%s=&%s=1"):
                    no("/api/%s?%s" % (r, q % (k, k)), "filter '%s' is given twice" % k)
                for q in ("%s=", "%s"):
                    no("/api/%s?%s" % (r, q % k), "filter '%s' is empty" % k)
        self.assertEqual(readapi.route(con, "/api/tickets?stage=0&owner=cap&release=1&blocked=x&limit=1&offset=0")[0], 200)
        self.assertEqual(readapi.route(con, "/api/tickets?limit=5&limits=5")[1]["error"], "filter 'limits' is not known here")
        self.assertEqual(readapi.route(con, "/api/nothing?x=1")[0], 404)
        self.assertEqual(readapi.route(con, "/api/ticket/nope?")[0], 404)

    def test_a_stage_that_does_not_exist_is_400(self):
        con = readapi.open_readonly(self.f)
        self.addCleanup(con.close)
        for n in range(8):
            self.assertEqual(readapi.route(con, "/api/tickets?stage=%d" % n)[0], 200)
        for n in ("8", "9", "-1", "99"):
            self.assertEqual(readapi.route(con, "/api/tickets?stage=" + n), (400, {"ok": False, "error": "bad request"}), n)

    def test_a_limit_that_is_cut_is_said(self):
        con = readapi.open_readonly(self.f)
        self.addCleanup(con.close)
        for r in ("rejected", "tickets"):
            self.assertEqual([readapi.route(con, "/api/%s%s" % (r, q))[1].get("limit") for q in ("", "?limit=7", "?limit=500", "?limit=501")], [100, 7, 500, 500], r)
        self.assertEqual(readapi.route(con, "/api/rejected")[1]["rejected"], [])

    def test_a_wrong_command_line_is_refused(self):
        """O6."""
        for argv, why in ((("--db",), "--db needs a value"), (("--port",), "--port needs a value"), (("--db", "--port", "1"), "--db needs a value"), (("--db", ""), "--db needs a value"), (("--port", "--db"), "--port needs a value"),
                          (("--port", "x"), "--port 'x' is no port"), (("--port", "-1"), "--port '-1' is no port"), (("--port", "1_0"), "--port '1_0' is no port"), (("--port", "٣"), "--port '٣' is no port"), (("--port", "65536"), "--port '65536' is no port"),
                          (("--prot", "1"), "unknown argument --prot"), (("x",), "unknown argument x"), (("--db=" + self.f,), "unknown argument --db="), (("--db", self.f, self.f), "unknown argument " + self.f)):
            with self.subTest(argv=argv):
                lines = []
                with mock.patch.object(readapi, "make_server", side_effect=AssertionError("it served")):
                    rc = self.said(lines, *argv)
                self.assertEqual((rc, len(lines), lines[0].startswith("REFUSED: " + why)), (1, 1, True), lines)
        got = end(start("bifrost.readapi", "--prot", "1", cwd=self.dir), 20)
        self.assertEqual(got, (1, "REFUSED: unknown argument --prot", "REFUSED: unknown argument --prot\n"))

    def said(self, lines, *argv):
        try:
            return readapi.main(list(argv), out=lines.append)
        except Exception as e:  # noqa: BLE001
            self.fail(f"a traceback, not an answer: {e!r}")

    def test_a_right_one_serves_what_it_names(self):
        class Srv:
            server_address = ("127.0.0.1", 5)

            def serve_forever(self):
                asked.append("served")
        for argv, want in (((), ["bifrost.db", 8780]), (("--db", "x"), ["x", 8780]), (("--port", "0", "--db", "x"), ["x", 0]), (("--port", "65535"), ["bifrost.db", 65535])):
            asked, lines = [], []
            with mock.patch.object(readapi, "make_server", lambda *a: asked.extend(a) or Srv()):
                self.assertEqual(self.said(lines, *argv), 0)
            self.assertEqual((asked, lines), (want + ["served"], ["read API on http://127.0.0.1:5/api/health (database %s, read only)" % want[0]]))

    def old(self, con):
        for p in ("tickets", "tickets?stage=3", "stuck", "partial", "rule_changed", "gates", "ticket/575"):
            with self.subTest(path=p):
                try:
                    st, body = readapi.route(con, "/api/" + p)
                except Exception as e:  # noqa: BLE001
                    self.fail(f"an error, not an answer: {e!r}")
                self.assertEqual((st, body["ok"]), (503, False))
                self.assertRegex(body["error"], r"^row \d+ is stored at stage 8, which is no stage: the file was saved under another numbering, NOT CHECKED$")

    @unittest.skipUnless(OLD_FILE.exists(), "the import of 24-11 is not on this box")
    def test_the_import_of_24_11_is_answered_with_the_reason(self):
        was = hashlib.sha256(OLD_FILE.read_bytes()).hexdigest()
        con = readapi.open_readonly(OLD_FILE)
        self.old(con)
        for p in ("health", "history/575", "rejected", "held", "pinned", "alarms", "escalations"):
            self.assertEqual(readapi.route(con, "/api/" + p)[0], 200, p)
        self.assertEqual(readapi.route(con, "/api/ticket/99999")[0], 404)
        con.close()
        self.serve(str(OLD_FILE))
        st, body, _ = self.ask("GET", "/api/tickets")
        self.assertEqual((st, "is stored at stage 8" in json.loads(body)["error"]), (503, True))
        self.assertEqual(hashlib.sha256(OLD_FILE.read_bytes()).hexdigest(), was)

    def test_so_is_a_small_file_with_a_row_at_8_and_it_reads_again_after_a_rebuild(self):
        con = ticket(db.connect(self.f), "575")
        con.execute("DROP TRIGGER tickets_stage_update")
        con.execute("UPDATE tickets SET stage = 8 WHERE ticket = '575'")
        self.old(con)
        self.assertEqual(readapi.route(con, "/api/ticket/1500")[0], 200)
        ledger.rebuild(con, XE)
        self.assertEqual([readapi.route(con, "/api/" + p)[0] for p in ("tickets", "gates", "ticket/575")], [200] * 3)


if __name__ == "__main__":
    unittest.main()
