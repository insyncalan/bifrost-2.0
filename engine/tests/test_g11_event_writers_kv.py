"""Row 2031 (G11, V3 gap): tools/event_writers_tick.py --kv writes BUILD_ROUND_LIMIT_HIT and QA_TIMEOUT as typed records on ENGINE_EVENTS.event.<ticket> (msg id event-writers:<sid>), read from the KV rows and the stage moves of ENGINE_EVENTS.
Fake rows and a fake stream; no KV, no JetStream, no GitHub, no wo.py, no crontab, no real clock (the clock and the QA hour are injected)."""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import event_writers_tick as ewt  # noqa: E402
from bifrost import db, stage_events  # noqa: E402

NOW = 20000
HOURS = 3
T_ROUND, T_QA, T_FEW, T_NEW = "10", "20", "30", "40"
SWITCH = "REFUSED: --apply needs --live-file FILE and that file must exist"
R_APPLY = "REFUSED: --db --apply writes no sqlite ledger; use --kv"
R_BOTH = "REFUSED: --kv and --db together"


def ev(t, frm, to, ts, rev):
    return {"ticket": t, "from": frm, "to": to, "ts": ts, "actor": "kv-guard", "role": "Builder", "basis": "ledger write rev %d" % rev, "pr": None, "source_rev": rev}


def trail():
    """T_ROUND: Build, three QA_FAILED moves (3 -> 2) in the current cycle; T_QA: at QA since ts 2000; T_FEW: Build, two failed rounds; T_NEW: three failed rounds, then a return from rework (4 -> 2) starts a new cycle with none"""
    out = []
    for t in (T_ROUND, T_FEW, T_NEW):
        out += [ev(t, None, 1, 900, 1), ev(t, 1, 2, 1000, 2)]
    rev = 3
    for t, n in ((T_ROUND, 3), (T_FEW, 2), (T_NEW, 3)):
        for i in range(n):
            out += [ev(t, 2, 3, 1100 + 200 * i, rev), ev(t, 3, 2, 1200 + 200 * i, rev + 1)]
            rev += 2
    out += [ev(T_NEW, 2, 3, 3000, 90), ev(T_NEW, 3, 4, 3100, 91), ev(T_NEW, 4, 2, 3200, 92)]
    out += [ev(T_QA, None, 1, 900, 1), ev(T_QA, 1, 2, 1000, 2), ev(T_QA, 2, 3, 2000, 3)]
    return out


ROWS = {T_ROUND: {"stage": 2, "stage_numbering": 2}, T_QA: {"stage": 3, "stage_numbering": 2, "sub_state": "qa"}, T_FEW: {"stage": 2, "stage_numbering": 2}, T_NEW: {"stage": 2, "stage_numbering": 2}}


class Store:
    """a fake ENGINE_EVENTS stream: append(subject, payload, msg_id) -> True / False when the msg id is held; read_all() -> [(subject, payload)]"""
    def __init__(self, events=(), fail_append=False, fail_read=False):
        self.msgs = [(stage_events.SUBJECT % e["ticket"], json.dumps(e, sort_keys=True).encode()) for e in events]
        self.ids, self.appended, self.fail_append, self.fail_read = set(), [], fail_append, fail_read

    def read_all(self):
        if self.fail_read:
            raise OSError("down")
        return list(self.msgs)

    def append(self, subject, payload, msg_id):
        if self.fail_append:
            raise OSError("refused")
        if msg_id in self.ids:
            return False
        self.ids.add(msg_id)
        self.appended.append((subject, json.loads(payload), msg_id))
        self.msgs.append((subject, payload))
        return True


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.switch = os.path.join(self.dir, "live")
        open(self.switch, "w").close()
        self.store = Store(trail())
        self.out = []

    def run_main(self, *argv, rows=None, store=None):
        self.out = []
        st = store or self.store
        return ewt.main(list(argv), out=self.out.append, now=NOW, hours=HOURS, source=lambda: (ROWS if rows is None else rows, [], st))

    def live(self):
        return self.run_main("--kv", "--apply", "--live-file", self.switch)


