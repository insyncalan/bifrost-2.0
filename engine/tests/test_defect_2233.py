"""Row 2233: the sweep readers fail closed on a row without a valid entered and on an unmarked events file (the LIMIT of row 2168 is gone), and the fixtures carry both.
The three readers: tools/sweep_tick.py (rows and the events file), engine/bifrost/sweep_runner.py (the tickets it is handed) and the build progress reader
(engine/bifrost/build_progress.build_progress_data for rows, tools/build_results.py for the events file). The marker is the one rows 2168 and 2207 already write: the keys
`entered` and `written` of an events file entry (tools/sweep_events.py: entries = dict(e, entered=e["ts"], written=stamp)); the row field is `entered` (kv_ledger.KVLedger.move, row 2207).
Stubs and tmp dirs only; no live file."""
import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))
sys.path.insert(0, str(HERE))
import sweep_tick  # noqa: E402
import build_results  # noqa: E402
from bifrost import build_progress, kv_ledger, sweep_runner  # noqa: E402
import test_defect_2207 as w2207  # noqa: E402
import test_g11_sweep_tick as st  # noqa: E402
import test_g11_v1_n3a_build_results as n3a  # noqa: E402

NOW = 1_000_000
H = 3600
SW = sweep_runner.load()
BAD = {"missing": None, "text": "5", "bool": True, "negative": -1, "future": NOW + 1}


def bad_row(stage, bad):
    r = {"stage": stage, "stage_numbering": 2, "title": "t"}
    if bad != "missing":
        r["entered"] = BAD[bad]
    return r


class Readers(unittest.TestCase):
    def test_a_row_without_a_valid_entered_is_not_checked_in_every_reader(self):
        seen = 0
        for name in BAD:
            with self.subTest(name):
                # reader 1: sweep_tick
                rows = {"7": bad_row(2, name), "8": dict(bad_row(2, "missing"), entered=NOW - 100)}
                ev = {"7": [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW - H, "entered": NOW - H, "written": NOW - H}]}
                tk, notes = sweep_tick.tickets_from_rows(rows, ev, now=NOW, require_entered=True)
                self.assertEqual(list(tk), ["8"])
                self.assertEqual([n for n in notes if "ticket 7:" in n and n.startswith("NOT CHECKED") and "no clock" in n].__len__(), 1, notes)
                seen += 1
                # reader 2: sweep_runner (a ticket handed to it with the bad value)
                t = {"stage": 2, "events": [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW - H}]}
                if name != "missing":
                    t["entered"] = BAD[name]
                calls = []
                rep = sweep_runner.run({"7": t}, NOW, lambda n, x: calls.append(x) or {}, lambda n, x, d: True, writer=None)
                self.assertEqual((rep["visits"], rep["items"], rep["writes"], calls), ([], [], [], []))
                self.assertEqual(len(rep["not_checked"]), 1)
                self.assertEqual(rep["not_checked"][0]["ticket"], "7")
                self.assertIn("entered", rep["not_checked"][0]["why"])
                seen += 1
                # reader 3: the build progress reader
                good = {"ticket": 1, "branch": "b", "pr": 1, "entered": 1, "plus": 3, "minus": 0}
                bad = dict(good, ticket=2, branch="c")
                bad.pop("entered") if name == "missing" else bad.update(entered=BAD[name])
                self.assertEqual(build_progress.build_progress_data([good, bad], now=NOW), {1: "fresh", 2: "not_checked"})
                seen += 1
        self.assertEqual(seen, 15)      # 3 readers x 5 bad values

    def test_a_good_entered_is_still_read(self):
        tk, notes = sweep_tick.tickets_from_rows({"1": bad_row(2, "missing") | {"entered": 0}}, None, now=NOW, require_entered=True)
        self.assertEqual((list(tk), notes), (["1"], []))
        rep = sweep_runner.run({"1": {"stage": 2, "events": [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW - H}], "entered": 0}}, NOW, lambda n, x: {}, lambda n, x, d: True)
        self.assertEqual((rep["visits"], rep["not_checked"]), (["1"], []))


