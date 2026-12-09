"""G11 board tick: tools/board_tick.py + bifrost/board_tick.py. A fake KV bucket under the real KVLedger, a fake items file, a fake client; nothing real is opened, sent or installed."""
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from tests import kvfake_merge as fk  # noqa: E402
from tests.test_kv_merge_event import krow  # noqa: E402
import board_tick  # noqa: E402
from bifrost import board_tick as pure  # noqa: E402
from tests.fake_stage_sender import with_fake_sender  # noqa: E402

PLANREPO = "insyncalan/clark-plan"
FIELD = 4242
NAMES = ["0 Backlog", "1 Ready for Build", "2 Build", "3 QA", "4 Ready to Merge", "5 Merged", "6 Released"]
OPTIONS = {"status": {n: "OPT_%d" % i for i, n in enumerate(NAMES + ["4 Rework"])}}
SHA = "ab12cd34" + "0" * 32
ROOT = Path(__file__).resolve().parents[2]


def item(n, status):
    return {"id": "PVTI_%d" % n, "type": "Issue", "status": status, "content": {"repository": PLANREPO, "number": n}}


def row(stage, **k):
    sub = k.pop("sub", None)
    return krow(stage=stage, sub=sub, stage_numbering=2, ts="2026-12-01T10:00:%02d" % stage, gh_state={"merge_sha": SHA}, **k)


class Client:
    def __init__(self, result=None, raises=()):
        self.calls, self.result, self.raises = [], result or {"status": "done"}, set(raises)

    def __call__(self, op, pl, key):
        self.calls.append((op, pl, key))
        if pl["item_id"] in self.raises:
            raise RuntimeError("boom")
        return self.result


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.sd = d.name
        self.client = Client()
        self.kv = fk.kvl({})

    def put(self, name, data):
        Path(self.sd, name).write_text(json.dumps(data))

    def setup(self, rows, items, options=OPTIONS):
        self.kv = fk.kvl(rows)
        self.put("items.json", items)
        if options is not None:
            self.put("board-options.json", options)
        elif os.path.exists(os.path.join(self.sd, "board-options.json")):
            os.remove(os.path.join(self.sd, "board-options.json"))

    def reopen(self, by):
        n = with_fake_sender(fk.kv_ledger.KVLedger(self.kv.bucket, self.kv.guard, by="t"))
        n.bucket = self.kv.bucket
        return n

    def run_it(self, extra=(), client=None):
        lines = []
        rc = board_tick.main(["--state-dir", self.sd] + list(extra), opener=self.reopen, client=client or self.client, out=lines.append)
        return rc, "\n".join(lines)

    def send(self, extra=()):
        return self.run_it(["--send", "--status-field", str(FIELD)] + list(extra))


