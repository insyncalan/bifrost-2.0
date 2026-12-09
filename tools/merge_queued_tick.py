#!/usr/bin/env python3
"""Row 2217 (plan N6): the merge queued tick. FILE (--prs) is the stored Dum-E poll of the open PRs of bifrost-2.0, a json list of {pr: int, head: 40-hex, title: 'Row N: ...', labels: [text], ci: 'success', draft: false, read: {sha8, verdict: 'APPROVE'}, engine: 'success', scan: 'success'}.
GATE (PM ruling 07-12, the small gate re-implemented; every fact is read from that stored poll entry, none from GitHub by this tool): draft = the PR's draft flag (only the value false passes); read = the READ APPROVE of the live_gates read (sha8 equal to the first 8 of the exact PR head, verdict APPROVE); engine and scan = the conclusion of the engine check and the Scan check on that head (only 'success' passes); ci = Tests passed. A fact that is missing, of another type or not met is NOT CHECKED naming it, no write (fail closed). The tick never merges: it only writes MERGE_QUEUED.
For every PR that carries the label `queue`, has a green head (ci success) and whose KV row is at engine stage 4 (not rework) with gh_state.head_sha equal to the PR head, ONE MERGE_QUEUED record is written on the row
(field merge_queued {pr, head, source_id pr:N:queued:HEAD, at}) in ONE guarded compare-and-set write (the same guard.write the other ticks use). The same pr and head again writes 0.

  python3 tools/merge_queued_tick.py --kv --prs FILE [--apply --allow FILE]

Dry by default: the planned writes are printed (`would write MERGE_QUEUED ...`), nothing is written. Live only with --apply AND --allow naming a regular, non-empty file (not a symlink, not a folder, not empty); any other flag state is dry.
The ticket is the title's `Row N:`; a PR with no ticket, a head that is not a full sha, a labels value that is not a list, a title over 300 characters, a ticket with no KV row, a row not at stage 4 or a head that is not the row's recorded head
is `NOT CHECKED: ...` (both values named for a stage or head mismatch), no write, exit 2. A failed or refused write leaves the row as it was, says which ticket, exit 2; the next run tries it again.
Never calls GitHub: a missing or unreadable --prs file is NOT CHECKED, exit 2. The KV is opened with kv_ledger.cli_open('merge-queued-tick'); no KV = one line, exit 2.
LIMIT: not run against the live KV, whether the tower guard accepts the merge_queued field, and whether Mergify is installed on the repo are NOT CHECKED. The crontab line is not installed by this tool."""
import argparse
import os
import re
import stat
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import kv_ledger, ledger  # noqa: E402
import exit_tick  # noqa: E402
import feed_events  # noqa: E402
import merge_failed_tick  # noqa: E402

NAME = "merge-queued-tick"
QUEUE_LABEL = "queue"
MAX_TITLE = 300
_TITLE = re.compile(r"Row ([0-9]+):")
_SHA = re.compile(r"[0-9a-f]{40}\Z")


def live_mode(apply, allow):
    """PURE-ish. True only for --apply with an allow file that is a regular, non-empty file reached without a symlink."""
    if not apply or not allow:
        return False
    try:
        st = os.lstat(allow)
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and st.st_size > 0


def gate_why(p, head):
    """PURE. None when every gate fact of the poll entry is met for this exact head, else the first fact that is missing or not met (fail closed)."""
    if p.get("draft") is not False:
        return "draft flag is %r (only false passes)" % (p.get("draft"),)
    r = p.get("read")
    if not isinstance(r, dict) or r.get("verdict") != "APPROVE":
        return "no READ APPROVE in the poll (read %r)" % (str(r)[:40],)
    if r.get("sha8") != head[:8]:
        return "the READ APPROVE is on another head (%r)" % (str(r.get("sha8"))[:8],)
    for k in ("engine", "scan"):
        if p.get(k) != "success":
            return "%s check is not green on this head (%s %r)" % (k, k, p.get(k))
    return None


