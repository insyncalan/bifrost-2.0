"""Row 2054 part T2 (AP5-AP9): rework_extra, rework_tick, shadow_daily, stage_renumber and cut_run refuse a non-regular input file (a FIFO, a symlink, a folder) BEFORE the open: a FIFO with no writer made the open block for ever.
Every tool runs as a SUBPROCESS under a hard timeout of 5 s, so a regression FAILS FAST. The valid-file cases hold the output of the tools before the fix, written out literally. Fakes only: cut_run runs through a small harness with a fake slot alert (its own command line would send a live alert)."""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
TOOLS = os.path.join(ROOT, "tools")
LIMIT = 5      # the elapsed check
HANG = 20      # the hard timeout of a subprocess: a regression is a hang past it
NC = re.compile(r"NOT[ _]CHECKED", re.I)

CUT_HARNESS = """import sys, datetime
sys.path.insert(0, %r)
import cut_run
calls = []
def fake(why, slot, kind):
    calls.append(kind)
    return {"status": "sent"}
out = []
rc = cut_run.check_slot(sys.argv[1], datetime.datetime(2026, 1, 5, 8, 0, tzinfo=datetime.timezone.utc), slot_alert=fake, out=out.append)
print(rc)
for ln in out:
    print(ln)
""" % TOOLS

RACE_HARNESS = """import os, sys
sys.path.insert(0, %r)
mod = __import__(sys.argv[1])
good, fifo = sys.argv[2], sys.argv[3]
real = os.lstat
os.lstat = lambda p, *a, **k: real(good) if p == fifo else real(p, *a, **k)
try:
    mod._open_regular(fifo)
    print("opened")
except OSError as e:
    print("refused: %%s" %% e)
"""

VERSION_HARNESS = """import sys
sys.path.insert(0, %r)
import cut_run
argv = cut_run.command(sys.argv[1], 1, python="py")
print(argv[0], argv[2:])
""" % TOOLS


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.fifo = self.p("fifo")
        os.mkfifo(self.fifo)
        self.link = self.p("link_to_fifo")
        os.symlink(self.fifo, self.link)
        self.dir = self.p("folder")
        os.mkdir(self.dir)
        self.good = self.p("good.json")
        self.write(self.good, "{}")
        self.reglink = self.p("link_to_regular")
        os.symlink(self.good, self.reglink)
        self.sd = self.p("sd")
        os.mkdir(self.sd)
        sys.path.insert(0, os.path.join(ROOT, "engine"))
        from bifrost import db
        self.db = self.p("ok.db")
        db.migrate(db.connect(self.db)).close()

    def p(self, name):
        return os.path.join(self.d, name)

    def write(self, path, text):
        with open(path, "w") as f:
            f.write(text)

    def run_py(self, args, name):
        t0 = time.monotonic()
        try:
            r = subprocess.run([sys.executable] + args, cwd=ROOT, capture_output=True, text=True, timeout=HANG, env=dict(os.environ, BIFROST_HEARTBEATS=os.path.join(tempfile.gettempdir(), "beats-2174.jsonl")))
        except subprocess.TimeoutExpired:
            self.fail("%s hung on a FIFO (no answer in %d s)" % (name, HANG))
        return r, time.monotonic() - t0

    def refused(self, args, name, rc, must=None):
        """a FIFO, a symlink to it, a symlink to a regular file and a folder: ONE NOT CHECKED line, the refusal rc, no traceback, under 5 s"""
        for label, make in (("fifo", self.fifo), ("symlink to fifo", self.link), ("symlink to regular", self.reglink), ("folder", self.dir)):
            r, secs = self.run_py(args(make), name)
            lines = [ln for ln in (r.stdout + r.stderr).splitlines() if ln.strip()]
            nc = [ln for ln in lines if NC.search(ln)]
            self.assertLess(secs, LIMIT, label)
            self.assertEqual(r.returncode, rc, (name, label, r.stdout, r.stderr))
            self.assertNotIn("Traceback", r.stderr, (name, label))
            self.assertEqual(len(nc), 1, (name, label, lines))
            if must and label in ("fifo", "symlink to fifo"):
                self.assertIn(must % (make if "rows file" in must else os.path.basename(make)), nc[0])

    def missing(self, args, name, rc):
        r, _ = self.run_py(args(self.p("nothing")), name)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(r.returncode, rc, (r.stdout, r.stderr))

    def same(self, args, name, want_out, want_rc):
        r, _ = self.run_py(args, name)
        self.assertEqual((r.stdout, r.returncode), (want_out, want_rc), r.stderr)


