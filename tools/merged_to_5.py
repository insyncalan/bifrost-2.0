#!/usr/bin/env python3
"""merged_to_5 (row 2198): move a KV row at engine stage 4 (Ready to Merge) to 5 (Merged) when its PR is MERGED on the row's exact head. Since row 2373 ONLY stage 4: a built row goes S3 QA, then S4 while Mergify queues, never straight 2 to 5 (row 2370 had added 1 and 2; they are refused again).
A row at stage 1, 2 or 3 whose PR is MERGED (on a record that is in the feed and titled for the row) is refused and stays put: `NOT CHECKED: ticket T: PR n is MERGED but the row is at stage S: missing the S3 QA and S4 Ready to Merge evidence (QA_PASSED), nothing written`.

    python3 tools/merged_to_5.py --kv --prs FILE [--apply] [--flag-stuck SEEN]

Row 2391: --flag-stuck SEEN FLAGS (does not move) a row at stage 2 whose PR is MERGED in the feed and titled for the row: one line per row and PR to the row owner and to jarvis through builder_order:tower_sender (only with --apply; dry prints `WOULD FLAG`), remembered in SEEN, nothing written to the ledger. A stage-2 row with no PR is a NOT CHECKED line (counted, exit 2). The row 2373 rule is unchanged.

Link key: a PR belongs to a row ONLY by its TITLE starting "Row N" (ruling 13:23), never by head ref; head.sha is the commit evidence. A title with no Row N, or two rows, or two merged PRs titled for one row: NOT CHECKED rc 2.
--prs FILE is the merged-PR feed of row 2210 (tools/pr_merged_feed.py, the tool never calls GitHub): ONE json object {"written_at": int, "window_from": int, "prs": [{"number", "title", "head_sha", "merge_commit_sha", "merged_at", ...} (the shape #1032 writes; the old "head": {"sha"} / "merge_commit" form is still read)}, ...]}. It is read ONLY through the shared reader pr_merged_feed.read_list (imported, not copied): a bare array (the old shape), a non-regular or unreadable file, a missing or non-int written_at or window_from, a written_at in the future or over 2 hours old is NOT CHECKED, rc 2, nothing written. Every entry of the feed is a MERGED PR: the head is head.sha, merge_sha is merge_commit, the repo is insyncalan/bifrost-2.0 unless the entry says another (the feed file does not carry the repo). The feed has NO check runs and none are required of the entry (the ROW's gh_state.checks must show the last Tests and the last Scan success on the row head, ts order, else NOT CHECKED rc 2, row 2198): an entry MAY carry `checks` [[name, conclusion, ts], ...] (then they are read and must show Bifrost CI and Scan success) and `repo`; without them the guard reads Tests and Scan itself.
A PR not in the feed is NOT CHECKED (open, closed or merged before window_from: the feed cannot say which); an entry merged before window_from is NOT CHECKED (not provable from this window; the window is the feeder's WINDOW_DAYS = 7 days since ticket 2297 (3 days since row 2248), so a PR merged earlier, e.g. rows 1908 and 2027, PRs 702 and 932, stays NOT CHECKED). A feed entry that is not an object, or a number repeated, makes the whole read NOT CHECKED.
A row at stage 4 whose `pr` (row 2196 sets it) has a MERGED record on the row's own head (gh_state.head_sha, 40 lowercase hex) is moved to 5 by the ONE merge_event.kv_writer write (the guard's merge_gate checks pr, merged state, merged_at, head, Tests and Scan, and a counted READ APPROVE on that head: nothing is waived here; the table row is T42 MERGED_EXTERNAL, from 4 to 5, taken by kv_plan only with this tool's evidence flag).
Dry by default: `WOULD MOVE` lines, nothing written; --apply writes. Lines: MOVED | WOULD MOVE ticket T: stage 4 -> 5, PR n MERGED on head <40 hex> | ticket T: refused: <reason> (no PR, head differs, hostile pr or head) | ticket T: duplicate (a row at 5 or 6 is not written again) | NOT CHECKED: <reason>.
A MERGED record with no usable merged_at or merge_sha (or checks that are present but unreadable) is NOT CHECKED, never MERGED. A guard refusal is NOT CHECKED with the guard's words and `change for Alan`; nothing is bypassed and no guard file is edited.
Exit 0 = every row moved, listed refused or duplicate; 2 = a row with no PR (counted in not_checked) or anything NOT CHECKED, the PR data or the KV not readable (nothing written then). Rows at other stages are not read.
LIMIT: not run against the live KV (NOT CHECKED); the live guard's READ APPROVE evidence is read by the guard, not here."""
import argparse
import datetime
import importlib
import json
import os
import re
import stat
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pr_merged_feed import NotChecked as FeedNotChecked, read_list  # noqa: E402  (the shared reader of row 2210)
import row_title  # noqa: E402
from bifrost import gh_facts, gh_state_writer, kv_ledger, merge_event as me  # noqa: E402