class Plan(Base):
    def test_a_card_behind_the_ledger_gets_one_order_for_every_stage_0_to_6(self):
        rows = {str(i + 1): row(i) for i in range(1, 7)}
        board = {str(i + 1): {"status": "0 Backlog"} for i in range(1, 7)}
        items = {str(i + 1): "PVTI_%d" % (i + 1) for i in range(1, 7)}
        p = pure.plan(rows, board, items, revisions={t: 10 + int(t) for t in rows})
        self.assertEqual([(o["ticket"], o["to"]) for o in p["orders"]], [(str(i + 1), NAMES[i]) for i in range(1, 7)])
        self.assertEqual((p["same"], p["ahead"], p["not_checked"]), (0, 0, []))
        # stage 0: a card at the lowest rank is never behind it; the one stage-0 order is a card below 0, so 0 is covered by the name table instead
        for text, rank in (("0 Backlog", 0), ("0 Ticket review", 0), ("1 Ready for Build", 1), ("1 Not started", 1), ("4 Rework", 4), ("6 Merge ready", 4), ("7 Merged", 5), ("8 Released", 6)):
            self.assertEqual(pure.RANK[text], rank, text)
        p = pure.plan({"9": row(4, sub="rework")}, {"9": {"status": "3 QA"}}, {"9": "PVTI_9"}, revisions={"9": 5})
        self.assertEqual([(o["to"], o["key"]) for o in p["orders"]], [("4 Rework", "BOARD_SET:9:status:rework:5")])
        p = pure.plan({"9": row(0)}, {"9": {"status": "0 Backlog"}}, {"9": "PVTI_9"})
        self.assertEqual((len(p["orders"]), p["same"]), (0, 1))

    def test_kv_is_read_only_and_a_stale_or_missing_items_file_sends_nothing(self):
        self.setup({"1": row(3)}, [item(1, "2 Build")])
        with mock.patch.object(sqlite3, "connect", side_effect=AssertionError("sqlite touched")):
            rc, out = self.run_it()
            self.assertEqual(rc, 0, out)
            rc, out = self.send()
        self.assertEqual((rc, self.kv.bucket.updates, len(self.client.calls)), (0, [], 1))
        # a missing items file: NOT CHECKED, exit 2, 0 calls
        os.remove(os.path.join(self.sd, "items.json"))
        self.client.calls.clear()
        for extra in ((), ("--send", "--status-field", str(FIELD))):
            rc, out = self.run_it(extra)
            self.assertEqual((rc, self.client.calls), (2, []))
            self.assertIn("NOT CHECKED: board items file", out)
        # a stale file: sends nothing with --send; a dry run still reads it
        self.put("items.json", [item(1, "2 Build")])
        old = time.time() - 3 * 3600
        os.utime(os.path.join(self.sd, "items.json"), (old, old))
        rc, out = self.send()
        self.assertEqual((rc, self.client.calls), (2, []))
        self.assertIn("min old", out)
        rc, out = self.run_it()
        self.assertEqual(rc, 0, out)
        # --db is refused, an unreachable KV is one NOT CHECKED line and no fallback
        rc, out = self.run_it(["--db", "x.sqlite"])
        self.assertEqual((rc, self.client.calls), (2, []))
        lines = []
        rc = board_tick.main(["--state-dir", self.sd], opener=lambda by: None, client=self.client, out=lines.append)
        self.assertEqual((rc, self.client.calls), (2, []))
        self.assertIn("exit=2", lines[-1])


class Revision(Base):
    def test_the_marker_for_stages_0_to_4_is_the_ledger_revision_not_ts(self):
        args = ({"1": row(3)}, {"1": {"status": "2 Build"}}, {"1": "PVTI_1"})
        a = pure.plan(*args, revisions={"1": 7})["orders"][0]["key"]
        b = pure.plan(*args, revisions={"1": 8})["orders"][0]["key"]
        c = pure.plan(*args, revisions=lambda t: 7)["orders"][0]["key"]
        self.assertEqual((a, b, c), ("BOARD_SET:1:status:qa:7", "BOARD_SET:1:status:qa:8", a))      # two moves through one stage = two keys; one revision = one key
        r = dict(row(3), ts="other text")
        self.assertEqual(pure.plan({"1": r}, *args[1:], revisions={"1": 7})["orders"][0]["key"], a)      # ts plays no part
        p = pure.plan({"5": row(5)}, {"5": {"status": "4 Ready to Merge"}}, {"5": "PVTI_5"}, revisions={"5": 99})
        self.assertEqual(p["orders"][0]["key"], "BOARD_SET:5:status:merged:ab12cd34")      # 5 and 6 keep the merge sha8
        for revs in (None, {}, {"1": None}, {"1": True}, {"1": "7"}, {"1": -1}, lambda t: 1 / 0):
            p = pure.plan(*args, revisions=revs)
            self.assertEqual(p["orders"], [])
            self.assertEqual(p["not_checked"], ["NOT CHECKED: ticket 1: no ledger revision for the row (no order)"])

    def test_a_ticket_that_revisits_a_stage_gets_a_new_key_through_the_tool(self):
        self.setup({"1": row(3)}, [item(1, "2 Build")])
        self.send()
        first = self.client.calls[-1][2]
        self.send()
        self.assertEqual(self.client.calls[-1][2], first)      # a lost order: the same revision, the same key
        self.kv.bucket.d["1"] = (self.kv.bucket.d["1"][0], 50)      # the row was written again (a rework and back): a new revision
        self.send()
        self.assertEqual((self.client.calls[-1][2] != first, self.kv.bucket.updates), (True, []))


