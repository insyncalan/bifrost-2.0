#!/usr/bin/env python3
"""merged_gh_state (row 2250): write gh_state (pr, head_sha, merged_at, merge_sha) on a stage 2 or 4 row whose pr the linker set to a MERGED PR, so tools/merged_to_5.py can read it.

    python3 tools/merged_gh_state.py --kv --prs FILE [--apply]

AP1, who writes gh_state on origin/main 4a2c30fc (read, not guessed):
  - the ONLY writer is engine/bifrost/gh_state_writer.py write_gh_state (:184, plan :132, patch :71); its CLI is tools/gh_state_write.py (main :43, lines :15) with --kv --facts FILE {ticket: {pr, merged_at, head_sha, merge_sha, checks}}.
  - the facts come from tools/gh_facts_collect.py, which reads OPEN PRs only; no cron entry or tool calls gh_state_write.
  - tools/pr_link_merged.py (the linker, row 2196) writes only the row pr (pr_set.kv_writer, :277), never gh_state.
  - so for a row linked to a MERGED PR nothing wrote gh_state, and tools/merged_to_5.py:171 refused 'the row pr is not the gh_state pr None'. This tool is the missing writer (AP2).
Facts for one row come from the merged feed entry of row 2210 (pr_merged_feed.read_list, shared with merged_to_5): number, head_sha, merged_at, merge_commit_sha. The write is gh_state_writer.write_gh_state (the guarded path, compare-and-set, logged; no hand KV write). The row link is the title 'Row N' only (merged_to_5.title_row). Only a stage 2 row whose pr IS the entry number is written.
State file: --state FILE (default gstate-failed.json next to --prs) holds the tickets whose read failed, so they run last next time; it is written in --apply only; a missing, non-regular (FIFO, symlink) or unparsable file is read as empty (NOT CHECKED, no stored marks).
Dry by default (`WOULD WRITE`), --apply writes. A row whose gh_state names ANOTHER pr, or the same pr on another head, is NOT overwritten: `NOT CHECKED: ticket T: gh_state is for PR a, the row pr is b`. One NOT CHECKED row never stops the others. rc 2 when any row is NOT CHECKED, else 0.
CHECKS (Hawkeye CHANGES 1, 2): the feed carries no check runs, so the tool reads the Tests ('Bifrost CI', the engine run) and Scan check runs of the merged head through the Dum-E READ op `commit checks` only (dume_checks_reader, injected; tests use a fake) and writes them to gh_state.checks through the writer. A row whose checks cannot be read, are incomplete, or lack Tests and Scan success on the head is NOT CHECKED, rc 2, nothing written. Live checks already on the row are never overwritten: the same Tests/Scan result keeps them, a different one is NOT CHECKED naming both. The repo must be 'insyncalan/bifrost-2.0' exactly. Nothing here invents a check. Not run against the live KV or live Dum-E (NOT CHECKED)."""
import argparse
import json
import os
import stat
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import gh_state_writer, kv_ledger, merge_event as me  # noqa: E402
import merged_to_5 as m5  # noqa: E402

NAME = "merged-gh-state"
REPO = gh_state_writer.BIFROST_REPO      # the default repo of a run (the cron's); row 2291: --repo takes the other known repo
CLARK_REPO = "insyncalan/clark"
KNOWN_REPOS = (REPO, CLARK_REPO)
MAX_ROWS = 10        # row 2253: Dum-E reads per run (builder's pick, the ticket default)
MAX_FAILED = 10      # row 2253: reads per run that gave no runs (unreadable rows); they do NOT use up MAX_ROWS
MAX_SECONDS = 600    # row 2253: seconds in all for the Dum-E reads of one run


