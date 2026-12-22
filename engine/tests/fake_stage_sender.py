"""Row 2276: the test sender of a KVLedger that applies a stage move. It stands in for the Dum-E queue: no network, no queue, no cron.
It records every request it is sent and applies the request to the FAKE guard (a call of guard.write on the fake bucket with the row the request describes), so a test that asserts the row, the writes or the log still sees what it saw when the tick wrote in its own process."""
import json


class FakeStageSender:
    def __init__(self, bucket=None, guard=None, log_path=None, raises=None):
        """bucket, guard: the fake ones of the test (both None = record only, apply nothing). raises: an exception to raise on every call (QueueUnreachable for the unreachable-queue case)."""
        self.bucket, self.guard, self.log_path, self.raises = bucket, guard, log_path, raises
        self.requests = []
        self.ledger = None

    def bind(self, kvl):
        """Use the bucket, guard and log_path the KVLedger has AT CALL TIME (a test may swap kvl.guard after building it). Returns the ledger, so KVLedger(...) can be wrapped: sender.bind(KVLedger(..., stage_sender=sender))."""
        self.ledger = kvl
        return kvl

    def __call__(self, op, row, payload, key, by, reason):
        if self.raises is not None:
            raise self.raises
        self.requests.append({"op": op, "row": row, "payload": payload, "key": key, "by": by, "reason": reason})
        bucket, guard, log_path = self.bucket, self.guard, self.log_path
        if self.ledger is not None:
            bucket, guard, log_path = self.ledger.b, self.ledger.guard, self.ledger.log_path
        if guard is None or bucket is None:
            return None
        loop_run = self._run
        got = loop_run(bucket.get(str(row)))
        old, rev = json.loads(got.value.decode()), got.revision
        if payload["if_rev"] != rev:
            raise RuntimeError("fake queue: if_rev %r is not the revision %r" % (payload["if_rev"], rev))
        new = dict(old, stage=payload["stage"])
        if payload["sub_state"] is None:
            new.pop("sub_state", None)
        else:
            new["sub_state"] = payload["sub_state"]
        for k, v in (payload["fields"] or {}).items():
            if v is None and k in ("stage_numbering", "sub_state"):      # row 2411: fields.sub_state None clears the field (the tower consumer's rule for stage 5 and 6 rows)
                new.pop(k, None)
            else:
                new[k] = v
        cmd = key[len("tick-"):].rsplit("-", 2)[0]
        return loop_run(guard.write(bucket, str(row), new, by=by, cmd=cmd, mode="update", last=rev, old=old, reason=reason, log_path=log_path))

    @staticmethod
    def _run(coro):
        import asyncio
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(coro)
        finally:
            loop.close()


def with_fake_sender(kvl):
    """Give a KVLedger built without a sender the FakeStageSender bound to it (the guard and bucket it has at call time); returns the ledger. Row 2276."""
    kvl.stage_sender = FakeStageSender()
    kvl.stage_sender.bind(kvl)
    return kvl
