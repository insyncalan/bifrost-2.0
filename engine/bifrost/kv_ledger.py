"""kv_ledger: the one ledger is the NATS KV bucket ITEMS (Alan 30-11 23:25); this reads it for the tools that read the sqlite ledger and moves a ticket's stage through ledger_guard.write.

KV row (key = plan issue number): stage 0..8 (0 Ticket review, 1 Not started, 2 Building, 3 PR open, 4 In reads, 5 Reads passed, 6 Merge ready, 7 Merged, 8 Released), release, title, owner, pr, hold, src, by, ts and optional fields.
There is NO event log in the row: what the tools read from events (READY_CHECK_PASSED body and hash, BUILD_ENTRY_CHECKED head, QA_CHECK_RESULT per head) is NOT CHECKED here (NotChecked), never invented.

Stage map by the names (Jarvis 30-11 23:49): engine 0 Backlog = KV 0, engine 1 Ready for Build = KV 1, engine 2 Build = KV 2, engine 5 Merged = KV 7, engine 6 Released = KV 8.
Engine 3 QA, engine 4 Ready to Merge and 4R Rework wait for Wanda's ruling (PROVISIONAL below): READING maps KV 3..5 to engine 3 and KV 6 to engine 4 (a read, flagged provisional); WRITING engine 3, 4 or 4R raises NotChecked, nothing is written.

The guard is the tower's ledger_guard.py (NOT in this repo): `guard` is that module, passed in. Writes: guard.write(raw_bucket, key, new, by=, cmd=, mode="update", last=rev, old=, reason=, log_path=). With a GuardedKV bucket the guard also runs the tower stage gates (they read tower files and
refuse off the tower); with a plain bucket (FakeKV, dry runs) it does not, and log_path says where the one line goes. `apply` is False by default: a move is checked and described, nothing is written.
"""
import asyncio
import json

ENGINE_TO_KV = {0: 0, 1: 1, 2: 2, 5: 7, 6: 8}
NOT_WIRED = "NOT CHECKED: live KV not wired in this tool, run by the owner"      # the CLI --kv message of the tools that take a KVLedger from a function parameter only
PENDING_RULING = ("3", "4", "4R")                 # engine stages with no KV stage yet (Wanda)
KV_TO_ENGINE = {0: 0, 1: 1, 2: 2, 3: 3, 4: 3, 5: 3, 6: 4, 7: 5, 8: 6}      # 3, 4, 5 -> 3 and 6 -> 4 are PROVISIONAL
PROVISIONAL_KV = (3, 4, 5, 6)


class NotChecked(Exception):
    """A fact the KV does not hold, or a stage with no ruling yet: said as NOT CHECKED, never guessed."""


class KVLedger:
    def __init__(self, bucket, guard, by, log_path=None, loop=None):
        self.b, self.guard, self.by, self.log_path = bucket, guard, by, log_path
        self.loop = loop or asyncio.new_event_loop()

    def _run(self, coro):
        return self.loop.run_until_complete(coro)

    def close(self):
        self.loop.close()

    def rows(self):
        """{ticket text: row dict} for every item key (non-item keys start with _ and are left out)."""
        async def go():
            out = {}
            try:
                keys = await self.b.keys()
            except Exception:
                return out
            for k in keys:
                if str(k).isdigit():
                    try:
                        out[str(k)] = json.loads((await self.b.get(k)).value)
                    except Exception:
                        pass
            return out
        return self._run(go())

    def get(self, ticket):
        """(row dict, revision) or None."""
        async def go():
            try:
                e = await self.b.get(str(ticket))
                return json.loads(e.value), e.revision
            except Exception:
                return None
        return self._run(go())

    def kv_stage(self, ticket):
        got = self.get(ticket)
        s = got[0].get("stage") if got else None
        return s if isinstance(s, int) and 0 <= s <= 8 else None

    def engine_stage(self, ticket):
        """(engine stage, provisional?) or (None, False) when the ticket has no row."""
        s = self.kv_stage(ticket)
        return (None, False) if s is None else (KV_TO_ENGINE[s], s in PROVISIONAL_KV)

    def engine_stages(self):
        return {t: KV_TO_ENGINE[r["stage"]] for t, r in self.rows().items() if isinstance(r.get("stage"), int) and 0 <= r["stage"] <= 8}

    @staticmethod
    def to_kv(step):
        """KV stage for an engine step ('0','1','2','5','6' or int); NotChecked for 3, 4, 4R (no ruling) and anything unknown."""
        k = str(step)
        if k in PENDING_RULING:
            raise NotChecked("engine stage %s has no KV stage yet (Wanda's ruling)" % k)
        if k.isdigit() and int(k) in ENGINE_TO_KV:
            return ENGINE_TO_KV[int(k)]
        raise NotChecked("engine stage %r is not in the stage map" % (step,))

    def move(self, ticket, step, cmd, reason, apply=False):
        """Move the row to the KV stage of engine `step` through guard.write. -> dict(ticket, from, to, applied, rev). A ticket with no row, an unmapped stage or a refusal of the guard is NotChecked / the guard's own exception."""
        to = self.to_kv(step)
        got = self.get(ticket)
        if got is None:
            raise NotChecked("ticket %s has no row in the KV" % ticket)
        old, rev = got
        res = dict(ticket=str(ticket), frm=old.get("stage"), to=to, applied=False, rev=None)
        if old.get("stage") == to:
            return res
        new = dict(old, stage=to)
        if apply:
            res["rev"] = self._run(self.guard.write(self.b, str(ticket), new, by=self.by, cmd=cmd, mode="update", last=rev, old=old, reason=reason, log_path=self.log_path))
            res["applied"] = True
        return res