def dume_checks_reader(client=None, repo=REPO):
    """The real checks reader: reader(head) -> (runs [[name, conclusion, ts]], None) or (None, why). ONLY the Dum-E READ op `commit checks` (tools/gh_facts_collect.DumeClient.checks, read-only by assertion); layout rules and the bifrost name table (engine -> Bifrost CI) are gh_facts' own. Not run against live Dum-E in tests: the layout is the one gh_facts documents (NOT CHECKED live)."""
    def read(head):
        try:
            c = client
            if c is None:
                import gh_facts_collect as gfc
                c = gfc.DumeClient(repo=repo)
            from bifrost import gh_facts
            res = c.checks(head)
            cd = gh_facts.detail_of(res)
            why = gh_facts.checks_why(res, cd)
            if why:
                return None, why
            if isinstance(cd, dict) and cd.get("sha") not in (None, head):
                return None, "the checks read is for commit %s, not the head %s" % (cd.get("sha"), head)
            runs, _sts = gh_facts._runs(cd)
            if runs is None:
                return None, "the check runs layout is not readable"
            table = gh_facts.CHECK_NAMES.get(repo, {})
            return [[table.get(r[0], r[0])] + r[1:] for r in runs], None
        except Exception as e:      # noqa: BLE001
            if isinstance(e, OSError) and e.filename:      # row 2285: a missing file is named with its path
                return None, "the checks read failed (%s: %s)" % (type(e).__name__, e.filename)
            return None, "the checks read failed (%s)" % type(e).__name__
    return read


def _norm(runs):
    """the Tests and Scan runs as the writer records them (Bifrost CI -> Tests passed), first three items, as comparable tuples"""
    out = []
    for r in runs or []:
        if isinstance(r, (list, tuple)) and len(r) >= 2 and r[0] in ("Bifrost CI", "Tests passed", "Scan"):
            out.append(("Tests passed" if r[0] == "Bifrost CI" else r[0], r[1], str(r[2]) if len(r) > 2 else None))
    return sorted(out, key=str)