class Kv(Base):
    def test_kv_mode_writes_the_event_to_the_kv_trail(self):
        self.assertEqual(self.live(), 0, self.out)
        got = {s: (p, i) for s, p, i in self.store.appended}
        self.assertEqual(sorted(got), ["ENGINE_EVENTS.event." + T_ROUND, "ENGINE_EVENTS.event." + T_QA])
        p, i = got["ENGINE_EVENTS.event." + T_ROUND]
        self.assertEqual(i, "event-writers:round-limit:10:c2:3")
        self.assertEqual((p["ticket"], p["event"], p["basis"], p["ts"], p["source"], p["source_id"]), (T_ROUND, {"type": "BUILD_ROUND_LIMIT_HIT", "limit": 3}, "event_writers_tick", 1600, "event-writers", "round-limit:10:c2:3"))
        p, i = got["ENGINE_EVENTS.event." + T_QA]
        self.assertEqual(i, "event-writers:qa-timeout:20:2000")
        self.assertEqual((p["event"], p["basis"], p["ts"]), ({"type": "QA_TIMEOUT", "wait_s": 3 * 3600}, "event_writers_tick", 2000 + 3 * 3600))
        self.assertEqual(self.out, ["wrote BUILD_ROUND_LIMIT_HIT 10", "wrote QA_TIMEOUT 20", "event_writers_tick live=1 round_limit=1 qa_timeout=1 not_written=0"])

    def test_a_rerun_is_a_duplicate_and_writes_nothing(self):
        self.assertEqual(self.live(), 0)
        n = len(self.store.appended)
        self.assertEqual(self.live(), 0, self.out)
        self.assertEqual(len(self.store.appended), n)
        self.assertEqual(self.out, ["event_writers_tick live=1 round_limit=0 qa_timeout=0 not_written=0"])
        self.store.ids.clear()
        self.store.msgs = [m for m in self.store.msgs if ".event." not in m[0]]
        self.assertEqual(self.live(), 0)
        self.assertEqual(len(self.store.appended), 2 * n)

    def test_the_round_limit_counts_qa_failed_moves_of_the_current_cycle_only(self):
        self.assertEqual(self.live(), 0)
        self.assertEqual(sorted(i for _, _, i in self.store.appended if "round-limit" in i), ["event-writers:round-limit:10:c2:3"])
        self.assertEqual(self.run_main("--kv", rows={T_FEW: {"stage": 2, "stage_numbering": 2}}), 0)
        self.assertEqual(self.out, ["event_writers_tick live=0 round_limit=0 qa_timeout=0 not_written=0"])

    def test_qa_timeout_is_not_due_before_the_hours(self):
        self.out = []
        rc = ewt.main(["--kv"], out=self.out.append, now=2000 + 3 * 3600 - 1, hours=HOURS, source=lambda: ({T_QA: ROWS[T_QA]}, [], self.store))
        self.assertEqual((rc, self.out), (0, ["event_writers_tick live=0 round_limit=0 qa_timeout=0 not_written=0"]))
        rc = ewt.main(["--kv"], out=self.out.append, now=2000 + 3 * 3600, hours=HOURS, source=lambda: ({T_QA: ROWS[T_QA]}, [], self.store))
        self.assertEqual(self.out[-2:], ["would write QA_TIMEOUT 20", "event_writers_tick live=0 round_limit=0 qa_timeout=1 not_written=0"])

    def test_apply_needs_the_switch_file(self):
        self.assertEqual(self.run_main("--kv", "--apply"), 2)
        self.assertEqual(self.out, [SWITCH])
        self.assertEqual(self.run_main("--kv", "--apply", "--live-file", os.path.join(self.dir, "nope")), 2)
        self.assertEqual(self.store.appended, [])

    def test_a_failed_read_or_write_is_not_checked_never_a_pass(self):
        bad = Store(trail(), fail_read=True)
        self.assertEqual(self.run_main("--kv", store=bad), 2)
        self.assertTrue(self.out[0].startswith("NOT CHECKED: "), self.out)
        bad = Store(trail(), fail_append=True)
        self.assertEqual(self.run_main("--kv", "--apply", "--live-file", self.switch, store=bad), 2)
        self.assertEqual(self.out[-1], "event_writers_tick live=1 round_limit=0 qa_timeout=0 not_written=2")
        self.assertTrue(all(l.startswith("NOT CHECKED: ") for l in self.out[:-1]) and len(self.out) == 3, self.out)
        junk = Store(trail())
        junk.msgs.append((stage_events.SUBJECT % "9", b"not json"))
        self.assertEqual(self.run_main("--kv", store=junk), 2)
        self.assertTrue(self.out[0].startswith("NOT CHECKED: "), self.out)

    def test_a_row_that_cannot_be_read_is_listed_and_the_others_still_run(self):
        self.out = []
        rc = ewt.main(["--kv"], out=self.out.append, now=NOW, hours=HOURS, source=lambda: (ROWS, ["NOT CHECKED: read of ticket 7 failed: OSError"], self.store))
        self.assertEqual(rc, 2)
        self.assertEqual(self.out[0], "NOT CHECKED: read of ticket 7 failed: OSError")
        self.assertIn("would write BUILD_ROUND_LIMIT_HIT 10", self.out)

    def test_the_live_source_that_is_not_reachable_is_not_checked(self):
        self.out = []
        rc = ewt.main(["--kv"], out=self.out.append, now=NOW, hours=HOURS, source=lambda: (_ for _ in ()).throw(ewt.kv_ledger.NotChecked("NOT CHECKED: live KV not reachable: x")))
        self.assertEqual((rc, self.out), (2, ["NOT CHECKED: live KV not reachable: x"]))


