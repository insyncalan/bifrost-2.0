"""kv_ledger: the one ledger is the NATS KV bucket ITEMS (Alan 30-11 23:25); this reads it for the tools that read the sqlite ledger and moves a ticket's stage through ledger_guard.write.

KV row (key = plan issue number): stage 0..6 = the ENGINE stage (0 Backlog, 1 Ready for Build, 2 Build, 3 QA, 4 Ready to Merge, 5 Merged, 6 Released) and stage_numbering 2, release, title, owner, pr, hold, src, by, ts and optional fields. Row 1878 step 6b (AP8): a row without stage_numbering 2 (the old numbers 0..8) and a stage 7 or 8 are REFUSED by engine_view (NotChecked); tools/stage_renumber.py keeps its own reader of the old rows.
There is NO event log in the row: what the tools read from events (READY_CHECK_PASSED body and hash, BUILD_ENTRY_CHECKED head, QA_CHECK_RESULT per head) is NOT CHECKED here (NotChecked), never invented.

Engine 3 QA and 4 Ready to Merge (4R Rework = 4 + sub_state rework) are KV stages 3 and 4, refined by the OPTIONAL row field sub_state in {"qa", "ready_to_merge", "rework"} (absent = default, never required): stage 3 with sub_state qa or none = engine 3; stage 4 with sub_state ready_to_merge or rework (or none) = engine 4. A stage 3 or 4 row WITHOUT sub_state is read as provisional. A (stage, sub_state) pair outside these rules is outside the rules ((None, False)). 5 Merged and 6 Released have no sub_state.
Writing (plan_for_row, a row marked stage_numbering 2 only): 3 + qa, 4 + ready_to_merge, 4R = 4 + rework, the marker kept; a write to 5 Merged or 6 Released is the guard's merge_gate (a row already there is no write). A row without the marker is NotChecked, nothing written.
Other optional row fields, read by accessors (a missing field is None here; saying NOT CHECKED is for the caller): ready_hash (hash of the body that passed READY_CHECK), entry_head (head sha of BUILD_ENTRY_CHECKED), qa ({head sha8: [result dicts]}), builder, pr.

The guard is the tower's ledger_guard.py (NOT in this repo): `guard` is that module, passed in. Writes: guard.write(raw_bucket, key, new, by=, cmd=, mode="update", last=rev, old=, reason=, log_path=). With a GuardedKV bucket the guard also runs the tower stage gates (they read tower files and
refuse off the tower); with a plain bucket it does not, and log_path says where the one line goes. `apply` is False by default: a move is checked and described, nothing is written.
"""
import asyncio
import json
import os
import sys
import time
import weakref

ENGINE_TO_KV = {0: 0, 1: 1, 2: 2, 5: 7, 6: 8}
MERGE_NAMES = {"merged": 7, "released": 8}
NOT_WIRED = "NOT CHECKED: live KV not wired in this tool, run by the owner"      # the CLI --kv message of the tools that take a KVLedger from a function parameter only
QUEUE_UNREACHABLE = "NOT CHECKED: Dum-E queue not reachable, nothing written"      # row 2276: a stage change goes through the Dum-E queue only; no sender or an unreachable queue writes nothing and never falls back to guard.write
SUB_STATES = ("qa", "ready_to_merge", "rework")
STEP_SUB = {"3": "qa", "4": "ready_to_merge", "4R": "rework"}      # engine steps that live in KV 3..6 as a sub_state
STAGE_NAMES_KV = {0: "Backlog", 1: "Ready for Build", 2: "Build", 3: "QA", 4: "Ready to Merge", 5: "Merged", 6: "Released"}      # row 1878 step 6b (AP8): the KV stage IS the engine stage 0..6 (stage_numbering 2); the old numbers 7 Merged and 8 Released and the old board names are refused


STAGE_NAMES_NUM2 = STAGE_NAMES_KV      # the same table (kept as a name for the callers written before step 6b)
NEW_MAX = 6
OLD_MAX = 8


def numbering_of(row):
    """PURE. The stage numbering a KV row is read by (row 1878 AP1): 1 = the OLD numbers (0..8; the field `stage_numbering` ABSENT or 1), 2 = the NEW numbers (stage = engine stage 0..6), None = NOT CHECKED (not a dict, or any other value: bool, 0, 3, a string, a null that is present).
    The number of `stage` is never trusted alone: old 5 'Reads passed' and new 5 'Merged' are told apart only by this field."""
    if not isinstance(row, dict):
        return None
    if "stage_numbering" not in row:
        return 1
    n = row["stage_numbering"]
    return n if isinstance(n, int) and not isinstance(n, bool) and n in (1, 2) else None


