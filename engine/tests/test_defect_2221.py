"""Row 2221 (Bifrost defect N45): an event log of every KV ledger write kept by the engine, and the release backfill (tools/release_backfill.py).
The guard and the bucket are fakes (a bucket with revisions and compare-and-set): no live KV, no tower, no Dum-E. No test is skipped."""
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
import weakref

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, HERE)
from bifrost import kv_ledger  # noqa: E402
import release_backfill  # noqa: E402
from kvfake_merge import Bucket  # noqa: E402
from fake_stage_sender import with_fake_sender  # noqa: E402

ENVS = []
KNOWN = ("1.1", "1.2", "1.3")


class Guard:
    """Stands in for ledger_guard.write: a compare-and-set update of the fake bucket; `fail_on` = tickets whose write raises."""
    def __init__(self, fail_on=()):
        self.fail_on, self.calls = set(fail_on), []

    async def write(self, b, key, new, **kw):
        self.calls.append(key)
        if key in self.fail_on:
            raise RuntimeError("write refused")
        return await b.update(key, json.dumps(new).encode(), last=kw["last"])


def row(stage=6, release="", **kw):
    return dict({"stage": stage, "stage_numbering": 2, "release": release, "title": "t", "by": "x"}, **kw)


class Env:
    def __init__(self, rows, by="Jarvis", fail_on=(), path=None):
        self.tmp = tempfile.TemporaryDirectory()
        ENVS.append(self)
        self.path = path or os.path.join(self.tmp.name, "events.jsonl")
        self.bucket, self.guard = Bucket(rows), Guard(fail_on)
        self.log = kv_ledger.WriteLog(self.path, now=lambda: 1796000000)
        self.kv = kv_ledger.KVLedger(self.bucket, self.guard, by=by, events=self.log)
        with_fake_sender(self.kv)      # row 2276: a stage move is a request to the queue (the fake applies it to the fake guard)
        weakref.finalize(self.kv, self.kv.loop.close)

    def lines(self):
        if not os.path.exists(self.path):
            return []
        with open(self.path, encoding="utf-8") as f:
            return [json.loads(x) for x in f.read().splitlines()]


