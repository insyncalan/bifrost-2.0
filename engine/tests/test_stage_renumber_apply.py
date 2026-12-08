"""Row 1878 step 5 (AP6, AP9): tools/stage_renumber.py --apply writes each old row once by compare-and-set through ledger_guard.write; --back restores it. Doubles only: no NATS, no live bucket."""
import asyncio
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tower-ref"))
from bifrost import kv_ledger  # noqa: E402
import ledger_guard as lg  # noqa: E402
import stage_renumber as sr  # noqa: E402
from tests.fake_stage_sender import with_fake_sender  # noqa: E402


class Entry:
    def __init__(self, value, revision):
        self.value, self.revision = value, revision


class Bucket:
    """In-memory ITEMS: get / update(last=) like nats kv; update with a stale last raises."""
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

    def row(self, k):
        return json.loads(self.d[k][0])


class Guard:
    """The real ledger_guard.write and its real log line, over the Bucket above."""
    write = staticmethod(lg.write)


def ledger(rows, log):
    return with_fake_sender(kv_ledger.KVLedger(Bucket(rows), Guard, "stage-renumber", log_path=log))


ROWS = {"20": {"stage": 7, "pr": 5, "title": "m"}, "21": {"stage": 8, "release": "1.0"}, "13": {"stage": 3, "sub_state": "qa", "x": [1]},
        "16": {"stage": 6, "sub_state": "ready_to_merge"}, "10": {"stage": 0}, "22": {"stage": 5, "stage_numbering": 2}}


class Apply(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.d = tempfile.mkdtemp()
        self.log = os.path.join(self.d, "fixes.log")

    def test_each_row_is_written_once_by_cas_and_a_second_run_changes_nothing(self):
        k = ledger(ROWS, self.log)
        out = []
        code = sr.main(["--kv", "--apply"], out=out.append, kvl=k)
        self.assertEqual(code, 0, out)
        b = k.b
        self.assertEqual(b.row("20"), {"stage": 5, "pr": 5, "title": "m", "stage_numbering": 2})
        self.assertEqual(b.row("21"), {"stage": 6, "release": "1.0", "stage_numbering": 2})
        self.assertEqual(b.row("13"), {"stage": 3, "sub_state": "qa", "x": [1], "stage_numbering": 2})
        self.assertEqual(b.row("16"), {"stage": 4, "sub_state": "ready_to_merge", "stage_numbering": 2})
        self.assertEqual(b.row("22"), ROWS["22"])      # already 2: untouched
        for t in ("20", "21", "13", "16", "10"):
            self.assertEqual(b.d[t][1], 2, t)           # one write each: revision 1 -> 2
        self.assertEqual(b.d["22"][1], 1)
        lines = open(self.log).read().splitlines()
        self.assertEqual(len(lines), 5)
        self.assertTrue(all("by stage-renumber" in x for x in lines))
        self.assertIn("stage 7 -> 5; stage_numbering null -> 2", [x.split("\t")[4] for x in lines if "row 20" in x][0])
        self.assertEqual(out[-1], "stage_renumber apply: 5 written, 1 skipped")
        out2 = []
        self.assertEqual(sr.main(["--kv", "--apply"], out=out2.append, kvl=k), 0)
        self.assertEqual(out2[-1], "stage_renumber apply: 0 written, 6 skipped")
        self.assertEqual(len(open(self.log).read().splitlines()), 5)
        for t in ("20", "21", "13", "16", "10"):
            self.assertEqual(b.d[t][1], 2, t)

    def test_a_changed_revision_stops_the_run_with_not_checked_and_writes_nothing_more(self):
        k = ledger(ROWS, self.log)
        real = k.get
        calls = []

        def get(t):
            got = real(t)
            if t == "16" and not calls:      # someone else writes 16 right after our read
                calls.append(t)
                k.b.d["16"] = (json.dumps({"stage": 6, "sub_state": "ready_to_merge", "pr": 9}).encode(), 2)
            return got
        k.get = get
        out = []
        code = sr.main(["--kv", "--apply"], out=out.append, kvl=k)
        self.assertEqual(code, 2, out)
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 16") for x in out), out)
        self.assertEqual(k.b.row("16")["pr"], 9)
        self.assertNotIn("stage_numbering", k.b.row("16"))
        done = [x.split("\t")[2] for x in open(self.log).read().splitlines()]
        self.assertNotIn("row 20", done[done.index("row 16"):] if "row 16" in done else [])      # nothing is written after the stop

    def test_a_refused_row_means_nothing_is_written(self):
        rows = dict(ROWS, **{"99": {"stage": 3}})
        k = ledger(rows, self.log)
        out = []
        self.assertEqual(sr.main(["--kv", "--apply"], out=out.append, kvl=k), 1)
        self.assertFalse(os.path.exists(self.log))
        self.assertTrue(all(k.b.d[t][1] == 1 for t in rows))

    def test_the_dry_run_stays_the_default_and_writes_nothing(self):
        k = ledger(ROWS, self.log)
        self.assertEqual(sr.main(["--kv"], out=lambda x: None, kvl=k), 0)
        self.assertFalse(os.path.exists(self.log))
        self.assertTrue(all(k.b.d[t][1] == 1 for t in ROWS))

    def test_apply_and_back_need_the_kv_and_not_both(self):
        import contextlib
        import io
        for argv in (["--rows-json", "x", "--apply"], ["--kv", "--apply", "--back"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                sr.main(argv, out=lambda x: None, kvl=ledger(ROWS, self.log))


class Back(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.d = tempfile.mkdtemp()
        self.log = os.path.join(self.d, "fixes.log")

    def test_back_restores_the_old_stage_sub_state_and_numbering(self):
        k = ledger(ROWS, self.log)
        self.assertEqual(sr.main(["--kv", "--apply"], out=lambda x: None, kvl=k), 0)
        out = []
        self.assertEqual(sr.main(["--kv", "--back"], out=out.append, kvl=k, log_path=self.log), 0, out)
        for t, row in ROWS.items():
            self.assertEqual(k.b.row(t), row, t)
        self.assertEqual(out[-1], "stage_renumber back: 5 written, 0 skipped")
        out2 = []
        self.assertEqual(sr.main(["--kv", "--back"], out=out2.append, kvl=k, log_path=self.log), 0)
        self.assertEqual(out2[-1], "stage_renumber back: 0 written, 5 skipped")

    def test_back_stops_when_a_row_changed_after_the_renumbering(self):
        k = ledger(ROWS, self.log)
        sr.main(["--kv", "--apply"], out=lambda x: None, kvl=k)
        k.b.d["20"] = (json.dumps({"stage": 6, "pr": 5, "title": "m", "stage_numbering": 2}).encode(), 3)
        out = []
        self.assertEqual(sr.main(["--kv", "--back"], out=out.append, kvl=k, log_path=self.log), 2)
        self.assertTrue(any("ticket 20" in x and x.startswith("NOT CHECKED") for x in out), out)
        self.assertEqual(k.b.row("20")["stage"], 6)

    def test_back_with_no_log_is_not_checked(self):
        out = []
        self.assertEqual(sr.main(["--kv", "--back"], out=out.append, kvl=ledger(ROWS, self.log), log_path=os.path.join(self.d, "none.log")), 2)


if __name__ == "__main__":
    unittest.main()
