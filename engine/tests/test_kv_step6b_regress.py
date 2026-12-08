"""Row 1878 step 6b, the regressions a hostile read found in c2f96c3b: (1) the --back rollback is refused by the new guard; (2) ONE old-numbered row stops whole ticks (stage_2, lead_counts, due_events, kv_tickets, real_kv_stage, check_reads, release_tick closures);
(3) the guard writes a digit key with no `stage`, and the keys ' 12' / '12\\n'. Doubles only: no NATS, no live bucket."""
import asyncio
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, HERE)
import guard_numbering2  # noqa: E402
guard_numbering2.use()   # tower-ref + the two guard patches (tower-ref itself stays the reference copy)
sys.path.insert(0, os.path.join(ROOT, "engine", "live_kv"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
from bifrost import kv_ledger  # noqa: E402
import build_progress_tick  # noqa: E402
import event_writers_tick  # noqa: E402
import exit_tick_kv  # noqa: E402
import keeper_off_env  # noqa: E402
import ledger_guard as lg  # noqa: E402
import pickup_queue  # noqa: E402
import release_tick  # noqa: E402
import stage_renumber as sr  # noqa: E402
from tests.fake_stage_sender import with_fake_sender  # noqa: E402

OLD = {"stage": 2}                                  # an old-numbered row: engine_view raises NotChecked
GOOD2 = {"stage": 2, "stage_numbering": 2}
GOOD1 = {"stage": 1, "stage_numbering": 2}


class Entry:
    def __init__(self, value, revision):
        self.value, self.revision = value, revision


class Bucket:
    def __init__(self, rows):
        self.d = {k: (json.dumps(v).encode(), 1) for k, v in rows.items()}

    async def get(self, k):
        return Entry(*self.d[k])

    async def keys(self):
        return list(self.d)

    async def update(self, k, data, last):
        if self.d[k][1] != last:
            raise RuntimeError("wrong last sequence")
        self.d[k] = (data, last + 1)
        return last + 1

    async def put(self, k, data):
        self.d[k] = (data, 1)
        return 1

    async def create(self, k, data):
        self.d[k] = (data, 1)
        return 1

    def row(self, k):
        return json.loads(self.d[k][0])


class Guard:
    write = staticmethod(lg.write)


def ledger(rows, log):
    return with_fake_sender(kv_ledger.KVLedger(Bucket(rows), Guard, "stage-renumber", log_path=log))


class Back(unittest.TestCase):
    ROWS = {"20": {"stage": 7, "pr": 5}, "21": {"stage": 8, "release": "1.0"}, "13": {"stage": 3, "sub_state": "qa"}, "16": {"stage": 6, "sub_state": "ready_to_merge"}, "10": {"stage": 0}}

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.log = os.path.join(self.d, "fixes.log")

    def test_back_restores_every_old_row_through_the_new_guard(self):
        k = ledger(self.ROWS, self.log)
        self.assertEqual(sr.main(["--kv", "--apply"], out=lambda x: None, kvl=k), 0)
        out = []
        self.assertEqual(sr.main(["--kv", "--back"], out=out.append, kvl=k, log_path=self.log), 0, out)
        for t, r in self.ROWS.items():
            self.assertEqual(k.b.row(t), r, t)

    def test_the_guard_refuses_an_old_row_for_any_other_writer_or_command(self):
        k = ledger({"1": GOOD2}, self.log)
        for by, cmd in (("someone", "stage-renumber-back"), ("stage-renumber", "stage-renumber"), ("stage-renumber", "x"), ("someone", "x")):
            with self.subTest(by=by, cmd=cmd):
                with self.assertRaises(lg.DirectWriteRefused):
                    asyncio.run(lg.write(k.b, "1", {"stage": 2}, by=by, cmd=cmd, mode="update", last=1, old=GOOD2, reason="t", log_path=self.log))
        self.assertEqual(k.b.row("1"), GOOD2)

    def test_the_rollback_writer_does_not_write_when_the_current_row_is_not_numbering_2(self):
        k = ledger({"1": {"stage": 2}}, self.log)
        with self.assertRaises(lg.DirectWriteRefused):
            asyncio.run(lg.write(k.b, "1", {"stage": 3}, by="stage-renumber", cmd="stage-renumber-back", mode="update", last=1, old={"stage": 2}, reason="t", log_path=self.log))

    def test_the_rollback_writer_cannot_write_a_non_row_or_a_stage_over_8(self):
        k = ledger({"1": GOOD2}, self.log)
        for bad in ({"stage": 9}, {"stage": True}, {"stage": 3, "stage_numbering": 3}, [1]):
            with self.subTest(bad=bad):
                with self.assertRaises(lg.DirectWriteRefused):
                    asyncio.run(lg.write(k.b, "1", bad, by="stage-renumber", cmd="stage-renumber-back", mode="update", last=1, old=GOOD2, reason="t", log_path=self.log))


class OneBadRow(unittest.TestCase):
    def test_stage_2_skips_the_old_row_and_says_not_checked(self):
        nc = []
        self.assertEqual(build_progress_tick.stage_2({"1": OLD, "2": GOOD2, "3": GOOD1}, nc), ["2"])
        self.assertEqual(len(nc), 1)
        self.assertTrue(nc[0].startswith("NOT CHECKED: ticket 1"), nc)

    def test_build_progress_tick_goes_on_and_prints_the_not_checked_line(self):
        out = []
        with tempfile.TemporaryDirectory() as d:
            res = os.path.join(d, "r.json")
            open(res, "w").write("{}")
            rc = build_progress_tick.main(["--results", res], reader=lambda: ({"1": OLD, "2": GOOD2}, []), out=out.append)
        self.assertEqual(rc, 2, out)
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1") for x in out), out)
        self.assertTrue(any(x.startswith("ticket 2 ") for x in out), out)

    def test_lead_counts_skips_the_old_row_and_says_not_checked(self):
        lead = pickup_queue.BUILD_LEADS[0]
        rows = {"1": OLD, "2": dict(GOOD2, **{pickup_queue.LEAD_FIELD: lead})}
        nc = []
        self.assertEqual(pickup_queue.lead_counts(rows, nc=nc)[lead], 1)
        self.assertEqual(len(nc), 1)
        self.assertTrue(nc[0].startswith("NOT CHECKED: ticket 1"), nc)

    def test_pickup_queue_main_lists_the_ready_rows_and_prints_the_not_checked_line(self):
        out = []
        rc = pickup_queue.main([], reader=lambda: ({"1": OLD, "2": GOOD1}, []), out=out.append)
        self.assertEqual(rc, 0, out)
        self.assertIn("NOT CHECKED: ticket 1", " ".join(out))
        self.assertTrue(any("2" in x and x.startswith("[") for x in out), out)

    def test_due_events_skips_the_old_row_and_says_not_checked(self):
        nc = []
        self.assertEqual(event_writers_tick.due_events({"1": OLD, "2": GOOD1}, [], set(), 0, 1, nc=nc), [])
        self.assertEqual(len(nc), 1)
        self.assertTrue(nc[0].startswith("NOT CHECKED: ticket 1"), nc)

    def test_event_writers_tick_main_prints_the_line_and_does_not_stop(self):
        class Store:
            def read_all(self):
                return []
        out = []
        rc = event_writers_tick.main(["--kv"], out=out.append, now=0, hours=1, source=lambda: ({"1": OLD, "2": GOOD1}, [], Store()))
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1") for x in out), out)
        self.assertTrue(any(x.startswith("event_writers_tick ") for x in out), out)
        self.assertEqual(rc, 2)

    def test_exit_tick_kv_a_row_that_became_old_numbered_between_the_reads_is_a_line(self):
        class K:
            def rows(self):
                return {"1": GOOD2}

            def failed_lines(self):
                return []

            def get(self, t):
                return OLD, 3
        tickets, revs, lines = exit_tick_kv.kv_tickets(K(), {})
        self.assertEqual((tickets, revs), ({}, {}))
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1") for x in lines), lines)

    def test_keeper_off_real_kv_stage_is_none_for_an_old_row(self):
        class K:
            def get(self, t):
                return OLD, 1

            def close(self):
                pass
        with mock.patch.object(kv_ledger, "open_live", return_value=K()):
            self.assertIsNone(keeper_off_env.real_kv_stage("1"))

    def test_check_reads_skips_the_old_row(self):
        import check_reads
        res = check_reads.run(kv_ledger.KVLedger(Bucket({"1": OLD, "2": GOOD1}), Guard, "x"))
        self.assertIn(("intake_check.run_kv: stage by name of every row", True), [(n, ok) for n, ok, _d in res], res)      # the comparison runs over the good row
        self.assertTrue(any(n.startswith("rows outside the stage numbering") and "NOT CHECKED: ticket 1" in d for n, _ok, d in res), res)      # and the old row is said, not silently dropped


class ReleaseWriter(unittest.TestCase):
    ITEM = {"kind": "event", "ticket": "7", "event": {"type": "RELEASE_CHECK_PASSED", "tag": "v1"}}

    def writer(self, kvl):
        counts = {}
        d = tempfile.mkdtemp()
        w = release_tick.kv_writer(kvl, os.path.join(d, "send"), counts)
        return w, counts

    def test_a_lost_reply_and_a_row_now_old_numbered_is_a_not_checked_line_not_a_new_error(self):
        class K:
            n = 0

            def get(self, t):
                K.n += 1
                return (dict(GOOD2, stage=5, gh_state={"merge_sha": "a"}), 4) if K.n == 1 else (OLD, 5)

            def move(self, *a, **k):
                raise RuntimeError("lost reply")
        w, counts = self.writer(K())
        with self.assertRaises(RuntimeError) as cm:
            w(self.ITEM)
        self.assertEqual(str(cm.exception), "lost reply")
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 7") for x in counts.get("lost_nc", [])), counts.get("lost_nc"))

    def test_a_row_old_numbered_at_the_first_read_is_refused_with_a_not_checked_text(self):
        class K:
            def get(self, t):
                return OLD, 4
        w, counts = self.writer(K())
        with self.assertRaises(RuntimeError) as cm:
            w(self.ITEM)
        self.assertTrue(str(cm.exception).startswith("NOT CHECKED: ticket 7"), str(cm.exception))


class GuardKeys(unittest.TestCase):
    def w(self, key, row):
        b = Bucket({})
        asyncio.run(lg.write(b, key, row, by="t", cmd="t", mode="put"))
        return b.d

    def test_a_digit_key_with_no_stage_is_refused(self):
        for r in ({"title": "x"}, {}, b"[1]", b'{"title": "x"}', b"[]", b"1"):
            with self.subTest(r=r):
                with self.assertRaises(lg.DirectWriteRefused):
                    self.w("12", r)

    def test_a_number_like_key_with_a_space_or_newline_or_unicode_digits_is_refused(self):
        for key in (" 12", "12\n", "12 ", "\t12", "١٢"):
            with self.subTest(key=key):
                with self.assertRaises(lg.DirectWriteRefused):
                    self.w(key, {"stage": 7})
                with self.assertRaises(lg.DirectWriteRefused):
                    self.w(key, {"stage": 3, "stage_numbering": 2})

    def test_the_plain_key_with_a_good_row_and_a_non_number_key_are_still_written(self):
        self.assertEqual(self.w("12", {"stage": 3, "stage_numbering": 2})["12"][0], json.dumps({"stage": 3, "stage_numbering": 2}).encode())
        self.assertIn("_keeper_prs", self.w("_keeper_prs", {"a": 1}))
        self.assertIn("history.12.ab", self.w("history.12.ab", {"body": "x"}))


if __name__ == "__main__":
    unittest.main()