class Files(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name

    def put(self, text, name="events.json"):
        p = os.path.join(self.dir, name)
        with open(p, "w") as f:
            f.write(text if isinstance(text, str) else json.dumps(text))
        return p

    def test_an_unmarked_file_is_not_checked_in_every_reader(self):
        bare = [{"ticket": "1", "event": "BUILD_EXIT_CHECKED", "ts": NOW - 3 * H}, {"ticket": "2", "event": "BUILD_EXIT_CHECKED", "ts": NOW - 3 * H}]
        marked = [dict(e, entered=e["ts"], written=NOW - H) for e in bare]
        # the loader both readers share
        got, why = sweep_tick.events_from_file(self.put(bare))
        self.assertEqual(got, {})
        self.assertEqual(len(why), 1)
        self.assertIn("unmarked file", why[0])
        got, why = sweep_tick.events_from_file(self.put(marked))
        self.assertEqual((sorted(got), why), (["1", "2"], []))
        # reader 1: sweep_tick main
        for text, expect_rows in ((bare, 0), (marked, 2)):
            kv = st.Stub({"1": st.row(3), "2": st.row(3)})
            lines = []
            rc = sweep_tick.main(["--state-dir", self.dir, "--events", self.put(text)], opener=lambda by: kv, out=lines.append, now=NOW, env={}, gather=lambda n, t: {"x": 1}, verify=lambda n, t, d: True)
            self.assertEqual(len([l for l in lines if l.startswith("sweep 1 stage") or l.startswith("sweep 2 stage")]), expect_rows, lines)
            if not expect_rows:
                self.assertEqual(rc, 2)
                self.assertTrue(any(l.startswith("NOT CHECKED: --events") and "unmarked file" in l for l in lines), lines)
        # reader 2 and 3: the build results tool, the file reader of the build progress
        for text, want in ((bare, 0), (marked, 1)):
            lines = []
            hist = os.path.join(self.dir, "h.json")
            rows = {"10": n3a.row()}
            ev = [dict(e, ticket="10", event="BUILD_ENTRY_CHECKED", ts=n3a.SINCE) for e in (text[0],)]
            ev = [dict(ev[0], entered=n3a.SINCE, written=n3a.SINCE)] if want else [ev[0]]
            self.put(ev, "ev2.json")
            self.put({"10": n3a.BODY}, "bodies.json")
            rc = build_results.main(["--events", os.path.join(self.dir, "ev2.json"), "--bodies", os.path.join(self.dir, "bodies.json"), "--runs", self.dir], reader=lambda: (rows, []), clock=lambda: n3a.SINCE + 10, out=lines.append)
            if not want:
                self.assertEqual(rc, 2)
                self.assertTrue(any("unmarked file" in l for l in lines), lines)
                self.assertFalse([l for l in lines if "entries=1" in l], lines)
        # sweep_runner and build_progress_data open no file: they get tickets and rows, which the two loaders above hand over (named in the PR body)


class Hostile(unittest.TestCase):
    def test_hostile_rows_and_files_are_not_checked_without_a_crash(self):
        deep = []
        for _ in range(100000):
            deep = [deep]
        values = [5, "x", None, [], {"entered": 1}, True]
        n = 0
        for v in values:      # rows that are not dicts
            tk, notes = sweep_tick.tickets_from_rows({"1": v}, None, now=NOW, require_entered=True)
            self.assertEqual((tk, len(notes)), ({}, 1))
            n += 1
        for v in ([1, 2], deep, {"a": 1}, 1e30, float("nan"), 10 ** 400):      # entered as a list, 100000 deep, a dict, a float, nan, a huge int
            tk, notes = sweep_tick.tickets_from_rows({"1": dict(bad_row(2, "missing"), entered=v)}, None, now=NOW, require_entered=True)
            self.assertEqual((tk, len(notes)), ({}, 1))
            rep = sweep_runner.run({"1": {"stage": 2, "events": [], "entered": v}}, NOW, lambda a, b: {})
            self.assertEqual((rep["visits"], len(rep["not_checked"])), ([], 1))
            self.assertEqual(build_progress.build_progress_data([{"ticket": 1, "branch": "b", "entered": v, "plus": 1, "minus": 0}], now=NOW), {1: "not_checked"})
        n += 1
        # a marker of the wrong type, a symlink, an unreadable file (a directory)
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d, True)
        real = os.path.join(d, "real.json")
        marked = [{"ticket": "1", "event": "BUILD_EXIT_CHECKED", "ts": 5, "entered": 5, "written": 5}]
        Path(real).write_text(json.dumps(marked))
        link = os.path.join(d, "link.json")
        os.symlink(real, link)
        wrong = os.path.join(d, "wrong.json")
        Path(wrong).write_text(json.dumps([{"ticket": "1", "event": "BUILD_EXIT_CHECKED", "ts": 5, "entered": "5", "written": [1]}]))
        directory = os.path.join(d, "dir.json")
        os.mkdir(directory)
        for path in (link, directory):
            got, why = sweep_tick.events_from_file(path)
            self.assertEqual((got, len(why)), ({}, 1), path)
            n += 1
        got, why = sweep_tick.events_from_file(wrong)
        tk, notes = sweep_tick.tickets_from_rows({"1": dict(bad_row(2, "missing"), entered=1)}, got, now=NOW, require_entered=True)
        self.assertEqual(tk["1"]["events"], [])
        self.assertTrue(any("ticket 1:" in x and "no usable entered and written" in x for x in notes), notes)
        n += 1
        # through main: exit 2, a line, no traceback
        for path in (link, directory, wrong):
            kv = st.Stub({"1": st.row(3)})
            lines = []
            rc = sweep_tick.main(["--state-dir", d, "--events", path], opener=lambda by: kv, out=lines.append, now=NOW, env={}, gather=lambda a, b: {"x": 1}, verify=lambda a, b, c: True)
            self.assertEqual(rc, 2, path)
            self.assertFalse([l for l in lines if l.startswith("sweep 1 stage")], lines)
            self.assertFalse([l for l in lines if "Traceback" in l], lines)
            n += 1
        self.assertEqual(n, 6 + 1 + 2 + 1 + 3)      # 6 hostile row values, then the 6 hostile entered values, then the hostile files


