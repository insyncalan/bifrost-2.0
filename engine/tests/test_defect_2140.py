"""Defect 2140 AP1 to AP5: the ready tick, read_tick and reentry_tick read back clean when dry; with --apply a stamped stage-0 row moves 0 to 1; a stale or missing stamp is not moved and says why. Fakes and stubs only: no live KV, no Dum-E, no wo.py, no ~/wo/state, no network."""
import contextlib
import datetime
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "tools"))
import kvfake_merge  # noqa: E402
import read_tick as cli_read  # noqa: E402
import ready_fix_tick  # noqa: E402
import ready_tick_run  # noqa: E402
import reentry_tick  # noqa: E402
from test_g11_ready_fix_tick import CURRENT, NONE_STAMP, clean_env  # noqa: E402
from test_g11_v1_ready_fix_move import apply, rig  # noqa: E402


def dry(r):
    with clean_env():
        return r.run(["--kv"])


class AP1ReadyTick(unittest.TestCase):
    def test_ready_tick_dry_read_back_is_clean(self):
        r = rig(verdict=CURRENT)
        sd = tempfile.mkdtemp()
        seen = []

        def runner(cmd):      # the real ready_fix_tick.main over the fake KV, through the caller's own command
            self.assertEqual(cmd[-1], "--kv")
            self.assertNotIn("--apply", cmd)
            rc, out = dry(r)
            seen.append(rc)
            return rc, "\n".join(out) + "\n"
        lines = []
        rc = ready_tick_run.main(["--state-dir", sd], runner=runner, now=lambda: __import__("datetime").datetime(2026, 12, 7, 20, 50), out=lines.append)
        self.assertEqual((rc, seen), (0, [0]), lines)
        self.assertIn("mode=dry rc=0 ready_fix_tick dry-run", lines[-1])
        log = [json.loads(x) for x in Path(sd, "ready-tick-runs.jsonl").read_text().splitlines()]
        self.assertEqual([(e["mode"], e["rc"]) for e in log], [("dry", 0)])
        self.assertEqual(r.dume.moves(), [])      # dry writes nothing
        self.assertEqual(r.kv_writes(), [])


class AP2ReadTick(unittest.TestCase):
    def _run(self, files, rows):
        d = tempfile.mkdtemp()
        for name, obj in files.items():
            Path(d, name).write_text(json.dumps(obj))
        kvl = kvfake_merge.kvl(rows)
        self.addCleanup(kvl.loop.close)
        buf = io.StringIO()
        with mock.patch.object(cli_read.kv_ledger, "cli_open", lambda by: kvl), contextlib.redirect_stdout(buf):
            rc = cli_read.main(["--kv", "--facts-dir", d])
        return rc, buf.getvalue()

    def test_read_tick_cause_is_named_and_fixed(self):
        # the cause (ticket 2140): facts files for tickets that are absent from the KV (284 on the tower, NOT CHECKED here) made read_tick exit 2
        fresh = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")      # since row 2235 (AGE RULE) a facts file needs a fresh read_at
        stale = {"%d-aaaaaaaa.json" % t: {str(t): {"ticket": str(t), "reads": [], "not_checked": [], "read_at": fresh}} for t in range(5000, 5284)}
        rc, text = self._run(stale, {})
        self.assertEqual(rc, 0, text[-300:])
        self.assertIn("no KV row: skipped 284", text)      # the cause, named in one line
        self.assertNotIn("NOT CHECKED", text)
        self.assertEqual(text.count(": skipped: no KV row"), 284)

    def test_a_missing_facts_folder_still_exits_2_not_checked(self):
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            rc = cli_read.main(["--kv", "--facts-dir", os.path.join(tempfile.mkdtemp(), "nope")])
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: facts folder", buf.getvalue())


class FakeLedger:
    """rows() only; any other attribute (a write) raises."""
    def __init__(self, r):
        self.r = r

    def rows(self):
        return self.r


class AP3ReentryTick(unittest.TestCase):
    def test_reentry_tick_dry_read_back_is_clean(self):
        rows = {"7": {"row": 7, "stage": 1, "stage_numbering": 2, "stopped": {"at": 1000, "reason": "r", "by": "Jarvis"}}, "3": {"row": 3, "stage": 1, "stage_numbering": 2}}
        code, got = reentry_tick.run_kv(FakeLedger(rows), ["3", "7"])      # a write would raise AttributeError
        self.assertEqual(code, 0, got)
        self.assertEqual(got["queue"], ["7", "3"])
        self.assertEqual(got.get("not_checked") or [], [])
        kvl = mock.Mock(spec=["rows", "failed_lines", "close"])
        kvl.rows.return_value, kvl.failed_lines.return_value = rows, []
        buf = io.StringIO()
        with mock.patch.object(reentry_tick.kv_ledger, "open_live", lambda by: kvl), contextlib.redirect_stdout(buf):
            rc = reentry_tick.main(["--kv"])
        self.assertEqual(rc, 0, buf.getvalue())
        self.assertEqual(json.loads(buf.getvalue())["queue"], ["7"])      # main without --queue lists the stopped rows only


class AP4Apply(unittest.TestCase):
    def test_apply_moves_a_stamped_row_0_to_1(self):
        r = rig(verdict=CURRENT)
        rc, out = apply(r)
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(r.dume.moves()), 1, out)      # 1 row 0 to 1, no person
        self.assertIn("move 7: move to Ready", out)
        self.assertIn("moves=1", out[-1])
        self.assertIn(" writes=1 ", out[-1])      # the ticket's 1 write (the board move); the fake KV sees none


class AP5Stale(unittest.TestCase):
    def test_a_stale_stamp_is_not_moved(self):
        for verdict, word, code in (({"pass": True, "codes": [], "stamp": "stale"}, "stale", "STAMP_STALE"), (NONE_STAMP, "none", "STAMP_NONE")):
            r = rig(verdict=verdict)
            rc, out = apply(r)
            self.assertEqual(r.dume.moves(), [], (verdict, out))
            self.assertIn("moves=0", out[-1])
            self.assertFalse(any(x.startswith("move 7") for x in out), out)
            why = [x for x in out if x.startswith("fix 7:") and ("lint clean, stamp %s," % word) in x and "not restamped" in x]
            self.assertEqual(len(why), 1, ("the reason is shown", verdict, out))
            self.assertTrue(any(x.startswith("job 7:") and "(%s)" % code in x for x in out), out)
            r2 = rig(verdict=verdict)
            self.assertFalse(any(x.startswith("WOULD move 7") for x in dry(r2)[1]))


if __name__ == "__main__":
    unittest.main()
