"""P8 snapshot builder: makes the snapshot file engine/release/cut_plan.py reads, with a "Mergify green" value per main sha, from GitHub facts read ONLY
through an injected Dum-E read function `request(op, payload, target="") -> {"status", "detail"}` (the one dume_steps.dume_request gives). It sends no write and imports no client.

    python3 engine/release/cut_snapshot.py --out FILE.json [--rows ROWS.json] [--requester NAME]                       (GitHub reads through Dum-E)
    python3 engine/release/cut_snapshot.py --out FILE.json --ledger LEDGER.db [--repo OWNER/NAME] [--last-tag T --last-sha S --last-date ISO] [--requester NAME]
                                                                                                                       (the ledger is the ONE source; see snapshot_from_ledger)

ROWS.json (the ledger facts GitHub cannot give): {"<PR number>": {"row", "files": [paths], "stage", "work", "release"}}. A merge with no entry has files [], stage "unknown",
ledger_known false: cut_plan counts it as not user-visible and never sets it Released (releasable needs stage "5"). No flag is ever guessed from a title.

Ops used (payload keys as dume_queue.validate accepts them): release.list {n, max_pages} -> detail.releases[{tag_name, draft, prerelease, published_at}];
commit.get {ref} -> detail {sha, date, committer_date, parents, tree}; pr.list {state, n, max_pages} -> detail {complete, prs[{number, title, draft, head_sha, head_ref,
base_ref, merged_at, merge_commit_sha, user, merged_by (always None in a list: GitHub's list endpoint does not return it)}]};
pr.get {} with TARGET = the PR number -> detail.pr {.., user, merged_by}; commit.checks {sha} -> detail {check_runs[{name, status, conclusion, details_url}], complete}.

Mergify green (proven on a real queue run): merge commit M of PR P is green when the Mergify bot merged P, AND a draft PR by the Mergify bot on mergify/merge-queue/*
titled for P has head T whose check "Tests passed" is success, AND tree(T) == tree(M). Anything else, or any fact not readable, is NOT green (None) with a short `why`.
"Tests passed" is never read on M or on P's head. Real finding: after the merge GitHub retitles the draft "merge queue: merged #P: ..."; both that and
"merge queue: checking #P on main (<short sha>)" are accepted.

LIMIT lines (not read here):
- `files` (user-visible) and stage/hold/release label come only from ROWS.json; GitHub gives none of them through the read ops used.
- Merges are the PRs of pr.list state=all (newest updated first, n=500, 5 pages): when "complete" is false the snapshot says so in `limits`. Direct (non-PR) commits to main are not listed.
- "since the tag" = merged_at later than the tag commit's committer date (no ancestor check without a clone; cut_plan does the git checks).
- next_tag is the last tag with the patch number plus one unless given; mac is always {"runner": "off", "build": "not_run"} (nothing here reads a Mac build).
- No real Dum-E request, no real Mergify run is exercised by the tests.
"""
import argparse
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cut_ready  # noqa: E402

BOT = "mergify[bot]"                 # the Mergify bot's login (data)
COMBINED = "Tests passed"
QUEUE_PREFIX = "mergify/merge-queue/"
SHA40 = re.compile(r"[0-9a-f]{40}")
PR_N, PR_PAGES = 500, 5
MAC = {"runner": "off", "build": "not_run"}


class SnapshotError(RuntimeError):
    """A fact the whole snapshot needs could not be read: no snapshot (never a partial pass)."""


class ReadFailed(Exception):
    """One read did not give an answer: NOT CHECKED."""


def read(request, op, payload, target=""):
    """The detail dict of one Dum-E read, or ReadFailed (a failed answer, an exception from the transport, a wrong shape). `target` is the request target (pr.get: the PR number)."""
    try:
        res = request(op, payload, target) if target else request(op, payload)
    except Exception as e:
        raise ReadFailed("%s: %s: %s" % (op, type(e).__name__, e))
    if not isinstance(res, dict) or res.get("status") not in ("done", "noop") or not isinstance(res.get("detail"), dict):
        err = ((res or {}).get("detail") or {}).get("error") if isinstance(res, dict) and isinstance(res.get("detail"), dict) else None
        raise ReadFailed("%s answered %s %s" % (op, (res or {}).get("status") if isinstance(res, dict) else "nothing", err or (res or {}).get("error") or ""))
    return res["detail"]