class T(unittest.TestCase):
    def tearDown(self):
        while ENVS:
            e = ENVS.pop()
            e.kv.close()
            e.tmp.cleanup()

    def test_every_ledger_write_appends_one_event_line(self):
        e = Env({"1": row(1, stage_numbering=2), "2": row(6), "3": row(6, p="P1")})
        e.kv.move("1", "2", cmd="move", reason="r", apply=True)
        e.kv.set_p_rank("3", p="P0", cmd="p_rank", reason="r", apply=True)
        e.kv.set_release("2", "1.2", KNOWN, cmd="release", reason="r", apply=True)
        ev = e.lines()
        self.assertEqual(len(ev), 3)
        self.assertEqual([x["kind"] for x in ev], ["requested", "write", "write"])      # the move is logged at request time (its own kind), the other 2 are written here
        self.assertEqual([x["field"] for x in ev], ["entered+stage", "p", "release"])
        self.assertEqual((ev[0]["before"]["stage"], ev[0]["after"]["stage"]), (1, 2))      # row 2207: a stage move also writes entered, so the line names both fields
        self.assertEqual((ev[1]["before"], ev[1]["after"]), ("P1", "P0"))
        self.assertEqual((ev[2]["before"], ev[2]["after"]), ("", "1.2"))
        for x in ev:
            self.assertEqual((x["by"], x["ts"]), ("Jarvis", 1796000000))
        self.assertEqual([x["ticket"] for x in ev], ["1", "3", "2"])
        # a dry run, a no-change write and a read-only verify append nothing
        e.kv.move("1", "3", cmd="move", reason="r", apply=False)
        e.kv.move("1", "2", cmd="move", reason="r", apply=True)
        kv_ledger.verify_log(e.path, e.kv.rows())
        self.assertEqual(len(e.lines()), 3)

    def test_a_failed_append_or_write_keeps_the_old_state(self):
        e = Env({"1": row(1), "2": row(6)})
        with open(e.path, "w") as f:
            f.write("")
        os.chmod(e.path, 0o400)
        e.log.path = os.path.join(e.tmp.name, "no-dir", "events.jsonl")      # an append that cannot be made
        before = e.bucket.row("1")
        with self.assertRaises(kv_ledger.NotChecked):
            e.kv.move("1", "2", cmd="move", reason="r", apply=True)
        self.assertEqual((e.bucket.row("1"), e.guard.calls), (before, []))      # 1 failed append: row unchanged, no write tried
        e.log.path = e.path
        os.chmod(e.path, 0o600)
        e.guard.fail_on = {"2"}
        before2 = e.bucket.row("2")
        with self.assertRaises(Exception):
            e.kv.set_release("2", "1.1", KNOWN, cmd="release", reason="r", apply=True)
        self.assertEqual(e.bucket.row("2"), before2)
        ev = e.lines()
        self.assertEqual([x["kind"] for x in ev], ["write", "not_applied"])
        self.assertEqual(ev[1]["of"], ev[0]["id"])
        # the verifier stub reads the log: the write is not counted as done, so the row agrees
        self.assertEqual(kv_ledger.verify_log(e.path, e.kv.rows()), (0, []))

    def test_the_release_plan_names_evidence_per_row_and_never_guesses(self):
        rows = {str(i): row(6) for i in range(1, 36)}
        rows["36"] = row(6, release="1.1")
        ev = {"1": {"merge_tag": "1.2"}, "2": {"board_release": "1.3"}, "3": {"merge_tag": "1.1", "board_release": "1.1"},
              "4": {"merge_tag": "1.1", "board_release": "1.2"}, "5": {"merge_tag": "9.9"}, "36": {"merge_tag": "1.3"}}
        plan = release_backfill.plan(rows, ev, KNOWN)
        self.assertEqual(len(plan), 35)      # the row that holds a release is not listed
        by = {p["ticket"]: p for p in plan}
        self.assertEqual((by["1"]["status"], by["1"]["release"], by["1"]["evidence"]), ("plan", "1.2", "merge_tag"))
        self.assertEqual((by["2"]["release"], by["2"]["evidence"]), ("1.3", "board_release"))
        self.assertEqual(by["3"]["release"], "1.1")
        for t in ("4", "5", "6"):      # disagreeing evidence, evidence outside the known list, no evidence
            self.assertEqual((by[t]["status"], by[t]["release"]), ("NOT CHECKED", None))
            self.assertTrue(by[t]["reason"])
        self.assertEqual(sum(1 for p in plan if p["status"] == "plan"), 3)

    def test_apply_writes_only_release_one_row_at_a_time_and_stops_on_failure(self):
        rows = {"1": row(6, p="P1"), "2": row(6, sub_state="qa"), "3": row(6), "4": row(6)}
        ev = {k: {"merge_tag": "1.2"} for k in rows}
        e = Env(rows, fail_on={"3"})
        out = io.StringIO()
        rc = release_backfill.run(e.kv, ev, KNOWN, apply=False, out=out.write)
        self.assertEqual((rc, e.guard.calls, e.lines()), (0, [], []))      # dry by default: 0 writes
        rc = release_backfill.run(e.kv, ev, KNOWN, apply=True, out=(out := io.StringIO()).write)
        self.assertEqual(rc, 2)
        self.assertIn("3", out.getvalue().split("stopped")[-1])
        self.assertEqual(e.guard.calls, ["1", "2", "3"])      # 2 applied, the 3rd failed, the 4th never tried
        for t in ("1", "2"):
            self.assertEqual(e.bucket.row(t), dict(rows[t], release="1.2"))      # only release changed
        self.assertEqual(e.bucket.row("3"), rows["3"])
        self.assertEqual(e.bucket.row("4"), rows["4"])
        kinds = [x["kind"] for x in e.lines()]
        self.assertEqual(kinds, ["write", "write", "write", "not_applied"])

    def test_an_existing_or_bad_release_is_never_written(self):
        bad = [True, ["1.2"], "1.2\n", "9.9"]
        rows = {"1": row(6, release="1.1")}
        e = Env(rows)
        r = e.kv.set_release("1", "1.2", KNOWN, cmd="release", reason="r", apply=True)      # 1 existing value kept
        self.assertFalse(r["applied"])
        self.assertEqual((e.bucket.row("1")["release"], e.guard.calls, e.lines()), ("1.1", [], []))
        e = Env({"1": row(6)})
        for v in bad:
            with self.assertRaises(kv_ledger.NotChecked):
                e.kv.set_release("1", v, KNOWN, cmd="release", reason="r", apply=True)
        self.assertEqual((e.bucket.row("1")["release"], e.guard.calls, e.lines()), ("", [], []))
        for v in bad:      # an existing bad release is not overwritten either
            e = Env({"1": row(6, release=v)})
            with self.assertRaises(kv_ledger.NotChecked):
                e.kv.set_release("1", "1.2", KNOWN, cmd="release", reason="r", apply=True)
            self.assertEqual(e.guard.calls, [])

    def test_a_log_that_disagrees_or_is_unreadable_is_not_a_pass(self):
        e = Env({"1": row(6), "2": row(6)})
        e.kv.set_release("1", "1.2", KNOWN, cmd="release", reason="r", apply=True)
        e.kv.set_release("2", "1.3", KNOWN, cmd="release", reason="r", apply=True)
        self.assertEqual(kv_ledger.verify_log(e.path, e.kv.rows()), (0, []))
        rows = e.kv.rows()
        rows["2"] = dict(rows["2"], release="1.1")      # the KV was changed behind the log
        rc, lines = kv_ledger.verify_log(e.path, rows)
        self.assertEqual(rc, 1)
        self.assertEqual(len(lines), 1)
        self.assertIn("2", lines[0])
        with open(e.path, "rb") as f:
            data = f.read()
        p2 = os.path.join(e.tmp.name, "trunc.jsonl")
        with open(p2, "wb") as f:
            f.write(data[:-5])      # truncated: the last line has no end
        p3 = os.path.join(e.tmp.name, "bin.jsonl")
        with open(p3, "wb") as f:
            f.write(b"\xff\xfe\x00garbage")
        for p in (p2, p3, os.path.join(e.tmp.name, "missing.jsonl")):
            rc, lines = kv_ledger.verify_log(p, e.kv.rows())
            self.assertEqual(rc, 2, p)
            self.assertTrue(lines[0].startswith("NOT CHECKED"))

    def test_hostile_ledger_input_is_not_checked_without_a_crash(self):
        e = Env({"1": row(6), "2": "not a dict", "3": row(True), "4": row(6)})
        n = 0
        cases = [
            lambda: e.kv.set_release("2", "1.2", KNOWN, cmd="c", reason="r", apply=True),      # a row that is not a dict
            lambda: e.kv.set_release("3", "1.2", KNOWN, cmd="c", reason="r", apply=True),      # a stage that is a bool
            lambda: e.kv.set_release("4", "1" * 100000, KNOWN, cmd="c", reason="r", apply=True),      # a 100000-char release
        ]
        e2 = Env({"1": row(6)}, by="Jar\nvis")      # a by with a newline
        cases.append(lambda: e2.kv.set_release("1", "1.2", KNOWN, cmd="c", reason="r", apply=True))
        for c in cases:
            with self.assertRaises(kv_ledger.NotChecked):
                c()
            n += 1
        self.assertEqual((e.guard.calls, e.lines(), e2.guard.calls, e2.lines()), ([], [], [], []))
        # an event file holding a forged line (id does not match its content)
        e3 = Env({"1": row(6)})
        e3.kv.set_release("1", "1.2", KNOWN, cmd="c", reason="r", apply=True)
        ev = e3.lines()[0]
        ev["after"] = "1.3"
        with open(e3.path, "a") as f:
            f.write(json.dumps(ev) + "\n")
        rc, lines = kv_ledger.verify_log(e3.path, e3.kv.rows())
        self.assertEqual(rc, 2)
        self.assertEqual(n, 4)
        # the plan lists the hostile rows as NOT CHECKED, no traceback
        plan = release_backfill.plan({"2": "x", "3": row(True), "5": row(6, release="x" * 100000)}, {}, KNOWN)
        self.assertTrue(all(p["status"] == "NOT CHECKED" for p in plan))
        self.assertEqual(len(plan), 2)      # a row that holds a (bad) release is not an empty row: left as it is

    def test_read_1056_findings(self):
        import threading
        # (1) an events path that is a FIFO is NOT CHECKED, never a block (a reader thread makes the open succeed)
        e = Env({"1": row(6)})
        fifo = os.path.join(e.tmp.name, "fifo")
        os.mkfifo(fifo)
        e.log.path = fifo
        res = []
        t = threading.Thread(target=lambda: res.append(self._try(lambda: e.kv.set_release("1", "1.2", KNOWN, cmd="c", reason="r", apply=True))), daemon=True)
        t.start()
        t.join(5)
        self.assertFalse(t.is_alive(), "append blocked on a FIFO")
        self.assertEqual(res, ["NotChecked"])
        self.assertEqual(e.bucket.row("1")["release"], "")
        t = threading.Thread(target=lambda: res.append(kv_ledger.verify_log(fifo, {})), daemon=True)
        t.start()
        t.join(5)
        self.assertFalse(t.is_alive(), "read blocked on a FIFO")
        self.assertEqual(res[1][0], 2)
        # (2) an empty log is NOT CHECKED, even for a row with release ''
        e = Env({"1": row(6)})
        open(e.path, "w").close()
        rc, lines = kv_ledger.verify_log(e.path, e.kv.rows())
        self.assertEqual(rc, 2)
        self.assertTrue(lines[0].startswith("NOT CHECKED"))
        # (3) a release is set only at stage 6
        for st in (0, 1, 2, 3, 4, 5):
            e = Env({"1": row(st)})
            with self.assertRaises(kv_ledger.NotChecked):
                e.kv.set_release("1", "1.2", KNOWN, cmd="c", reason="r", apply=True)
            self.assertEqual((e.guard.calls, e.lines()), ([], []))
        e = Env({"1": row(6)})
        self.assertTrue(e.kv.set_release("1", "1.2", KNOWN, cmd="c", reason="r", apply=True)["applied"])
        plan = release_backfill.plan({"1": row(5)}, {"1": {"merge_tag": "1.2"}}, KNOWN)
        self.assertEqual(plan[0]["status"], "NOT CHECKED")
        # (4) a 100 KB value is refused, not logged as a 100 KB line
        e = Env({"1": row(6, title="x")})
        with self.assertRaises(kv_ledger.NotChecked):
            e.log.write_event("Jarvis", "1", "c", "title", "a", "x" * 100000)
        self.assertEqual(e.lines(), [])
        # (4) a ticket that is not a plain whole number is refused
        e = Env({"1": row(6)})
        for tk in (" 12", "012", "#12", 12.0, True, "\u0661\u0662", "", None, -1, "1 "):
            with self.assertRaises(kv_ledger.NotChecked, msg=repr(tk)):
                e.log.write_event("Jarvis", tk, "c", "release", "", "1.2")
        self.assertEqual(e.log.write_event("Jarvis", 12, "c", "release", "", "1.2") and e.lines()[0]["ticket"], "12")

    def test_an_old_numbering_row_at_stage_6_gets_no_release(self):
        """READ 1056 (1): only stage_numbering 2 rows are read; old 6 = Ready to Merge is not Released."""
        for old in ({"stage": 6, "release": "", "title": "t"}, {"stage": 6, "stage_numbering": 1, "release": "", "title": "t"}):
            e = Env({"1": dict(old)})
            with self.assertRaises(kv_ledger.NotChecked):
                e.kv.set_release("1", "1.2", KNOWN, cmd="c", reason="r", apply=True)
            self.assertEqual((e.guard.calls, e.lines(), e.bucket.row("1")["release"]), ([], [], ""))
            plan = release_backfill.plan({"1": dict(old)}, {"1": {"merge_tag": "1.2"}}, KNOWN)
            self.assertEqual((plan[0]["status"], plan[0]["release"]), ("NOT CHECKED", None))
            self.assertIn("numbering", plan[0]["reason"])
            out = []
            self.assertEqual(release_backfill.run(e.kv, {"1": {"merge_tag": "1.2"}}, KNOWN, apply=True, out=out.append), 0)
            self.assertEqual((e.guard.calls, e.lines()), ([], []))

    def test_a_row_that_gained_a_release_between_plan_and_write_is_not_counted(self):
        """READ 1056 (2): set_release applied False (0 writes) must not be counted or printed as written."""
        stale = {"1": row(6), "2": row(6)}
        e = Env({"1": row(6, release="1.1"), "2": row(6)})      # row 1 already holds a valid release at write time
        e.kv.rows = lambda: stale      # the plan was made from the older read
        out = io.StringIO()
        rc = release_backfill.run(e.kv, {"1": {"merge_tag": "1.2"}, "2": {"merge_tag": "1.2"}}, KNOWN, apply=True, out=out.write)
        self.assertEqual(rc, 0)
        self.assertIn("1 rows written", out.getvalue())
        self.assertNotIn("2 rows written", out.getvalue())
        self.assertEqual(e.guard.calls, ["2"])
        self.assertEqual(e.bucket.row("1")["release"], "1.1")

    def test_a_set_release_result_that_is_not_applied_true_is_never_counted_as_written(self):
        """READ 1056 (18:42Z): None, a list or a dict without a held valid release stops with NOT CHECKED naming the row, rc 2; applied False with the row's own valid release is a named skip."""
        for bad in (None, [1], "x", {"applied": False}, {"applied": "yes"}, {"applied": 1, "release": "1.2"}, {"applied": False, "release": "9.9"}):
            e = Env({"1": row(6)})
            e.kv.set_release = lambda *a, _b=bad, **k: _b
            out = io.StringIO()
            rc = release_backfill.run(e.kv, {"1": {"merge_tag": "1.2"}}, KNOWN, apply=True, out=out.write)
            self.assertEqual(rc, 2, repr(bad))
            self.assertIn("NOT CHECKED: stopped at row 1", out.getvalue(), repr(bad))
            self.assertNotIn("rows written", out.getvalue(), repr(bad))
        e = Env({"1": row(6)})
        e.kv.set_release = lambda *a, **k: {"applied": False, "release": "1.1"}
        out = io.StringIO()
        self.assertEqual(release_backfill.run(e.kv, {"1": {"merge_tag": "1.2"}}, KNOWN, apply=True, out=out.write), 0)
        self.assertIn("row 1 skipped", out.getvalue())
        self.assertIn("0 rows written, 1 skipped", out.getvalue())

    @staticmethod
    def _try(f):
        try:
            f()
        except kv_ledger.NotChecked:
            return "NotChecked"
        return "ok"

    def test_the_guard_and_the_verifier_files_are_not_edited(self):
        pins = {"tower-ref/ledger_guard.py": "ad4ec57f8cb5217a30157e609c51869b422647be268ad9e1e0defce170bffca0",
                "tower-patch/fixtures/ledger_verify.live-b6dfbd5c.py": "b6dfbd5c715348318a0ad9dd1797acec8102f791cd34e4945a48b9aa1e7fcd88"}
        for rel, want in pins.items():
            with open(os.path.join(ROOT, rel), "rb") as f:
                self.assertEqual(hashlib.sha256(f.read()).hexdigest(), want, rel)
        with open(os.path.join(ROOT, "tools", "release_backfill.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn(".put(", src)      # no raw KV put: only KVLedger.set_release (the guarded path)


if __name__ == "__main__":
    unittest.main()