def kv_stage_of(row):
    """PURE. The KV `stage` int of a row when it is readable under the row's numbering (old 0..8, new 0..6), else None (also for an unknown numbering)."""
    n = numbering_of(row)
    s = row.get("stage") if isinstance(row, dict) else None
    if n is None or not isinstance(s, int) or isinstance(s, bool):
        return None
    return s if 0 <= s <= (OLD_MAX if n == 1 else NEW_MAX) else None


def kv_stage_name(row):
    """PURE. The name of the row's KV stage (STAGE_NAMES_KV, stage 0..6, stage_numbering 2). NotChecked for a row without stage_numbering 2 (the old numbers are refused, row 1878 step 6b) or a stage outside 0..6 (also 7 and 8)."""
    if numbering_of(row) != 2:
        raise NotChecked("stage_numbering %r is not 2" % (row.get("stage_numbering") if isinstance(row, dict) and "stage_numbering" in row else None))
    s = kv_stage_of(row)
    if s is None or s > NEW_MAX:
        raise NotChecked("KV stage %r is not in 0..%d under stage_numbering 2" % (row.get("stage"), NEW_MAX))
    return STAGE_NAMES_KV[s]


def engine_view(row):
    """(engine stage, provisional) of a KV row dict, by the row's `stage_numbering` (row 1878 step 6b, AP8): ONLY stage_numbering 2 is read (stage = engine stage 0..6; 0,1,2 = Backlog, Ready for Build, Build; 3 = QA with sub_state qa, provisional without; 4 = Ready to Merge with ready_to_merge or rework, provisional without; 5 = Merged, 6 = Released, no sub_state).
    NotChecked for a row without stage_numbering 2 (absent, 1, any other value, not a dict) and for a stage that is not an int in 0..6 (7 and 8 are the old numbers: refused). (None, False) for a (stage, sub_state) pair outside the rules."""
    n = numbering_of(row)
    if n != 2:
        raise NotChecked("stage_numbering %r is not 2" % (row.get("stage_numbering") if isinstance(row, dict) and "stage_numbering" in row else None))
    s = kv_stage_of(row)
    if s is None:
        raise NotChecked("KV stage %r is not in 0..%d under stage_numbering 2" % (row.get("stage"), NEW_MAX))
    sub = row.get("sub_state")
    if sub is not None and sub not in SUB_STATES:
        return None, False
    if s in (0, 1, 2, 5, 6):
        return (s, False) if sub is None else (None, False)
    if s == 3:
        return (3, sub is None) if sub in (None, "qa") else (None, False)
    return (4, sub is None) if sub in (None, "ready_to_merge", "rework") else (None, False)


class NotChecked(Exception):
    """A fact the KV does not hold, or a stage with no ruling yet: said as NOT CHECKED, never guessed."""


class QueueUnreachable(NotChecked):
    """Row 2276: the Dum-E queue could not be reached (raised by a stage_sender, or by a KVLedger with none). Its text is QUEUE_UNREACHABLE; nothing was written."""
    def __init__(self, msg=None):
        super().__init__(QUEUE_UNREACHABLE)


def classify_read_error(exc):
    """PURE. 'missing' for a key that is not there (a class in the exception's MRO named KeyNotFound*, or with NotFound in its name, or NoKeys* for an empty bucket), else 'failed'."""
    for c in type(exc).__mro__:
        n = c.__name__
        if "NotFound" in n or n in ("KeyNotFound", "KeyNotFoundError") or n.startswith("NoKeys"):
            return "missing"
    return "failed"


def failed_lines(failed):
    """PURE. {key: exception class name} -> ['NOT CHECKED: read of ticket K failed: Class', ...] in key order."""
    return ["NOT CHECKED: read of ticket %s failed: %s" % (k, failed[k]) for k in sorted(failed or {}, key=lambda x: (len(x), x))]


def row_engine_stage(row, ticket="?"):
    """PURE. (engine stage, provisional) of one row dict; (None, False) ONLY for no row (not a dict); NotChecked when a row exists without stage_numbering 2 (row 1878 step 6b), with a KV stage that is not an int in 0..6, or a (stage, sub_state) pair outside the rules."""
    if not isinstance(row, dict):
        return None, False
    s = row.get("stage")
    if numbering_of(row) != 2:
        raise NotChecked("ticket %s: stage_numbering %r is not 2" % (ticket, row.get("stage_numbering")))
    if kv_stage_of(row) is None or kv_stage_of(row) > NEW_MAX:
        raise NotChecked("ticket %s: KV stage %r is not in 0..%d" % (ticket, s, NEW_MAX))
    v = engine_view(row)
    if v[0] is None:
        raise NotChecked("ticket %s: KV stage %r with sub_state %r is not in the stage rules" % (ticket, row.get("stage"), row.get("sub_state")))
    return v