def plan(rows, prs):
    """PURE. -> {writes: [{ticket, pr, head, env}], same: int, ignored: int, not_checked: [text]}. Nothing is written, `rows` is not changed."""
    out = dict(writes=[], same=0, ignored=0, not_checked=[])
    for p in prs:
        if not isinstance(p, dict):
            out["not_checked"].append("NOT CHECKED: one poll entry is not an object")
            continue
        labels = p.get("labels")
        if not isinstance(labels, list):
            out["not_checked"].append("NOT CHECKED: PR %s: labels is not a list" % str(p.get("pr"))[:20])
            continue
        if QUEUE_LABEL not in labels:
            out["ignored"] += 1
            continue
        pr, head, title = p.get("pr"), p.get("head"), p.get("title")
        if isinstance(pr, bool) or not isinstance(pr, int):
            out["not_checked"].append("NOT CHECKED: a queued PR has no number")
            continue
        if not isinstance(title, str) or len(title) > MAX_TITLE:
            out["not_checked"].append("NOT CHECKED: PR %d: the title is missing or over %d characters" % (pr, MAX_TITLE))
            continue
        m = _TITLE.match(title)
        if not m:
            out["not_checked"].append("NOT CHECKED: PR %d: the title has no 'Row N:' ticket" % pr)
            continue
        t = m.group(1)
        if not isinstance(head, str) or not _SHA.match(head):
            out["not_checked"].append("NOT CHECKED: ticket %s: PR %d head is not a full sha" % (t, pr))
            continue
        if p.get("ci") != "success":
            out["not_checked"].append("NOT CHECKED: ticket %s: PR %d head %s is not green (ci %r)" % (t, pr, head[:8], p.get("ci")))
            continue
        why = gate_why(p, head)
        if why:
            out["not_checked"].append("NOT CHECKED: ticket %s: PR %d head %s: %s" % (t, pr, head[:8], why))
            continue
        row = rows.get(t)
        if not isinstance(row, dict):
            out["not_checked"].append("NOT CHECKED: ticket %s: no KV row" % t)
            continue
        try:
            state = feed_events._state_of(row, t)
        except kv_ledger.NotChecked as x:
            out["not_checked"].append("NOT CHECKED: %s" % x if str(x).startswith("ticket") else "NOT CHECKED: ticket %s: %s" % (t, x))
            continue
        if state != "4":
            out["not_checked"].append("NOT CHECKED: ticket %s: the row is at stage %s, MERGE_QUEUED needs stage 4 (PR %d head %s)" % (t, state, pr, head[:8]))
            continue
        if str(row.get("pr")) != str(pr):
            out["not_checked"].append("NOT CHECKED: ticket %s: the row holds pr %s, the poll says %d" % (t, row.get("pr"), pr))
            continue
        rec = merge_failed_tick._recorded_head(row)
        if rec != head:
            out["not_checked"].append("NOT CHECKED: ticket %s: the PR head %s is not the row's recorded head %s" % (t, head[:8], (rec or "none")[:8]))
            continue
        q = row.get("merge_queued")
        if isinstance(q, dict) and q.get("pr") == pr and q.get("head") == head:
            out["same"] += 1
            continue
        out["writes"].append(dict(ticket=t, pr=pr, head=head))
    return out


def _envelope(w, now):
    return {"ticket": w["ticket"], "source": "github", "source_id": "pr:%d:queued:%s" % (w["pr"], w["head"]), "actor": "merge-queued-tick", "role": "Engine", "ts": int(now),
            "event": {"type": "MERGE_QUEUED", "result": "pass", "head": w["head"], "github_fact": True, "pr": w["pr"]}}