NAME = "merged-to-5"
_HEAD = re.compile(r"\A[0-9a-f]{40}\Z")


title_row = row_title.title_row      # row 2247: the ONE shared reader of the Row N of a title (tools/row_title.py), also used by pr_link_merged.py


def _head(x):
    return x if isinstance(x, str) and _HEAD.match(x) else None


def _ts_ok(x):
    """a run ts the writer can read (finite, no overflow) and not more than a day ahead of now"""
    try:
        v = gh_state_writer._ts(x)
    except (OverflowError, ValueError):
        return False
    return v is not None and v <= time.time() + 86400


def _checks_ok(ck):
    """a non-empty list of [name, conclusion, ts] (name and conclusion text, ts a readable time: text or a whole number, not in the future)"""
    return isinstance(ck, list) and bool(ck) and all(isinstance(r, (list, tuple)) and len(r) == 3 and isinstance(r[0], str) and isinstance(r[1], str) and (isinstance(r[2], str) or (isinstance(r[2], int) and not isinstance(r[2], bool))) and _ts_ok(r[2]) for r in ck)


def _merged_at_ok(t):
    """ISO time WITH a timezone, from year 2000, not more than a day ahead of now"""
    try:
        d = datetime.datetime.fromisoformat(t)
        return d.tzinfo is not None and d.year >= 2000 and d.timestamp() <= time.time() + 86400
    except Exception:      # noqa: BLE001
        return False


CLARK_REPO = "insyncalan/clark"      # row 2292
KNOWN_REPOS = (gh_state_writer.BIFROST_REPO, CLARK_REPO)
CLARK_TESTS = "Tests passed"


def _last_ok(runs, name):
    """every run of the name at the latest ts is success (two runs at one ts with different conclusions: the order is not known)"""
    r = [x for x in runs if x[0] == name]
    if not r:
        return False
    last = max(gh_state_writer._ts(x[2]) for x in r)
    return all(x[1] == "success" for x in r if gh_state_writer._ts(x[2]) == last)


def _row_gate(g, head):
    """ROW-level gate (row 2198, read point 1): the row's own gh_state.checks must hold a usable Tests success ('Tests passed', or the bifrost repo's 'Bifrost CI') AND a usable Scan success for the row head. -> None when usable, else the reason text.
    Per name the LAST run by ts (not list order) counts; runs at the last ts that differ in conclusion are a tie, not usable; a ts that cannot be read, or is more than a day ahead of now, is not usable. A run that names another head (4th item) or a checks object whose head_sha is not the row head is not for this head. The guard (ledger_guard.stage7_check) reads only Tests, so Scan is held here."""
    ck = g.get("checks")
    if not isinstance(ck, dict) or not isinstance(ck.get("runs"), list):
        return "the row has no gh_state.checks runs (Tests and Scan not recorded)"
    if "head_sha" in ck and ck["head_sha"] != head:
        return "the row checks are for head %r, not the row head %s" % (ck["head_sha"], head)
    runs = ck["runs"]
    if not all(isinstance(r, (list, tuple)) and len(r) >= 3 and isinstance(r[0], str) and isinstance(r[1], str) for r in runs):
        return "the row checks are not a list of [name, conclusion, ts]"
    for label, names in (("Tests", ("Tests passed", gh_state_writer.BIFROST_CHECK)), ("Scan", ("Scan",))):
        mine = [r for r in runs if r[0] in names and (len(r) < 4 or r[3] == head)]
        if not mine:
            return "no %s run recorded on the row head %s" % (label, head)
        tss = [gh_state_writer._ts(r[2]) if _ts_ok(r[2]) else None for r in mine]
        if any(t is None for t in tss):
            return "a %s run has a ts that cannot be read" % label
        last = max(tss)
        top = [r[1] for r, t in zip(mine, tss) if t == last]
        if any(c != "success" for c in top):
            return "the last %s run on the row head is not success (or equal-ts runs disagree)" % label
    return None


