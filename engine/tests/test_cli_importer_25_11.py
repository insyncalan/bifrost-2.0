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
COPY = ROOT.parent / "data" / "ledger-copy-24-11.json"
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


class Keeper(Cli):
    def test_a_keeper_entry_of_another_shape_is_not_checked(self):
        for bad in (None, 5, "Row 1500", ["Row 1500"], [], True, {"title": 1500}, {"title": 0}, {"title": True}, {"title": ["Row 1500"]}, {"title": {"a": "Row 1500"}}, {"title": "Row 1500", "body": 5},
                    {"title": "Row 1500", "body": ["b"]}, {"title": "other", "body": ["Row 1500"]}):
            for where in ("open_prs", "closed_prs"):
                for apply in ((), ("--apply",)):
                    with self.subTest(bad=bad, where=where, apply=apply):
                        rc, out = self.setpr("1600", {where: {"1600": bad}}, *apply)
                        self.assertEqual((rc, out), (1, "REFUSED: row 1500: Keeper data not readable, NOT CHECKED (PR 1600 is not an object with a title and a body of text)"))
        self.assertEqual(self.con.execute("SELECT count(*) FROM events").fetchone()[0], 1)

    def test_so_is_the_entry_of_the_old_pr(self):
        self.assertEqual(self.setpr("1600", {"open_prs": {"1600": self.GOOD}}, "--apply")[0], 0)
        for bad in (None, 5, "x", [1], {"title": 7}):
            rc, out = self.setpr("1601", {"open_prs": {"1601": self.GOOD}, "closed_prs": {"1600": bad}}, "--apply")
            self.assertEqual((rc, "NOT CHECKED (PR 1600 is not" in out), (1, True), (bad, out))
        self.assertEqual(view(ledger.load_state(self.con, "1500"))["ledger_pr"], 1600)

    def test_a_list_of_prs_or_no_object_at_all_is_not_checked(self):
        for data in ([], 5, None, "x", {"open_prs": [self.GOOD]}, {"open_prs": ["1600"]}, {"closed_prs": 5}, {"open_prs": "1600"}):
            rc, out = self.setpr("1600", data)
            self.assertEqual((rc, "NOT CHECKED" in out), (1, True), (data, out))

    def test_what_the_keeper_writes_is_read_as_before(self):
        for e in (self.GOOD, {"title": "Row 1500", "body": None}, {"title": None, "body": "row 1500"}, {"body": "row 1500"}, {"title": "", "body": "row 1500", "number": 1600, "draft": False, "labels": []}):
            rc, out = self.setpr("1600", {"open_prs": {"1600": e}, "closed_prs": {"7": {"title": "y", "merged_at": None}, "8": {}}})
            self.assertEqual((rc, out.startswith("DRY RUN")), (0, True), out)
        rc, out = self.setpr("1600", {"open_prs": {"1600": {"title": None}}})
        self.assertEqual((rc, out), (1, "REFUSED: row 1500: PR 1600 does not name row 1500 (Keeper title/body: '')"))

    def test_an_entry_of_another_pr_stops_nothing(self):
        for other in (None, 5, False, "x", [1], {"title": 7}, {"title": "z", "body": []}):
            for where in ("open_prs", "closed_prs"):
                with self.subTest(other=other, where=where):
                    data = {"open_prs": {"1600": self.GOOD}, "closed_prs": {}}
                    data[where]["7"] = other
                    rc, out = self.setpr("1600", data)
                    self.assertEqual((rc, out.startswith("DRY RUN row 1500 setpr: pr None -> 1600")), (0, True), out)
        self.assertEqual(self.setpr("1600", {"open_prs": {"1600": self.GOOD}}, "--apply")[0], 0)
        for bad in (None, 5, {"title": 7}):                                                    # the row's present PR is one the command uses, in either list
            for where in ("open_prs", "closed_prs"):
                data = {"open_prs": {"1601": self.GOOD}, "closed_prs": {}}
                data[where]["1600"] = bad
                self.assertIn("NOT CHECKED (PR 1600 is not", self.setpr("1601", data)[1])
        rc, out = self.setpr("1601", {"open_prs": {"1601": self.GOOD}, "closed_prs": {"1600": {"title": "y", "merged_at": None}, "7": None}})
        self.assertEqual((rc, out.startswith("DRY RUN row 1500 setpr: pr 1600 -> 1601")), (0, True), out)

    def test_the_rule_on_the_keys_is_as_before(self):
        for key in ("x", "1_0", "", "-1", "1.0"):
            rc, out = self.setpr("1600", {"open_prs": {"1600": self.GOOD}, "closed_prs": {key: {"title": "y"}}})
            self.assertEqual((rc, out), (1, "REFUSED: row 1500: Keeper data not readable, NOT CHECKED (%r is not a PR number)" % key))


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

    def test_a_file_that_is_not_there_is_exit_2_and_is_not_made(self):
        for f in ("typo.db", "no/typo.db", "a?b.db"):
            rc, out = self.run_(f=f)
            self.assertEqual((rc, out.startswith("database could not be opened, NOT CHECKED ("), self.there()), (2, True, []), out)

    def test_nobody_takes_the_file_between_the_look_and_the_copy(self):
        """The copy would wait for a lock without end: the read lock of the look is kept."""
        f, got = str(self.dir / "l.db"), []
        ticket(db.migrate(db.connect(f)))

        class Con(sqlite3.Connection):
            def backup(self, target):
                with contextlib.closing(sqlite3.connect(f, isolation_level=None, timeout=0)) as other:
                    try:
                        other.execute("BEGIN EXCLUSIVE")
                        got.append("taken")
                    except sqlite3.OperationalError as e:
                        got.append(str(e))
                super().backup(target)
        with mock.patch.object(readapi, "open_readonly", lambda path: sqlite3.connect(path, factory=Con)):
            self.assertEqual((self.run_()[0], got), (0, ["database is locked"]))

    def test_a_file_is_not_migrated(self):
        for name, make in (("e.db", lambda f: Path(f).write_text("")), ("o.db", three_migrations)):
            make(str(self.dir / name))
            was = sha(self.dir / name)
            self.assertEqual(self.run_(f=name), (1, "REFUSED: row 1500 is not in the ledger"))     # asked of a copy that has every table
            self.assertEqual((sha(self.dir / name), self.there()), (was, [name]))
            (self.dir / name).unlink()

    def test_it_says_what_apply_then_does(self):
        for name in ("l.db", "a?b#c%20 d.db"):
            f = str(self.dir / name)
            ticket(db.migrate(db.connect(f)))
            was = sha(f)
            rc, out = self.run_(f=name)
            self.assertEqual((rc, out[:29], sha(f)), (0, "DRY RUN row 1500 own: owner  ", was), out)
            self.assertEqual(self.run_("--apply", f=name), (0, "OK row 1500 own: owner  -> cap"))
            self.assertIn("already applied", self.run_(f=name)[1])
        self.assertEqual(self.there(), ["a?b#c%20 d.db", "l.db"])

    def test_a_last_event_that_cannot_be_read_is_exit_2(self):
        """O7."""
        class Con:
            def __init__(self, con):
                self.con = con

            def execute(self, sql, *a):
                if "order_ref LIKE" in sql:
                    raise sqlite3.OperationalError("database is locked")
                return self.con.execute(sql, *a)
        for apply in ((), ("--apply",)):
            rc, out = self.run_(*apply, con=Con(ticket(fresh())))
            self.assertEqual((rc, out), (2, "database could not be opened, NOT CHECKED (database is locked)"))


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

    def test_a_killed_worker_is_exit_2_and_the_next_command_works(self):
        for apply in ((), ("--apply",)):
            e = XEngine()
            self.addCleanup(e.close)
            e._p.kill()
            e._p.wait()
            rc, out = self.run_("own", "1500", "cap", "--by", "w", *apply, engine=e)
            self.assertEqual((rc, out.startswith("the machine did not answer, NOT CHECKED (the xstate worker died"), self.con.execute("SELECT count(*) FROM events").fetchone()[0]), (2, True, 1), out)
            self.assertIn("nothing written", out)
            self.assertEqual(self.run_("own", "1500", "cap", "--by", "w", engine=e)[0], 0)

    def test_a_worker_that_dies_at_the_write_or_cannot_start_is_exit_2_and_nothing_is_written(self):
        for at in (1, 2):
            for err in (RuntimeError("the xstate worker died"), FileNotFoundError("node")):
                with self.subTest(at=at, err=err):
                    rc, out = self.run_("own", "1500", "cap", "--by", "w", "--apply", engine=self.Dies(at, err))
                    self.assertEqual((rc, out), (2, f"the machine did not answer, NOT CHECKED ({err}): row 1500, nothing written"))
                    self.assertEqual((self.con.execute("SELECT count(*) FROM events").fetchone()[0], self.con.in_transaction), (1, False))
        self.assertEqual(self.run_("own", "1500", "cap", "--by", "w", "--apply")[0], 0)

    def test_a_refusal_of_the_machine_is_still_1(self):
        self.assertEqual(self.run_("own", "1500", "nobody", "--by", "w")[0], 1)