def engine_stages_split(rows):
    """PURE. ({ticket: engine stage}, {ticket: reason text}) over {ticket: row dict}: the second lists every row whose KV stage is not an int in 0..8 or whose (stage, sub_state) pair is outside the rules; a non-dict row is no row and in neither."""
    out, outside = {}, {}
    for t, r in rows.items():
        if not isinstance(r, dict):
            continue
        try:
            st = row_engine_stage(r, t)[0]
        except NotChecked as e:
            outside[t] = str(e)
            continue
        out[t] = st
    return out, outside


def engine_stages_of(rows):
    """PURE. {ticket: engine stage} over {ticket: row dict}; a row outside the rules is left out (engine_stages_split lists it)."""
    return engine_stages_split(rows)[0]


def outside_lines(outside):
    """PURE. {ticket: reason} -> ['NOT CHECKED: <reason>', ...] in ticket order (as failed_lines)."""
    return ["NOT CHECKED: %s" % outside[k] for k in sorted(outside or {}, key=lambda x: (len(x), x))]


def field_of(row, name):
    """PURE. The optional field `name` of a row dict, None when the row or the field is missing."""
    return row.get(name) if isinstance(row, dict) else None


def qa_results_of(row, head8):
    """PURE. The list of result dicts under qa[head8] of a row dict, or None when the row, the qa field or that head is missing."""
    qa = field_of(row, "qa")
    return qa.get(str(head8)) if isinstance(qa, dict) else None


NEW_STEPS = {"0": (0, None), "1": (1, None), "2": (2, None), "3": (3, "qa"), "4": (4, "ready_to_merge"), "4R": (4, "rework"), "5": (5, None), "6": (6, None), "7": (5, None), "8": (6, None), "merged": (5, None), "released": (6, None)}      # engine step -> (KV stage, sub_state) under stage_numbering 2: the KV stage IS the engine stage; 7 and 8 name the old KV numbers of Merged and Released and are written as 5 and 6


def plan_for_row(row, step):
    """PURE. (KV stage, sub_state or None) the writers write for engine `step` on THIS row, by the row's numbering: numbering 2 = NEW_STEPS (3 qa, 4 ready_to_merge, 4R rework under 4, 5 Merged, 6 Released).
    4R needs the row at engine stage 3 or 4 (the old rule: at KV 3..6). NotChecked for a row without stage_numbering 2 (row 1878 step 6b) or a step outside the map. The ONE function every KV stage write goes through (plan_move)."""
    n = numbering_of(row)
    if n is None:
        raise NotChecked("stage_numbering %r is not 1 or 2, nothing written" % (row.get("stage_numbering") if isinstance(row, dict) else None))
    if n != 2:
        raise NotChecked("stage_numbering %r is not 2 (the old numbers are refused, row 1878 step 6b), nothing written" % (row.get("stage_numbering"),))
    k = str(step)
    k = "4R" if k.lower() == "4r" else k.lower()
    if k not in NEW_STEPS:
        raise NotChecked("engine stage %r is not in the stage map" % (step,))
    if k == "4R" and engine_view(row)[0] not in (3, 4):
        raise NotChecked("engine stage 4R needs the row at engine stage 3 or 4 (now KV stage %r), nothing written" % (row.get("stage"),))
    # a write to Merged or Released (engine 5, 6) is allowed here: the evidence gate is ledger_guard's merge_gate (row 1965); a row already there is no write (plan_move)
    return NEW_STEPS[k]


def plan_move(row, ticket, step, sub_state=None):
    """PURE. The move of a row dict to engine `step`: dict(ticket, frm, to, sub, changed, new) where new is the row to write (None when nothing changes). NotChecked: no row (None), unmapped step, 4R outside KV 3..6, or a sub_state that is not the one the step implies."""
    if not isinstance(row, dict):
        raise NotChecked("ticket %s has no row in the KV" % ticket)
    n = numbering_of(row)
    if n is None:
        raise NotChecked("ticket %s: stage_numbering %r is not 1 or 2, nothing written" % (ticket, row.get("stage_numbering")))
    to, sub = plan_for_row(row, step)
    if sub_state is not None and sub_state != sub:
        raise NotChecked("engine stage %s implies sub_state %r, not %r" % (step, sub, sub_state))
    res = dict(ticket=str(ticket), frm=row.get("stage"), to=to, sub=sub, changed=False, new=None)
    if row.get("stage") == to and row.get("sub_state") == sub:
        return res
    new = dict(row, stage=to)
    if sub is None:
        new.pop("sub_state", None)
    else:
        new["sub_state"] = sub
    res["changed"], res["new"] = True, new
    return res