def feed_to_prs(doc):
    """the feed object -> ({str(number): record}, window_from). Every feed entry is a MERGED PR; a non-object entry, a number that is not a whole number or a repeated number: ValueError (the whole read is NOT CHECKED)."""
    prs = {}
    for i, e in enumerate(doc["prs"]):
        if not isinstance(e, dict):
            raise ValueError("feed entry %d is not an object" % i)
        n = e.get("number")
        if not me._pr(n):
            raise ValueError("feed entry %d: number %r is not a whole number from 1 to %d" % (i, n, me.PR_MAX))
        if str(n) in prs:
            raise ValueError("PR %d is repeated in the feed" % n)
        hd = e.get("head") if isinstance(e.get("head"), dict) else {}
        prs[str(n)] = {"state": "MERGED", "pr": n, "head_sha": e["head_sha"] if "head_sha" in e else hd.get("sha"), "merged_at": e.get("merged_at"), "merge_sha": e["merge_commit_sha"] if "merge_commit_sha" in e else e.get("merge_commit"),
                       "repo": e.get("repo", gh_state_writer.BIFROST_REPO), "checks": e.get("checks"), "title_row": title_row(e.get("title"))}
    return prs, doc["window_from"]


def row_old_why(row, window_from):
    """row 2285. "merged before the feed window (YYYY-MM-DD)" when the row's OWN merge date (gh_state.merged_at, else merge_event.merged_at) is before the feed window start, else None (a row with no usable date cannot be told: the caller keeps "not in the feed")"""
    if window_from is None or not isinstance(row, dict):
        return None
    for k in ("gh_state", "merge_event"):
        m = row.get(k)
        at = m.get("merged_at") if isinstance(m, dict) else None
        if isinstance(at, str) and _merged_at_ok(at) and me._epoch(at) < window_from:
            return "merged before the feed window (%s)" % time.strftime("%Y-%m-%d", time.gmtime(window_from))
    return None