class Feed(Base):
    """Cap READ CHANGES on #844: a typed record on ENGINE_EVENTS.event.* must not make the readers of the stage log say NOT CHECKED"""
    def typed(self):
        self.assertEqual(self.live(), 0, self.out)
        self.assertTrue(self.store.appended)
        return self.store

    def test_read_events_skips_the_typed_records(self):
        evs, why = stage_events.read_events(self.typed())
        self.assertIsNone(why)
        self.assertEqual(len(evs), len(trail()))
        self.assertTrue(all(e["ticket"] and "from" in e for e in evs))
        want, _ = stage_events.read_events(Store(trail()))
        self.assertEqual(evs, want)

    def test_a_junk_line_on_a_stage_subject_is_still_not_checked(self):
        st = self.typed()
        st.msgs.append((stage_events.SUBJECT % "9", b"not json"))
        evs, why = stage_events.read_events(st)
        self.assertIsNone(evs)
        self.assertEqual(why, "a stored line is not JSON")
        st = Store(trail())
        st.msgs.append(("ENGINE_EVENTS.event.9", b"not json"))
        evs, why = stage_events.read_events(st)
        self.assertIsNone(why)
        self.assertEqual(len(evs), len(trail()))

    def test_sweep_events_still_runs_with_typed_records_in_the_stream(self):
        import sweep_events
        st = self.typed()
        out_path = os.path.join(self.dir, "sweep-events.json")
        lines = []

        class KV:
            failed = []

            def rows(self):
                return dict(ROWS)

            def failed_lines(self):
                return []

            def close(self):
                pass
        rc = sweep_events.main(["--out", out_path], out=lines.append, opener=lambda by: KV(), reader=lambda: st)
        self.assertEqual(rc, 0, lines)
        self.assertFalse([l for l in lines if "NOT CHECKED" in l], lines)
        self.assertFalse(os.path.exists(out_path), "dry: no file")


class Sqlite(Base):
    def test_the_sqlite_ledger_is_not_written(self):
        path = os.path.join(self.dir, "LEDGER.db")
        db.migrate(db.connect(path)).close()
        before = hashlib.sha256(open(path, "rb").read()).hexdigest()
        self.assertEqual(self.run_main("--db", path, "--apply", "--live-file", self.switch), 2)
        self.assertEqual(self.out, [R_APPLY])
        self.assertEqual(self.run_main("--kv", "--db", path), 2)
        self.assertEqual(self.out, [R_BOTH])
        self.assertEqual(self.run_main("--db", path, "--kv", "--apply", "--live-file", self.switch), 2)
        self.assertEqual(self.out, [R_BOTH])
        self.assertEqual(self.run_main("--db", path), 0, self.out)
        self.assertEqual(hashlib.sha256(open(path, "rb").read()).hexdigest(), before)
        self.assertEqual(sorted(os.listdir(self.dir)), ["LEDGER.db", "live"])
        self.assertEqual(self.store.appended, [])

    def test_a_kv_run_makes_no_sqlite_file_and_needs_no_db(self):
        self.assertEqual(self.live(), 0)
        self.assertEqual(sorted(os.listdir(self.dir)), ["live"])
        self.assertEqual(self.run_main(), 2)
        self.assertEqual(self.out, ["REFUSED: needs --kv or --db LEDGER"])