class Migration(unittest.TestCase):
    ROW_FILES = ("test_g11_sweep_tick", "test_g11_v1_n2b_sweep_readers", "test_g11_v1_n2c_sweep_readers", "test_g11_v1_n3a_build_results", "test_g11_v1_sweep_flag_sender", "test_g11_v1_sweep_wiring",
                 "test_sweep_readers_live", "test_g11_v1_n2a_sweep_events")
    FILE_FILES = ("test_g11_v1_n2b_sweep_readers", "test_g11_v1_n2c_sweep_readers", "test_g11_v1_n3a_build_results", "test_g11_v1_sweep_flag_sender", "test_g11_v1_sweep_wiring", "test_sweep_readers_live",
                  "test_defect_2128", "test_defect_2129", "test_defect_2153", "test_defect_2167", "test_g11_sweep_tick", "test_g11_v1_red_marker_sender")
    EV = re.compile(r'\{(?:"ticket": [^,{}]+, )?"event": [^{}]*?, "ts": [^{}]+?\}')

    def test_every_fixture_row_has_entered_and_every_file_the_marker(self):
        rows = events = 0
        for m in self.ROW_FILES:
            for i, line in enumerate((HERE / (m + ".py")).read_text().split("\n"), 1):
                if '"stage_numbering": 2' in line and '"stage": 1, "stage_numbering": 2' not in line.split('"entered"')[0] or '"stage_numbering": 2}' in line:
                    self.assertIn('"entered"', line, "%s:%d row fixture without entered" % (m, i))
                    rows += 1
        for m in self.FILE_FILES:
            for i, line in enumerate((HERE / (m + ".py")).read_text().split("\n"), 1):
                for hit in self.EV.findall(line):
                    if '"stage": ' in line and '"events": [' in line:
                        continue      # a ticket handed straight to the runner: it reads no file, the marker is not its input
                    self.assertTrue('"entered"' in hit and '"written"' in hit, "%s:%d event fixture without the marker: %s" % (m, i, hit))
                    events += 1
        self.assertGreaterEqual(rows, 15)
        self.assertGreaterEqual(events, 30)

    def changed(self):
        env = dict(os.environ, GIT_CONFIG_COUNT="0")
        if subprocess.run(["git", "rev-parse", "--verify", "-q", "origin/main"], cwd=ROOT, env=env, capture_output=True).returncode != 0:
            return None
        base = subprocess.run(["git", "merge-base", "HEAD", "origin/main"], cwd=ROOT, env=env, capture_output=True, text=True).stdout.strip()      # origin/main may have moved on since the branch was cut
        out = subprocess.run(["git", "diff", "-U0", base, "--", "engine/tests"], cwd=ROOT, env=env, capture_output=True, text=True).stdout
        files, cur = {}, None
        for ln in out.split("\n"):
            if ln.startswith("+++ b/"):
                cur = ln[6:]
                files[cur] = ([], [])
            elif cur and ln.startswith("-") and not ln.startswith("---"):
                files[cur][0].append(ln[1:])
            elif cur and ln.startswith("+") and not ln.startswith("+++"):
                files[cur][1].append(ln[1:])
        return files

    @staticmethod
    def norm(line):
        line = re.sub(r', "(entered|written)": [^,{}]*?(?=[,}])', "", line)      # the added fields
        return re.sub(r'\s+', " ", re.sub(r'"entered": [^,{}]*?(, |(?=\}))', "", line)).strip()

    # tests that asserted the old lenient behaviour, rewritten to assert NOT CHECKED (named in the PR body)
    REWRITTEN = ("test_defect_2168.py", "test_g11_sweep_tick.py", "test_g11_v1_n3a_build_results.py", "test_g11_v1_n2a_sweep_events.py")

    REWRITTEN_COUNT = {"test_defect_2168.py": (7, 10), "test_g11_sweep_tick.py": (3, 10), "test_g11_v1_n3a_build_results.py": (2, 4), "test_g11_v1_n2a_sweep_events.py": (1, 1)}      # (assert lines removed, added) against the merge base

    # how many `"entered"` fields each migrated module carries after the migration (on main each is lower: the migration adds them)
    ENTERED = {"test_c1_intake_gather": 1, "test_defect_2128": 3, "test_defect_2129": 1, "test_defect_2134": 1, "test_defect_2153": 2, "test_defect_2167": 1, "test_defect_2168": 11, "test_g11_controls_drivers": 4,
               "test_g11_sweep_tick": 12, "test_g11_v1_n2a_sweep_events": 2, "test_g11_v1_n2b_sweep_readers": 15, "test_g11_v1_n2c_sweep_readers": 13, "test_g11_v1_n3a_build_results": 17,
               "test_g11_v1_red_marker_sender": 7, "test_g11_v1_sweep_flag_sender": 5, "test_g11_v1_sweep_flags": 2, "test_g11_v1_sweep_wiring": 8, "test_p2_build_progress_data": 1, "test_p2_sweep_runner": 2,
               "test_p3_qa_sendback": 1, "test_sweep_readers_live": 8, "test_defect_2128_junit": 2}

    # row 2166: the tick now reads closed-by-hand.jsonl, so the state dir lists it. These 6 state-dir listing asserts (normalized) are the ONLY asserts a later change may remove, each with an added line that names the file.
    LISTING_HUNKS = ('self.assertEqual(os.listdir(self.sd), ["sweep-tick.lock"])',
                     'self.assertEqual(sorted(os.listdir(self.sd)), ["sweep-tick.lock", "sweep-tick.off"]) # the lock file is made by flock',
                     'self.assertEqual((opened, os.listdir(self.sd)), ([], []))',
                     'self.assertEqual(sorted(os.listdir(self.sd)), ["cut.json", "sweep-tick.lock"])',
                     'self.assertEqual(os.listdir(self.sub), ["sweep-tick.lock"]) # no file opened or made')

    # row 2288: the one assert whose expected words changed (an absent PR run folder now says "no run started on that head"); its replacement must carry those words
    ROW_2288_HUNKS = ('self.assertIn("NOT CHECKED: ticket 10: no junit.xml in the QA run folder %s-%s" % (PR, H8), out)',)

    def check_only_listing_hunks(self, files):
        removed = 0
        for f, (old, new) in files.items():
            if not f.endswith(".py") or f.endswith("test_defect_2233.py") or os.path.basename(f)[:-3] not in self.ENTERED:      # only the 22 migrated files are checked here (18 plain + 4 rewritten): any other test file is not row 2233's to guard
                continue
            for o in old:
                if "assert" in o and self.norm(o) in self.ROW_2288_HUNKS:
                    self.assertTrue(any("no run started on that head" in n for n in new), "%s: the row 2288 assert was not replaced by one that names the new words" % f)
                    continue
                if "assert" in o and ("was not read" in o or "no verdict for" in o):      # row 2326: an unread-line assert keeps its words and gains the reason after them; its replacement must still carry them
                    self.assertTrue(any("was not read" in n or "no verdict for" in n for n in new), "%s: the row 2326 assert was not replaced by one that names the unread line: %s" % (f, o.strip()))
                    continue
                if "assert" in o:
                    self.assertIn(self.norm(o), self.LISTING_HUNKS, "%s: an assert was removed that is not one of the state-dir listing asserts of row 2166: %s" % (f, o.strip()))
                    self.assertTrue(any("closed-by-hand.jsonl" in n and "listdir" in n for n in new), "%s: the listing assert was not replaced by one that names closed-by-hand.jsonl: %s" % (f, o.strip()))
                    removed += 1
        self.assertLessEqual(removed, 6)      # exactly the 6 listing hunks of row 2166 and no more

    def test_the_migration_adds_fields_and_removes_no_assert(self):
        for m, n in self.ENTERED.items():
            self.assertGreaterEqual((HERE / (m + ".py")).read_text().count('"entered"'), n, m)      # the migration is there
        files = self.changed()
        if files and not all(any(os.path.basename(f) == r for f in files) for r in self.REWRITTEN):      # row 2166: a diff that does not carry the whole migration (all 4 rewritten files) is a later change: in the 22 migrated files it may remove only the 6 state-dir listing asserts it names
            self.check_only_listing_hunks(files)
            return
        if not files:      # no origin/main ref (None), an empty diff (a push to main: HEAD is origin/main) or a diff that does not carry the row 2233 migration (a later change): the migration diff cannot be read here, the field counts above still hold
            return
        checked = 0
        for f, (old, new) in files.items():
            if not f.endswith(".py") or f.endswith("test_defect_2233.py"):
                continue
            if os.path.basename(f) in self.REWRITTEN:
                continue
            newn = [self.norm(x) for x in new]
            for o in old:
                if "assert" in o:
                    self.assertIn(self.norm(o), newn, "%s: an assert changed beyond entered and the marker: %s" % (f, o.strip()))
                    checked += 1
        self.assertEqual(checked, 0)      # the 18 files not rewritten lose no assert line at all: their old asserts are all kept (checked counts the removed assert lines, there are none)
        plain = [f for f in files if f.endswith(".py") and not f.endswith("test_defect_2233.py") and os.path.basename(f) not in self.REWRITTEN]
        self.assertEqual(len(plain), 18, plain)      # 22 migrated files minus the 4 rewritten ones: the loop above really ran over them
        # the 4 rewritten files: the removed and the added assert lines are counted exactly (13 removed, 25 added: 12 of the 13 are the rewritten asserts named in the PR body, 1 is a one-for-one call edit in test_g11_v1_n2a_sweep_events)
        for f, (old, new) in files.items():
            if os.path.basename(f) in self.REWRITTEN:
                want = self.REWRITTEN_COUNT[os.path.basename(f)]
                self.assertEqual((sum("assert" in x for x in old), sum("assert" in x for x in new)), want, f)


