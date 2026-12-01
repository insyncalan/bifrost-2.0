"""gh_facts (row 1881): PURE mapper from recorded Dum-E READ results to ONE facts dict per ticket and head. No clock (read_at is handed in), no network, no file.
Input: each result is a dume result object {status, detail} (status done|noop = read; anything else, None or a detail that is not an object = NOT READ). detail is read as the GitHub payload:
  pr:       {number, title, state, merged, merged_at, merge_commit_sha, mergeable_state, user.login, merged_by.login, head.sha, base.repo.full_name}
  checks:   {check_runs: [{name, status, conclusion, completed_at|started_at}], statuses: [{context, state, updated_at}]}
  comments: {comments: [...]} or a list of issue-comment objects {body, created_at, user.login}
LIMIT: the exact detail layout of the real dume results was not read from a live run (NOT CHECKED); a layout that does not fit gives NOT CHECKED keys, never a pass.
The ticket here is the 'Row N' of the PR title (the branch name is never read); the collector takes the real ticket from the KV row of the PR and uses the title only as a cross-check.
PAGES: a checks, comments or open-list read with any sign of more pages (more_pages) is NOT CHECKED, never complete. A fact not read is the text NC ("not checked", the text merge_event and live_gates use) in the live-gates keys, and None/absent inside `gh_state`
(gh_state_writer records a present merged_at as a merge, so a marker text must never sit there). `not_checked` lists the keys that were not read.
Facts keys -> consumer:
  ticket                     merge_event.py:62 (ticket_of reads facts.ticket)
  approvals {pr,sha,tests,scan,read_approve_head}  merge_event.py:55 (approvals_of; parts not listed become 'not checked' there)
  pr, head_sha, merge_state, checks {runs, statuses}, reads, pr_author, repo   live_gates.write_live_gates (origin/hawkeye-live-gates-2-6 engine/bifrost/live_gates.py:57-110 open_gates; tools/live_gates_write.py --facts)
  gh_state {pr, merged_at, head_sha, merge_sha, checks [[name, conclusion, ts]], repo}   gh_state_writer.py:99-141 gh_state_patch (tools/gh_state_write.py --facts)
  merge {pr, sha, merged_by, ts, ticket}   merge_event.py:129-139 (_ev_problem: pr, sha, merged_by, ts) for a MERGED PR only
  read_at, head8, not_checked   this collector only (stale-head order, file name)
qa_apply's lines (qa_apply.py:50) come from the QA server, not from GitHub: not collected here."""
import re

from . import gh_state_writer, read_record

NC = "not checked"
_ROW = re.compile(r"\ARow (\d+)\b")
_SHA40 = re.compile(r"\A[0-9a-f]{40}\Z")


def detail_of(res):
    """-> the detail object of a READ result, or None when it was not read (queued, failed, rate limited, any other status, no object)."""
    if not isinstance(res, dict) or res.get("status") not in ("done", "noop"):
        return None
    d = res.get("detail")
    return d if isinstance(d, (dict, list)) else None


PAGE_LIMITS = (30, 100)      # per-page sizes GitHub uses (default 30, max 100): a list of exactly this length may have more pages
MORE_KEYS = ("next", "next_page", "nextPage", "next_url", "next_cursor", "cursor", "page", "pages", "page_count", "truncated", "has_more", "hasMore", "more", "incomplete_results", "incomplete")


def more_pages(res, detail, list_keys=()):
    """-> True when a read result shows ANY sign of more pages: a next/page/truncated marker (any MORE_KEYS key with a set value) on the result or its detail, a total_count that is not the length of a list read, or a list whose length equals a per-page limit. The real dume payload layout was not seen, so True means NOT CHECKED, never complete."""
    lists = [detail] if isinstance(detail, list) else [detail[k] for k in list_keys if isinstance(detail, dict) and isinstance(detail.get(k), list)]
    for d in (res, detail):
        if isinstance(d, dict):
            if any(d.get(k) not in (None, False, "", 0, [], {}) for k in MORE_KEYS):
                return True
            tc = d.get("total_count")
            if isinstance(tc, int) and not isinstance(tc, bool) and lists and tc not in [len(x) for x in lists]:
                return True
    return any(len(x) in PAGE_LIMITS for x in lists)


def _get(d, *path):
    for p in path:
        if not isinstance(d, dict):
            return None
        d = d.get(p)
    return d


def _epoch(ts):
    v = gh_state_writer._ts(ts)
    return None if v is None else int(v)


def ticket_of_title(title):
    m = _ROW.match(title) if isinstance(title, str) else None
    return m.group(1) if m else None


def _runs(d):
    """-> ([[name, conclusion or status, ts]], [[context, state, ts]]) or (None, None) when the layout is not readable."""
    if not isinstance(d, dict) or not isinstance(d.get("check_runs"), list):
        return None, None
    runs = []
    for r in d["check_runs"]:
        if not isinstance(r, dict) or not r.get("name"):
            return None, None
        runs.append([r["name"], r.get("conclusion") or r.get("status"), r.get("completed_at") or r.get("started_at")])
    sts = d.get("statuses")
    if sts is None:
        sts = []
    if not isinstance(sts, list) or not all(isinstance(s, dict) and s.get("context") for s in sts):
        return None, None
    return runs, [[s["context"], s.get("state"), s.get("updated_at") or s.get("created_at")] for s in sts]