def plan_row(t, row, prs, claims=None, held=None, others=None, window_from=None):
    """PURE. -> ("candidate", env, line) | ("refused", None, line) | ("not_checked", None, line) | ("skip", None, None) for one KV row. claims {pr: [tickets at stage 4]}, held {pr numbers of rows at 5 or 6} and others {pr: [tickets at stage 0, 1, 2, 3]} come from run()."""
    if not isinstance(row, dict):
        return "not_checked", None, "NOT CHECKED: ticket %s: the row is not an object (%s)" % (t, type(row).__name__)
    try:
        st = kv_ledger.row_engine_stage(row, t)[0]
    except kv_ledger.NotChecked as e:
        return "not_checked", None, "NOT CHECKED: %s" % e
    pr = row.get("pr")
    if st in (5, 6):
        if me._pr(pr) and str(pr) in prs:
            return "duplicate", None, "ticket %s: duplicate (already at stage %s, nothing written)" % (t, st)
        return "skip", None, None
    if st in (1, 2, 3):      # row 2373: a merged PR alone never moves a row to 5 before S3 QA and S4: refuse, name the missing evidence, write nothing
        rec = prs.get(str(pr)) if me._pr(pr) and isinstance(prs, dict) else None
        if isinstance(rec, dict) and rec.get("state") == "MERGED" and (rec.get("title_row") or (None,))[0] == str(t):
            return "not_checked", None, "NOT CHECKED: ticket %s: PR %s is MERGED but the row is at stage %d: missing the S3 QA and S4 Ready to Merge evidence (QA_PASSED), a merged PR moves a row to 5 only from stage 4, nothing written" % (t, pr, st)
        return "skip", None, None
    if st != 4:
        return "skip", None, None
    if pr is None:
        return "not_checked", None, "ticket %s: refused: no PR on the row" % t
    if not me._pr(pr):
        return "refused", None, "ticket %s: refused: the row pr %r is not a whole number from 1 to %d" % (t, pr, me.PR_MAX)
    if held and pr in held:
        return "not_checked", None, "NOT CHECKED: ticket %s: PR %s is already held by a row at stage 5 or 6" % (t, pr)
    if others and others.get(pr):
        return "not_checked", None, "NOT CHECKED: ticket %s: PR %s is also on the row at stage 0, 1, 2 or 3: %s" % (t, pr, ", ".join(others[pr]))
    if claims and len(claims.get(pr, ())) > 1:
        return "not_checked", None, "NOT CHECKED: ticket %s: PR %s claimed by rows %s" % (t, pr, ", ".join(claims[pr]))
    g = row.get("gh_state") if isinstance(row.get("gh_state"), dict) else {}
    rec, amb = _lookup(prs, pr, t, g)
    if amb:
        return "not_checked", None, "NOT CHECKED: ticket %s: %s" % (t, amb)
    if not isinstance(rec, dict) or rec.get("state") != "MERGED":
        old = row_old_why(row, window_from) if not isinstance(rec, dict) else None
        if old:
            return "not_checked", None, "NOT CHECKED: ticket %s: PR %s %s: not provable from this feed, never MERGED" % (t, pr, old)
        return "not_checked", None, "NOT CHECKED: ticket %s: PR %s is not in the merged feed (open, closed, or merged before window_from %s: the feed cannot say which), never MERGED" % (t, pr, window_from)
    tr, why = rec.get("title_row", (None, "no title read"))
    if tr is None:
        return "not_checked", None, "NOT CHECKED: ticket %s: PR %s: %s; a PR is linked to its row by the title Row N only, never by head ref" % (t, pr, why)
    if tr != str(t):
        return "not_checked", None, "NOT CHECKED: ticket %s: PR %s has the title Row %s, not Row %s" % (t, pr, tr, t)
    sames = sorted((r for r in (prs or {}).values() if isinstance(r, dict) and r.get("title_row", (None,))[0] == tr and r.get("repo") == rec.get("repo")), key=lambda r: str(r.get("pr")))
    if len(sames) > 1:
        why = _part_why(row, rec, sames)      # row 2297: two merged PRs for one row are NOT CHECKED unless every earlier one is a recorded part of the row
        if why:
            return "not_checked", None, "NOT CHECKED: ticket %s: PRs %s are all merged with the title Row %s (%s)" % (t, ", ".join(str(r.get("pr")) for r in sames), tr, why)
    if window_from is not None and not rec.get("by_read") and isinstance(rec.get("merged_at"), str) and _merged_at_ok(rec["merged_at"]) and me._epoch(rec["merged_at"]) < window_from:      # a record read by its own PR (read_old) is proven without the feed window
        return "not_checked", None, "NOT CHECKED: ticket %s: PR %s merged before window_from %s: not provable from this feed" % (t, pr, window_from)
    if type(g.get("pr")) is not int or g.get("pr") != pr:
        return "not_checked", None, "NOT CHECKED: ticket %s: the row pr %s is not the gh_state pr %r" % (t, pr, g.get("pr"))
    if "pr" in rec and (type(rec["pr"]) is not int or rec["pr"] != pr):
        return "not_checked", None, "NOT CHECKED: ticket %s: the record under PR %s names PR %r" % (t, pr, rec["pr"])
    rowhead, prhead = _head(g.get("head_sha")), _head(rec.get("head_sha"))
    if rowhead is None:
        return "refused", None, "ticket %s: refused: the row head %r is not 40 lowercase hex" % (t, g.get("head_sha"))
    if prhead is None:
        return "refused", None, "ticket %s: refused: the head %r of PR %s is not 40 lowercase hex" % (t, rec.get("head_sha"), pr)
    if rowhead != prhead:
        return "refused", None, "ticket %s: refused: PR %s merged on head %s, the row head is %s" % (t, pr, prhead, rowhead)
    repo = rec.get("repo")
    if repo not in KNOWN_REPOS or ("repo" in g and g["repo"] != repo):      # row 2292: the clark repo is known too; a record and a row of two repos stay NOT CHECKED
        return "not_checked", None, "NOT CHECKED: ticket %s: the repo of PR %s (%r) is not one of %s or not the row repo (%r)" % (t, pr, repo, " and ".join(KNOWN_REPOS), g.get("repo"))
    ts = me._epoch(rec.get("merged_at")) if isinstance(rec.get("merged_at"), str) and _merged_at_ok(rec["merged_at"]) else None
    sha = me._sha40(rec.get("merge_sha"))
    ck = rec.get("checks")
    if ts is None or sha is None or (ck is not None and not _checks_ok(ck)):
        return "not_checked", None, "NOT CHECKED: ticket %s: the MERGED record of PR %s is partial or not usable (merged_at with a timezone, merge_sha, or checks [name, conclusion, ts] when the entry carries them, not read)" % (t, pr)
    if ck is not None:      # an entry MAY carry checks; the #1032 feed has none and the guard reads Tests and Scan itself
        runs, _why = gh_state_writer._ordered_checks(ck)
        tests_name = gh_state_writer.BIFROST_CHECK if repo == gh_state_writer.BIFROST_REPO else CLARK_TESTS      # row 2292: clark's Tests run is 'Tests passed'
        if runs is None or not _last_ok(runs, tests_name) or not _last_ok(runs, "Scan"):
            return "not_checked", None, "NOT CHECKED: ticket %s: PR %s needs the last '%s' and the last 'Scan' run to be success" % (t, pr, tests_name)
    why = _row_gate(g, rowhead)
    if why is not None:
        return "not_checked", None, "NOT CHECKED: ticket %s: PR %s: %s; Tests and Scan must both be success on the row head before the move" % (t, pr, why)
    ev = {"pr": pr, "sha": sha, "merged_by": NAME, "ts": ts, "outside_pipeline": False, "title": None, "ticket": t,
          "merged_at": rec["merged_at"], "head_sha": prhead, "merge_sha": sha, "checks": ck}
    env = me.build_envelope(ev, {"ticket": t}, t)
    env["event"]["merged_pr_evidence"] = True
    env["event"]["gh_state_facts"]["repo"] = repo      # the Bifrost CI run becomes the Tests input
    return "candidate", env, "stage 4 -> 5, PR %s MERGED on head %s" % (pr, prhead)