class Robust(Base):
    def test_odd_input_is_not_checked_and_never_raises(self):
        for args in ((None, {}, {}), ([], {}, {}), ({}, None, {}), ({"1": row(3)}, [], None), ({}, {}, [])):
            p = pure.plan(*args)
            self.assertEqual(p["orders"], [])
        self.assertEqual(len(pure.plan(None, {}, {})["not_checked"]), 1)
        p = pure.plan({"1": "text", "2": None, "3": row(3)}, {"1": {"status": "2 Build"}, "3": {"status": "2 Build"}}, {"3": "PVTI_3"}, revisions={"3": 1})
        self.assertIn("NOT CHECKED: ticket 1: the KV row is not an object (no order)", p["not_checked"])
        self.assertEqual(len(p["orders"]), 1)
        p = pure.plan({"1": row(3)}, {"1": {"status": "2 Build"}}, {"1": "PVTI_1"}, revisions={"1": 1}, dups={"1"})
        self.assertEqual((p["orders"], p["not_checked"]), ([], ["NOT CHECKED: ticket 1: more than one card on the board (no order)"]))

    def test_two_cards_for_one_ticket_get_no_order(self):
        self.setup({"1": row(3), "2": row(3)}, [item(1, "2 Build"), dict(item(1, "1 Ready for Build"), id="PVTI_X"), item(2, "2 Build")])
        rc, out = self.send()
        self.assertEqual((rc, [c[1]["item_id"] for c in self.client.calls]), (2, ["PVTI_2"]))
        self.assertIn("NOT CHECKED: ticket 1: more than one card on the board (no order)", out)


class Forward(Base):
    def test_a_card_ahead_is_not_checked_and_never_moved(self):
        self.setup({"1": row(2), "2": row(5), "3": row(4, sub="rework"), "4": row(5), "5": row(3)},
                   [item(1, "4 Ready to Merge"), item(2, "6 Released"), item(3, "4 Ready to Merge"), item(4, "7 Merged"), item(5, "3 QA")])
        rc, out = self.send()
        self.assertEqual((rc, [c[2] for c in self.client.calls]), (0, ["BOARD_SET:1:back:build:1", "BOARD_SET:2:back:merged:ab12cd34"]))
        self.assertNotIn("ahead of", out)
        self.assertIn("back=2", out)
        self.assertIn("ahead=2", out)
        self.assertIn("same=3", out)      # rework vs ready to merge and old '7 Merged' at 5 are the same rank; ticket 5 is the same too
        self.assertNotIn("ticket 3: the board", out)


class Dry(Base):
    def test_dry_run_lists_the_orders_and_calls_nothing(self):
        self.setup({"1": row(3), "2": row(4)}, [item(1, "2 Build"), item(2, "4 Ready to Merge")])
        rc, out = self.run_it()
        self.assertEqual((rc, self.client.calls, self.kv.bucket.updates), (0, [], []))
        self.assertIn("board tick dry-run orders=1 sent=0 same=1 ahead=0 not_checked=0", out)
        self.assertRegex(out, r"would send ticket 1 status '2 Build' -> '3 QA' key BOARD_SET:1:status:qa:\d+\b")
        rc, out = self.run_it(["--status-field", str(FIELD)])      # a field id alone is still dry
        self.assertEqual((rc, self.client.calls), (0, []))
        self.assertEqual(sorted(os.listdir(self.sd)), ["board-options.json", "board-tick.lock", "items.json"])


