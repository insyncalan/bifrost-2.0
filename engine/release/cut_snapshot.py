"""P8 snapshot builder: makes the snapshot file engine/release/cut_plan.py reads, with a "Mergify green" value per main sha, from GitHub facts read ONLY
through an injected Dum-E read function `request(op, payload, target="") -> {"status", "detail"}` (the one dume_steps.dume_request gives). It sends no write and imports no client.

    python3 engine/release/cut_snapshot.py --out FILE.json [--rows ROWS.json] [--requester NAME]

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


def mergify_green(request, merge, prs=None, complete=True):
    """{"sha", "mergify": "success" | None, "why", "tested_sha", "draft_pr", "run"} for one merge {"pr", "merge_sha", "merged_by" (from pr.get), ["merged_by_why"]}.
    `prs` (a pr.list answer) is read when not given. Never raises for a read problem: that is "not checked"."""
    m, p = merge.get("merge_sha"), merge.get("pr")
    out = {"sha": m, "mergify": None, "why": "", "tested_sha": None, "draft_pr": None, "run": None}
    by = merge.get("merged_by")
    if by is None:
        out["why"] = merge.get("merged_by_why") or "not checked: merged_by was not read"
        return out
    if by != BOT:
        out["why"] = "merged by a person (%s), not the Mergify bot" % by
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
                    if tt != tm:
                        whys.append("trees differ: tested %s has %s, merge commit %s has %s" % (t[:8], tt[:8], m[:8], tm[:8]))
                    else:
                        out.update(mergify="success", why="", run=run)
                        return out
        out["why"] = "; ".join(dict.fromkeys(whys))
    except ReadFailed as e:
        out["why"] = "not checked: %s" % e
    return out


def next_patch(tag):
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", tag or "")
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
            "sources": ["release.list", "commit.get", "pr.list", "pr.get", "commit.checks"], "limits": limits}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build the cut snapshot from Dum-E reads (writes nothing to GitHub).")
    ap.add_argument("--out", required=True)
    ap.add_argument("--rows", help="ROWS.json: ledger facts by PR number")
    ap.add_argument("--requester", default="jarvis")
    a = ap.parse_args(argv)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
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
