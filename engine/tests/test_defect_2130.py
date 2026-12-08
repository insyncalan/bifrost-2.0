"""clark-plan #2130: the pickup writes entry_head, the main sha the branch was ordered on, in the SAME guarded write as the stage 1 -> 2 move; stage 2 resume reads it back.
Real KVLedger on a fake bucket and a fake guard (engine/tests/test_kv_stage_dual_write.py shapes); Dum-E is a fake client. Nothing live."""
import asyncio
import json
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger  # noqa: E402
from fake_stage_sender import FakeStageSender  # noqa: E402
import pickup_path  # noqa: E402
from tests.test_entry_facts_queue_rows import HEAD, data, kvrows  # noqa: E402

QUOTE = "pick up 1 (06-12-2026 22:00)"
OTHER = "d" * 40


class Entry:
    def __init__(self, v, rev):
        self.value, self.revision = json.dumps(v).encode(), rev


class FakeBucket:
    def __init__(self, rows):
        self.rows = dict(rows)

    async def keys(self):
        return list(self.rows)

    async def get(self, k):
        return Entry(self.rows[k], 7)


class FakeGuard:
    def __init__(self, refuse=False):
        self.writes, self.refuse = [], refuse

    async def write(self, b, key, new, **kw):
        if self.refuse:
            raise kv_ledger.NotChecked("NOT CHECKED: the guard refused the write")
        self.writes.append((key, new, kw))
        return 8


def done(op, payload, key, repo=None):
    return {"status": "done"}


def not_done(op, payload, key, repo=None):
    return {"status": "failed"}


def run(stored, client=done, guard=None, extra=None):
    """run_kv on a one-row KV (ticket 1) -> (out, guard)"""
    g = guard or FakeGuard()
    kvl = kv_ledger.KVLedger(FakeBucket({"1": stored}), g, by="t", loop=asyncio.new_event_loop(), stage_sender=FakeStageSender()); kvl.stage_sender.bind(kvl)
    d = data(["1"], {"1": ["a.py"]}, **dict({"open_prs": {}, "repos": {"1": "insyncalan/bifrost-2.0"}, "heads": {"insyncalan/bifrost-2.0": HEAD}}, **(extra or {})))      # row 2171 AP3: no default repo      # row 2164 (Romanoff R4 02:33): open-prs is given (none open); no assert here changes
    tmp, inputs = tempfile.mkdtemp(), {}
    for k, v in d.items():
        inputs[k] = os.path.join(tmp, k + ".json")
        with open(inputs[k], "w") as f:
            json.dump(v, f)
    out = pickup_path.run_kv(kvl, ["1"], HEAD, QUOTE, inputs, apply=True, client=client, gate_writer=False)
    return out, g


class EntryHead(unittest.TestCase):
    def stage1(self):
        return kvrows({"1": 1})["1"]

    def test_pickup_writes_entry_head_with_the_move(self):
        out, g = run(self.stage1())
        self.assertEqual(out["rows"][0]["action"], "pick", out)
        (key, new, _), = g.writes
        self.assertEqual((key, new["stage"]), ("1", 2))
        self.assertRegex(new.get("entry_head", ""), r"^[0-9a-f]{40}$")

    def test_entry_head_is_the_checked_main_sha(self):
        out, g = run(self.stage1())
        (_, new, _), = g.writes
        self.assertEqual(new.get("entry_head"), HEAD)
        repos, heads = {"1": "code"}, {"code": OTHER}      # per-repo main sha: the branch is cut on it, so entry_head is it
        out, g = run(self.stage1(), extra={"repos": repos, "heads": heads})
        (_, new, _), = g.writes
        self.assertEqual(new.get("entry_head"), OTHER)

    def test_a_refused_move_writes_no_entry_head(self):
        g = FakeGuard(refuse=True)
        out, g = run(self.stage1(), guard=g)
        self.assertEqual(g.writes, [])
        self.assertNotIn("moved", out["rows"][0])
        out, g = run(self.stage1(), client=not_done)      # the branch order failed: no move, no entry_head
        self.assertEqual(g.writes, [])

    def test_resume_reads_entry_head(self):
        out, g = run(self.stage1())
        (_, written, _), = g.writes      # feed the row the pickup wrote back into the decision
        r = pickup_path.kv_decide({"1": written}, ["1"], "e" * 40, pickup_path.kv_pickup(QUOTE, now=0), data(["1"], {"1": ["a.py"]}))[0]
        self.assertEqual((r["action"], r["head"]), ("resume", HEAD))
        self.assertNotIn("not_checked", r)

    def test_no_entry_head_is_not_checked(self):
        r = pickup_path.kv_decide({"1": {"stage": 2, "stage_numbering": 2}}, ["1"], HEAD, pickup_path.kv_pickup(QUOTE, now=0), data(["1"], {"1": ["a.py"]}))[0]
        self.assertEqual(r["action"], "skip")
        self.assertIn("NOT CHECKED: the KV row has no entry_head", r["skipped"])


if __name__ == "__main__":
    unittest.main()