def list_prs(request):
    """(prs, complete) from pr.list state=all."""
    d = read(request, "pr.list", {"state": "all", "n": PR_N, "max_pages": PR_PAGES})
    if not isinstance(d.get("prs"), list):
        raise ReadFailed("pr.list answered no prs list")
    return d["prs"], d.get("complete") is not False


def _draft_title(p):
    return re.compile(r"^merge queue: (?:checking #%d on main \([0-9a-f]{6,40}\)|merged #%d:)" % (p, p))


def _tests_passed(request, tested):
    """(ok, why, run url) for the check "Tests passed" on the tested sha."""
    d = read(request, "commit.checks", {"sha": tested})
    runs = [r for r in d.get("check_runs") or [] if r.get("name") == COMBINED]
    if not runs:
        return False, ("not checked: the check list of %s is incomplete" if d.get("complete") is False else "\"Tests passed\" missing on %s") % tested[:8], None
    bad = [r for r in runs if not (r.get("status") == "completed" and r.get("conclusion") == "success")]
    if bad:
        return False, "\"Tests passed\" is %s on %s" % (bad[0].get("conclusion") or bad[0].get("status"), tested[:8]), runs[0].get("details_url")
    return True, "", runs[0].get("details_url")


def _tree(request, sha):
    t = read(request, "commit.get", {"ref": sha}).get("tree")
    if not (isinstance(t, str) and SHA40.fullmatch(t)):
        raise ReadFailed("commit.get gives no tree sha (40 hex) for %s" % sha[:8])
    return t


def merged_by_of(request, n):
    """The login that merged PR n, from pr.get (target = the number; the list endpoint does not carry it). ReadFailed when it is not read."""
    pr = read(request, "pr.get", {}, str(n)).get("pr")
    if not isinstance(pr, dict) or pr.get("number") != n:
        raise ReadFailed("pr.get #%s answered no pr row" % n)
    if not pr.get("merged_by"):
        raise ReadFailed("pr.get #%s has no merged_by" % n)
    return pr["merged_by"]


def _sha40(v):
    return isinstance(v, str) and SHA40.fullmatch(v) is not None


def green_from_facts(merged_by, tree_m, queue):
    """THE rule of "Mergify green", one place, pure (no read): green when the Mergify bot merged the PR AND the merge queue's draft is on mergify/merge-queue/* AND its
    combined run concluded success AND tree(draft head) == tree(merge commit M), both 40 hex. `queue` = {pr, head_sha, head_ref, tree, conclusion, run_url}; `tree_m` = tree of M.
    -> {"mergify": "success" | None, "why", "tested_sha", "draft_pr", "run"}. A fact that is missing (None) is "not checked: ..." naming it; never a guess."""
    out = {"mergify": None, "why": "", "tested_sha": None, "draft_pr": None, "run": None}
    q = queue if isinstance(queue, dict) else None
    if q:
        out.update(tested_sha=q.get("head_sha"), draft_pr=q.get("pr"), run=q.get("run_url"))
    if not merged_by:
        out["why"] = "not checked: merged_by was not read"
    elif merged_by != BOT:
        out["why"] = "merged by a person (%s), not the Mergify bot" % merged_by
    elif q is None:
        out["why"] = "not checked: queue (the merge queue's draft) was not read"
    elif not q.get("head_ref"):
        out["why"] = "not checked: queue.head_ref was not read"
    elif not str(q["head_ref"]).startswith(QUEUE_PREFIX):
        out["why"] = "the draft is on %s, not on %s*" % (q["head_ref"], QUEUE_PREFIX)
    elif not q.get("conclusion"):
        out["why"] = "not checked: queue.conclusion (the draft's \"Tests passed\") was not read"
    elif q["conclusion"] != "success":
        out["why"] = "\"Tests passed\" is %s on the draft" % q["conclusion"]
    elif not _sha40(q.get("tree")):
        out["why"] = "not checked: queue.tree (tree of the draft head) was not read"
    elif not _sha40(tree_m):
        out["why"] = "not checked: tree (of the merge commit) was not read"
    elif q["tree"] != tree_m:
        out["why"] = "trees differ: tested %s has %s, merge commit has %s" % ((q.get("head_sha") or "?")[:8], q["tree"][:8], tree_m[:8])
    else:
        out["mergify"] = "success"
    return out


