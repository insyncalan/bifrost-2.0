#!/usr/bin/env python3
"""guard_refusal_proof (defect 2229): proves the ledger guard really refuses two moves, on a scratch bucket.

    python3 tools/guard_refusal_proof.py [--controls] [--guard FILE] [--out FILE]

It wraps a scratch in-memory bucket in the guard's GuardedKV (a plain bucket skips both gates), points the guard's log paths at a temp dir for the run (restored after), and tries
  (1) a stage 0 -> 1 move with a stubbed lint answer 'no CURRENT stamp'  (expects StageGateRefused),
  (2) a move into stage 5 (Merged, stage_numbering 2) with no pr, no tests record and no read  (expects Stage7GateRefused).
One REFUSED line each (exception class and row), then one count line 'refused=N allowed=N not_checked=N'. Exit 0 only when both were refused and each left the old row unchanged (and no gate7 field); 1 when a move was allowed; 2 when anything is NOT CHECKED (no traceback).
--controls adds two CONTROL lines: the same moves WITH a stamp and WITH full evidence are allowed and the row changes (so the proof can tell a refusal from a bucket that refuses everything).
--guard FILE uses that ledger_guard.py as it is. Default: tools/../tower-ref/ledger_guard.py copied to a temp dir with the two tower-patch stage-numbering patches applied (the stage 5 gate needs them); the original file is never edited.
--out FILE also writes the output there (temp file, then rename; a failed write leaves the old file as it was and exits 2).
Reads and writes nothing real: no real ITEMS bucket, no nats connection, no real state log. Never calls GitHub."""
import asyncio
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
PATCHES = ("ledger_guard_stage_numbering.patch", "ledger_guard_refuse_old_numbers.patch")
KEY = re.compile(r"[0-9]+\Z", re.A)


class NotChecked(Exception):
    pass


def load_guard(path=None):
    """-> the ledger_guard module (a fresh import). Default: a temp copy of tower-ref/ledger_guard.py with PATCHES applied; the temp dir is removed after the import."""
    if path is None:
        d = tempfile.mkdtemp(prefix="guard_proof_src_")
        try:
            path = os.path.join(d, "ledger_guard.py")
            shutil.copyfile(os.path.join(ROOT, "tower-ref", "ledger_guard.py"), path)
            for p in PATCHES:
                subprocess.run(["patch", "-s", path, os.path.join(ROOT, "tower-patch", p)], check=True, capture_output=True, timeout=60)
            return _import(path)
        finally:
            shutil.rmtree(d, True)
    return _import(path)