def plan_row(t, row, prs, reader=None, repo=REPO, window_from=None):
    """PURE. -> ("write", facts, line) | ("not_checked", None, line) | ("skip", None, None)"""
    if not isinstance(row, dict):
        return "not_checked", None, "NOT CHECKED: ticket %s: the row is not an object" % t
    try:
        st = kv_ledger.row_engine_stage(row, t)[0]
    except kv_ledger.NotChecked as e:
        return "not_checked", None, "NOT CHECKED: %s" % e
    pr = row.get("pr")
    if st not in (2, 4) or not me._pr(pr):      # row 2373: the mover takes stage 4 only now, so a stage 4 row gets its gh_state too (stage 2 as before)
        return "skip", None, None
    rec = prs.get(str(pr))
    if repo != REPO and (not isinstance(rec, dict) or rec.get("title_row", (None,))[0] != str(t)):
        return "skip", None, None      # row 2297: a pass for the clark feed only speaks of the rows its own feed names by title; every other row is the bifrost pass's to report
    if not isinstance(rec, dict):
        old = m5.row_old_why(row, window_from)      # row 2285: a row whose own merge date is before the feed window says so
        if old:
            return "not_checked", None, "NOT CHECKED: ticket %s: PR %s %s, no gh_state written" % (t, pr, old)
        return "not_checked", None, "NOT CHECKED: ticket %s: PR %s is not in the merged feed, no gh_state written" % (t, pr)
    tr, why = rec.get("title_row", (None, "no title read"))
    if tr != str(t):
        return "not_checked", None, "NOT CHECKED: ticket %s: PR %s: %s" % (t, pr, why or "the title is Row %s, not Row %s" % (tr, t))
    head, sha = m5._head(rec.get("head_sha")), me._sha40(rec.get("merge_sha"))
    ma = rec.get("merged_at")
    if head is None or sha is None or not (isinstance(ma, str) and m5._merged_at_ok(ma)):
        return "not_checked", None, "NOT CHECKED: ticket %s: the MERGED record of PR %s is partial (head_sha, merge_sha, merged_at with a timezone), no gh_state written" % (t, pr)
    run_repo, repo = repo, rec.get("repo")      # row 2291: repo is the repo of THIS run, rec.repo the one the feed says
    if repo != run_repo:
        return "not_checked", None, "NOT CHECKED: ticket %s: the repo of PR %s is %r, not %s, no gh_state written" % (t, pr, repo, run_repo)
    ck = rec.get("checks")
    if ck is not None and not m5._checks_ok(ck):
        return "not_checked", None, "NOT CHECKED: ticket %s: the checks of PR %s are not [name, conclusion, ts], no gh_state written" % (t, pr)
    g = row.get("gh_state") if isinstance(row.get("gh_state"), dict) else {}
    if g.get("pr") is not None and str(g["pr"]) != str(pr):
        return "not_checked", None, "NOT CHECKED: ticket %s: gh_state is for PR %s, the row pr is %s; not overwritten" % (t, g["pr"], pr)
    if g.get("head_sha") not in (None, "", head):
        return "not_checked", None, "NOT CHECKED: ticket %s: gh_state head %s is not the merged head %s of PR %s; not overwritten" % (t, g.get("head_sha"), head, pr)
    if g.get("repo") not in (None, "", run_repo):
        return "not_checked", None, "NOT CHECKED: ticket %s: gh_state repo %r is not %s; not overwritten" % (t, g.get("repo"), run_repo)
    live0 = g.get("checks")
    if ck is None and g.get("merge_sha") == sha and g.get("merged_at") == ma and g.get("pr") is not None and isinstance(live0, dict) and live0.get("runs"):
        # row 2253 AP3: gh_state already written for this head with checks: no Dum-E read, the next run does not read it again
        lr, _lw = gh_state_writer._ordered_checks(live0["runs"])
        if lr is not None and m5._row_gate({"checks": {"runs": lr}}, head) is None:
            ck = live0["runs"]
    if ck is None:
        if reader is None:
            return "not_checked", None, "NOT CHECKED: ticket %s: the feed has no checks and no checks reader is given, Tests and Scan of head %s not read, no gh_state written" % (t, head[:8])
        ck, why = reader(head)
        if ck is None or not m5._checks_ok(ck):
            return "not_checked", None, "NOT CHECKED: ticket %s: the Tests and Scan runs of head %s could not be read (%s), no gh_state written" % (t, head[:8], why or "not [name, conclusion, ts]")
    runs, _w = gh_state_writer._ordered_checks(ck)
    gate = m5._row_gate({"checks": {"runs": runs}}, head) if runs is not None else "the checks are not usable"
    if gate is not None:
        return "not_checked", None, "NOT CHECKED: ticket %s: PR %s head %s: %s; nothing written" % (t, pr, head[:8], gate)
    live = g.get("checks")
    keep = False
    if isinstance(live, dict) and live.get("runs"):
        if _norm(live["runs"]) != _norm(runs):
            return "not_checked", None, "NOT CHECKED: ticket %s: the row already has checks %s for head %s, the fetched checks are %s; live checks are never overwritten" % (t, _norm(live["runs"]), head[:8], _norm(runs))
        keep = True      # same Tests and Scan result: the live checks stay as they are
    elif live not in (None, {}, []):
        return "not_checked", None, "NOT CHECKED: ticket %s: the row checks are not readable, not overwritten" % t
    facts = {"pr": pr, "head_sha": head, "merged_at": ma, "merge_sha": sha, "repo": repo}
    if not keep:
        facts["checks"] = ck
    return "write", facts, "ticket %s: gh_state pr %s head %s merged_at %s" % (t, pr, head[:8], ma)


