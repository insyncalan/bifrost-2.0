"""A fake KV for the merge-event tests: an in-memory bucket with revisions and compare-and-set (update raises on a wrong last, put and create are not offered), under the real kv_ledger.KVLedger and the tower-ref ledger_guard.write. Nothing real is opened or written."""
import json
import os
import sys
import weakref

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import guard_numbering2  # noqa: E402
guard_numbering2.use()   # tower-ref + the two guard patches (row 1878 step 6b)
import ledger_guard  # noqa: E402
from bifrost import kv_ledger  # noqa: E402
from fake_stage_sender import FakeStageSender  # noqa: E402


class WrongLast(Exception):
    pass


class Entry:
    def __init__(self, value, revision):
        self.value, self.revision = value, revision


class Bucket:
    def __init__(self, rows):
        self.d = {str(k): (json.dumps(v).encode(), i + 1) for i, (k, v) in enumerate(rows.items())}
        self.rev = len(self.d)
        self.updates = []
        self.before_update = None      # test hook: called with the key just before an update is checked

    async def keys(self):
        return list(self.d)

    async def get(self, k):
        if str(k) not in self.d:
            class KeyNotFoundError(Exception):
                pass
            raise KeyNotFoundError(k)
        v, r = self.d[str(k)]
        return Entry(v, r)

    async def update(self, k, data, last=None):
        if self.before_update:
            self.before_update(str(k))
        if self.d[str(k)][1] != last:
            raise WrongLast("wrong last sequence")
        self.rev += 1
        self.d[str(k)] = (data, self.rev)
        self.updates.append(str(k))
        return self.rev

    def row(self, k):
        return json.loads(self.d[str(k)][0])


def kvl(rows, by="t"):
    b = Bucket(rows)
    sender = FakeStageSender()
    k = sender.bind(kv_ledger.KVLedger(b, ledger_guard, by=by, stage_sender=sender))      # row 2276: a stage change is one request to the fake queue, applied to the fake guard the ledger has at that moment
    weakref.finalize(k, k.loop.close)  # the fake ledger owns an event loop: close it when the ledger is collected
    k.bucket = b
    return k