def run(kvl, prs, apply=False, now=None):
    """I/O: one read (kvl.rows()), the plan, and with apply=True ONE guarded compare-and-set write per planned row (the row is read again and must still be as planned). A write that raises is listed, the rest go on.
    -> plan dict plus written: [ticket], failed: [text]."""
    now = int(time.time()) if now is None else now
    rows = kvl.rows()
    out = plan(rows, prs)
    out["not_checked"] = kvl.failed_lines() + out["not_checked"]
    out["written"], out["failed"] = [], []
    if apply is True:
        for w in out["writes"]:
            t = w["ticket"]
            try:
                p = ledger._problem(_envelope(w, now))
                if p:
                    out["not_checked"].append("NOT CHECKED: ticket %s: the MERGE_QUEUED record is refused: %s" % (t, str(p)[:80]))
                    continue
                got = kvl.get(t)
                fresh = plan({t: got[0]} if got else {}, [dict(pr=w["pr"], head=w["head"], title="Row %s:" % t, labels=[QUEUE_LABEL], ci="success", draft=False, read=dict(sha8=w["head"][:8], verdict="APPROVE"), engine="success", scan="success")])
                if not fresh["writes"]:
                    out["not_checked"].append("NOT CHECKED: ticket %s: the row changed since the read, nothing written" % t)
                    continue
                new = dict(got[0], merge_queued={"pr": w["pr"], "head": w["head"], "source_id": "pr:%d:queued:%s" % (w["pr"], w["head"]),
                                                 "at": datetime.fromtimestamp(now, timezone.utc).isoformat()})
                kvl._run(kvl.guard.write(kvl.b, t, new, by=kvl.by, cmd=NAME, mode="update", last=got[1], old=got[0], reason="MERGE_QUEUED pr %d head %s" % (w["pr"], w["head"][:8]), log_path=kvl.log_path))
                out["written"].append(t)
            except kv_ledger.NotChecked as e:
                out["not_checked"].append("NOT CHECKED: ticket %s: %s" % (t, str(e)[:100]))
            except Exception as e:      # noqa: BLE001  (a refused or lost write leaves the row as it was; the next run takes it again)
                out["failed"].append("NOT CHECKED: write of ticket %s failed: %s: %s" % (t, type(e).__name__, str(e)[:100]))
    return out


def main(argv=None, opener=None, out=print, clock=time.time):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kv", action="store_true")
    ap.add_argument("--db")
    ap.add_argument("--prs")
    ap.add_argument("--apply", action="store_true", help="write the records (needs --allow FILE, a regular non-empty file; default: dry)")
    ap.add_argument("--allow")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    if not a.kv:
        out("usage: --kv is required (this tool has no sqlite mode)")
        return 2
    r = kv_ledger.refuse_cli(a.kv, a.db)
    if r is not None:
        return r
    try:
        if not a.prs:
            raise KeyError("--prs")
        prs = exit_tick._load(a.prs)
        if not isinstance(prs, list):
            raise ValueError("not a list")
    except KeyError:
        out("NOT CHECKED: --prs not given (the tool never calls GitHub)")
        return 2
    except (OSError, ValueError, RecursionError, MemoryError):
        out("NOT CHECKED: the poll file could not be read, nothing written")
        return 2
    live = live_mode(a.apply, a.allow)
    kvl = (opener or kv_ledger.cli_open)(NAME)
    if kvl is None:
        return 2
    try:
        res = run(kvl, prs, live, int(clock()))
    except kv_ledger.NotChecked as x:
        out(str(x))
        return 2
    finally:
        kvl.close()
    bad = res["not_checked"] + res["failed"]
    out("merge queued tick would=%d written=%d same=%d ignored=%d not_checked=%d %s" % (0 if live else len(res["writes"]), len(res["written"]), res["same"], res["ignored"], len(bad), "applied" if live else "dry-run"))
    out_lines = bad[:]
    for w in res["writes"]:
        out_lines.append("%s MERGE_QUEUED ticket %s pr %d head %s" % ("wrote" if w["ticket"] in res["written"] else "would write" if not live else "NOT written", w["ticket"], w["pr"], w["head"][:8]))
    for x in out_lines:
        out(x)
    return 2 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