class Send(Base):
    def test_send_calls_project_field_set_with_option_id_and_key(self):
        self.setup({"1": row(3), "2": row(5), "3": row(6), "4": row(2)}, [item(1, "2 Build"), item(2, "4 Ready to Merge"), item(3, "5 Merged"), item(4, "1 Ready for Build")])
        rc, out = self.send()
        self.assertEqual(rc, 0, out)
        got = {c[2].split(":")[1]: c for c in self.client.calls}
        self.assertEqual(sorted(got), ["1", "2", "3", "4"])
        self.assertEqual(got["1"][0:2], ("project.field.set", {"project": 3, "item_id": "PVTI_1", "field_id": FIELD, "value": "OPT_3"}))
        self.assertRegex(got["1"][2], r"^BOARD_SET:1:status:qa:\d+$")
        self.assertEqual(got["2"][2], "BOARD_SET:2:status:merged:ab12cd34")      # the merge sweep key
        self.assertEqual((got["3"][2], got["3"][1]["value"]), ("BOARD_SET:3:status:released:ab12cd34", "OPT_6"))
        self.assertIn("sent=4", out)
        # refusals: no field, no options file, an options file that is empty or not an object, a TO text with no option id
        for opts, extra in ((OPTIONS, []), (None, ["--status-field", "1"]), ([], ["--status-field", "1"]), ({}, ["--status-field", "1"])):
            self.setup({"1": row(3)}, [item(1, "2 Build")], options=opts)
            self.client.calls.clear()
            rc, out = self.run_it(["--send"] + extra)
            self.assertEqual((rc, self.client.calls), (2, []))
            self.assertIn("REFUSED: send needs --status-field", out)
        self.setup({"1": row(3)}, [item(1, "2 Build")], options={"status": {"5 Merged": "X"}})
        rc, out = self.send()
        self.assertEqual((rc, self.client.calls), (2, []))
        self.assertIn("NOT CHECKED: ticket 1: no option id for status '3 QA'", out)


class Idem(Base):
    def test_second_run_plans_nothing_and_a_lost_order_keeps_its_key(self):
        self.setup({"1": row(3), "2": row(5)}, [item(1, "2 Build"), item(2, "4 Ready to Merge")])
        lost = Client(result={"status": "error"})
        rc, out = self.run_it(["--send", "--status-field", str(FIELD)], client=lost)
        self.assertEqual(rc, 2)
        self.assertIn("client said error", out)
        rc, out = self.send()
        self.assertEqual(rc, 0, out)
        self.assertEqual([c[2] for c in lost.calls], [c[2] for c in self.client.calls])      # the same keys again
        self.put("items.json", [item(1, "3 QA"), item(2, "5 Merged")])      # the fresh read after the moves
        self.client.calls.clear()
        rc, out = self.send()
        self.assertEqual((rc, self.client.calls), (0, []))
        self.assertIn("orders=0 sent=0 same=2", out)


class Skip(Base):
    def test_a_failing_card_does_not_block_the_next_and_exit_is_2(self):
        self.setup({"1": row(3), "2": row(3), "3": row(3), "4": row(3), "5": row(3), "6": row(5), "7": row(9)},
                   [item(1, "2 Build"), item(2, "2 Build"), item(3, "2 Build"), item(4, "2 Build"), item(5, "2 Build"), item(6, "2 Build"), item(7, "2 Build")])
        items = json.loads(Path(self.sd, "items.json").read_text())
        items[3]["id"] = "bad id"      # a bad item id
        del items[2]["id"]      # no item id
        self.put("items.json", items)
        c = Client(raises={"PVTI_1"})
        rc, out = self.run_it(["--send", "--status-field", str(FIELD)], client=c)
        self.assertEqual(rc, 2)
        self.assertEqual(sorted(x[1]["item_id"] for x in c.calls), ["PVTI_1", "PVTI_2", "PVTI_5", "PVTI_6"])      # all tried, the raising one did not stop the rest
        self.assertIn("NOT CHECKED: ticket 1: client raised", out)
        self.assertIn("ticket 3: no project item id", out)
        self.assertIn("ticket 4: bad item id", out)
        self.assertIn("ticket 7:", out)      # a row outside the stage rules
        self.assertIn("sent=3", out)
        # the cap: the rest wait for the next run
        self.setup({str(i): row(3) for i in range(1, 6)}, [item(i, "2 Build") for i in range(1, 6)])
        self.client.calls.clear()
        rc, out = self.send(["--max-orders", "2"])
        self.assertEqual(len(self.client.calls), 2)
        self.assertIn("deferred=3", out)

    def test_unknown_text_board_only_and_missing_card_are_not_checked(self):
        self.setup({"1": row(3), "2": row(3), "3": row(3)}, [item(1, "Weird"), item(2, "2 Build"), item(9, "2 Build")])
        self.kv.bucket.d["8"] = (b"{", 99)      # a key that cannot be read comes first
        rc, out = self.send(["--clear"])
        self.assertEqual(rc, 2)
        self.assertEqual(len(self.client.calls), 2)      # ticket 2 forward plus a clear for ticket 9
        self.assertIn("NOT CHECKED: ticket 1: board status 'Weird' has no stage", out)
        self.assertIn("NOT CHECKED: ticket 3: not on the board (no card is created)", out)
        self.assertIn("clear ticket 9", out)
        self.assertNotIn("ticket 8: on the board", out)
        self.assertLess(out.index("read of ticket 8 failed"), out.index("ticket 1: board status"))

    def test_without_clear_nothing_is_cleared_and_the_card_is_only_listed(self):
        # row 2255: same setup as the test above, no --clear: only ticket 2 is sent; the no-KV-row card is listed, never cleared
        self.setup({"1": row(3), "2": row(3), "3": row(3)}, [item(1, "Weird"), item(2, "2 Build"), item(9, "2 Build")])
        self.kv.bucket.d["8"] = (b"{", 99)
        rc, out = self.send()
        self.assertEqual(rc, 2)
        self.assertEqual(len(self.client.calls), 1)      # only ticket 2
        self.assertEqual(self.client.calls[0][1]["item_id"], "PVTI_2")
        self.assertIn("would clear ticket 9 status '2 Build'", out)
        self.assertIn("(--clear is off: not sent)", out)
        self.assertNotIn("NOT CHECKED: ticket 9: on the board, no KV row", out)      # the old text is no longer printed


