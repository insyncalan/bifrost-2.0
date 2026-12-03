#!/usr/bin/env python3
"""ledger_pr_read.py (tower file, ~/wo/): the live PR read behind `ledger.py setpr ... --repo R`. Keeper is off, so state/keeper-state.json is stale and setpr no longer reads it.
A PR is read through Dum-E only: `dume_cli.py pr get N --repo R --json` (the result), then `dume_cli.py body pr.<name>.N` (the full body Dum-E stored for that read; the result holds 300 characters).
No GitHub call in this file and nothing is written to the ledger. Anything but a complete, matching, known-shape answer raises NotRead (failed, queued, not found, truncated, wrong repo or
number, unknown shape). There is no fallback."""
import json, os, re, subprocess, sys
CLI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dume_cli.py")
REPOS = ("insyncalan/clark", "insyncalan/bifrost-2.0")
WAIT = 60
class NotRead(Exception): pass
def run(argv):
    """-> (returncode, stdout) of one dume_cli call. Swapped by tests."""
    p = subprocess.run([sys.executable, CLI] + argv, capture_output=True, text=True, timeout=WAIT + 60)
    return p.returncode, p.stdout
def _call(argv, runner):
    """-> (returncode, last output line as a dict or None, that line cut to 160 characters)"""
    try: rc, out = (runner or run)(argv)
    except Exception as e: raise NotRead("Dum-E did not run, NOT CHECKED (%s)" % type(e).__name__)
    last = ((out or "").strip().splitlines() or ["no output"])[-1]
    try: j = json.loads(last)
    except Exception: j = None
    return rc, j if isinstance(j, dict) else None, last[:160]
def read_pr(repo, n, by, runner=None):
    """-> dict(number, title, body, state 'open'|'closed', merged_at str|None) of PR n of repo, read now. Raises NotRead."""
    what = "PR %d of %s" % (n, repo)
    rc, r, last = _call(["pr", "get", str(n), "--repo", repo, "--by", by, "--reason", "ledger setpr: verify the PR", "--wait", str(WAIT), "--json"], runner)
    d = r.get("detail") if r else None; d = d if isinstance(d, dict) else {}
    if rc != 0 or not r or r.get("status") != "done": raise NotRead("%s not read, NOT CHECKED (Dum-E exit %s: %s)" % (what, rc, str(d.get("error") or last)[:160]))
    x = d.get("pr"); unknown = NotRead("%s: Dum-E answer has an unknown shape or is for another PR, NOT CHECKED" % what)
    if (r.get("op"), r.get("mode"), r.get("repo"), str(r.get("target"))) != ("pr.get", "live", repo, str(n)) or not isinstance(x, dict): raise unknown
    m = x.get("merged_at"); key = "pr.%s.%d" % (repo.partition("/")[2], n)
    if not (type(x.get("number")) is int and x["number"] == n and x.get("html_url") == "https://github.com/%s/pull/%d" % (repo, n) and x.get("store") == key
            and isinstance(x.get("title"), str) and isinstance(x.get("head_sha"), str) and re.fullmatch(r"[0-9a-f]{40}", x["head_sha"])
            and type(x.get("body_len")) is int and isinstance(x.get("body_head"), str)
            and x.get("state") in ("open", "closed") and type(x.get("merged")) is bool and "merged_at" in x
            and ((x["state"] == "closed" and isinstance(m, str) and re.fullmatch(r"[0-9]{4}-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9]Z", m)) if x["merged"] else m is None)): raise unknown
    rc, doc, last = _call(["body", key], runner)
    if rc != 0 or not doc: raise NotRead("%s: the stored body was not read, NOT CHECKED (exit %s: %s)" % (what, rc, last))
    body = doc.get("body")
    if not (doc.get("repo") == repo and doc.get("row") == n and doc.get("head_sha") == x["head_sha"] and doc.get("title") == x["title"] and not doc.get("truncated")
            and isinstance(body, str) and len(body) == x["body_len"] and body[:300] == x["body_head"]): raise NotRead("%s: the stored body is truncated or is not the body of this read, NOT CHECKED" % what)
    return dict(number=n, title=x["title"], body=body, state=x["state"], merged_at=m)
def pr_data(repo, n, d, by, runner=None):
    """-> (open dict, closed dict) of PR number -> record for the new PR n and the row's current PR, both read live from repo (the shape setpr's checks use). Raises NotRead."""
    if repo not in REPOS: raise NotRead("--repo is required, one of %s (PR numbers collide between the repos)" % " | ".join(REPOS))
    g = d.get("gh_state") or {}
    for have in (g.get("repo"), (g.get("checks") or {}).get("repo")):
        if have and have != repo: raise NotRead("the row's gh_state names repo %s, not %s: not replaced" % (have, repo))
    cur = d.get("pr")
    if cur and type(cur) is not int: raise NotRead("old PR %r is not a number, NOT CHECKED" % (cur,))
    op, cl = {}, {}
    for k in [n] + ([cur] if cur and cur != n else []):
        x = read_pr(repo, k, by, runner)
        (op if x["state"] == "open" else cl)[k] = x
    return op, cl
