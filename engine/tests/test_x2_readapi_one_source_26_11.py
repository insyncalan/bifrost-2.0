"""X.2, Jarvis 26-11 08:30 (WO-M22789): one source. The stage a gate reaches is read by the read API from the gate files the machine reads (rulesets/*.json, stage_to, through
rulesets.load_all), never from a map written in readapi.py. (1) every gate: what readapi says it reaches = what its gate file says = what the machine's generated config carries
(compared with the file, so it holds before and after the r-x2 build); (2) a copy of the folder with one gate's stage_to changed, and with a gate added, shows the change in readapi
with no code change; (3) readapi started on gate files it cannot read refuses to answer (503, the words below), with no fallback to old values.

LIMIT: the files are read once, at the start (import, make_server): a file changed while a server runs is seen at its next start. The machine's generator refuses a gate it does not
know (generate.mjs `unknown gate`); readapi shows one, as ruled. The command line has no flag for another folder: the shipped rulesets/ is read."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import common, readapi, rulesets  # noqa: E402
from test_readapi_8_1 import populate  # noqa: E402

WORDS = "the gate files cannot be read: %s. The read API answers nothing until it is started on gate files it can read (no gate's stage is taken from anywhere else)"
PATHS = ("/api/health", "/api/gates", "/api/ticket/2007", "/api/tickets", "/api/stuck", "/api/rejected", "/api/nothing")


def file_says(folder):
    """{gate: stage_to} read straight from the JSON files, without bifrost: the test's own reading."""
    out = {}
    for f in sorted(Path(folder).glob("*.json")):
        if f.name != "schema.json":
            b = json.loads(f.read_text(encoding="utf-8"))
            out[b["gate"]] = b["stage_to"]
    return out


def machine_says():
    """{gate: reached} of the config the machine is built on (generate.mjs over rulesets/)."""
    p = subprocess.run(["node", "generate.mjs"], cwd=ROOT / "xstate", capture_output=True, timeout=120)
    assert p.returncode == 0, p.stderr.decode()[-800:]
    return {g: v["reached"] for g, v in json.loads(p.stdout)["gates"].items()}


class Served:
    def __init__(self, dbfile, folder):
        self.srv = readapi.make_server(dbfile, 0, rulesets=folder)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def get(self, path):
        try:
            r = urllib.request.urlopen("http://127.0.0.1:%d%s" % (self.srv.server_address[1], path), timeout=10)
        except urllib.error.HTTPError as e:
            r = e
        with r:
            return r.status, json.loads(r.read())

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.db = os.path.join(cls.dir, "new.db")
        populate(cls.db).close()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def copy(self, name):
        d = Path(self.dir) / name
        shutil.copytree(rulesets.RULESETS, d)
        return d

    def edit(self, folder, gate, **kw):
        f = Path(folder) / ("%s.json" % gate)
        b = json.loads(f.read_text(encoding="utf-8"))
        b.update(kw)
        f.write_text(json.dumps(b, indent=2), encoding="utf-8")

    def served(self, folder):
        s = Served(self.db, folder)
        self.addCleanup(s.close)
        return s


class OneSource(Base):
    """(1)"""

    def test_every_gate_reaches_in_readapi_the_stage_its_file_says_and_the_machine_carries(self):
        want = file_says(rulesets.RULESETS)
        self.assertEqual(sorted(want), sorted(common.GATE_ORDER), "the shipped files are the eight gates")
        self.assertEqual(readapi.GATE_REACHED, want)
        self.assertEqual(machine_says(), want, "the machine's generated config: the other reader")
        con = readapi.open_readonly(self.db)
        try:
            st, body = readapi.route(con, "/api/gates")
        finally:
            con.close()
        self.assertEqual((st, body["reached"]), (200, want))
        st, body = self.served(None).get("/api/gates")
        self.assertEqual((st, body["reached"]), (200, want))

    def test_readapi_writes_no_map_of_its_own(self):
        src = (ROOT / "bifrost" / "readapi.py").read_text(encoding="utf-8")
        for g in common.GATE_ORDER:
            for n in range(8):
                for lit in ('"%s": %d' % (g, n), "'%s': %d" % (g, n), "%s=%d" % (g, n)):
                    self.assertFalse(lit in src, "%s: a stage written in readapi.py, a second source" % lit)


