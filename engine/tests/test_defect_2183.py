"""Row 2183: merge_tick_run, merge_tick, board_tick, shadow_daily and poll_events fail closed. A lost poll.json is NOT CHECKED (no priming); a deep file does not stop the merge tick; duplicate cards and bad evidence are refused; a bad event is not repeated; a future mtime, a dry run, a bad outbox and deferred orders are told. Fake KV, tmp dirs and stubs only; nothing real is opened or sent."""
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from tests import kvfake_merge as fk  # noqa: E402
from tests.test_kv_merge_event import krow  # noqa: E402
from tests.test_w9_4b_poller import EVENTS, PLAN, Fake  # noqa: E402
from bifrost import poller  # noqa: E402
from bifrost.collector import Collector  # noqa: E402
import board_tick  # noqa: E402
import merge_tick_run  # noqa: E402
import shadow_daily  # noqa: E402
from tests.fake_stage_sender import with_fake_sender  # noqa: E402

PLANREPO = "insyncalan/clark-plan"
FIELD = 4242
OPTIONS = {"status": {"5 Merged": "OPT_MERGED", "4 Ready to Merge": "OPT_4", "5 Merged ": "x"}}
DEEP = "[" * 200000 + "]" * 200000


def item(n, status):
    return {"id": "PVTI_%d" % n, "type": "Issue", "status": status, "content": {"repository": PLANREPO, "number": n}}


class Client:
    def __init__(self):
        self.calls = []

    def __call__(self, op, pl, key):
        self.calls.append((op, pl, key))
        return {"status": "done"}


def merged_event():
    got = []
    col = Collector(emit=got.append, plan_repo=PLAN)
    poller.poll_once(Fake(EVENTS), PLAN, {}, col.ingest, prime=False)
    return [e for e in got if e["name"] == "MERGED"][0]


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.sd = d.name
        self.put("poll.json", {"last_id": 50})
        self.put("items.json", [item(7, "4 Ready to Merge")])
        self.put("board-options.json", OPTIONS)
        self.kv = fk.kvl({"7": krow(pr=11)})
        self.fetch = Fake(EVENTS[:2], per_page=30)
        self.client = Client()

    def put(self, name, data):
        Path(self.sd, name).write_text(data if isinstance(data, str) else json.dumps(data))

    def pending(self):
        return json.loads(Path(self.sd, "merge-events.json").read_text())

    def reopen(self, by):
        n = with_fake_sender(fk.kv_ledger.KVLedger(self.kv.bucket, self.kv.guard, by="t"))
        n.bucket = self.kv.bucket
        return n

    def run_it(self, extra=(), fetch=None, now=None):
        lines = []
        rc = merge_tick_run.main(["--repo", PLAN, "--state-dir", self.sd, "--no-done-check"] + list(extra), fetch=fetch or self.fetch, opener=self.reopen, client=self.client, out=lines.append, now=now)
        return rc, "\n".join(lines)


