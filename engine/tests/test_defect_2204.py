"""Row 2204 (only the two cases that reproduce on main; AP1 foreign head, AP2 undecidable repo, AP3 unreadable reader and AP6 no new GitHub path are already covered by row 2171 and pass on main: dropped): resume and the pickup plan check the row's entry_head against the row's TARGET repo; back_move 2 -> 1 clears entry_head in the same write.
Stubs only: Dum-E, the commit reader and the mover are recording fakes; the guard is the pinned fixture on an in-memory bucket. Nothing real is called."""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import pickup_path  # noqa: E402
from bifrost import back_move, kv_ledger  # noqa: E402
from tests.fake_stage_sender import FakeStageSender  # noqa: E402

BIFROST, MAIN = "insyncalan/bifrost-2.0", "b" * 40
CLARK_SHA, GOOD_SHA = "ca3ce0d0" + "0" * 32, "a" * 40
QUOTE = "pick up (08-12-2026 10:00)"
DATA = {"repos": {"7": BIFROST}, "heads": {BIFROST: MAIN}}
GUARD = os.path.join(HERE, "..", "..", "tower-patch", "fixtures", "ledger_guard.live-03-12-3c76e6df.py")


class Fake:
    def __init__(self, known=(), exc=None, answer=None):
        self.log, self.known, self.exc, self.answer = [], set(known), exc, answer

    def client(self, op, payload, key, repo="DEFAULT"):
        self.log.append(("order", repo, payload["sha"]))
        return {"status": "done"}

    def commit_reader(self, repo, ref):
        self.log.append(("read", repo, ref))
        if self.exc:
            raise self.exc
        if self.answer is not None:
            return self.answer
        if ref in self.known:
            return {"status": "done", "detail": {"sha": ref}}
        return {"status": "failed", "detail": {"err": "No commit found for SHA"}}

    def count(self, kind):
        return len([e for e in self.log if e[0] == kind])


def resume(fake, head=CLARK_SHA, data=DATA):
    def decide(rows, tickets_, hd, pickup, dt, apply=False, limit=None, stopped=(), failed=()):
        return [{"ticket": t, "stage": 2, "action": "resume", "head": head, "resumed": "branch order only"} for t in tickets_]
    with mock.patch.object(pickup_path, "kv_decide", decide), mock.patch.object(pickup_path, "_load", lambda inputs, key: (data or {}).get(key)):
        return pickup_path.kv_run({"7": {"stage": 2}}, [], ["7"], MAIN, QUOTE, {}, apply=True, mover=None, client=fake.client, commit_reader=fake.commit_reader)["rows"][0]


class Entry:
    def __init__(self, value, revision):
        self.value, self.revision = value, revision


class Bucket:
    def __init__(self, rows):
        self.d = {k: (json.dumps(v).encode(), 5) for k, v in rows.items()}
        self.updates = 0

    async def get(self, key):
        v, r = self.d[key]
        return Entry(v, r)

    async def keys(self):
        return list(self.d)

    async def update(self, key, data, last=None):
        if self.d[key][1] != last:
            raise RuntimeError("wrong last sequence")
        self.updates += 1
        self.d[key] = (data, last + 1)
        return last + 1

    def row(self, key="12"):
        return json.loads(self.d[key][0])


class Defect2204(unittest.TestCase):
    def test_back_move_clears_entry_head_in_the_same_write(self):      # AP4
        spec = importlib.util.spec_from_file_location("ledger_guard_fixture_2204", GUARD)
        guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(guard)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        b = Bucket({"12": {"row": 12, "stage": 2, "stage_numbering": 2, "owner": "Owner-x", "entry_head": CLARK_SHA}})
        sender = FakeStageSender()      # main (row 2276): a stage move is one request to the Dum-E queue, not a write of this process
        k = sender.bind(kv_ledger.KVLedger(b, guard, by="tester", log_path=os.path.join(tmp, "moves.log"), stage_sender=sender))
        code, lines = back_move.run_kv(k, "12", "1", apply=True, event_id="e1")
        self.assertEqual(code, 0, lines)
        self.assertEqual(len(sender.requests), 1)      # 1 request: the move and the drop travel together
        pl = sender.requests[0]["payload"]
        self.assertEqual(pl["stage"], 1)
        self.assertIn("entry_head", pl["fields"])
        self.assertIsNone(pl["fields"]["entry_head"])      # a field gone from the row travels as None (stage_queue.diff_fields form)
        self.assertTrue(pl["fields"].get("back_move_key"))
        # NOT CHECKED: that the tower's ledger.correct removes a None field (the consumer is not in this repo)

    def test_hostile_sha_values_are_not_checked(self):      # AP5
        for bad in ("", None, "abc1234", "A" * 40, "g" * 40, ["a" * 40], 1234, "a" * 41):
            f = Fake(known=[GOOD_SHA])
            r = resume(f, head=bad)
            self.assertEqual((f.count("read"), f.count("order"), r["action"]), (0, 0, "skip"), repr(bad))
            self.assertTrue(r["skipped"].startswith("NOT CHECKED:"), repr(bad))


if __name__ == "__main__":
    unittest.main()