class Verify(unittest.TestCase):
    def imp(self, *rows, append=False):
        self.con = getattr(self, "con", None) if append else fresh()
        return importer.import_rows(self.con, list(rows), "c.json", TS, XE, append=True)

    def ver(self, *rows):
        try:
            return importer.verify(self.con, list(rows), XE)
        except Exception as e:  # noqa: BLE001
            self.fail(f"the replay check ended with an error, after the rows were written: {e!r}")


class Twice(Tmp):
    def imp(self, *rows):
        self.con = fresh()
        return importer.import_rows(self.con, list(rows), "c.json", TS, XE)

    WHY = ["the same row number appears twice with different contents"]


class Command(Tmp):
    def setUp(self):
        super().setUp()
        self.db = str(self.dir / "n.db")
        self.cwd = os.getcwd()
        os.chdir(self.dir)                                                                     # a file made by mistake lands here, and is found
        self.addCleanup(os.chdir, self.cwd)

    def main(self, *argv):
        lines = []
        try:
            return importer.main(list(argv), out=lines.append), lines
        except Exception as e:  # noqa: BLE001
            self.fail(f"a traceback, not an answer: {e!r}")

    def copy(self, *rows):
        return self.file("c.json", json.dumps(list(rows)))

    def there(self):
        return sorted(p.name for p in self.dir.iterdir())


    def report(self, lines):
        return [x.replace("IMPORTED ", "DRY RUN ", 1) if x.startswith("IMPORTED ") else x for x in lines if not x.startswith("Nothing written")]

    def same(self, c, *argv):
        """The dry run says what --apply then says, and leaves every byte of the file. -> (exit, the dry run's lines)."""
        f = Path(self.db)
        was = hashlib.sha256(f.read_bytes()).hexdigest() if f.exists() else None
        dry = self.main(c, "--db", self.db, *argv)
        self.assertEqual(hashlib.sha256(f.read_bytes()).hexdigest() if f.exists() else None, was, "a dry run writes nothing")
        done = self.main(c, "--db", self.db, "--apply", *argv)
        self.assertEqual((dry[0], self.report(dry[1])), (done[0], self.report(done[1])))
        return dry


    @unittest.skipUnless(OLD_FILE.exists() and COPY.exists(), "the import of 24-11 is not on this box")
    def test_a_dry_run_on_the_import_of_24_11_as_it_is_stored(self):
        shutil.copy(OLD_FILE, self.db)
        rc, lines = self.same(str(COPY), "--append")
        self.assertIn("253 rows read: 0 imported, 253 duplicate, 0 rejected", lines[0])

    def stored(self, f=None):
        with contextlib.closing(db.connect(f or self.db)) as con:
            return con.execute("SELECT count(*) FROM events").fetchone()[0]

    def machine(self, e):
        p = mock.patch.object(importer, "XEngine", e)
        p.start()
        self.addCleanup(p.stop)

    def lock(self, kind):
        con = sqlite3.connect(self.db, isolation_level=None)
        self.addCleanup(con.close)
        con.execute("BEGIN " + kind)
        return con


    def cannot(self, f, *more):
        """The dry run and --apply say the same, exit 2, and nothing is made."""
        c, was = self.copy(BASE, dict(BASE, row=10)), self.there()
        dry, done = self.main(c, "--db", f, *more), self.main(c, "--db", f, "--apply", *more)
        self.assertEqual((dry, dry[0], len(dry[1]), dry[1][0].startswith("REFUSED: the database could not be opened, NOT CHECKED (")), (done, 2, 1, True), (dry, done))
        self.assertEqual(self.there(), was)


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
