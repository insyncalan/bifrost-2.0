#!/usr/bin/env python3
"""rework_prs (row 1971, piece a): the producer of the --prs json that tools/rework_tick.py reads.

    python3 tools/rework_prs.py --out FILE [--extra FILE]     (the KV is only read; the one file written is FILE)

One entry per ticket at 4R (KV rows with sub_state 'rework', the rule is rework_tick.kv_tickets). Store of each fact:
  lead = row rework_job.lead, else row builder     failed_head = row rework_job.head     fixed_head = row gh_state.head_sha
  read_head = fixed_head when live_gates._read (the gate's own rule: signer kind, owner and author excluded, readable time) passes the row read_record on fixed_head
  pr_files, fix_files, proofs = the --extra file {ticket: {pr_files, fix_files, proofs}} (no ledger or Dum-E read holds them: made by another row)
A fact that cannot be read makes the entry {"lead": .., "not_checked": [why, ..]} with none of the rework_tick keys: rework_tick lists that ticket NOT CHECKED, never a pass.
An --extra value of the wrong shape (pr_files, fix_files not a list of text, proofs not an object) is NOT CHECKED the same way. The --extra file is read with exit_tick._load (regular file only, non-blocking, size cap). A KV key whose read failed gets such an entry too. Nothing is read from GitHub. The write is atomic (temp file in the same folder, fsync, rename); on a failed write the old file stays.
Exit: 0 every entry complete, 2 any entry NOT CHECKED or the KV/file could not be read or written. LIMIT: not run against the live KV (NOT CHECKED)."""
import argparse
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
import exit_tick  # noqa: E402  (_load: regular file only, non-blocking, size cap)
import pickup_queue  # noqa: E402  (write_list: the one atomic writer)
import rework_tick  # noqa: E402
from bifrost import kv_ledger, live_gates  # noqa: E402  (live_gates._read: the ONE read rule)

SHA = re.compile(r"[0-9a-f]{40}\Z")
KV_USER = "rework-prs"


def live_reader():
    """-> (rows, {ticket: failure class}). Raises kv_ledger.NotChecked."""
    kvl = kv_ledger.open_live(by=KV_USER)
    try:
        rows = kvl.rows()
        return rows, dict(getattr(kvl, "failed", None) or {})
    finally:
        kvl.close()


def _sha(x):
    return x if isinstance(x, str) and SHA.match(x) else None


def _texts(x):
    return isinstance(x, list) and all(isinstance(i, str) for i in x)


def _counts(row, lead, fixed):
    """PURE. True only when live_gates._read, the gate itself, passes the row's read_record on the fixed head (signer kind, owner and author exclusion, readable time). The author is the row builder and the job lead (the names that wrote the fix). Any other result, or an error, is no read."""
    names = ", ".join(n for n in (row.get("builder"), lead) if isinstance(n, str) and n.strip())
    try:
        v, _ = live_gates._read(dict(row, pr=(row.get("gh_state") or {}).get("pr")), {"pr_author": names or None, "reads": []}, fixed, 4, time.time())
    except Exception:      # noqa: BLE001  a row this rule cannot judge is no read
        return False
    return v == "pass"


def _finite(x):
    """PURE. False when x holds a NaN or an infinity anywhere (json would write a bare NaN)."""
    if isinstance(x, float):
        return x == x and x not in (float("inf"), float("-inf"))
    if isinstance(x, dict):
        return all(_finite(v) for v in x.values())
    if isinstance(x, list):
        return all(_finite(v) for v in x)
    return True


def entry(row, extra):
    """PURE. One --prs entry from a 4R row and its extra facts (dict or None)."""
    job = row.get("rework_job") if isinstance(row.get("rework_job"), dict) else {}
    gh = row.get("gh_state") if isinstance(row.get("gh_state"), dict) else {}
    rr = row.get("read_record") if isinstance(row.get("read_record"), dict) else {}
    lead = job.get("lead") or row.get("builder")
    lead = lead if isinstance(lead, str) and lead.strip() else None
    failed, fixed = _sha(job.get("head")), _sha(gh.get("head_sha"))
    ex = extra if isinstance(extra, dict) else {}
    why = []
    if failed is None:
        why.append("no failed head in rework_job.head")
    if fixed is None:
        why.append("no head in gh_state.head_sha")
    read = fixed if fixed and rr.get("verdict") == "APPROVE" and _counts(row, lead, fixed) else None
    if read is None:
        why.append("no read approval of the head in read_record")
    why += ["no %s in the extra file" % k for k in ("pr_files", "fix_files", "proofs") if k not in ex]
    why += ["%s in the extra file is not %s" % (k, what) for k, what, ok in (("pr_files", "a list of text", _texts(ex.get("pr_files"))), ("fix_files", "a list of text", _texts(ex.get("fix_files"))), ("proofs", "an object", isinstance(ex.get("proofs"), dict) and _finite(ex["proofs"]))) if k in ex and not ok]
    if why:
        return {"lead": lead, "not_checked": why}
    return {"lead": lead, "failed_head": failed, "fixed_head": fixed, "pr_files": ex["pr_files"], "fix_files": ex["fix_files"], "proofs": ex["proofs"], "read_head": read}


def build(rows, failed, extra):
    """PURE. ({ticket: entry}, number of NOT CHECKED entries): the tickets at 4R plus every key whose read failed."""
    tickets, _ = rework_tick.kv_tickets(rows, {})
    out = {t: entry(rows[t], (extra or {}).get(t)) for t in tickets}
    for t, cls in (failed or {}).items():
        out[str(t)] = {"lead": None, "not_checked": ["read of the ticket failed: %s" % cls]}
    return out, sum(1 for v in out.values() if "not_checked" in v)


def main(argv=None, reader=None, out=print):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True, metavar="FILE")
    ap.add_argument("--extra", metavar="FILE")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    try:
        extra = None
        if a.extra:
            extra = exit_tick._load(a.extra)
            if not isinstance(extra, dict):
                raise ValueError("the extra file is not an object")
        rows, failed = (reader or live_reader)()
        prs, bad = build(rows, failed, extra)
        pickup_queue.write_list(os.path.abspath(a.out), json.dumps(prs, indent=1, sort_keys=True, allow_nan=False) + "\n")
    except (OSError, ValueError, RecursionError, kv_ledger.NotChecked) as e:
        out("NOT CHECKED: rework_prs did not run (%s)" % type(e).__name__)
        return 2
    except Exception as e:      # noqa: BLE001  any other error: the same line, rc 2 (cron), never a traceback
        out("NOT CHECKED: rework_prs did not run (%s)" % type(e).__name__)
        return 2
    out("rework-prs entries=%d not_checked=%d written=%s" % (len(prs), bad, exit_tick.safe_line(os.path.abspath(a.out))))
    return 2 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