def mergify_green(request, merge, prs=None, complete=True):
    """{"sha", "mergify": "success" | None, "why", "tested_sha", "draft_pr", "run"} for one merge {"pr", "merge_sha", "merged_by" (from pr.get), ["merged_by_why"]}.
    `prs` (a pr.list answer) is read when not given. Never raises for a read problem: that is "not checked"."""
    m, p = merge.get("merge_sha"), merge.get("pr")
    out = {"sha": m, "mergify": None, "why": "", "tested_sha": None, "draft_pr": None, "run": None}
    by = merge.get("merged_by")
    if by is None:
        out["why"] = merge.get("merged_by_why") or green_from_facts(None, None, None)["why"]
        return out
    if by != BOT:
        out["why"] = green_from_facts(by, None, None)["why"]
        return out
    try:
        if prs is None:
            prs, complete = list_prs(request)
        title = _draft_title(p)
        drafts = sorted((x for x in prs if x.get("draft") is True and str(x.get("head_ref") or "").startswith(QUEUE_PREFIX) and title.match(x.get("title") or "")),
                        key=lambda x: x.get("number") or 0, reverse=True)
        if not drafts:
            out["why"] = ("not checked: no draft found but the PR list is incomplete" if not complete else "no Mergify merge-queue draft PR found for #%s" % p)
            return out
        whys = []
        for x in drafts:
            out["draft_pr"], out["tested_sha"] = x.get("number"), x.get("head_sha")
            if x.get("user") is None:
                whys.append("not checked: the draft's author (user) is not in the answer")
            elif x.get("user") != BOT:
                whys.append("draft #%s is not by the Mergify bot" % x.get("number"))
            elif not x.get("head_sha"):
                whys.append("not checked: draft #%s has no head sha" % x.get("number"))
            else:
                t = x["head_sha"]
                ok, why, run = _tests_passed(request, t)
                out["run"] = run
                if not ok:
                    whys.append(why)
                else:
                    tt, tm = _tree(request, t), _tree(request, m)
                    g = green_from_facts(by, tm, {"pr": x.get("number"), "head_sha": t, "head_ref": x.get("head_ref"), "tree": tt, "conclusion": "success", "run_url": run})
                    if g["mergify"] != "success":
                        whys.append(g["why"].replace("merge commit has", "merge commit %s has" % m[:8]))
                    else:
                        out.update(mergify="success", why="", run=run)
                        return out
        out["why"] = "; ".join(dict.fromkeys(whys))
    except ReadFailed as e:
        out["why"] = "not checked: %s" % e
    return out


def check_next_tag(next_tag, last_tag):
    """--next-tag must be vX.Y.Z and above the last release; anything else is a SnapshotError (nothing is sent, nothing is written)."""
    import re
    part = r"(0|[1-9][0-9]*)"                      # no leading zero: v01.0.2 and v1.0.01 are not version tags
    m, l = re.fullmatch(r"v%s\.%s\.%s" % (part, part, part), next_tag or ""), re.fullmatch(r"v([0-9]+)\.([0-9]+)\.([0-9]+)", last_tag or "")
    if not m:
        raise SnapshotError("--next-tag %r is not a version tag vX.Y.Z" % next_tag)
    if l and tuple(map(int, m.groups())) <= tuple(map(int, l.groups())):
        raise SnapshotError("--next-tag %s is not above the last release %s" % (next_tag, last_tag))