class _Missing(kv_ledger.NotChecked):
    """the dry run found evidence the guard wants and the tower has not recorded: nothing for Alan to change"""


STUCK_TO = "jarvis"


def _stuck_text(t, pr):
    return ("Jarvis (stuck row): row %s is at stage 2 but its PR %s is merged. The S3 QA and S4 evidence is missing, so no tick moves it (row 2373). Owner: finish QA and Ready to Merge, or tell Jarvis what is wrong." % (t, pr))


def _lead(v):
    return v.strip().lower() if isinstance(v, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,30}", v.strip()) else None


def _seen_stuck(path):
    if not os.path.lexists(path):
        return {}
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            raise ValueError("not a regular file")
        with open(path) as f:
            v = json.load(f)
    except (OSError, ValueError, RecursionError, MemoryError) as e:
        raise ValueError(str(e)[:80]) from e
    if not isinstance(v, dict):
        raise ValueError("not a json object")
    return v


def flag_stuck(rows, prs, seen_path, sender, apply, out):
    """Row 2391. The move was NOT chosen (a merged PR never moves a row before S3 QA and S4: row 2373 stays); the row is FLAGGED: one line per row and PR to its owner and to jarvis, remembered in `seen_path`, never in the ledger.
    A stage-2 row whose PR is MERGED in the feed and titled for the row is flagged; an open PR (not in the merged feed) or a row at another stage is left alone; a stage-2 row with no PR is a NOT CHECKED line. Dry (apply False): `WOULD FLAG`, nothing sent, nothing remembered.
    -> list of NOT CHECKED lines (a failed send is tried again at the next run)."""
    bad, todo = [], []
    for t in sorted(rows, key=lambda x: (len(str(x)), str(x))):
        r = rows[t]
        try:
            if not isinstance(r, dict) or kv_ledger.row_engine_stage(r, t)[0] != 2:
                continue
        except kv_ledger.NotChecked:
            continue
        pr = r.get("pr")
        if pr is None:
            bad.append("NOT CHECKED: ticket %s: stage 2 and no PR on the row, the merged check was not run" % t)
            continue
        if not me._pr(pr):
            bad.append("NOT CHECKED: ticket %s: the row pr %r is not a whole number, the merged check was not run" % (t, pr))
            continue
        rec = prs.get(str(pr)) if isinstance(prs, dict) else None
        if not (isinstance(rec, dict) and rec.get("state") == "MERGED" and (rec.get("title_row") or (None,))[0] == str(t)):
            continue
        owner = _lead(r.get("owner"))
        if owner is None:
            bad.append("NOT CHECKED: ticket %s: PR %s is merged at stage 2 but the row has no usable owner name, not flagged" % (t, pr))
            continue
        for to in dict.fromkeys((owner, STUCK_TO)):
            todo.append((t, pr, to, "stuck|%s|%s|%s" % (t, pr, to)))
    if not todo:
        return bad
    try:
        seen = _seen_stuck(seen_path)
    except ValueError as e:
        return bad + ["NOT CHECKED: stuck-row flags not sent: the seen file is not readable (%s)" % e]
    for t, pr, to, key in todo:
        if key in seen:
            continue
        text = _stuck_text(t, pr)
        if not apply:
            out("WOULD FLAG to %s: %s" % (to, text))
            continue
        try:
            got = sender(to, text, key)
            if not (got is True or (isinstance(got, dict) and got.get("ok") is True and not got.get("error"))):
                raise RuntimeError("the sender did not say it was sent")
        except Exception as e:      # noqa: BLE001  (tried again at the next run)
            bad.append("NOT CHECKED: stuck-row flag not sent to %s for row %s (%s)" % (to, t, str(e)[:100]))
            continue
        seen[key] = int(time.time())
        try:
            tmp = seen_path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(seen, f, sort_keys=True)
            os.replace(tmp, seen_path)
        except OSError as e:
            bad.append("NOT CHECKED: stuck-row flag sent but the seen file cannot be written (%s): it may repeat" % type(e).__name__)
        out("flagged stuck row %s (PR %s) to %s" % (t, pr, to))
    return bad


def _words(e):
    return "%s: %s" % (type(e).__name__, str(e)[:300])