class Fifo(Base):
    def test_rework_extra_refuses_a_fifo(self):
        out = self.p("out.json")
        a = lambda f: [os.path.join(TOOLS, "rework_extra.py"), "--jobs", f, "--out", out]    # noqa: E731
        self.refused(a, "rework_extra", 2)
        self.missing(a, "rework_extra", 2)
        for text, want, rc in (("{}", "rework-extra entries=0 not_checked=0 written=%s\n" % out, 0),
                               ("[]", "NOT CHECKED: rework_extra did not run (ValueError)\n", 2),
                               ("junk", "NOT CHECKED: rework_extra did not run (JSONDecodeError)\n", 2)):
            self.write(self.p("j.json"), text)
            self.same(a(self.p("j.json")), "rework_extra", want, rc)

    def _tick(self, extra):
        return lambda f: [os.path.join(TOOLS, "rework_tick.py")] + extra + ["--prs", f]

    def test_rework_tick_refuses_a_fifo(self):
        a = self._tick(["--db", self.db])
        self.refused(a, "rework_tick --prs", 2, "not checked: %s is not a regular file")
        self.missing(a, "rework_tick --prs", 2)
        want = json.dumps({"applied": False, "held": [], "jobs": [], "not_checked": [], "open_jobs_source": "ledger outbox rows of kind REWORK_JOB, open = payload closed_at empty or absent", "queue": [], "refused": [], "shadow": True, "writes": 0}, indent=1, sort_keys=True) + "\n"
        for text, out, rc in (("{}", want, 0), ("  {}\n", want, 0), ("[]", "", 2)):
            self.write(self.p("p.json"), text)
            r, _ = self.run_py(a(self.p("p.json")), "rework_tick")
            self.assertEqual((r.stdout, r.returncode), (out, rc), r.stderr)

    def test_rework_tick_kv_prs_refuses_a_fifo(self):
        self.refused(self._tick(["--kv"]), "rework_tick --kv --prs", 2, "not checked: %s is not a regular file")

    def _shadow(self, which):
        return lambda f: [os.path.join(TOOLS, "shadow_daily.py"), "--db", self.db, "--day", "2026-01-05", "--state-dir", self.sd, which, f]

    def test_shadow_daily_refuses_a_fifo(self):
        self.refused(self._shadow("--keeper-json"), "shadow_daily --keeper-json", 2)
        self.missing(self._shadow("--keeper-json"), "shadow_daily --keeper-json", 2)
        line = "shadow 2026-01-05 NOT_CHECKED diffs=0 unexplained=0 streak=0/7 drills_missing=release_cut,force_push,revert,hand_merge not_read=%s\n"
        for text, nr in (("{}", "board"), ("junk", "board,keeper side"), ("[]", "board,keeper side")):
            self.write(self.p("k.json"), text)
            self.same(self._shadow("--keeper-json")(self.p("k.json")), "shadow_daily", line % nr, 2)

    def test_shadow_daily_board_json_refuses_a_fifo(self):
        self.refused(self._shadow("--board-json"), "shadow_daily --board-json", 2)
        self.missing(self._shadow("--board-json"), "shadow_daily --board-json", 2)
        line = "shadow 2026-01-05 NOT_CHECKED diffs=0 unexplained=0 streak=0/7 drills_missing=release_cut,force_push,revert,hand_merge not_read=%s\n"
        for text, nr in (("{}", "board,keeper side"), ("junk", "board,keeper side"), ("[]", "keeper side")):
            self.write(self.p("b.json"), text)
            self.same(self._shadow("--board-json")(self.p("b.json")), "shadow_daily", line % nr, 2)

    def test_stage_renumber_refuses_a_fifo(self):
        a = lambda f: [os.path.join(TOOLS, "stage_renumber.py"), "--rows-json", f]    # noqa: E731
        self.refused(a, "stage_renumber", 2, "NOT CHECKED: the rows file could not be read: %s")
        self.missing(a, "stage_renumber", 2)
        for text, want, rc in (("{}", "stage_renumber dry: 0 planned, 0 skipped, nothing written\n", 0),
                               ("[]", "NOT CHECKED: the rows file could not be read: %s\n", 2),
                               ('{"1": {"stage": 3}}', "REFUSED: ticket 1: KV stage 3 with no sub_state is provisional, a person places it first\nREFUSED: 1 row(s) refused, NOTHING planned for any ticket\n", 1)):
            self.write(self.p("r.json"), text)
            self.same(a(self.p("r.json")), "stage_renumber", want.replace("%s", self.p("r.json")), rc)

    def _cut(self, state):
        t0 = time.monotonic()
        try:
            r = subprocess.run([sys.executable, "-c", CUT_HARNESS, state], cwd=ROOT, capture_output=True, text=True, timeout=HANG, env=dict(os.environ, BIFROST_HEARTBEATS=os.path.join(tempfile.gettempdir(), "beats-2174.jsonl")))
        except subprocess.TimeoutExpired:
            self.fail("cut_run hung on a FIFO (no answer in %d s)" % HANG)
        self.assertLess(time.monotonic() - t0, LIMIT)
        self.assertNotIn("Traceback", r.stderr)
        return r.stdout

    NEVER = "CUT SLOT 2026-01-05-12: NEVER STARTED; alert=sent\n"

    def _state(self):
        st = self.p("st")
        os.mkdir(st)
        return st

    def _kinds(self, name):
        return (lambda s: os.mkfifo(os.path.join(s, name)),
                lambda s: os.symlink(self.fifo, os.path.join(s, name)),
                lambda s: os.symlink(self.good, os.path.join(s, name)),
                lambda s: os.mkdir(os.path.join(s, name)))

    def test_cut_run_refuses_a_fifo(self):
        """<state>/cut.json as a FIFO, a symlink (to a FIFO or a regular file) or a folder: ONE NOT CHECKED line, then the same slot line as for a missing file; the exit code stays 0"""
        for i, make in enumerate(self._kinds("cut.json")):
            st = self.p("st%d" % i)
            os.mkdir(st)
            make(st)
            self.assertEqual(self._cut(st), "2\nNOT CHECKED: cut.json is not a regular file\n" + self.NEVER)

    def test_cut_run_cutpending_refuses_a_fifo(self):
        name = "cutpending.2026-01-04-12.abc"
        for i, make in enumerate(self._kinds(name)):
            st = self.p("sp%d" % i)
            os.mkdir(st)
            make(st)
            self.assertEqual(self._cut(st), "2\nNOT CHECKED: %s is not a regular file\n" % name + self.NEVER)

    def test_cut_run_cut_version_refuses_a_fifo(self):
        """<state>/cut.version as a FIFO, a symlink or a folder: ONE NOT CHECKED line, then the command without --version"""
        want = "NOT CHECKED: cut.version is not a regular file\npy ['--no-send', '--state', '%s', '--min', '1']\n"
        for i, make in enumerate(self._kinds("cut.version")):
            st = self.p("sv%d" % i)
            os.mkdir(st)
            make(st)
            r, secs = self.run_py(["-c", VERSION_HARNESS, st], "cut_run cut.version")
            self.assertLess(secs, LIMIT)
            self.assertEqual((r.stdout, r.stderr), (want % st, ""), i)

    def test_open_regular_race_refuses_a_fifo(self):
        """RACE: the file is regular when it is checked and a FIFO when it is opened (lstat answers for a regular file): the one open (O_NONBLOCK, then fstat) refuses it at once, in every tool"""
        for tool in ("rework_extra", "rework_tick", "shadow_daily", "stage_renumber", "cut_run"):
            code = RACE_HARNESS % TOOLS
            r, secs = self.run_py(["-c", code, tool, self.good, self.fifo], tool)
            self.assertLess(secs, LIMIT, tool)
            self.assertEqual((r.stdout, r.stderr), ("refused: fifo is not a regular file\n", ""), tool)

    def test_cut_run_valid_files_unchanged(self):
        st = self._state()
        self.assertEqual(self._cut(st), "2\n" + self.NEVER)
        self.write(os.path.join(st, "cut.json"), json.dumps({"when": "2026-01-05T08:00:00+00:00"}))
        self.assertEqual(self._cut(st), "0\nCUT SLOT 2026-01-05-12: started\n")
        self.write(os.path.join(st, "cutpending.2026-01-04-12.abc"), "why")
        self.assertEqual(self._cut(st), "0\nCUT ALERT retry for slot 2026-01-04-12: sent\nCUT SLOT 2026-01-05-12: started\n")
        self.assertFalse(os.path.exists(os.path.join(st, "cutpending.2026-01-04-12.abc")))


if __name__ == "__main__":
    unittest.main()