def check_rehearsal_tag(tag):
    """--rehearsal-tag must be rehearsal-<letters and digits, single dashes> (ASCII only): a name that cannot match v*, so no release workflow can start on it."""
    import re
    if not re.fullmatch(r"rehearsal-[A-Za-z0-9]+(-[A-Za-z0-9]+)*", tag or ""):
        raise SnapshotError("--rehearsal-tag %r is not a rehearsal-<n> name" % tag)


def next_patch(tag):
    m = re.fullmatch(r"v?([0-9]+)\.([0-9]+)\.([0-9]+)", tag or "")
    return "v%s.%s.%d" % (m.group(1), m.group(2), int(m.group(3)) + 1) if m else None


def build_snapshot(request, since_tag=None, now=None, rows=None, next_tag=None):
    """The dict cut_plan.make_plan accepts. Raises SnapshotError when the last tag or the PR list cannot be read."""
    rows = rows or {}
    try:
        if since_tag is None:
            rel = read(request, "release.list", {"n": 30, "max_pages": 1}).get("releases") or []
            tag = next((r.get("tag_name") for r in rel if not r.get("draft") and not r.get("prerelease") and r.get("tag_name")), None)
            if tag is None:
                raise ReadFailed("release.list gives no published release")
        else:
            tag = since_tag
        c = read(request, "commit.get", {"ref": tag})
        prs, complete = list_prs(request)
    except ReadFailed as e:
        raise SnapshotError("NOT CHECKED: %s" % e)
    if not c.get("sha") or not (c.get("committer_date") or c.get("date")):
        raise SnapshotError("NOT CHECKED: commit.get %s gives no sha or date" % tag)
    since = c.get("committer_date") or c.get("date")
    picked = sorted((x for x in prs if x.get("merged_at") and x.get("base_ref") == "main" and x.get("merge_commit_sha") and x["merge_commit_sha"] != c["sha"] and x["merged_at"] > since),
                    key=lambda x: x["merged_at"], reverse=True)
    merges, main = [], []
    for x in picked:
        n = x["number"]
        led = rows.get(str(n)) or rows.get(n)
        try:
            by, by_why = merged_by_of(request, n), None
        except ReadFailed as e:
            by, by_why = None, "not checked: %s" % e
        g = mergify_green(request, {"pr": n, "merge_sha": x["merge_commit_sha"], "merged_by": by, "merged_by_why": by_why}, prs, complete)
        merges.append({"row": (led or {}).get("row") or "pr-%d" % n, "pr": n, "merge_sha": x["merge_commit_sha"], "files": list((led or {}).get("files") or []),
                       "stage": str((led or {}).get("stage") or ("5" if led else "unknown")), "work": (led or {}).get("work", "active"), "release": (led or {}).get("release"),
                       "ledger_known": bool(led), "title": x.get("title"), "merged_at": x["merged_at"], "merged_by": by,
                       "merged_by_bot": None if by is None else by == BOT})
        main.append(g)
    limits = [] if complete else ["pr.list was incomplete (n=%d, %d pages): older merges may be missing" % (PR_N, PR_PAGES)]
    return {"last_release": {"tag": tag, "sha": c["sha"], "date": since}, "next_tag": next_tag or next_patch(tag), "merges": merges, "main": main,
            "mac": dict(MAC), "built_at": now or datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "ready": None, "resolutions": None, "epics": None,              # no ledger in this mode: the gate says NOT CHECKED and nothing is cut
            "sources": ["release.list", "commit.get", "pr.list", "pr.get", "commit.checks"], "limits": limits}


def _when(text):
    """An ISO time as an aware datetime (the ledger gives +04:00, GitHub gives Z); ValueError when it is not one."""
    d = datetime.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    if d.tzinfo is None:
        raise ValueError("time without its offset: %r" % (text,))
    return d