class Defect2183(Base):
    def test_a_lost_poll_file_is_not_checked_not_primed(self):
        for lost in (None, "{}"):
            if lost is None:
                os.remove(os.path.join(self.sd, "poll.json"))
            else:
                self.put("poll.json", lost)
            self.fetch = Fake(EVENTS[:2], per_page=30)
            rc, out = self.run_it()
            self.assertEqual(rc, 2, out)
            self.assertIn("NOT CHECKED: poll", out)
            self.assertNotIn("poll=primed", out)
            self.assertEqual(self.fetch.calls, [])      # no poll was made
            self.assertFalse(os.path.exists(os.path.join(self.sd, "poll.json")) and json.loads(Path(self.sd, "poll.json").read_text()) != {})      # nothing was saved
        # the first-run flag lets a really new file prime, once, by hand
        os.remove(os.path.join(self.sd, "poll.json"))
        rc, out = self.run_it(["--first-run"])
        self.assertIn("poll=primed", out)
        self.assertEqual(json.loads(Path(self.sd, "poll.json").read_text())["last_id"], 103)
        # last_id must be an int below 2**53, flag or not
        for bad in (10 ** 21, 2 ** 53, True, "5", -1, 1.5):
            self.put("poll.json", {"last_id": bad})
            self.fetch = Fake(EVENTS[:2], per_page=30)
            rc, out = self.run_it(["--first-run"])
            self.assertEqual((rc, self.fetch.calls), (2, []), repr(bad))
            self.assertIn("NOT CHECKED: poll", out)

    def test_a_deep_file_does_not_stop_the_merge_tick(self):
        self.assertIsNone(shadow_daily.load_json(self._deep("deep.json")))      # RecursionError is NOT CHECKED for that file
        self.put("items.json", DEEP)
        rc, out = self.run_it()
        self.assertEqual(rc, 2, out)
        self.assertIn("board items not read", out)
        self.assertIn("written=1", out)      # the merge was still recorded
        self.assertEqual(self.kv.bucket.row("7")["stage"], 5)
        # the board tick says NOT CHECKED, no crash
        lines = []
        brc = board_tick.main(["--state-dir", self.sd], opener=self.reopen, client=self.client, out=lines.append)
        self.assertEqual(brc, 2)
        self.assertTrue(any("NOT CHECKED" in x for x in lines))
        # a deep pending file and a deep poll state are NOT CHECKED, not a crash
        self.put("merge-events.json", DEEP)
        rc, out = self.run_it()
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: pending events file", out)
        os.remove(os.path.join(self.sd, "merge-events.json"))
        self.put("poll.json", DEEP)
        rc, out = self.run_it()
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", out)

    def _deep(self, name):
        self.put(name, DEEP)
        return os.path.join(self.sd, name)

    def test_duplicate_cards_is_one_function_and_skips_unreadable_items(self):      # Hawkeye read 1118: a second def dropped the dict guard (float item -> AttributeError)
        import re
        src = open(os.path.join(os.path.dirname(shadow_daily.__file__), "shadow_daily.py")).read()
        self.assertEqual(len(re.findall(r"^def duplicate_cards\(", src, re.M)), 1)
        card = lambda n: {"type": "Issue", "content": {"repository": shadow_daily.PLAN_REPO, "number": n}}      # noqa: E731
        self.assertEqual(shadow_daily.duplicate_cards([card(7), float("nan"), None, "x", card(7), card(True), card(8)]), {"7"})
        self.assertFalse(shadow_daily.duplicate_cards([card(1), card(2), 3]))
        self.assertEqual(shadow_daily.duplicate_cards("not a list"), set())

    def test_duplicate_cards_and_bad_evidence_are_refused(self):
        # a: two cards for ticket 7: no order, NOT CHECKED for that ticket
        self.put("items.json", [item(7, "4 Ready to Merge"), item(8, "4 Ready to Merge"), dict(item(7, "4 Ready to Merge"), id="PVTI_77")])
        self.put("poll.json", {"last_id": 50})
        rc, out = self.run_it(["--send", "--status-field", str(FIELD)])
        self.assertEqual(self.client.calls, [])
        self.assertIn("NOT CHECKED: ticket 7", out)
        self.assertIn("more than one board card", out)
        self.assertEqual(rc, 2)
        # b: evidence that is not 40 hex: the move is refused, the row is not moved
        self.kv = fk.kvl({"7": krow(pr=11)})
        bad = dict(merged_event(), evidence="x")
        self.put("merge-events.json", [bad])
        self.put("poll.json", {"last_id": 50})
        rc, out = self.run_it(fetch=Fake([], per_page=30))
        self.assertEqual((rc, self.kv.bucket.updates, self.kv.bucket.row("7")["stage"]), (2, [], 4), out)
        self.assertIn("NOT CHECKED: ticket 7", out)
        self.assertIn("evidence", out)

    def test_a_bad_event_is_not_repeated_every_run(self):
        for ev in (["x"], "x", None, 5, {"a": 1}):
            self.kv = fk.kvl({"7": krow(pr=11)})
            self.put("merge-events.json", [dict(merged_event(), evidence=ev)])
            self.put("poll.json", {"last_id": 50})
            rc, out = self.run_it(fetch=Fake([], per_page=30))      # run 1: told once, no traceback, the KV is not written
            self.assertEqual((rc, self.kv.bucket.updates), (2, []), repr(ev))
            self.assertIn("NOT CHECKED: ticket 7", out)
            self.assertEqual(self.pending(), [], repr(ev))      # pruned in the same run
            rc, out = self.run_it(fetch=Fake([], per_page=30))      # run 2: nothing repeats
            self.assertNotIn("NOT CHECKED: ticket 7", out)
            self.assertEqual(rc, 0, out)

    def test_future_mtime_dry_run_outbox_and_deferred(self):
        far = time.time() + 30 * 86400
        # a: a future items.json is not fresh (merge tick run, with --send)
        os.utime(os.path.join(self.sd, "items.json"), (far, far))
        rc, out = self.run_it(["--send", "--status-field", str(FIELD)])
        self.assertEqual(self.client.calls, [])
        self.assertIn("NOT CHECKED: board items file is in the future", out)
        self.assertIn("written=1", out)
        # b: the same in board_tick
        self.kv = fk.kvl({"7": krow(stage=5, sub=None, stage_numbering=2, gh_state={"merge_sha": "ab" * 20})})
        lines = []
        brc = board_tick.main(["--state-dir", self.sd, "--send", "--status-field", str(FIELD)], opener=self.reopen, client=self.client, out=lines.append)
        self.assertEqual((brc, self.client.calls), (2, []))
        self.assertTrue(any("in the future" in x for x in lines), lines)
        # c: a dry run changes no file: a 0-byte and an existing non-sqlite outbox keep bytes, size and mode
        now = time.time()
        os.utime(os.path.join(self.sd, "items.json"), (now, now))
        for content in (b"", b"not a database at all"):
            p = os.path.join(self.sd, "outbox.db")
            Path(p).write_bytes(content)
            os.chmod(p, 0o644)
            before = (Path(p).read_bytes(), os.stat(p).st_mode)
            lines = []
            brc = board_tick.main(["--state-dir", self.sd, "--team-outbox", p, "--team-field", "9"], opener=self.reopen, client=self.client, out=lines.append)
            self.assertEqual((Path(p).read_bytes(), os.stat(p).st_mode), before)
            self.assertEqual(self.client.calls, [])
            self.assertEqual(brc, 2)
        # d: a non-sqlite outbox with --send is caught BEFORE any order: no order sent, a line says so
        p = os.path.join(self.sd, "outbox.db")
        Path(p).write_bytes(b"not a database at all")
        lines = []
        brc = board_tick.main(["--state-dir", self.sd, "--send", "--status-field", str(FIELD), "--team-outbox", p, "--team-field", "9"], opener=self.reopen, client=self.client, out=lines.append)
        self.assertEqual((brc, self.client.calls), (2, []))
        self.assertTrue(any("not a sqlite file" in x for x in lines), lines)
        self.assertTrue(any(x.startswith("board-tick ") for x in lines), lines)      # the log line is still written
        self.assertEqual(Path(p).read_bytes(), b"not a database at all")
        # e: 25 orders with --send and --max-orders 20: 5 deferred are counted in not_checked
        rows = {str(n): krow(stage=5, sub=None, stage_numbering=2, gh_state={"merge_sha": "ab" * 20}) for n in range(100, 125)}
        self.kv = fk.kvl(rows)
        self.put("items.json", [item(n, "4 Ready to Merge") for n in range(100, 125)])
        lines = []
        brc = board_tick.main(["--state-dir", self.sd, "--send", "--status-field", str(FIELD)], opener=self.reopen, client=self.client, out=lines.append)
        self.assertEqual(len(self.client.calls), 20)
        self.assertEqual(brc, 2)
        self.assertTrue(any("5 orders deferred" in x for x in lines), lines)
        self.assertTrue(lines[-1].startswith("board-tick ") and "not_checked=1 " in lines[-1] and "deferred=5" in lines[-1], lines[-1])

    def test_only_outbox_errors_are_not_checked_other_errors_are_raised(self):      # Wanda 11:55 read: the team step catches sqlite3.Error and OSError, not every Exception
        import sqlite3
        from unittest import mock
        p = os.path.join(self.sd, "outbox.db")
        con = sqlite3.connect(p)
        con.execute("CREATE TABLE t (a)")
        con.commit()
        con.close()
        argv = ["--state-dir", self.sd, "--team-outbox", p, "--team-field", "9"]
        for exc in (sqlite3.OperationalError("boom"), PermissionError("no")):
            lines = []
            with mock.patch.object(board_tick.notifier, "open_outbox_readonly", side_effect=exc):
                brc = board_tick.main(argv, opener=self.reopen, client=self.client, out=lines.append)
            self.assertEqual(brc, 2, repr(exc))
            self.assertTrue(any("cannot be opened" in x for x in lines), lines)
        with mock.patch.object(board_tick.notifier, "open_outbox_readonly", side_effect=RuntimeError("a bug")):
            with self.assertRaises(RuntimeError):
                board_tick.main(argv, opener=self.reopen, client=self.client, out=[].append)
        self.assertEqual(self.client.calls, [])

    def test_a_normal_merge_run_is_unchanged_2183(self):
        rc, out = self.run_it(["--send", "--status-field", str(FIELD)])
        self.assertEqual(rc, 0, out)
        self.assertIn("poll=ok events=2 written=1", out)
        self.assertEqual((self.kv.bucket.row("7")["stage"], self.kv.bucket.updates), (5, ["7"]))
        self.assertEqual([c[0] for c in self.client.calls], ["project.field.set"])
        self.assertEqual(self.pending(), [])
        # a good outbox in a dry board tick is read, not changed
        from bifrost import notifier
        p = os.path.join(self.sd, "ok.db")
        notifier.open_outbox(p).close()
        before = Path(p).read_bytes()
        lines = []
        brc = board_tick.main(["--state-dir", self.sd, "--team-outbox", p, "--team-field", "9"], opener=self.reopen, client=self.client, out=lines.append)
        self.assertEqual(brc, 0, lines)
        self.assertEqual(Path(p).read_bytes(), before)
        self.assertTrue(any("team orders dry-run sent=0 pending=0" in x for x in lines), lines)


if __name__ == "__main__":
    unittest.main()