def _reads(d, pr):
    """-> the issue-comment objects that are READ lines of this PR (empty list = read, none found), or None when the comments were not read."""
    items = d.get("comments") if isinstance(d, dict) else d
    if not isinstance(items, list):
        return None
    out = []
    for c in items:
        p = read_record.parse_read_line(c.get("body")) if isinstance(c, dict) else None
        if p is not None and p["pr"] == str(pr):
            out.append(c)
    return out


def _last_value(runs, names):
    """'pass'|'fail'|'wait' of the newest run of one of names by ts (ties: the worst), or NC. Only for the approvals text."""
    rs = [r for r in (runs or []) if r[0] in names]
    ts = [gh_state_writer._ts(r[2]) for r in rs]
    if not rs or any(t is None for t in ts):
        return NC
    top = max(ts)
    val = []
    for r, t in zip(rs, ts):
        if t == top:
            val.append("pass" if r[1] == "success" else "wait" if r[1] in ("queued", "in_progress", "pending", "waiting", "requested") else "fail" if r[1] else NC)
    return NC if NC in val else "fail" if "fail" in val else "wait" if "wait" in val else "pass"


def facts_of(pr_res, checks_res, comments_res, read_at, repo_name=None):
    """PURE. -> ONE facts dict, or None when the PR itself was not read (no head, no ticket: nothing can be named). read_at = ISO time text of the read, given by the caller."""
    pr = detail_of(pr_res)
    if not isinstance(pr, dict):
        return None
    nc = []

    def need(key, val):
        if val in (None, "", [], {}):
            nc.append(key)
            return NC
        return val
    head = pr.get("head", {}).get("sha") if isinstance(pr.get("head"), dict) else None
    head = head if isinstance(head, str) and _SHA40.match(head) else None
    number = pr.get("number")
    if head is None or isinstance(number, bool) or not isinstance(number, int):
        return None
    ticket = ticket_of_title(pr.get("title"))
    merged = pr.get("merged") is True
    merged_at = pr.get("merged_at") if merged else None
    msha = pr.get("merge_commit_sha") if merged and isinstance(pr.get("merge_commit_sha"), str) and _SHA40.match(pr.get("merge_commit_sha")) else None
    ms = pr.get("mergeable_state")
    ms = ms.upper() if isinstance(ms, str) else None
    cd = detail_of(checks_res)
    if cd is not None and more_pages(checks_res, cd, ("check_runs", "statuses")):
        cd = None      # maybe more pages: NOT CHECKED
    runs, sts = _runs(cd)
    rd = detail_of(comments_res)
    if rd is not None and more_pages(comments_res, rd, ("comments",)):
        rd = None      # maybe more pages: NOT CHECKED
    reads = _reads(rd, number) if rd is not None else None
    author = _get(pr, "user", "login")
    f = {"ticket": need("ticket", ticket), "pr": number, "head_sha": head, "head8": head[:8], "read_at": read_at,
         "pr_state": "merged" if merged else pr.get("state") if pr.get("state") in ("open", "closed") else need("pr_state", None),
         "merge_state": need("merge_state", ms), "pr_author": need("pr_author", author if isinstance(author, str) else None),
         "checks": need("checks", {"runs": runs, "statuses": sts} if runs is not None else None),
         "reads": reads if reads is not None else NC}
    if reads is None:
        nc.append("reads")
    if repo_name or _get(pr, "base", "repo", "full_name") == gh_state_writer.BIFROST_REPO:
        f["repo"] = repo_name or gh_state_writer.BIFROST_REPO
    f["gh_state"] = {"pr": number, "merged_at": merged_at, "head_sha": head, "merge_sha": msha, "checks": runs}
    if merged and ticket and msha and _epoch(merged_at) and isinstance(_get(pr, "merged_by", "login"), str):
        f["merge"] = {"pr": number, "sha": msha, "merged_by": pr["merged_by"]["login"], "ts": _epoch(merged_at), "ticket": ticket}
    ra = NC
    if reads is not None:
        # a line whose named reader is the PR author never counts (the row owner is not known here: live_gates compares it); on this head CHANGES beats APPROVE
        ps = [p for p in (read_record.parse_read_line(c.get("body")) for c in reads) if p and p["sha8"] == head[:8] and not (isinstance(author, str) and (read_record.clean_name(p["by"] or "") or "").casefold() == author.casefold())]
        ra = "CHANGES" if any(p["verdict"] == "CHANGES" for p in ps) else "APPROVE" if ps else NC
    f["approvals"] = {"pr": number, "sha": head, "tests": _last_value(runs, ("Tests passed", gh_state_writer.BIFROST_CHECK)), "scan": _last_value(runs, ("Scan",)), "read_approve_head": ra}
    for k, v in f["approvals"].items():
        if v == NC:
            nc.append("approvals." + k)
    f["not_checked"] = sorted(set(nc))
    return f
