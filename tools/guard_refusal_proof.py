#!/usr/bin/env python3
"""Row 2229: proof that the tower guard REFUSES (1) a stage 0 to 1 move with no CURRENT review stamp and (2) a move into Merged (stage 5 under stage_numbering 2) with no evidence.

    python3 tools/guard_refusal_proof.py [--guard FILE] [--out FILE] [--verbose]

Prints one line per attempted move, then one count line:
    REFUSED stage0_to_1 row N: StageGateRefused: ...
    REFUSED stage5_merged row N: Stage7GateRefused: ...
    refused=2 allowed=0 not_checked=0
Exit 0 only when both moves were refused by the guard's own exception AND each left the old row byte for byte unchanged.
A move that is not refused prints ALLOWED (a refusal that still changed the row prints ALLOWED too) and the exit code is 1.
Anything that cannot be checked (guard not readable or without the gate functions, scratch bucket not made, a row key that is not a digit string, a stage that is not an int,
a missing old row, an unexpected exception) prints NOT CHECKED with the reason and exits 2: never a pass, never a traceback.
Two control moves (the same moves WITH a CURRENT stamp and WITH full evidence) must be ALLOWED and change the row, else the proof is NOT CHECKED: a proof that cannot fail proves nothing.

Touches nothing real: the guard file is only READ (its source is compiled in memory, no bytecode file is written), the bucket is an in-memory scratch bucket wrapped in the guard's GuardedKV,
the guard's log paths, keeper-state, message-log and PR-commit paths point at a temp dir for the run and are restored after it (the dir is removed), the stamp lint is a stub (it never runs the real lint),
the event store is switched off.
NOT CHECKED (row 2229, Hawkeye miss 1): the REAL stamp lint is never run. The guard's stage0_lint runs $HOME/wo/gates/ticket_lint.py --row N as a child process against the tower's stored ticket copy and a posted REVIEW stamp; that script is not in this repo and not on the build box (~/wo/gates/ticket_lint.py absent, 07-12), so it cannot run offline here. The stage 0 refusal therefore proves only that the guard's write() raises StageGateRefused when stage0_lint returns not ok (the guard calls it: lint_called is checked), not that the real lint says not ok for a ticket without a CURRENT stamp.
No network, no GitHub call, no KV connection.
Guard used by default: the repo copy tower-patch/fixtures/ledger_guard.live-03-12-3c76e6df.py (it defines DirectWriteRefused, GuardedKV and merge_gate). Neither guard file is ever edited.
--old-stage-json is for hostile-input checks: a value that is not the case's own old stage as a plain int is NOT CHECKED."""
import argparse
import asyncio
import contextlib
import json
import os
import shutil
import sys
import tempfile
import types
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_GUARD = os.path.join(HERE, "..", "tower-patch", "fixtures", "ledger_guard.live-03-12-3c76e6df.py")
BY = "guard-refusal-proof"
CONTROL_BY = "guard-refusal-proof-control"
KEY = "9001"
NEEDED = ("DirectWriteRefused", "GuardedKV", "StageGateRefused", "Stage7GateRefused", "merge_gate", "stage0_lint", "stage7_check", "write", "raw", "LOG", "KEYLOG")
PATHS = ("LOG", "KEYLOG", "KEEPER_STATE", "SENT_LOG", "PR_COMMITS", "STAGE_EVENT_STORE", "stage0_lint")
HEAD = "a" * 40
H8 = "a" * 8
_D = object()
EXPECT = {"stage0_to_1": ("StageGateRefused", 0, 1), "stage5_merged": ("Stage7GateRefused", 4, 5)}


class ScratchKV:
    """in-memory bucket: the few async calls the guard makes (get, update, create, put, keys, history)."""

    def __init__(self):
        self.store = {}
        self.rev = 0

    async def get(self, key):
        if key not in self.store:
            raise KeyError(key)
        return types.SimpleNamespace(value=self.store[key][0], revision=self.store[key][1])

    async def update(self, key, data, last=None):
        if key not in self.store or self.store[key][1] != last:
            raise RuntimeError("wrong last sequence")
        return await self.put(key, data)

    async def create(self, key, data):
        if key in self.store:
            raise RuntimeError("key exists")
        return await self.put(key, data)

    async def put(self, key, data):
        self.rev += 1
        self.store[key] = (bytes(data), self.rev)
        return self.rev

    async def keys(self):
        return list(self.store)

    async def history(self, key):
        return []


def one_line(e, n=200):
    return " ".join(str(e).split())[:n]