def _ties(rows):
    """-> ({pr: [tickets at stage 4]}, {pr of rows at stage 5 or 6}, {pr: [tickets at stage 0, 1, 2, 3]})"""
    claims, held, others = {}, set(), {}
    for t in sorted(rows, key=lambda x: (len(x), x)):
        r = rows[t]
        if not isinstance(r, dict) or not me._pr(r.get("pr")):
            continue
        try:
            st = kv_ledger.row_engine_stage(r, t)[0]
        except kv_ledger.NotChecked:
            continue
        if st == 4:
            claims.setdefault(r["pr"], []).append(str(t))
        elif st in (5, 6):
            held.add(r["pr"])
        elif st in (0, 1, 2, 3):
            others.setdefault(r["pr"], []).append(str(t))
    return claims, held, others


def run(rows, prs, write=None, rules=None, check=None, consulted=None, window_from=None):
    """-> (lines, not_checked count, moved count). write None = dry (kv_plan, then check(old row, new row) -> the guard's missing items, read only); a writer = the live write, one per row."""
    rules = rules if rules is not None else me.back_move.load_rules()
    lines, nc, moved = [], 0, 0
    claims, held, others = _ties(rows)
    for t in sorted(rows, key=lambda x: (len(x), x)):
        try:
            kind, env, line = plan_row(t, rows[t], prs, claims, held, others, window_from)
        except Exception as e:      # noqa: BLE001  (one bad row never stops the rest)
            kind, env, line = "not_checked", None, "NOT CHECKED: ticket %s: the row could not be read (%s)" % (t, type(e).__name__)
        if kind == "skip":
            continue
        if kind != "candidate":
            lines.append(line)
            nc += kind == "not_checked"
            continue
        try:
            if write is None:
                new, _ = me.kv_plan(rows[t], env, rules)
                out = {"applied": new is not None}
                miss = check(rows[t], new) if check is not None and new is not None else None
                if miss:
                    raise _Missing("dry: the guard would refuse: %s" % "; ".join(str(m) for m in miss))
            else:
                out = write(env)
        except Exception as e:      # noqa: BLE001  (a refusal is listed, the rest go on)
            lines.append("NOT CHECKED: ticket %s: %s%s" % (t, _words(e), "" if isinstance(e, _Missing) else " (change for Alan if the guard must change: it refuses this 2 -> 5 write; nothing bypassed, no guard edit)"))
            nc += 1
            continue
        if out.get("applied") is False:
            lines.append("ticket %s: duplicate (nothing written)" % t)
            continue
        moved += 1
        lines.append("%s ticket %s: %s" % ("MOVED" if write is not None else "WOULD MOVE", t, line))
    return lines, nc, moved


def _load_prs(path, now=None):
    """the feed through the shared reader -> ({pr: record}, window_from, written_at); the reader's NotChecked and any bad entry: ValueError (NOT CHECKED)"""
    try:
        doc = read_list(path, now=now)
    except FeedNotChecked as e:
        raise ValueError(str(e)) from None
    except RecursionError:
        raise ValueError("json nested too deep") from None
    prs, wf = feed_to_prs(doc)
    return prs, wf, doc["written_at"]


def repo_key(repo, n):
    """row 2297: the key of a record in the merged map: the PR number text for bifrost (as before), 'repo#number' for any other repo, so PR 7 of two repos never collide"""
    return str(n) if repo == gh_state_writer.BIFROST_REPO else "%s#%s" % (repo, n)


def _load_many(paths, now=None):
    """row 2297: one or more feeds (the bifrost list, then the clark list) -> ({key: record}, window_from, written_at). window_from is the LATEST of the feeds (a PR is provable only inside every window), written_at the OLDEST. A repeat of a repo+number: ValueError."""
    prs, wf, wa = {}, None, None
    for path in paths:
        one, w, at = _load_prs(path, now=now)
        for rec in one.values():
            k = repo_key(rec.get("repo"), rec["pr"])
            if k in prs:
                raise ValueError("PR %s of %s is repeated in the feeds" % (rec["pr"], rec.get("repo")))
            prs[k] = rec
        wf = w if wf is None else max(wf, w)
        wa = at if wa is None else min(wa, at)
    return prs, wf, wa


def _lookup(prs, pr, t, g):
    """row 2297: the record of the row's PR among the feeds -> (record or None, ambiguous text or None). The row's gh_state repo decides when it names one; else the records of that number whose title is Row <t> (one = it, two = ambiguous); else the bifrost record as before."""
    if g.get("repo") not in (None, ""):
        hit = prs.get(repo_key(g["repo"], pr)) or next((r for r in prs.values() if isinstance(r, dict) and r.get("pr") == pr and r.get("repo") == g["repo"]), None)
        return (hit if hit is not None else prs.get(str(pr))), None      # none of the row's repo: the plain record, which the repo test below names as NOT CHECKED
    same_no = [r for k, r in prs.items() if isinstance(r, dict) and r.get("pr", None) == pr and (k == str(pr) or k.endswith("#%s" % pr))]
    mine = [r for r in same_no if r.get("title_row", (None,))[0] == str(t)]
    if len(mine) > 1:
        return None, "PR %s is merged in %s, both titled Row %s" % (pr, " and ".join(sorted(str(r.get("repo")) for r in mine)), t)
    if mine:
        return mine[0], None
    return prs.get(str(pr)), None


