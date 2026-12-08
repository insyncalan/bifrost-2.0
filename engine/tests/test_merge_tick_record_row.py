"""Row 2110: a shipped record row (engine stage 5/6, pr null, no merge sha: no PR, no file change) is not a NOT CHECKED line in the board sweeper, so the tick exits 0; a merged row that has a pr and no merge sha still gives the line and exit 2; a dry tick with nothing to do prints its run line and exits 0.
Real tools/merge_tick.main and tools/merge_tick_run.main on a fake bucket under the real KVLedger, a fake board file, a fake client. Nothing real is opened or sent."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from tests import kvfake_merge as fk  # noqa: E402
from tests.test_kv_merge_event import krow  # noqa: E402
from tests.test_w9_4b_poller import PLAN, Fake  # noqa: E402
import merge_tick  # noqa: E402
import merge_tick_run  # noqa: E402
from tests.fake_stage_sender import with_fake_sender  # noqa: E402

REPO = "insyncalan/clark-plan"
NO_SHA = "NOT CHECKED: ticket 1: no merge sha on the row (no order)"


def item(n, status):
    return {"id": "PVTI_%d" % n, "type": "Issue", "status": status, "content": {"repository": REPO, "number": n}}


class Record(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.sd = d.name

    def put(self, name, data):
        p = os.path.join(self.sd, name)
        Path(p).write_text(json.dumps(data))
        return p

    def reopen(self, k):
        n = with_fake_sender(fk.kv_ledger.KVLedger(k.bucket, k.guard, by="t"))
        n.bucket = k.bucket
        return n

    def tick(self, k, board):
        argv = ["--kv", "--events", self.put("e.json", []), "--board-json", self.put("b.json", board)]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = merge_tick.main(argv, opener=lambda by: self.reopen(k), client=lambda *a: {"status": "done"})
        return rc, out.getvalue()

    def test_no_sha_record_row_exits_0(self):
        k = fk.kvl({"1": krow(stage=5, sub=None, pr=None)})
        rc, out = self.tick(k, [item(1, "1 Ready for Build")])
        self.assertEqual(rc, 0, out)
        self.assertNotIn("NOT CHECKED", out)
        self.assertIn("not_checked=0", out)

    def test_merge_row_without_sha_still_exit_2(self):
        k = fk.kvl({"1": krow(stage=5, sub=None, pr=7)})
        rc, out = self.tick(k, [item(1, "4 In Review")])
        self.assertEqual(rc, 2, out)
        self.assertEqual(out.count(NO_SHA), 1, out)

    def test_dry_tick_exit_0(self):
        self.put("poll.json", {"last_id": 50})
        self.put("items.json", [item(1, "4 In Review")])
        k = fk.kvl({"1": krow()})
        lines = []
        rc = merge_tick_run.main(["--repo", PLAN, "--state-dir", self.sd], fetch=Fake([], per_page=30), opener=lambda by: self.reopen(k), client=lambda *a: {"status": "done"}, out=lines.append)
        self.assertEqual(rc, 0, lines)
        self.assertRegex(lines[-1], r"^merge-tick-run \d{4}-\d\d-\d\d \d\d:\d\d poll=\S+ events=0 written=0 sweep_orders=0 sent=0 exit=0$")