class Cron(Base):
    def test_print_cron_never_carries_send_and_installs_nothing(self):
        lines = []
        before = sorted(os.listdir(self.sd))
        rc = board_tick.main(["--print-cron", "--state-dir", self.sd, "--python", "/py/python3", "--checkout", "/co"], out=lines.append)
        self.assertEqual((rc, sorted(os.listdir(self.sd))), (0, before))
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("# once, by hand") and "mkdir -p" in lines[0])
        m = re.match(r"^(\d+) \* \* \* \* flock -n \S+/board-tick\.cron\.lock timeout -k 10 600 /py/python3 /co/tools/board_tick\.py --state-dir \S+ >> \S+/logs/board-tick\.out 2>&1 \|\| echo \"NOT CHECKED: board-tick did not run or did not finish \(lock held, timeout or error\)\" >> \S+/logs/board-tick\.out$", lines[1])
        self.assertTrue(m, lines[1])
        self.assertNotIn("--send", " ".join(lines))
        self.assertTrue(int(m.group(1)) != 7 and int(m.group(1)) % 5 != 3)
        # exit codes: bad arguments and a state dir that is no folder are REFUSED (1); a held lock is 0 and does nothing
        self.assertEqual(board_tick.main(["--bogus"], out=lines.append), 1)
        out = []
        self.assertEqual(board_tick.main(["--state-dir", os.path.join(self.sd, "nope")], out=out.append), 1)
        self.assertIn("REFUSED", out[0])
        import fcntl
        with open(os.path.join(self.sd, "board-tick.lock"), "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            rc, out = self.run_it()
        self.assertEqual((rc, self.client.calls), (0, []))
        self.assertIn("busy", out)

    def test_run_line_and_install_doc_name_the_not_checked_items(self):
        self.setup({"1": row(3)}, [item(1, "2 Build")])
        rc, out = self.run_it()
        self.assertRegex(out.splitlines()[-1], r"^board-tick \d{4}-\d\d-\d\d \d\d:\d\d orders=1 sent=0 same=0 ahead=0 not_checked=0 deferred=0 exit=0$")
        doc = (ROOT / "docs" / "board-tick-install.md").read_text()
        for w in ("What one run does", "State folder", "Install", "Dry-run first", "Exit codes", "NOT CHECKED", "3 clean dry runs", "project.field.set", "board_sync", "field id", "option names", "--print-cron"):
            self.assertIn(w, doc)
        self.assertNotIn("--send\n", doc.split("Install")[1].split("##")[0].replace("never carries `--send`", ""))


if __name__ == "__main__":
    unittest.main()