READ_OLD_MAX = 20


def read_old(rows, prs, getter, cap):
    """Clark-plan #2413 (WO-M74344). A stage 4 row whose PR is not in the merged feeds (older than the clark window) is proved merged by ONE read of its own PR: getter(pr, repo) -> the dume envelope of `pr get` ({status: done, detail: {pr: {number, title, state, merged, merged_at, merge_commit_sha, head_sha}}}), unwrapped with gh_facts.detail_of; anything else adds nothing. At most `cap` reads a run (the rest are named `not read`); a read that fails, is for another PR or says not merged adds nothing, so plan_row says NOT CHECKED as before. -> (records {repo_key: record with by_read True}, [lines]). PURE except the getter; nothing is written."""
    got, lines, reads = {}, [], 0
    for t in sorted(rows, key=lambda x: (len(str(x)), str(x))):
        r = rows[t]
        if not isinstance(r, dict):
            continue
        try:
            if kv_ledger.row_engine_stage(r, t)[0] != 4:
                continue
        except kv_ledger.NotChecked:
            continue
        pr = r.get("pr")
        g = r.get("gh_state") if isinstance(r.get("gh_state"), dict) else {}
        repo = g.get("repo")
        if not me._pr(pr) or repo not in KNOWN_REPOS or repo_key(repo, pr) in prs or repo_key(repo, pr) in got:
            continue
        if reads >= cap:
            lines.append("NOT CHECKED: ticket %s: PR %s is not in the merged feed and was not read (at most %d per-PR reads a run)" % (t, pr, cap))
            continue
        reads += 1
        try:
            d = getter(pr, repo)
        except Exception as e:      # noqa: BLE001
            lines.append("NOT CHECKED: ticket %s: the read of PR %s failed (%s)" % (t, pr, type(e).__name__))
            continue
        d = gh_facts.detail_of(d)      # the real client answers the dume envelope {status, detail: {pr: {...}}}: only status done/noop has a detail
        p = d.get("pr") if isinstance(d, dict) and isinstance(d.get("pr"), dict) else None
        if p is None or p.get("number") != pr or p.get("merged") is not True or not isinstance(p.get("merged_at"), str):
            lines.append("NOT CHECKED: ticket %s: the read of PR %s did not show it merged (or was not for PR %s)" % (t, pr, pr))
            continue
        got[repo_key(repo, pr)] = {"state": "MERGED", "pr": pr, "head_sha": p.get("head_sha"), "merged_at": p["merged_at"], "merge_sha": p.get("merge_commit_sha"),
                                   "repo": repo, "checks": None, "title_row": title_row(p.get("title")), "by_read": True}
    return got, lines


def _part_why(row, rec, same):
    """row 2297 (AP4): two or more merged PRs are titled for one row. The row's PR may still be the row's PR when every OTHER such PR is a recorded part of the row (row['parts'], a list of PR numbers) and the row's PR has the strictly latest merged_at. -> None when it holds, else why not."""
    parts = row.get("parts")
    if not isinstance(parts, list) or any(type(x) is not int for x in parts):
        return "no recorded parts"
    others = [r for r in same if r is not rec]
    if any(r.get("pr") not in parts for r in others):
        return "an earlier PR is not a recorded part of the row"
    ts = [me._epoch(r["merged_at"]) if isinstance(r.get("merged_at"), str) and _merged_at_ok(r["merged_at"]) else None for r in same]
    mine = me._epoch(rec["merged_at"]) if isinstance(rec.get("merged_at"), str) and _merged_at_ok(rec["merged_at"]) else None
    if mine is None or any(x is None for x in ts):
        return "a merged_at cannot be read"
    if any(x >= mine for x, r in zip(ts, same) if r is not rec):
        return "the row PR is not the one with the latest merged_at"
    return None