REFUSAL = "REFUSED: --kv reads the live KV; --db is not used with it"


def refuse_db_with_kv(kv, db):
    """The one refusal for --kv together with --db: the line to print (stderr, exit 2) or None. Called before anything is opened."""
    return REFUSAL if kv and db else None


def refuse_cli(kv, db):
    """Print the refusal line to stderr and give the exit code 2 (as tools/pickup_path.py), or None when there is nothing to refuse."""
    m = refuse_db_with_kv(kv, db)
    if m is None:
        return None
    print(m, file=sys.stderr)
    return 2


def cli_open(by):
    """The --kv CLIs' one way in: open_live(by=by); a NotChecked prints its one line to stderr and gives None (the tool then exits 2: no fallback to another store)."""
    try:
        return open_live(by=by)
    except NotChecked as e:
        print(str(e), file=sys.stderr)
        return None


P_VALUES = ("P0", "P1", "P2", "P3")      # the board P column values (row 2045)
UNSET = object()      # "field not given": None is a value (and a bad one)


class Refused(Exception):
    """A bad p or rank: str() is the one REFUSED line (row 2045). Nothing was written."""


RANK_MAX = 10 ** 18      # a rank above this is refused (a huge int must never be turned into text)


def _shown(v):
    if isinstance(v, int) and not isinstance(v, bool) and v.bit_length() > 1000:
        return "<int of %d bits>" % v.bit_length()      # never str() a huge int (ValueError past 4300 digits)
    try:
        return " ".join(repr(v).split())[:60]
    except (ValueError, RecursionError):      # a huge int inside a list or dict, or a list nested 100000 deep
        return "<value too large to show>"


def check_p(v):
    """The row field p: exactly one of P0 P1 P2 P3 (text); anything else raises Refused before any write."""
    if isinstance(v, str) and v in P_VALUES:
        return v
    raise Refused("REFUSED: p %s is not one of P0 P1 P2 P3" % (v if isinstance(v, str) and v.isprintable() and len(v) <= 60 else _shown(v)))


def check_rank(v):
    """The row field rank: an int of 0 or more (not a bool, float or text); anything else raises Refused before any write."""
    if isinstance(v, int) and not isinstance(v, bool) and v > RANK_MAX:
        raise Refused("REFUSED: rank %s is above %d" % (_shown(v), RANK_MAX))
    if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
        return v
    raise Refused("REFUSED: rank %s is not an int of 0 or more" % (_shown(v) if not isinstance(v, str) else (v if v.isprintable() and len(v) <= 60 else _shown(v))))


def p_rank_fields(p=UNSET, rank=UNSET):
    """{field: value} to set, validated (Refused on the first bad one, p before rank); a field left at UNSET is not touched."""
    out = {}
    if p is not UNSET:
        out["p"] = check_p(p)
    if rank is not UNSET:
        out["rank"] = check_rank(rank)
    return out


def p_rank_cli(kvl, ticket, p=UNSET, rank=UNSET, apply=False, cmd="p_rank", reason="", out=print):
    """Set p and/or rank on one row through KVLedger.set_p_rank. Exit 0 ok; 2 for a REFUSED (one line, nothing written) or a NotChecked (one line). Never a traceback from a bad value."""
    try:
        res = kvl.set_p_rank(ticket, p=p, rank=rank, cmd=cmd, reason=reason, apply=apply)
    except Refused as e:
        out(str(e))
        return 2
    except NotChecked as e:
        out(str(e))
        return 2
    out("ticket %s: p %s rank %s %s" % (ticket, res["p"], res["rank"], "written" if res["applied"] else "dry, nothing written"))
    return 0


MOVE_FIELDS = ("entry_head", "rework_job", "merge_failed_seen", "back_move_key", "stopped")      # row 2186 AP1: the keys the callers send in move(fields=) (pickup_path, merge_failed_tick, back_move, reentry_tick); stopped only as None (re-entry clears it); never stage, stage_numbering, sub_state, rev, owner, hold, gate7, pr