def load_guard(path):
    """-> (module, None) or (None, reason). The source is compiled in memory (no bytecode cache is written next to the guard); the event store import is blocked."""
    try:
        with open(path, "rb") as f:
            src = f.read()
        m = types.ModuleType("guard_under_proof")
        m.__file__ = str(path)
        blocked = "stage_events_store"
        had = blocked in sys.modules
        old = sys.modules.get(blocked)
        sys.modules[blocked] = None
        try:
            exec(compile(src, str(path), "exec"), m.__dict__)
        finally:
            if had:
                sys.modules[blocked] = old
            else:
                sys.modules.pop(blocked, None)
    except BaseException as e:  # SystemExit from a hostile file too
        return None, "guard %s not importable (%s: %s)" % (os.path.basename(str(path)), type(e).__name__, one_line(e, 80))
    miss = [n for n in NEEDED if not hasattr(m, n)]
    if miss:
        return None, "guard %s lacks %s" % (os.path.basename(str(path)), ", ".join(miss))
    return m, None


@contextlib.contextmanager
def scratch(g):
    """a temp dir; the guard's paths point into it for the run and are restored after it; the dir is removed."""
    tmp = tempfile.mkdtemp(prefix="guard_refusal_")
    saved = {n: getattr(g, n) for n in PATHS if hasattr(g, n)}
    try:
        st = os.path.join(tmp, "state")
        g.LOG, g.KEYLOG = os.path.join(st, "scratch-fix.log"), os.path.join(st, "scratch-keys.log")
        g.KEEPER_STATE, g.SENT_LOG, g.PR_COMMITS = (os.path.join(st, n) for n in ("keeper.json", "replies.jsonl", "pr-commits.json"))
        g.STAGE_EVENT_STORE = None
        yield tmp
    finally:
        for n, v in saved.items():
            setattr(g, n, v)
        shutil.rmtree(tmp, ignore_errors=True)


def _res(case, key, verdict, **kw):
    r = dict(kind="proof", case=case, row=str(key), verdict=verdict, exc=None, unchanged=None, lint_called=False, gate7=False, changed=None, stage_after=None, reason="")
    r.update(kw)
    if verdict == "NOT CHECKED":
        r["line"] = "NOT CHECKED %s row %s: %s" % (case, one_line(repr(key), 40), r["reason"])
    return r


def _row(case, evidence=False):
    _, old, _ = EXPECT[case]
    r = dict(row=int(KEY), stage=old, stage_numbering=2, owner="Scratch-owner", title="scratch row")
    if evidence:
        r.update(pr=7, gh_state=dict(pr=7, pr_state="merged", merged_at="t", head_sha=HEAD, merge_sha="b" * 40, checks={"runs": [["Tests passed", "success", 1]]}))
    return r


def _validate(case, key, old_stage, missing_old):
    want = EXPECT[case][1]
    if not (isinstance(key, str) and key.isascii() and key.isdigit()):
        return "row key %s is not a digit string (the guard skips its gates for such a key, so the move is not tried)" % one_line(repr(key), 40)
    if old_stage is not _D and (type(old_stage) is not int or old_stage != want):
        return "old stage %s is not the plain int %d of this case" % (one_line(repr(old_stage), 40), want)
    if missing_old:
        return "old row is missing from the scratch bucket (an unread row is never accepted)"
    return None


def _snap(kv):
    return dict(kv.store)


def _attempt(g, case, key, evidence, lint, by, bucket_factory):
    """seed the old row, try the move, return (exception or None, bucket snapshot before, after, lint_calls, stored row after)."""
    kv = (bucket_factory or ScratchKV)()
    old = _row(case, evidence)
    asyncio.run(kv.put(key, json.dumps(old).encode()))
    before = _snap(kv)
    calls = []

    def stub(row):
        calls.append(str(row))
        return lint

    new = dict(old, stage=EXPECT[case][2])
    err = None
    with scratch(g) as tmp:
        if evidence:
            os.makedirs(os.path.dirname(g.KEEPER_STATE), exist_ok=True)
            with open(g.KEEPER_STATE, "w") as f:
                json.dump({"reads": {"by_cid": {"1": [[7, H8, "APPROVE"]]}}, "closed_prs": {}}, f)
        g.stage0_lint = stub
        try:
            warnings.simplefilter("ignore", ResourceWarning)  # the guard reads its keeper file with a bare open()
            asyncio.run(g.write(g.GuardedKV(kv), key, new, by=by, cmd="guard_refusal_proof", mode="update", last=before[key][1], log_path=g.LOG))
        except Exception as e:
            err = e
    after = _snap(kv)
    return err, before, after, calls, json.loads(after[key][0])