class TheFileMovesReadapi(Base):
    """(2)"""

    def test_a_gate_whose_file_says_another_stage_reaches_that_stage_in_readapi(self):
        d = self.copy("moved")
        self.edit(d, "DONE", stage_to=6)
        want = dict(readapi.GATE_REACHED, DONE=6)
        self.assertEqual(readapi.load_reached(d), (want, None))
        s = self.served(d)
        st, body = s.get("/api/gates")
        self.assertEqual((st, body["reached"]), (200, want))
        st, t = s.get("/api/ticket/2007")                                  # the row at stage 6: DONE reaches 6 in this folder
        self.assertEqual((st, t["stage"], t["gates"]["DONE"]), (200, 6, True))
        self.assertEqual(self.served(None).get("/api/ticket/2007")[1]["gates"]["DONE"], False, "the shipped folder: DONE reaches 7")

    def test_a_gate_added_to_the_files_shows_up_in_readapi(self):
        d = self.copy("added")
        b = json.loads((d / "READ.json").read_text(encoding="utf-8"))
        b.update(gate="SECOND_READ", stage_to=3)
        (d / "SECOND_READ.json").write_text(json.dumps(b), encoding="utf-8")
        got, why = readapi.load_reached(d)
        self.assertEqual((why, got), ('SECOND_READ.json: unknown gate "SECOND_READ"', None))      # moved with Jarvis 11:03/11:23 (R4), for Romanoff's sign
        s = self.served(d)
        st, body = s.get("/api/gates")
        self.assertEqual((st, body), (503, {"ok": False, "error": WORDS % why}))      # moved with Jarvis 11:03/11:23 (R4), for Romanoff's sign
        self.assertEqual([s.get("/api/ticket/%d" % t)[0] for t in (2002, 2003)], [503, 503])      # moved with Jarvis 11:03/11:23 (R4), for Romanoff's sign


class NoFileNoAnswer(Base):
    """(3)"""

    def refused(self, folder, why):
        s = self.served(folder)
        self.assertEqual(s.srv.refused, WORDS % why)
        for p in PATHS:
            self.assertEqual(s.get(p), (503, {"ok": False, "error": WORDS % why}), p)

    def test_no_folder(self):
        gone = os.path.join(self.dir, "gone")
        self.refused(gone, "no folder %s" % gone)

    def test_a_gate_without_its_file(self):
        d = self.copy("short")
        (d / "TAG.json").unlink()
        self.refused(d, "no gate file for TAG")

    def test_a_file_that_does_not_parse(self):
        d = self.copy("broken")
        (d / "LINT.json").write_text("{", encoding="utf-8")
        self.refused(d, "LINT.json: not JSON")      # moved with Jarvis 11:03/11:23 (R4), for Romanoff's sign

    def test_a_file_that_cannot_be_opened(self):
        d = self.copy("closed")
        (d / "READ.json").unlink()
        (d / "READ.json").mkdir()                                          # (a folder in place of the file: read_text fails, as for a file without read rights, also as root)
        got = readapi.load_reached(d)
        self.assertIsNone(got[0])
        self.assertEqual(got[1], "READ.json: cannot be read")      # moved with Hawkeye's read of v1, finding 2 (one line in both readers), for Romanoff's sign: NOT in Jarvis 11:23's list
        self.refused(d, got[1])

    def test_a_stage_to_that_is_no_stage(self):
        for bad in ("7", None, True, 8, -1, 6.0):
            with self.subTest(stage_to=bad):
                d = self.copy("bad-%r" % (bad,))
                self.edit(d, "MERGE_ARGOS", stage_to=bad)
                self.refused(d, 'MERGE_ARGOS.json: "stage_to" is not a whole number 0 to 7')      # moved with Jarvis 11:03/11:23 (R4), for Romanoff's sign

    def test_the_command_line_refuses_to_start(self):
        gone, lines = os.path.join(self.dir, "gone2"), []
        with mock.patch.object(rulesets, "RULESETS", Path(gone)), mock.patch.object(readapi.ThreadingHTTPServer, "serve_forever", lambda srv: lines.append("served") or srv.server_close()):
            rc = readapi.main(["--db", self.db, "--port", "0"], out=lines.append)
        self.assertEqual((rc, lines), (1, ["REFUSED: " + WORDS % ("no folder %s" % gone)]))

    def test_unread_at_import_the_functions_answer_nothing_from_old_values(self):
        why = "no folder /x"
        con = readapi.open_readonly(self.db)
        self.addCleanup(con.close)
        with mock.patch.object(readapi, "GATE_REACHED", None), mock.patch.object(readapi, "GATE_FILES_WHY", why):
            for p in PATHS:
                self.assertEqual(readapi.route(con, p), (503, {"ok": False, "error": WORDS % why}), p)
            for f in (lambda: readapi.gates(con), lambda: readapi.ticket(con, "2007"), lambda: readapi.gate_approved({}, 7, "LINT")):
                with self.assertRaises(readapi.GateFilesUnread) as e:
                    f()
                self.assertEqual(str(e.exception), WORDS % why)


if __name__ == "__main__":
    unittest.main()