class Dry(Base):
    def test_dry_writes_nothing(self):
        self.assertEqual(self.run_main("--kv"), 0, self.out)
        self.assertEqual(self.store.appended, [])
        self.assertEqual(self.out, ["would write BUILD_ROUND_LIMIT_HIT 10", "would write QA_TIMEOUT 20", "event_writers_tick live=0 round_limit=1 qa_timeout=1 not_written=0"])
        self.assertEqual(sorted(os.listdir(self.dir)), ["live"])


class Doc(unittest.TestCase):
    def test_the_doc_says_kv_and_the_round_limit_limit(self):
        doc = open(os.path.join(ROOT, "docs", "event-writers-tick-install.md"), encoding="utf-8").read()
        self.assertNotIn("There is no `--kv` flag", doc)
        for s in ("--kv", "ENGINE_EVENTS.event.", "event-writers:", "`QA_FAILED` moves", R_APPLY, R_BOTH):
            self.assertIn(s, doc, s)


class DueEventsGuard(Base):
    """Row 2037: the due list is built inside the NOT CHECKED handler, completely before the first write"""
    def one_line(self, rows, *argv):
        self.store, self.out = Store(trail()), []
        rc = ewt.main(["--kv"] + list(argv), out=self.out.append, now=NOW, hours=HOURS, source=lambda: (rows, [], self.store))
        self.assertEqual(rc, 2, (rows, argv, self.out))
        self.assertEqual(len(self.out), 1, self.out)
        self.assertTrue(self.out[0].startswith("NOT CHECKED: "), self.out)
        self.assertNotIn("Traceback", self.out[0])
        self.assertEqual(self.store.appended, [])

    def test_rows_none_is_not_checked(self):
        self.one_line(None)
        self.one_line(None, "--apply", "--live-file", self.switch)
        self.assertIn("NoneType", self.out[0])

    def test_rows_list_is_not_checked(self):
        for bad in ([], [ROWS[T_ROUND]], ["10"]):
            self.one_line(bad)
            self.one_line(bad, "--apply", "--live-file", self.switch)
            self.assertIn("list", self.out[0])

    def test_a_failure_in_due_events_writes_nothing(self):
        real = ewt.kv_ledger.engine_view

        def boom(row):
            if isinstance(row, dict) and row.get("boom"):
                raise RuntimeError("bad row")
            return real(row)
        rows = dict(ROWS)
        rows["99"] = {"stage": 2, "stage_numbering": 2, "boom": True}      # sorted last: tickets 10 and 20 are due before it fails
        with mock.patch.object(ewt.kv_ledger, "engine_view", boom):
            self.one_line(rows, "--apply", "--live-file", self.switch)
            self.assertIn("bad row", self.out[0])
        self.assertEqual(self.store.appended, [])
        self.assertEqual(self.store.msgs, [m for m in Store(trail()).msgs])

    def test_a_normal_source_is_unchanged(self):
        self.assertEqual(self.run_main("--kv"), 0, self.out)
        self.assertEqual(self.out, ["would write BUILD_ROUND_LIMIT_HIT 10", "would write QA_TIMEOUT 20", "event_writers_tick live=0 round_limit=1 qa_timeout=1 not_written=0"])
        self.assertEqual(self.live(), 0, self.out)
        self.assertEqual(self.out, ["wrote BUILD_ROUND_LIMIT_HIT 10", "wrote QA_TIMEOUT 20", "event_writers_tick live=1 round_limit=1 qa_timeout=1 not_written=0"])


if __name__ == "__main__":
    unittest.main()