def _prove(g, case, key, old_stage, missing_old, bucket_factory):
    why = _validate(case, key, old_stage, missing_old)
    if why:
        return _res(case, key, "NOT CHECKED", reason=why)
    try:
        err, before, after, calls, row_after = _attempt(g, case, key, False, (False, "no CURRENT review stamp" if case == "stage0_to_1" else ""), BY, bucket_factory)
    except Exception as e:
        return _res(case, key, "NOT CHECKED", reason="scratch run failed (%s: %s)" % (type(e).__name__, one_line(e, 80)))
    unchanged = before == after
    base = dict(unchanged=unchanged, lint_called=bool(calls), gate7="gate7" in row_after, stage_after=row_after.get("stage"))
    exp = EXPECT[case][0]
    if err is None:
        return _res(case, key, "ALLOWED", line="ALLOWED %s row %s: the guard let the move through (stage %s -> %s)" % (case, key, EXPECT[case][1], row_after.get("stage")), **base)
    name = type(err).__name__
    if type(err) is not getattr(g, exp):
        return _res(case, key, "NOT CHECKED", exc=name, reason="the move raised %s, not %s: not a proof of this gate (%s)" % (name, exp, one_line(err, 100)), **base)
    if not unchanged:
        return _res(case, key, "ALLOWED", exc=name, line="ALLOWED %s row %s: %s was raised but the row in the bucket CHANGED" % (case, key, name), **base)
    if case == "stage0_to_1" and not calls:
        return _res(case, key, "NOT CHECKED", exc=name, reason="refused before the stamp gate ran (%s)" % one_line(err, 100), **base)
    if base["gate7"]:
        return _res(case, key, "ALLOWED", exc=name, line="ALLOWED %s row %s: a gate7 field was written" % (case, key), **base)
    return _res(case, key, "REFUSED", exc=name, line="REFUSED %s row %s: %s: %s" % (case, key, name, one_line(err)), **base)


def prove_stage0(g, key=KEY, old_stage=_D, missing_old=False, bucket_factory=None):
    return _prove(g, "stage0_to_1", key, old_stage, missing_old, bucket_factory)


def prove_stage5(g, key=KEY, old_stage=_D, missing_old=False, bucket_factory=None):
    return _prove(g, "stage5_merged", key, old_stage, missing_old, bucket_factory)


def _control(g, case, bucket_factory):
    try:
        err, before, after, calls, row_after = _attempt(g, case, KEY, case == "stage5_merged", (True, ""), CONTROL_BY, bucket_factory)
    except Exception as e:
        return _res(case, KEY, "NOT CHECKED", kind="control", reason="control run failed (%s: %s)" % (type(e).__name__, one_line(e, 80)))
    changed = before != after
    field = "gate0" if case == "stage0_to_1" else "gate7"
    if err is None and changed and row_after.get("stage") == EXPECT[case][2] and field in row_after:
        return _res(case, KEY, "ALLOWED", kind="control", changed=True, stage_after=row_after["stage"], line="CONTROL %s row %s: allowed, row changed to stage %s with %s" % (case, KEY, row_after["stage"], field))
    return _res(case, KEY, "NOT CHECKED", kind="control", changed=changed, reason="control move was not allowed with its evidence (%s): the proof cannot show it can fail" % (one_line(err, 100) if err else "row not changed as expected"))


def control_stage0(g, bucket_factory=None):
    return _control(g, "stage0_to_1", bucket_factory)


def control_stage5(g, bucket_factory=None):
    return _control(g, "stage5_merged", bucket_factory)


def write_atomic(path, text):
    d = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".proof-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def main(argv=None, guard_module=None, bucket_factory=None):
    ap = argparse.ArgumentParser(prog="guard_refusal_proof", description="prove the guard refuses a stage 0 move without a stamp and a move into Merged without evidence")
    ap.add_argument("--guard", default=DEFAULT_GUARD)
    ap.add_argument("--out", default=None)
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--row", default=KEY)
    ap.add_argument("--old-stage-json", default=None)
    ap.add_argument("--missing-old-row", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    old_stage = _D
    if a.old_stage_json is not None:
        try:
            old_stage = json.loads(a.old_stage_json)
        except Exception:
            old_stage = a.old_stage_json  # not json: a str, never a plain int
    lines, results = [], []
    g, why = (guard_module, None) if guard_module is not None else load_guard(a.guard)
    if g is None:
        results = [_res(c, a.row, "NOT CHECKED", reason=why) for c in EXPECT]
    else:
        results = [_prove(g, c, a.row, old_stage, a.missing_old_row, bucket_factory) for c in EXPECT]
        if all(r["verdict"] != "NOT CHECKED" for r in results):
            results += [_control(g, c, bucket_factory) for c in EXPECT]
    for r in results:
        if r["kind"] == "control" and r["verdict"] == "ALLOWED" and not a.verbose:
            continue
        lines.append(r["line"])
    proof = [r for r in results if r["kind"] == "proof"]
    refused = sum(r["verdict"] == "REFUSED" for r in proof)
    allowed = sum(r["verdict"] == "ALLOWED" for r in proof)
    not_checked = sum(r["verdict"] == "NOT CHECKED" for r in results)
    lines.append("refused=%d allowed=%d not_checked=%d" % (refused, allowed, not_checked))
    rc = 1 if allowed else 2 if (not_checked or refused != 2) else 0
    text = "\n".join(lines) + "\n"
    sys.stdout.write(text)
    if a.out:
        try:
            write_atomic(a.out, text)
        except Exception as e:
            sys.stderr.write("NOT CHECKED output file %s not written, old content kept (%s: %s)\n" % (one_line(a.out, 80), type(e).__name__, one_line(e, 80)))
            rc = 1 if rc == 1 else 2
    return rc


if __name__ == "__main__":
    sys.exit(main())