def capped_reader(reader, max_rows=MAX_ROWS, max_seconds=MAX_SECONDS, clock=time.monotonic, max_failed=MAX_FAILED):
    """row 2253 AP2 (Hawkeye CHANGES 1): wrap a checks reader. max_rows counts only reads that GAVE runs (the reads that lead to a write);
    a read answering (None, why) counts against the separate max_failed, never against max_rows; max_seconds bounds all reads. A read over
    a cap is not made and answers (None, why with the word cap). .state: ok, failed, over; .ticket is set by run() so a failure is remembered."""
    t0 = clock()
    st = {"ok": 0, "failed": 0, "over": 0, "failed_tickets": [], "ok_tickets": []}

    def read(head):
        why = None
        if st["ok"] >= max_rows:
            why = "cap: %d good reads per run reached, picked up by a later run" % max_rows
        elif st["failed"] >= max_failed:
            why = "cap: %d failed reads per run reached, picked up by a later run" % max_failed
        elif clock() - t0 >= max_seconds:
            why = "cap: %d s per run reached, picked up by a later run" % max_seconds
        if why:
            st["over"] += 1
            return None, why
        res = reader(head)
        if res is not None and res[0] is not None:
            st["ok"] += 1
            st["ok_tickets"].append(getattr(read, "ticket", None))
        else:
            st["failed"] += 1
            st["failed_tickets"].append(getattr(read, "ticket", None))
        return res
    read.state = st
    read.ticket = None
    return read


def load_failed(path):
    """-> {ticket: failed reads in a row}; a missing or unreadable file is {} (rows then run in the plain order)"""
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode):      # a FIFO, device, directory or symlink is never opened (an open of a FIFO hangs): NOT CHECKED, no stored marks
            return {}
        d = json.loads(Path(path).read_text())
        return {str(k): int(v) for k, v in d.items() if isinstance(v, int) and v > 0} if isinstance(d, dict) else {}
    except (OSError, ValueError, AttributeError, RecursionError):
        return {}


def save_failed(path, failed):
    try:
        tmp = str(path) + ".tmp"
        try:
            if not stat.S_ISREG(os.lstat(tmp).st_mode):      # a FIFO, symlink or device at the tmp path: removed, never opened or written through (an open of a FIFO hangs)
                os.unlink(tmp)
        except FileNotFoundError:
            pass
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_NONBLOCK, 0o644)
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(failed, sort_keys=True))
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def run(kvl, rows, prs, apply=False, reader=None, max_rows=MAX_ROWS, max_seconds=MAX_SECONDS, clock=time.monotonic, max_failed=MAX_FAILED, failed=None, stats=None, repo=REPO, window_from=None):
    """-> (lines, not_checked, written). One bad row never stops the rest. The reader is capped per run (row 2253). `failed` ({ticket: n}, updated in place) remembers rows whose read failed: they run AFTER the rows never refused, so the same unreadable rows do not come first every run; a good read clears the mark. `stats` (dict) gets read, written, not_checked, over."""
    if reader is not None:
        reader = capped_reader(reader, max_rows, max_seconds, clock, max_failed)
    failed = {} if failed is None else failed
    lines, nc, w = [], 0, 0
    for t in sorted(rows, key=lambda x: (failed.get(x, 0), len(x), x)):
        if reader is not None:
            reader.ticket = t
        n_ok, n_bad = (reader.state["ok"], reader.state["failed"]) if reader is not None else (0, 0)
        try:
            kind, facts, line = plan_row(t, rows[t], prs, reader, repo, window_from)
        except Exception as e:      # noqa: BLE001
            kind, facts, line = "not_checked", None, "NOT CHECKED: ticket %s: the row could not be read (%s)" % (t, type(e).__name__)
        if reader is not None:
            if reader.state["ok"] > n_ok and kind != "write":      # a read that gave runs but no write (red or partial checks) is a failed read too
                reader.state["ok"] -= 1
                reader.state["failed"] += 1
            if reader.state["failed"] > n_bad:
                failed[t] = failed.get(t, 0) + 1
            elif reader.state["ok"] > n_ok:
                failed.pop(t, None)
        if kind == "skip":
            continue
        if kind != "write":
            lines.append(line)
            nc += 1
            continue
        try:
            r = gh_state_writer.write_gh_state(kvl, t, facts, by=NAME, cmd=NAME, reason="gh_state from the merged feed (row 2250)", apply=apply)
        except Exception as e:      # noqa: BLE001
            lines.append("NOT CHECKED: ticket %s: %s: %s" % (t, type(e).__name__, str(e)[:200]))
            nc += 1
            continue
        if r["refused"]:
            lines.append("NOT CHECKED: ticket %s: %s" % (t, "; ".join(r["notes"])))
            nc += 1
            continue
        if not r["changed"]:
            lines.append("ticket %s: gh_state already as the feed says (nothing written)" % t)
            continue
        w += 1
        lines.append("%s %s" % ("WROTE" if r["applied"] else "WOULD WRITE", line))
    if stats is not None:
        rs = reader.state if reader is not None else {}
        stats.update(read=rs.get("ok", 0) + rs.get("failed", 0), written=w, not_checked=nc, over=rs.get("over", 0))
    return lines, nc, w