def check_move_args(cmd, reason, fields, if_rev):
    """PURE. Row 2186 AP1-AP3: Refused (nothing read, nothing written) for a fields key outside MOVE_FIELDS, a stopped value that is not None, an entry_head that is not non-blank one-line text, an if_rev that is not an int (None, float, bool), or a cmd or reason that is not non-blank text with no control character (tab, line break, U+2028)."""
    for name, v in (("cmd", cmd), ("reason", reason)):
        if not isinstance(v, str) or not v.strip() or not v.isprintable():
            raise Refused("REFUSED: move %s must be non-blank one-line text, got %s" % (name, _shown(v)))
    if if_rev is not UNSET and (not isinstance(if_rev, int) or isinstance(if_rev, bool)):
        raise Refused("REFUSED: move if_rev must be an int, got %s" % _shown(if_rev))
    if fields:
        if not isinstance(fields, dict):
            raise Refused("REFUSED: move fields must be a dict, got %s" % _shown(fields))
        for k, v in fields.items():
            if k not in MOVE_FIELDS:
                raise Refused("REFUSED: move fields key %s is not allowed (allowed: %s)" % (_shown(k), ", ".join(MOVE_FIELDS)))
            if (k == "stopped" and v is not None) or (k == "entry_head" and (not isinstance(v, str) or not v.strip() or not v.isprintable())):
                raise Refused("REFUSED: move fields %s has a value that is not allowed: %s" % (k, _shown(v)))