class Writes(unittest.TestCase):
    def test_a_failed_write_keeps_the_old_state(self):
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d, True)
        state = os.path.join(d, "sweep.json")
        Path(state).write_text("{}")
        before = Path(state).read_bytes()
        kv = st.Stub({"1": st.row(2, entered=NOW - 10)})
        w = sweep_tick.Writer(kv, state, {"1": 5}, allowed=frozenset({"act:baseline"}))
        item = {"ticket": "1", "act": "baseline"}
        with mock.patch("os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                w.write(item)
        self.assertEqual(Path(state).read_bytes(), before)      # 0 bytes changed
        self.assertEqual(sorted(os.listdir(d)), ["sweep.json"])      # no half file
        self.assertEqual(w.done, {})
        # the runner lists it NOT CHECKED
        class Boom:
            def write(self, x):
                raise OSError("disk full")
        t = {"1": {"stage": 2, "events": [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW - 5 * H}], "entered": NOW - 5 * H}}
        rep = sweep_runner.run(t, NOW, lambda n, x: {}, lambda n, x, dd: True, writer=Boom(), live=True)
        self.assertTrue(rep["writes"])
        self.assertTrue([n for n in rep["not_checked"] if "failed" in n["why"]], rep["not_checked"])


class Order(unittest.TestCase):
    def test_the_readers_pass_on_rows_written_by_the_2207_writer(self):
        k, g = w2207.kvl_of(w2207.row(1), clock=w2207.T1)
        r = k.move("1", "2", "t", "why", apply=True)      # the real KVLedger.move on a fake bucket and guard: the 2207 writer
        self.assertTrue(r["applied"])
        stored = g.writes[0][1]
        self.assertEqual(stored["entered"], w2207.T1)
        now = w2207.T1 + 5 * H
        tk, notes = sweep_tick.tickets_from_rows({"1": stored}, {"1": [{"event": "BUILD_ENTRY_CHECKED", "ts": w2207.T1, "entered": w2207.T1, "written": w2207.T1 + 1}]}, now=now, require_entered=True)
        self.assertEqual((list(tk), notes), (["1"], []))
        rep = sweep_runner.run(tk, now, lambda n, x: {}, lambda n, x, d: True)
        self.assertEqual((rep["visits"], rep["not_checked"]), (["1"], []))
        self.assertEqual(build_progress.build_progress_data([{"ticket": 1, "branch": "b", "entered": stored["entered"], "plus": 2, "minus": 0}], now=now), {1: "fresh"})
        # the flip of row 2198 is not made here: the tool is dry by default and still needs --apply --state
        kv = st.Stub({"1": stored})
        lines = []
        with tempfile.TemporaryDirectory() as d:
            sweep_tick.main(["--state-dir", d], opener=lambda by: kv, out=lines.append, now=now, env={}, gather=lambda n, t: {"x": 1}, verify=lambda n, t, dd: True)
        self.assertEqual(kv.guard.calls, [])


if __name__ == "__main__":
    unittest.main()