def main(argv=None, opener=None, reader=None, clock=time.monotonic):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kv", action="store_true")
    ap.add_argument("--db")
    ap.add_argument("--prs")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--max-rows", type=int, default=MAX_ROWS, help="Dum-E reads per run (default %d)" % MAX_ROWS)
    ap.add_argument("--max-failed", type=int, default=MAX_FAILED, help="reads per run that give no runs (default %d); they do not use up --max-rows" % MAX_FAILED)
    ap.add_argument("--state", help="file of rows whose read failed (default: gstate-failed.json next to --prs); written in --apply only")
    ap.add_argument("--max-seconds", type=int, default=MAX_SECONDS, help="seconds for the Dum-E reads of one run (default %d)" % MAX_SECONDS)
    ap.add_argument("--repo", default=REPO, help="the repo of this run (default %s; the other known repo is %s): the checks read, the PR repo test and the gh_state repo test use it" % (REPO, CLARK_REPO))
    a = ap.parse_args(argv)
    if a.repo not in KNOWN_REPOS:
        print("usage: --repo %r is not one of %s (nothing read, nothing written)" % (a.repo, ", ".join(KNOWN_REPOS)), file=sys.stderr)
        return 2
    if not a.kv:
        print("usage: --kv is required (this tool has no sqlite mode)", file=sys.stderr)
        return 2
    r = kv_ledger.refuse_cli(a.kv, a.db)
    if r is not None:
        return r
    if not a.prs:
        print("usage: --prs FILE is required", file=sys.stderr)
        return 2
    try:
        prs, window_from, written_at = m5._load_prs(a.prs)
    except (OSError, ValueError, RecursionError) as e:
        print("NOT CHECKED: PR data %s: %s (nothing written)" % (a.prs, e))
        return 2
    kvl = (opener or kv_ledger.cli_open)(NAME)
    if kvl is None:
        return 2
    try:
        rows = kvl.rows()
        if not isinstance(rows, dict) or not all(isinstance(k, str) for k in rows):
            print("NOT CHECKED: the KV rows are not an object keyed by ticket text (nothing written)")
            return 2
        spath = a.state or os.path.join(os.path.dirname(os.path.abspath(a.prs)), "gstate-failed.json")
        failed = load_failed(spath)
        stats = {}
        lines, nc, w = run(kvl, rows, prs, apply=a.apply, reader=reader or dume_checks_reader(repo=a.repo), repo=a.repo, max_rows=a.max_rows, max_seconds=a.max_seconds, clock=clock, max_failed=a.max_failed, failed=failed, stats=stats, window_from=window_from)
        if a.apply and not save_failed(spath, failed):
            lines.append("NOT CHECKED: the failed-read state file %s could not be written (the next run starts in the plain order)" % spath)
            nc += 1
    except kv_ledger.NotChecked as e:
        print(str(e))
        return 2
    finally:
        kvl.close()
    over = stats.get("over", 0)
    print("\n".join(lines + ["merged-gh-state %s written=%d not_checked=%d feed written_at=%d window_from=%d read=%d %s=%d left_over_cap=%d" % ("apply" if a.apply else "dry-run", w, nc, written_at, window_from, stats.get("read", 0), "written" if a.apply else "would_write", w, over)]).encode("utf-8", "backslashreplace").decode("utf-8"))
    if a.apply:
        return 2 if nc else 0
    return 2 if nc - over > 0 else 0      # dry: rows over the cap are counted in the line, not an error; unreadable rows still are


if __name__ == "__main__":
    sys.exit(main())