def snapshot_from_ledger(ledger, last_release, repo="insyncalan/clark", next_tag=None, now=None, live_epics=None):
    """The same snapshot as build_snapshot, from ONE source: bifrost.merged.rows(ledger, repo). `last_release` = {"tag", "sha", "date"} given by the caller.
    Merges = the rows merged after last_release["date"] (by date, no ancestor check: cut_plan does those), newest first, at most PR_N. Raises SnapshotError when `files`
    was not read on a merge of the window, or the ledger or last_release cannot be used. A ticket with no state keeps its merge with stage "unknown" (named in `limits`)."""
    try:
        since = _when(last_release["date"])
        tag = last_release["tag"]
        if not (tag and _sha40(last_release.get("sha"))):
            raise ValueError("last_release needs tag and a 40-hex sha")
    except (KeyError, TypeError, ValueError) as e:
        raise SnapshotError("NOT CHECKED: last release unusable: %s: %s" % (type(e).__name__, e))
    try:
        from bifrost import merged                         # lazy: only this path needs the ledger code
        rows = merged.rows(ledger, repo)
    except Exception as e:
        raise SnapshotError("NOT CHECKED: ledger cannot be read: %s: %s" % (type(e).__name__, str(e)[:200]))
    picked, undated = [], []
    for r in rows.values():
        try:
            at = _when(r["merged_at"])
        except (KeyError, TypeError, ValueError):
            undated.append(r["pr"])
            continue
        if at > since:
            picked.append((at, r))
    picked.sort(key=lambda p: (p[0], p[1]["pr"]), reverse=True)
    picked = [r for _, r in picked]
    unread = sorted(r["pr"] for r in picked if r.get("files") is None)
    if unread:
        raise SnapshotError("files not read: the count of user-visible merges cannot be known; not checked is not a pass (PR %s)" % ", ".join(map(str, unread)))
    limits, cut = [], picked[PR_N:]
    picked = picked[:PR_N]
    if cut:
        limits.append("%d older merges beyond the first %d of the window are left out" % (len(cut), PR_N))
    if undated:
        limits.append("PR %s has no merge time in the ledger: not in the window" % ", ".join(map(str, sorted(undated))))
    merges, main = [], []
    for r in picked:
        stage = r.get("stage")
        if stage in (None, "", "None"):
            stage = "unknown"
            limits.append("PR %d (row %s): the ticket has no state in the ledger, stage unknown, never releasable" % (r["pr"], r["row"]))
        merges.append({"row": r["row"], "pr": r["pr"], "merge_sha": r["merge_sha"], "files": list(r["files"]), "stage": stage, "work": r.get("work") or "active",
                       "release": r.get("release"), "merged_at": r["merged_at"], "merged_by": r.get("merged_by"), "ledger_known": True})
        g = green_from_facts(r.get("merged_by"), r.get("tree"), r.get("queue"))
        main.append({"sha": r["merge_sha"], **g})
    try:
        ready, resolutions = cut_ready.ready_from_ledger(ledger)
        epics = cut_ready.epics_from_ledger(ledger, [r.get("row") for r in rows.values()], live_epics)
    except cut_ready.EpicsNotChecked as exc:                        # the live ledger has epics the shadow lacks
        raise SnapshotError(str(exc))
    except Exception as exc:                                        # sqlite, json: the leads' statements could not be read
        raise SnapshotError("the leads' CUT_READY events could not be read from the ledger (%s: %s)" % (type(exc).__name__, str(exc)[:120]))
    if live_epics is None:
        limits.append("epics: the live ledger's epics were NOT compared with the shadow's (live_epics not given)")
    return {"last_release": {"tag": tag, "sha": last_release["sha"], "date": last_release["date"]}, "next_tag": next_tag or next_patch(tag), "merges": merges, "main": main,
            "mac": dict(MAC), "built_at": now or datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "ready": ready, "resolutions": resolutions, "epics": epics,     # ready/resolutions: the leads' CUT_READY events in the ledger; epics: the EPIC_SPLIT events, a part is merged when its row is a merged row of the ledger
            "sources": ["ledger: bifrost.merged.rows", "ledger: CUT_READY and EPIC_SPLIT events"], "limits": limits}


