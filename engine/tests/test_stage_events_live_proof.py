"""Row 1879 AP4, AP7, AP10: the read-only live proof tool (tools/stage_events_live_proof.py) on a fake store."""
import contextlib
import io
import json
import os
import sys
import tempfile
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import stage_events_live_proof as lp  # noqa: E402
from bifrost import stage_events as se  # noqa: E402

T0 = 1_800_000_000


def ev(t, rev, to=3):
    return {"ticket": t, "from": 2, "to": to, "ts": T0, "actor": "a", "role": None, "basis": "b", "pr": None, "source_rev": rev}


class TheProof(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def f(self, name, text):
        p = os.path.join(self.d, name)
        with open(p, "w") as fh:
            fh.write(text)
        return p

    def args(self, **kw):
        return types.SimpleNamespace(**dict(dict(movements=None, mode_file=None, movements_old=None, swap=T0 + 1), **kw))

    def run_it(self, a, events, why=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = lp.run(a, events, why, {})
        return rc, out.getvalue()

    def test_ap4_one_event_per_key_and_a_duplicate_key_fails(self):
        self.assertEqual(lp.ap4([ev("1", 5), ev("1", 6), ev("2", 5)])[0], "OK")
        self.assertEqual(lp.ap4([ev("1", 5), ev("1", 5)])[0], "FAIL")
        self.assertEqual(lp.ap4([{"ticket": "1"}])[0], "FAIL")
        self.assertEqual(lp.ap4([])[0], "NOT CHECKED")                # empty log is no pass

    def test_ap7_a_second_import_adds_0_only_when_every_line_is_in_the_log(self):
        line = {"t": T0, "row": 9, "from": 1, "to": 2}
        logged = se.import_event(line)
        self.assertEqual(lp.ap7([logged], [line])[0], "OK")
        self.assertIn("adds 0", lp.ap7([logged], [line])[1])
        r = lp.ap7([logged], [line, {"t": T0 + 1, "row": 9, "from": 2, "to": 3}])
        self.assertEqual(r[0], "FAIL")
        self.assertIn("adds 1", r[1])
        self.assertEqual(lp.ap7([logged], [])[0], "FAIL")             # no lines proves nothing

    def test_ap10_flag_file_reads_the_old_path_and_the_old_file_is_kept(self):
        m = self.f("mode", "file\n")
        old = self.f("mv.jsonl", json.dumps({"t": T0, "row": 1, "from": 1, "to": 2}) + "\n")
        st, msg = lp.ap10(m, old)
        self.assertEqual(st, "OK")
        self.assertIn("mode=file", msg)
        self.assertIn("source_now=file", msg)
        self.assertEqual(lp.ap10(m, self.f("empty", ""))[0], "FAIL")
        self.assertEqual(lp.ap10(m, os.path.join(self.d, "nope"))[0], "NOT CHECKED")

    def test_ap10_a_missing_mode_file_means_no_flag_so_the_log_is_read(self):
        st, msg = lp.ap10(os.path.join(self.d, "no-mode"), None)
        self.assertEqual(st, "OK")
        self.assertIn("mode=%s" % se.mode_of(None), msg)
        self.assertIn("source_now=%s" % se.source(None), msg)

    def test_an_unreadable_log_is_not_checked_exit_2_never_an_empty_pass(self):
        rc, out = self.run_it(self.args(), None, "the event log could not be read: X")
        self.assertEqual(rc, 2)
        self.assertIn("ap4=NOT CHECKED", out)

    def test_all_ok_exits_0_and_a_failure_exits_1(self):
        line = {"t": T0, "row": 9, "from": 1, "to": 2}
        mv = self.f("mv", json.dumps(line) + "\n")
        mode = self.f("mode", "log")
        a = self.args(movements=mv, mode_file=mode, movements_old=mv)
        rc, out = self.run_it(a, [se.import_event(line)])
        self.assertEqual(rc, 0, out)
        rc, _ = self.run_it(a, [ev("1", 1), ev("1", 1), se.import_event(line)])
        self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()