def cli_open_for_write(by):
    """Row 2359: the write handle of --kv --apply = kv_ledger.open_live with the Dum-E stage_sender (the one build_progress_tick uses since row 2328), so the stage move 4 -> 5 is ONE
    ledger.correct request, not QueueUnreachable (kv_ledger refuses a stage change without a sender, row 2276). A client that cannot be loaded prints its NOT CHECKED line to stderr and gives
    None (exit 2) BEFORE anything is opened or moved. A dry run does not call it."""
    import build_progress_tick      # lazy: one sender, no second copy
    import ready_fix_tick      # lazy: one loader of the tower client
    try:
        send = ready_fix_tick.load_dume()
        return kv_ledger.open_live(by=by, stage_sender=build_progress_tick.dume_stage_sender(send))
    except kv_ledger.NotChecked as e:
        print(str(e), file=sys.stderr)
        return None


def main(argv=None, opener=None, sender=None, reader=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kv", action="store_true")
    ap.add_argument("--db")
    ap.add_argument("--prs", action="append", help="a merged feed; repeat it for a second repo (the bifrost feed, then the clark feed)")
    ap.add_argument("--apply", action="store_true", help="write the moves (default: dry)")
    ap.add_argument("--read-old", type=int, default=0, metavar="N", help="clark-plan #2413: a stage 4 row whose PR is not in the feeds (older than the window) is proved merged by one `pr get` of its own PR, at most N reads a run (0 = off, max %d); read only, the moves still need --apply" % READ_OLD_MAX)
    ap.add_argument("--flag-stuck", metavar="SEEN", help="row 2391: flag a stage-2 row whose PR is merged to its owner and jarvis, once per PR (SEEN: json file of the flags sent); with --apply the lines are sent, dry they are printed")
    a = ap.parse_args(argv)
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
        prs, window_from, written_at = _load_many(a.prs)
    except (OSError, ValueError, RecursionError) as e:
        print("NOT CHECKED: PR data %s: %s (nothing written)" % (" ".join(a.prs), e))
        return 2
    kvl = (opener or (cli_open_for_write if a.apply else kv_ledger.cli_open))(NAME)      # row 2359: --apply opens with the Dum-E stage_sender
    if kvl is None:
        return 2
    try:
        rows = kvl.rows()
        if not isinstance(rows, dict) or not all(isinstance(k, str) for k in rows):
            print("NOT CHECKED: the KV rows are not an object keyed by ticket text (nothing written)")
            return 2
        chk = getattr(kvl.guard, "stage7_check", None)      # the guard's own read-only gate, for the dry run only
        gate = {"none": chk is None}      # True when the guard's check was missing or said the gate does not apply

        def _check(old, new):
            res = chk(old, new, by=NAME)
            if not isinstance(res, tuple) or len(res) < 2 or (res[0] is None and res[1] is None):
                gate["none"] = True
                return None
            return res[1]
        extra = []
        if a.read_old:
            if not 0 < a.read_old <= READ_OLD_MAX:
                print("usage: --read-old N is 1 to %d" % READ_OLD_MAX, file=sys.stderr)
                return 2
            import gh_facts_collect as gfc      # lazy: only this option needs the Dum-E client
            clients = {}
            getter = lambda n, repo: clients.setdefault(repo, gfc.DumeClient(repo=repo)).pr(n)      # noqa: E731
            more, extra = read_old(rows, prs, getter if reader is None else reader, a.read_old)
            prs.update(more)
        lines, nc, moved = run(rows, prs, me.kv_writer(kvl, by=NAME, cmd=NAME) if a.apply else None, check=_check if chk else None, window_from=window_from)
        lines = extra + lines
        nc += len(extra)
        if a.flag_stuck:
            snd = sender
            if snd is None and a.apply:
                try:
                    snd = importlib.import_module("builder_order").tower_sender
                except Exception:      # noqa: BLE001
                    lines.append("NOT CHECKED: stuck-row flags not sent: the order sender could not be loaded")
                    nc += 1
            if snd is not None or not a.apply:
                bad = flag_stuck(rows, prs, a.flag_stuck, snd, a.apply, lines.append)
                lines += bad
                nc += len(bad)
    except kv_ledger.NotChecked as e:
        print(str(e))
        return 2
    finally:
        kvl.close()
    text = "\n".join(lines + ["merged-to-5 %s moved=%d not_checked=%d feed written_at=%d window_from=%d" % ("apply" if a.apply else "dry-run", moved, nc, written_at, window_from)] + ([] if a.apply else ["dry: nothing was written (add --apply); the guard's stage 7 check was %s" % ("NOT consulted (the opened ledger has no guard check, or the gate does not apply)" if gate["none"] else "run read only")]))
    print(text.encode("utf-8", "backslashreplace").decode("utf-8"))      # a lone surrogate in a ticket id prints as \\udXXX
    return 2 if nc or (not a.apply and gate["none"]) else 0      # a dry run the guard did not check is not trusted


if __name__ == "__main__":
    sys.exit(main())