class KVLedger:
    def __init__(self, bucket, guard, by, log_path=None, loop=None, clock=None, horizon=None, stage_sender=None):
        """clock / horizon (row 2207): callables returning whole epoch seconds, injectable so a test never reads the wall clock. clock = the move's time written as `entered`; horizon = the latest time a clock value may have (a later one is a future time, NOT CHECKED). Defaults: the wall clock, and the wall clock plus 60 s."""
        self.b, self.guard, self.by, self.log_path = bucket, guard, by, log_path
        self.stage_sender = stage_sender      # row 2276: stage_sender(op, row, payload, key, by, reason), the Dum-E queue; None = a stage change is NOT CHECKED (QUEUE_UNREACHABLE), never a direct write
        self.clock = clock or (lambda: int(time.time()))
        self.horizon = horizon or (lambda: int(time.time()) + 60)
        self._own_loop = loop is None      # row 2262: only a loop this ledger made itself is closed when it is dropped
        self.loop = loop or asyncio.new_event_loop()
        self._lender = None
        if self._own_loop:
            try:
                self.loop._kv_owner_ref = weakref.ref(self)      # a weak mark, so no cycle is made
            except Exception:
                pass
        else:
            ref = getattr(self.loop, "_kv_owner_ref", None)      # a ledger that borrows this loop (check_reads, check_moves) keeps its maker alive
            self._lender = ref() if ref else None

    def __del__(self):
        """row 2262: a dropped ledger gives back the 3 descriptors of the loop it made itself (close() exists, nothing called it for a dropped ledger). A loop passed in (the factories below close their own) is never touched; no nats drain here; a loop already closed or running, or any error, is left alone and prints nothing."""
        try:
            loop = self.loop
            if self._own_loop and not loop.is_closed() and not loop.is_running():
                loop.close()
        except Exception:
            pass

    def _run(self, coro):
        return self.loop.run_until_complete(coro)

    def close(self):
        nc = getattr(self, "nc", None)
        if nc is not None:
            try:
                self.loop.run_until_complete(nc.drain())
            except Exception:
                pass
        self.loop.close()

    def rows(self):
        """{ticket text: row dict} for every item key (non-item keys start with _ and are left out). A single key whose read fails is left out and recorded in self.failed {key: exception class name}
        (callers print it as NOT CHECKED, see failed_lines); a keys() that fails for any reason but a missing/empty bucket is NotChecked."""
        self.failed = {}

        async def go():
            out = {}
            try:
                keys = await self.b.keys()
            except Exception as e:
                if classify_read_error(e) == "missing":
                    return out
                raise NotChecked("NOT CHECKED: read of the ticket keys failed: %s" % type(e).__name__)
            for k in keys:
                if str(k).isascii() and str(k).isdigit():
                    try:
                        out[str(k)] = json.loads((await self.b.get(k)).value)
                    except Exception as e:
                        if classify_read_error(e) != "missing":
                            self.failed[str(k)] = type(e).__name__
            return out
        return self._run(go())

    def failed_lines(self):
        """One 'NOT CHECKED: read of ticket T failed: Class' line per key the last rows() could not read."""
        return failed_lines(getattr(self, "failed", None))

    def get(self, ticket):
        """(row dict, revision), or None when the key is missing. Any other failed read is NotChecked (class name only): a failed read is never 'no row'."""
        async def go():
            try:
                e = await self.b.get(str(ticket))
                return json.loads(e.value), e.revision
            except Exception as e:
                if classify_read_error(e) == "missing":
                    return None
                raise NotChecked("NOT CHECKED: read of ticket %s failed: %s" % (ticket, type(e).__name__))
        return self._run(go())

    def kv_stage(self, ticket):
        got = self.get(ticket)
        return kv_stage_of(got[0]) if got else None

    def engine_stage(self, ticket):
        """I/O wrapper of row_engine_stage over the stored row."""
        got = self.get(ticket)
        return row_engine_stage(got[0] if got else None, ticket)

    def engine_stages(self):
        """{ticket: engine stage}; the rows outside the rules are left out here and kept in self.outside (see outside_lines)."""
        stages, self.outside = engine_stages_split(self.rows())
        return stages

    def outside_lines(self):
        """One 'NOT CHECKED: ticket T: <reason>' line per row the last engine_stages() could not place."""
        return outside_lines(getattr(self, "outside", None))

    def _field(self, ticket, name):
        got = self.get(ticket)
        return field_of(got[0] if got else None, name)

    def ready_hash(self, ticket):
        return self._field(ticket, "ready_hash")

    def entry_head(self, ticket):
        return self._field(ticket, "entry_head")

    def builder(self, ticket):
        return self._field(ticket, "builder")

    def sub_state(self, ticket):
        return self._field(ticket, "sub_state")

    def qa_results(self, ticket, head8):
        got = self.get(ticket)
        return qa_results_of(got[0] if got else None, head8)

    @staticmethod
    def plan(step, cur=None):
        """(KV stage, sub_state or None) for an engine step ('0','1','2','3','4','4R','5','6' or int). 4R needs the row's current KV stage `cur` (kept if 3..6). NotChecked for anything else."""
        k = str(step)
        if k == "4r":
            k = "4R"
        if k == "3":
            return 3, "qa"
        if k == "4":
            return 6, "ready_to_merge"
        if k == "4R":
            if isinstance(cur, int) and not isinstance(cur, bool) and 3 <= cur <= 6:
                return cur, "rework"
            raise NotChecked("engine stage 4R needs the row at KV stage 3..6 (now %r), nothing written" % (cur,))
        if k.isascii() and k.isdigit() and int(k) in ENGINE_TO_KV:
            return ENGINE_TO_KV[int(k)], None
        if k.lower() in MERGE_NAMES:        # by NAME (R1): Merged = KV 7 (engine 5), Released = KV 8 (engine 6)
            return MERGE_NAMES[k.lower()], None
        if k in ("7", "8"):                 # the engine numbers 0..6: 7 and 8 can only be the KV numbers of Merged and Released (the collector writes them)
            return int(k), None
        raise NotChecked("engine stage %r is not in the stage map" % (step,))

    @classmethod
    def to_kv(cls, step, cur=None):
        """KV stage for an engine step (see plan); 4R needs `cur`."""
        return cls.plan(step, cur)[0]

    def _entry_time(self):
        """Row 2207: the move's time, whole epoch seconds from self.clock (the form of `ts`). None, empty, a bool, a non-integer, 0 or less, or a time after self.horizon() is NotChecked: the move is not made."""
        try:
            t, h = self.clock(), self.horizon()
        except Exception as e:
            raise NotChecked("NOT CHECKED: the clock could not be read (%s), nothing written" % type(e).__name__)
        if isinstance(t, bool) or not isinstance(t, int) or t <= 0:
            raise NotChecked("NOT CHECKED: the clock gave %r, not a whole number of seconds above 0, nothing written" % (t,))
        if isinstance(h, bool) or not isinstance(h, int) or t > h:
            raise NotChecked("NOT CHECKED: the clock gave %r, a time in the future, nothing written" % (t,))
        return t

    def move(self, ticket, step, cmd, reason, apply=False, sub_state=None, fields=None, if_rev=UNSET, drop=()):
        """I/O: read the row, decide with the pure plan_move, write through guard.write when apply. -> dict(ticket, frm, to, sub, applied, rev).
        A move that changes the KV stage also sets the row field `entered` to the move's time (self.clock, whole seconds) in the same write (row 2207); a bad clock is NotChecked, nothing written.
        fields: optional {name: value} set on the row in the SAME write as the move (one compare-and-set); it never makes a write by itself (an unchanged stage and sub_state stays 0 writes).
        if_rev: when given, a real int (not None, float or bool; else Refused) and the revision the read must still be at; another revision raises NotChecked and nothing is written (the guard's `last` then holds the same revision for the write). Left out = no revision check, as before.
        Row 2186: cmd and reason must be non-blank one-line text and fields keys must be in MOVE_FIELDS (else Refused, before the read and before any write)."""
        check_move_args(cmd, reason, fields, if_rev)
        got = self.get(ticket)
        if if_rev is not UNSET and (got is None or got[1] != if_rev):
            raise NotChecked("NOT CHECKED: ticket %s changed since the read (revision), nothing written" % ticket)
        p = plan_move(got[0] if got else None, ticket, step, sub_state)
        if p["changed"] and fields:
            p["new"] = dict(p["new"], **fields)
        if p["changed"] and drop:      # row 2204: field names removed from the row in the same write
            p["new"] = {k: v for k, v in p["new"].items() if k not in drop}
        if p["changed"] and apply and p["frm"] != p["to"]:
            # row 2207: every applied move that CHANGES the KV stage also writes `entered` (the move's time) in the same write; a same-stage write (sub_state only) leaves it alone; a dry run never reads the clock (same plan as main)
            p["new"] = dict(p["new"], entered=self._entry_time())
        res = dict(ticket=p["ticket"], frm=p["frm"], to=p["to"], sub=p["sub"], applied=False, rev=None)
        if p["changed"] and apply:
            sent = dict(fields) if fields else {}
            if "entered" in p["new"] and p["new"].get("entered") != got[0].get("entered"):
                sent["entered"] = p["new"]["entered"]      # the move's time travels in the same request (row 2207)
            for k in drop:
                if k in got[0] and k not in p["new"]:
                    sent[k] = None      # row 2204: a field gone from the new row travels as None, the stage_queue.diff_fields form
            self.send_stage(ticket, p["new"]["stage"], p["new"].get("sub_state"), sent or None, got[1], cmd, reason)
            res["applied"] = True
        return res

    def send_stage(self, ticket, stage, sub_state, fields, rev, cmd, reason, by=None):
        """Row 2276: the ONE way a stage change leaves a tick: one request to the Dum-E queue through the injected stage_sender (op ledger.correct, payload stage, sub_state, fields, if_rev = the revision read, key tick-<cmd>-<row>-<rev>). No sender: QueueUnreachable, nothing written, no fallback to guard.write. A request that cannot be built is Refused, nothing sent."""
        if self.stage_sender is None:
            raise QueueUnreachable()
        from . import stage_queue
        try:
            req = stage_queue.build(ticket, stage, sub_state, fields, rev, cmd, rev, by or self.by, reason)
        except ValueError as e:
            raise Refused("REFUSED: stage request not built: %s" % e)
        stage_queue.send(self.stage_sender, req)
        return req

    def set_p_rank(self, ticket, p=UNSET, rank=UNSET, cmd="p_rank", reason="", apply=False):
        """Row 2045. Set the row fields p and/or rank in ONE guard.write (compare-and-set on the revision read). Both are validated first (Refused, nothing read or written). -> dict(ticket, p, rank, applied, rev).
        A missing row is NotChecked. Nothing is written when apply is false or the values are already on the row. The only write is self.guard.write."""
        fields = p_rank_fields(p, rank)
        got = self.get(ticket)
        if got is None:
            raise NotChecked("NOT CHECKED: ticket %s has no row in the KV, nothing written" % ticket)
        new = dict(got[0], **fields)
        res = dict(ticket=str(ticket), p=new.get("p"), rank=new.get("rank"), applied=False, rev=None)
        if fields and new != got[0] and apply:
            res["rev"] = self._run(self.guard.write(self.b, str(ticket), new, by=self.by, cmd=cmd, mode="update", last=got[1], old=got[0], reason=reason, log_path=self.log_path))
            res["applied"] = True
        return res

    def write_row(self, ticket, new, last, old, cmd, reason, by=None):
        """Row 2220. ONE compare-and-set guard.write of a whole row built by the caller (back_move.run_reverts), on the revision `last` and the row `old` it read. -> the new revision. The guard's refusal or any failure is raised as it came; nothing else is written."""
        return self._run(self.guard.write(self.b, str(ticket), new, by=by or self.by, cmd=cmd, mode="update", last=last, old=old, reason=reason, log_path=self.log_path))