def last_release_from_request(request):
    """({"tag", "sha", "date"}, reads) of the newest published release, through release.list + commit.get. SnapshotError when not read."""
    try:
        rel = read(request, "release.list", {"n": 30, "max_pages": 1}).get("releases") or []
        tag = next((r.get("tag_name") for r in rel if not r.get("draft") and not r.get("prerelease") and r.get("tag_name")), None)
        if tag is None:
            raise ReadFailed("release.list gives no published release")
        c = read(request, "commit.get", {"ref": tag})
    except ReadFailed as e:
        raise SnapshotError("NOT CHECKED: %s" % e)
    date = c.get("committer_date") or c.get("date")
    if not c.get("sha") or not date:
        raise SnapshotError("NOT CHECKED: commit.get %s gives no sha or date" % tag)
    return {"tag": tag, "sha": c["sha"], "date": date}, ["release.list", "commit.get"]


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build the cut snapshot from Dum-E reads (writes nothing to GitHub).")
    ap.add_argument("--out", required=True)
    ap.add_argument("--rows", help="ROWS.json: ledger facts by PR number (GitHub-read mode only)")
    ap.add_argument("--requester", default="jarvis")
    ap.add_argument("--ledger", help="the ledger file: the ONE source of the merges (no GitHub read for them)")
    ap.add_argument("--repo", default="insyncalan/clark", help="with --ledger: the repo whose merges are read")
    ap.add_argument("--last-tag")
    ap.add_argument("--last-sha")
    ap.add_argument("--last-date")
    ap.add_argument("--live-epics", type=int, help="with --ledger: how many epics (EPIC_SPLIT) the LIVE ledger holds, as the caller read it; more than the shadow's = NOT CHECKED; not given = not compared")
    a = ap.parse_args(argv)
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path[:0] = [here, os.path.dirname(here)]                  # release/ for dume_steps, engine/ for the bifrost package (the ledger read)
    flags = [a.last_tag, a.last_sha, a.last_date]
    if a.ledger:
        if a.rows or (any(flags) and not all(flags)):
            print("snapshot not built: --ledger is the one source (no --rows); --last-tag, --last-sha and --last-date go together", file=sys.stderr)
            return 2
        try:
            if all(flags):
                last, reads = {"tag": a.last_tag, "sha": a.last_sha, "date": a.last_date}, []
            else:
                import dume_steps              # lazy: only when the last release must be read
                last, reads = last_release_from_request(dume_steps.dume_request(a.requester))
            snap = snapshot_from_ledger(a.ledger, last, a.repo, live_epics=a.live_epics)
            snap["sources"] += reads
        except (OSError, ValueError, SnapshotError) as e:
            print("snapshot not built: %s: %s" % (type(e).__name__, e), file=sys.stderr)
            return 2
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(snap, f, indent=2)
        print("snapshot written: %s (%d merges, %d green)" % (a.out, len(snap["merges"]), sum(1 for c in snap["main"] if c["mergify"] == "success")))
        return 0
    if any(flags):
        print("snapshot not built: --last-* need --ledger", file=sys.stderr)
        return 2
    import dume_steps                      # lazy: tests and the dry run stay offline
    rows = None
    try:
        if a.rows:
            with open(a.rows, encoding="utf-8") as f:
                rows = json.load(f)
        snap = build_snapshot(dume_steps.dume_request(a.requester), rows=rows)
    except (OSError, ValueError, SnapshotError) as e:
        print("snapshot not built: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 2
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(snap, f, indent=2)
    print("snapshot written: %s (%d merges, %d green)" % (a.out, len(snap["merges"]), sum(1 for c in snap["main"] if c["mergify"] == "success")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