def _import(path):
    spec = importlib.util.spec_from_file_location("ledger_guard_proof_copy", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Entry:
    def __init__(self, value, revision):
        self.value, self.revision = value, revision


class Bucket:
    """scratch bucket: in-memory, revisions, compare-and-set update."""
    def __init__(self, rows):
        self.d = {}
        self.rev = 0
        for k, v in rows.items():
            self.rev += 1
            self.d[str(k)] = (json.dumps(v).encode(), self.rev)

    async def get(self, k):
        if str(k) not in self.d:
            raise KeyError(k)
        return Entry(*self.d[str(k)])

    async def update(self, k, data, last=None):
        if self.d[str(k)][1] != last:
            raise RuntimeError("wrong last sequence")
        self.rev += 1
        self.d[str(k)] = (data, self.rev)
        return self.rev

    async def create(self, k, data):
        self.rev += 1
        self.d[str(k)] = (data, self.rev)
        return self.rev

    put = create

    def raw(self, k):
        return self.d[str(k)][0]


def default_cases():
    return [dict(kind="stage0", key="9001", old=dict(row=9001, stage=0, stage_numbering=2, title="scratch"), new_stage=1),
            dict(kind="stage5", key="9002", old=dict(row=9002, stage=4, stage_numbering=2, title="scratch"), new_stage=5)]


def _int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _validate(c):
    """-> None, or the reason the case is not checked (never a pass)."""
    if c.get("kind") not in ("stage0", "stage5"):
        return "unknown case kind %r" % (c.get("kind"),)
    if not (isinstance(c.get("key"), str) and KEY.match(c["key"])):
        return "row key %r is not a digit string" % (c.get("key"),)
    old = c.get("old")
    if not isinstance(old, dict):
        return "old row missing (%s)" % type(old).__name__
    if not _int(old.get("stage")):
        return "old stage %r is not an int" % (old.get("stage"),)
    if not _int(c.get("new_stage")):
        return "new stage %r is not an int" % (c.get("new_stage"),)
    return None


def _evidence_state(tmp, guard, ok):
    """point the guard's Keeper, WO-read and PR-commit files at temp files; ok: write a read APPROVE for PR 77 head aaaaaaaa."""
    ks = dict(reads=dict(by_cid={"1": [[77, "aaaaaaaa", "APPROVE"]]}) if ok else {}, closed_prs={})
    for name, data in (("keeper-state.json", ks), ("pr-commits.json", {}), ("replies.jsonl", None)):
        p = os.path.join(tmp, name)
        with open(p, "w") as f:
            if data is not None:
                json.dump(data, f)
        guard_attr = dict(zip(("keeper-state.json", "pr-commits.json", "replies.jsonl"), ("KEEPER_STATE", "PR_COMMITS", "SENT_LOG")))[name]
        setattr(guard, guard_attr, p)


def _new_row(c, evidence):
    new = dict(c["old"])
    new["stage"] = c["new_stage"]
    if evidence and c["kind"] == "stage5":
        new.update(pr=77, gh_state=dict(pr=77, pr_state="merged", merged_at="2026-12-07T00:00:00Z", head_sha="a" * 40, merge_sha="b" * 40, checks=dict(runs=[["Tests passed", "success"]])))
    return new


def _attempt(guard, c, lint, evidence=False):
    """one move through guard.write on a fresh scratch bucket -> dict(result REFUSED|ALLOWED|NOT CHECKED, exc, unchanged, changed, gate7, line)."""
    bad = _validate(c)
    if bad:
        return dict(result="NOT CHECKED", kind=c.get("kind"), line="NOT CHECKED %s: reason: %s" % (c.get("kind"), bad))
    key, old = c["key"], c["old"]
    b = Bucket({key: old})
    gk = guard.GuardedKV(b)
    before = b.raw(key)
    want = "StageGateRefused" if c["kind"] == "stage0" else "Stage7GateRefused"
    new = _new_row(c, evidence)

    async def go():
        e = await b.get(key)
        return await guard.write(gk, key, new, by="proof", cmd="guard_refusal_proof", last=e.revision, old=old, reason="scratch proof")
    try:
        asyncio.run(go())
        exc = None
    except Exception as e:
        exc = e
    after = b.raw(key)
    gate7 = "gate7" in json.loads(after)
    out = dict(kind=c["kind"], key=key, exc=type(exc).__name__ if exc else None, unchanged=after == before, changed=after != before, gate7=gate7)
    if exc is None:
        out.update(result="ALLOWED", line="ALLOWED %s row %s: the move went through and the row %s" % (c["kind"], key, "changed" if after != before else "did not change"))
    elif type(exc).__name__ != want:
        out.update(result="NOT CHECKED", line="NOT CHECKED %s row %s: reason: raised %s, expected %s: %s" % (c["kind"], key, type(exc).__name__, want, str(exc)[:160]))
    elif after != before or gate7:
        out.update(result="ALLOWED", line="ALLOWED %s row %s: %s raised but the row changed or gate7 was written" % (c["kind"], key, want))
    else:
        out.update(result="REFUSED", line="REFUSED %s row %s: %s: %s" % (c["kind"], key, want, str(exc).replace("\n", " ")[:200]))
    return out


def run_proof(cases=None, controls=False, lint=None, guard=None, guard_path=None):
    """-> dict(lines, counts, rc, attempts, controls, restored, log_used). lint: the stub for guard.stage0_lint (default: 'no CURRENT stamp')."""
    lint = lint or (lambda row: (False, "no CURRENT stamp"))
    res = dict(lines=[], counts=dict(refused=0, allowed=0, not_checked=0), rc=2, attempts=[], controls=[], restored=False, log_used=None)
    tmp = None
    saved = {}
    try:
        try:
            guard = guard or load_guard(guard_path)
            tmp = tempfile.mkdtemp(prefix="guard_proof_")
            for n in ("LOG", "KEYLOG", "KEEPER_STATE", "PR_COMMITS", "SENT_LOG", "stage0_lint"):
                saved[n] = getattr(guard, n)
        except Exception as e:
            res["lines"] = ["NOT CHECKED: scratch bucket or guard not made: reason: %s: %s" % (type(e).__name__, str(e)[:160])]
            res["counts"]["not_checked"] = 1
            return res
        guard.LOG, guard.KEYLOG = os.path.join(tmp, "ledger-fixes.log"), os.path.join(tmp, "ledger-keys.log")
        res["log_used"] = guard.LOG
        _evidence_state(tmp, guard, False)
        guard.stage0_lint = lint
        for c in (cases if cases is not None else default_cases()):
            a = _attempt(guard, c, lint)
            res["attempts"].append(a)
            res["lines"].append(a["line"])
            k = {"REFUSED": "refused", "ALLOWED": "allowed"}.get(a["result"], "not_checked")
            res["counts"][k] += 1
        if controls:
            _evidence_state(tmp, guard, True)
            for c in default_cases():
                guard.stage0_lint = lambda row: (True, "")
                a = _attempt(guard, c, None, evidence=True)
                ok = a["result"] == "ALLOWED" and a["changed"]
                a["result"] = "ALLOWED" if ok else "NOT CHECKED"
                a["line"] = "CONTROL %s row %s: %s" % (c["kind"], c["key"], "allowed, row changed (with stamp / full evidence)" if ok else "NOT CHECKED: reason: control move did not change the row (%s)" % a["line"][:120])
                res["controls"].append(a)
                res["lines"].append(a["line"])
                if not ok:
                    res["counts"]["not_checked"] += 1
        n = res["counts"]
        res["lines"].append("refused=%d allowed=%d not_checked=%d" % (n["refused"], n["allowed"], n["not_checked"]))
        res["rc"] = 1 if n["allowed"] else 2 if n["not_checked"] or not n["refused"] else 0
        return res
    except Exception as e:   # never a traceback
        res["lines"].append("NOT CHECKED: reason: %s: %s" % (type(e).__name__, str(e)[:160]))
        res["counts"]["not_checked"] += 1
        res["rc"] = 2
        return res
    finally:
        if guard is not None and saved:
            for n, v in saved.items():
                setattr(guard, n, v)
            res["restored"] = True
        if tmp:
            shutil.rmtree(tmp, True)


def write_out(path, text):
    """temp file in the same dir, then rename: a failed write leaves the old file as it was. -> None or the error text."""
    t = None
    try:
        fd, t = tempfile.mkstemp(prefix=".proof_", dir=os.path.dirname(os.path.abspath(path)))
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(t, path)
        return None
    except Exception as e:
        if t:
            try:
                os.unlink(t)
            except OSError:
                pass
        return "%s: %s" % (type(e).__name__, str(e)[:120])


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    controls, out, gp = False, None, None
    try:
        while a:
            x = a.pop(0)
            if x == "--controls":
                controls = True
            elif x == "--out":
                out = a.pop(0)
            elif x == "--guard":
                gp = a.pop(0)
            else:
                raise IndexError(x)
    except IndexError as e:
        print("NOT CHECKED: reason: bad argument %s (usage: [--controls] [--guard FILE] [--out FILE])" % e)
        return 2
    r = run_proof(controls=controls, guard_path=gp)
    text = "\n".join(r["lines"]) + "\n"
    sys.stdout.write(text)
    rc = r["rc"]
    if out:
        err = write_out(out, text)
        if err:
            print("NOT CHECKED: reason: output file not written (%s); the old file is unchanged" % err)
            rc = 2
    return rc


if __name__ == "__main__":
    sys.exit(main())