def open_live(by, wo_dir=None, stage_sender=None):
    """The live KV: the NATS bucket ITEMS, opened through the tower's own ledger.kv() (NATS_URL and the cred file are read by THAT module at run time, never here and never printed).
    Run the --kv CLIs with the tower python that has nats-py (~/wo/venv/bin/python). `by` names the writer (the guard refuses an empty one). Returns the KVLedger over the guarded bucket (reads pass, a direct write is refused: writes go through ledger_guard.write only).
    Raises NotChecked, with the reason in one line, when the tower modules or the bucket cannot be reached: the caller prints it and exits 2, never falls back to another store.
    The tower modules ledger.py and ledger_guard.py are NOT in this repo (tower-ref/ is a read-only copy): wo_dir (env BIFROST_WO, default ~/wo) is where they are."""
    wo = wo_dir or os.environ.get("BIFROST_WO") or os.path.expanduser("~/wo")
    if not (os.path.isfile(os.path.join(wo, "ledger.py")) and os.path.isfile(os.path.join(wo, "ledger_guard.py"))):
        raise NotChecked("NOT CHECKED: live KV not reachable: ledger.py / ledger_guard.py not found in %s" % wo)
    if wo not in sys.path:
        sys.path.insert(0, wo)
    try:
        import ledger
        import ledger_guard
    except Exception as e:      # an import of a tower module failed
        raise NotChecked("NOT CHECKED: live KV not reachable: tower modules did not import (%s)" % type(e).__name__)
    loop = asyncio.new_event_loop()
    try:
        nc, bucket = loop.run_until_complete(ledger.kv())
    except BaseException as e:
        loop.close()
        raise NotChecked("NOT CHECKED: live KV not reachable: %s" % (str(e)[:120] or type(e).__name__))
    k = KVLedger(bucket, ledger_guard, by=by, loop=loop, stage_sender=stage_sender)
    k.nc = nc
    return k


