"""Defect 2189: a dangling pickup.pause symlink pauses (fails closed, like the STOP file); the clean flag of a pickup tick run is read from the structured result (rc plus an explicit not_checked count), not from a case-sensitive text search; the docs say --apply needs no prior clean dry record; the row hold falsy values are pinned (no behaviour change); a valid pause file, an empty one and the stop file still pause. Folders are temporary; the KV, the subprocess call and the clock are fakes."""
import datetime
import io
import json
import os
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import controls  # noqa: E402
import pickup_path  # noqa: E402
import pickup_tick_run  # noqa: E402

NOW = datetime.datetime(2026, 12, 8, 10, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=4)))


def live_folder(test, **files):
    d = tempfile.TemporaryDirectory()
    test.addCleanup(d.cleanup)
    open(os.path.join(d.name, controls.LIVE), "w").write("{}")
    for name, text in files.items():
        open(os.path.join(d.name, name), "w").write(text)
    return d.name


class Pause(unittest.TestCase):
    def apply_main(self, ctl):
        calls = []
        o, e = io.StringIO(), io.StringIO()
        with mock.patch("bifrost.kv_ledger.open_live", side_effect=lambda by=None: calls.append(by)), redirect_stdout(o), redirect_stderr(e):
            rc = pickup_path.main(["--kv", "1", "2", "--quote", "go", "--apply", "--head", "a" * 40, "--controls", ctl])
        return rc, calls, o.getvalue() + e.getvalue()

    def test_a_dangling_pause_symlink_pauses(self):      # AP1: 1 dangling link, 0 orders, 0 KV writes
        ctl = live_folder(self)
        os.symlink(os.path.join(ctl, "gone-target"), os.path.join(ctl, "pickup.pause"))
        self.assertFalse(os.path.exists(os.path.join(ctl, "pickup.pause")))
        self.assertTrue(os.path.lexists(os.path.join(ctl, "pickup.pause")))
        verdict, lines = controls.pause_view(ctl, "pickup")
        self.assertNotEqual(verdict, "run")
        self.assertTrue(lines and lines[0].startswith("NOT CHECKED"), lines)
        rc, opened, text = self.apply_main(ctl)
        self.assertEqual(opened, [], "the KV was opened: nothing may be read or written")
        self.assertEqual(rc, 2, text)
        shadow = tempfile.mkdtemp()
        os.symlink(os.path.join(shadow, "gone-target"), os.path.join(shadow, "pickup.pause"))
        self.assertEqual(controls.pause_view(shadow, "pickup"), ("run", ["WOULD PAUSE pickup"]))      # shadow reports it

    def test_valid_pause_and_stop_files_still_pause(self):      # AP5: 3 files, 3 pauses
        good = live_folder(self, **{"pickup.pause": json.dumps(dict(by="ann", reason="why", at=1))})
        self.assertEqual(controls.pause_view(good, "pickup"), ("paused", ["pickup paused by ann: why"]))
        empty = live_folder(self, **{"pickup.pause": ""})
        self.assertEqual(controls.pause_view(empty, "pickup")[0], "unreadable")      # as today: counted as paused, NOT CHECKED
        self.assertEqual(controls.pause_view(live_folder(self), "pickup"), ("run", []))      # no file: runs
        state = tempfile.mkdtemp()
        open(os.path.join(state, "pickup-tick.stop"), "w").write("")
        args = pickup_tick_run.main(["--state-dir", state, "--checkout", "/x/co", "--quote", "go", "--apply"], run=mock.Mock(side_effect=AssertionError("started")), now=NOW, out=lambda s: None)
        self.assertEqual(args, 0)      # stop file: nothing run


class Hold(unittest.TestCase):
    def rows(self, value):
        return {"7": {"hold": value}}

    def test_the_row_hold_falsy_values_are_not_held_pinned(self):      # AP4: 5 falsy values picked, 7 held values skipped
        ctl = live_folder(self)
        for value in (0, False, None, "", []):
            self.assertEqual(controls.hold_view(ctl, self.rows(value), ["7"]), ({}, []), repr(value))
        for value in ("Wanda", " ", "false", "0", ["x"], 1, True):
            held, lines = controls.hold_view(ctl, self.rows(value), ["7"])
            self.assertEqual(list(held), ["7"], repr(value))
            self.assertEqual(lines, [])


def doc(not_checked_reads=(), rows=None):
    return json.dumps({"head": "a" * 40, "not_checked_reads": list(not_checked_reads), "queue_lines": [],
                       "rows": rows if rows is not None else [{"ticket": "1", "action": "pick"}]}, indent=1)


class Clean(unittest.TestCase):
    def run_dry(self, text, rc=0):
        d = tempfile.mkdtemp()
        q = os.path.join(d, "q.json")
        json.dump(["1"], open(q, "w"))
        out = []
        got = pickup_tick_run.main(["--state-dir", d, "--checkout", "/x/co", "--queue", q], run=lambda argv, timeout, env: (rc, text), now=NOW, out=out.append)
        with open(os.path.join(d, "pickup-tick-runs.jsonl")) as f:
            return got, json.loads(f.read().splitlines()[-1])

    def test_the_clean_flag_is_parsed_from_the_structured_result(self):      # AP2: 3 outputs (upper case, lower case, count 1), 3 not clean
        rc, log = self.run_dry(doc())
        self.assertTrue(log["clean"])      # the plain document is clean
        self.assertEqual(pickup_tick_run.not_checked_count(doc()), 0)
        for text in ("NOT CHECKED: one read failed\n" + doc(), "not checked: x\n" + doc(), doc(["the owner of row 1 was read"])):
            rc, log = self.run_dry(text)
            self.assertEqual(rc, 0, text)
            self.assertFalse(log["clean"], text)
            self.assertGreaterEqual(pickup_tick_run.not_checked_count(text), 1, text)
        rc, log = self.run_dry(doc(rows=[{"ticket": "1", "action": "pick", "not_checked": ["owner missing"]}]))
        self.assertFalse(log["clean"])
        rc, log = self.run_dry("Refused: x\n" + doc())
        self.assertFalse(log["clean"])
        rc, log = self.run_dry(doc(), rc=1)
        self.assertFalse(log["clean"])

    def test_the_docs_say_apply_needs_no_prior_clean_dry_record(self):      # AP3: 1 comment, 1 docstring line
        with open(os.path.join(ROOT, "tools", "pickup_cron.sh")) as f:
            cron = f.read()
        self.assertNotRegex(cron, r"after 3 clean dry runs")
        self.assertRegex(cron, r"(?i)LIMIT:.*--apply needs no prior clean dry record")
        self.assertRegex(pickup_tick_run.__doc__, r"LIMIT: --apply needs no prior clean dry record")


if __name__ == "__main__":
    unittest.main()