ISSUEBODY_MOVE_LOG = "issuebody-moves.log"      # in the tower folder (wo): the guard's log line of a move on the raw ISSUEBODY bucket


def open_issuebody(by, wo_dir=None, stage_sender=None):
    """The live ISSUEBODY bucket (Dum-E's store of issue text, key = plan issue number; the tower's dume_store.open_bucket) as a KVLedger over the raw bucket, write path = ledger_guard.write. Row 1884 piece d.
    Same rules as open_live: tower python, NotChecked with one line when dume_store.py / ledger_guard.py are not in wo_dir (env BIFROST_WO, default ~/wo), do not import, or the bucket is not there. NOT CHECKED against the real tower: that ledger_guard.write accepts this bucket."""
    wo = wo_dir or os.environ.get("BIFROST_WO") or os.path.expanduser("~/wo")
    if not (os.path.isfile(os.path.join(wo, "dume_store.py")) and os.path.isfile(os.path.join(wo, "ledger_guard.py"))):
        raise NotChecked("NOT CHECKED: live ISSUEBODY not reachable: dume_store.py / ledger_guard.py not found in %s" % wo)
    if wo not in sys.path:
        sys.path.insert(0, wo)
    try:
        import dume_store
        import ledger_guard
    except Exception as e:
        raise NotChecked("NOT CHECKED: live ISSUEBODY not reachable: tower modules did not import (%s)" % type(e).__name__)
    loop = asyncio.new_event_loop()
    try:
        nc, bucket = loop.run_until_complete(dume_store.open_bucket())
    except BaseException as e:
        loop.close()
        raise NotChecked("NOT CHECKED: live ISSUEBODY not reachable: %s" % (str(e)[:120] or type(e).__name__))
    if bucket is None:
        loop.close()
        raise NotChecked("NOT CHECKED: live ISSUEBODY not reachable: the bucket is not there")
    k = KVLedger(bucket, ledger_guard, by=by, log_path=os.path.join(wo, ISSUEBODY_MOVE_LOG), loop=loop, stage_sender=stage_sender)      # row 2186 AP4: a raw bucket writes no log line unless the guard gets a path, so every move here is logged to this file
    k.nc = nc
    return k


def stopped_of(row):
    """PURE. The `stopped` field of a row dict ({at, reason, by}) when it is a well-formed stop, else None. A stop that is present but malformed is None here and listed by stopped_rows as NOT CHECKED."""
    s = field_of(row, "stopped")
    return s if isinstance(s, dict) and set(s) >= {"at", "reason", "by"} and all(s.get(k) not in (None, "") for k in ("at", "reason", "by")) else None


def stopped_rows(rows):
    """PURE. ({ticket: stop dict} for the rows that carry a well-formed `stopped`, [tickets whose `stopped` is present but malformed: NOT CHECKED]). The stop list of the re-entry queue reads this instead of the event log (BUILD_STOPPED is not in the KV)."""
    stops, bad = {}, []
    for t, r in sorted(rows.items(), key=lambda kv: str(kv[0])):
        if isinstance(r, dict) and r.get("stopped") is not None:
            s = stopped_of(r)
            if s is None:
                bad.append(str(t))
            else:
                stops[str(t)] = s
    return stops, bad
