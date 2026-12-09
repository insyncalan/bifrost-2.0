"""gh_facts (row 1881): PURE mapper from recorded Dum-E READ results to ONE facts dict per ticket and head. No clock (read_at is handed in), no network, no file.
Input: each result is a dume result object {status, detail} (status done|noop = read; anything else, None or a detail that is not an object = NOT READ). REAL layout of detail (read from live dume samples, repo 'code' only):
  pr get:        {pr: {number, title, state, draft, head_sha, head_ref, base_ref, mergeable, mergeable_state, merged, merged_at, merge_commit_sha}, store}  (head sha = detail.pr.head_sha; also body_head/body_len, user_login, built_by when the tower gives them; user.login, merged_by.login, base.repo.full_name are NOT in it: read only when present)
  commit checks: {sha, check_runs [{name, status, conclusion, started_at, completed_at}], check_total, pages, complete, statuses [{context, state, updated_at}], status_total, statuses_complete}
                 a run counts as read only when its status is completed; complete and statuses_complete must be True and len(check_runs) == check_total, else the checks are NOT CHECKED
  comments list: {issue, count, pages, complete, last: [{id, user, created_at, body, ...}]}  only the LAST few comments are inlined: complete not True or len(last) < count = reads NOT CHECKED
  pr list:       {state, count, pages, complete, prs [...], result_rows_cut}  complete must be True and result_rows_cut False
A real-layout read that also carries a next/truncated style marker (more_marker, the page counters excluded) is a contradiction: NOT CHECKED. A checks payload whose sha is not the PR head sha (or has none) is NOT CHECKED. A bare [] for comments or checks is NOT CHECKED (no flags: not proof of none).
Dum-E reads only the clark repo (repo code), so this collector cannot read bifrost-2.0 PRs; a bifrost PR needs another read path.
Old guessed layouts (head.sha, {check_runs, statuses} without complete flags, {comments: [...]} or a bare list) stay as a FALLBACK only where the real fields are absent, with the old more_pages rule.
The ticket here is the 'Row N' of the PR title (the branch name is never read); the collector takes the real ticket from the KV row of the PR and uses the title only as a cross-check.
PAGES: a checks, comments or open-list read that is not shown complete (real flags, or in the fallback layout any sign of more pages, more_pages) is NOT CHECKED, never complete. A fact not read is the text NC ("not checked", the text merge_event and live_gates use) in the live-gates keys, and None/absent inside `gh_state`
(gh_state_writer records a present merged_at as a merge, so a marker text must never sit there). `not_checked` lists the keys that were not read.
Facts keys -> consumer:
  pr_author is the 'Built by:' line of the PR body: detail.pr.built_by (list of the values of every such line of the full body; exactly one = the author), else body_head only when body_len <= len(body_head), else NOT CHECKED with the reason. The GitHub login detail.pr.user_login is kept apart as pr_login and is never pr_author (user.login is not read at all). Check names of a repo go through CHECK_NAMES (bifrost: engine is recorded as 'Bifrost CI', original kept in check_source_names)
  ticket                     merge_event.py:62 (ticket_of reads facts.ticket)
  approvals {pr,sha,tests,scan,read_approve_head}  merge_event.py:55 (approvals_of; parts not listed become 'not checked' there)
  pr, head_sha, merge_state, checks {runs, statuses}, reads, pr_author, repo   live_gates.write_live_gates (origin/hawkeye-live-gates-2-6 engine/bifrost/live_gates.py:57-110 open_gates; tools/live_gates_write.py --facts)
  gh_state {pr, merged_at, head_sha, merge_sha, checks [[name, conclusion, ts]], repo}   gh_state_writer.py:99-141 gh_state_patch (tools/gh_state_write.py --facts)
  merge {pr, sha, merged_by, ts, ticket}   merge_event.py:129-139 (_ev_problem: pr, sha, merged_by, ts) for a MERGED PR only
  read_at, head8, not_checked   this collector only (stale-head order, file name)
qa_apply's lines (qa_apply.py:50) come from the QA server, not from GitHub: not collected here."""
import os
import re
import stat

from . import gh_state_writer, live_gates, read_record

NC = "not checked"
_ROW = re.compile(r"\ARow ([0-9]+)\b")
_SHA40 = re.compile(r"\A[0-9a-f]{40}\Z")
# per-repo check-name table (Jarvis ruling 14:55): keyed by the repo the facts were read from (the value of the facts' repo key). A run named on the left is recorded under the name on the right, which gh_state_writer, live_gates and the approvals text already read as the repo's tests run; the original name is kept in facts.check_source_names. Any other repo (clark) and any other name: no mapping.
CHECK_NAMES = {gh_state_writer.BIFROST_REPO: {"engine": gh_state_writer.BIFROST_CHECK},
               "insyncalan/clark": {"Tests passed": "Tests passed", "Scan": "Scan"}}      # row 2291: the clark CI has these two names on a merged head (read from 99e3b187): kept as they are, the row gate takes both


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


COUNTER_KEYS = ("page", "pages", "page_count")      # real dume payloads carry pages: 1 (a count, not a marker)


def more_marker(res, detail):
    """-> True when the result or its detail carries a next/truncated/has_more style marker (MORE_KEYS without the page counters). Used as an ALWAYS-on veto on top of the real completeness flags: complete True together with next_page 2 or truncated True is a contradiction = NOT CHECKED."""
    for d in (res, detail):
        if isinstance(d, dict) and any(d.get(k) not in (None, False, "", 0, [], {}) for k in MORE_KEYS if k not in COUNTER_KEYS):
            return True
    return False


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
        st = r.get("status")
        runs.append([r["name"], st if isinstance(st, str) and st != "completed" else r.get("conclusion") or st, r.get("completed_at") or r.get("started_at")])
    sts = d.get("statuses")
    if sts is None:
        sts = []
    if not isinstance(sts, list) or not all(isinstance(s, dict) and s.get("context") for s in sts):
        return None, None
    return runs, [[s["context"], s.get("state"), s.get("updated_at") or s.get("created_at")] for s in sts]


def checks_why(res, cd):
    """-> None when the checks read is usable, else the reason text. Real layout (any of complete, statuses_complete, check_total present): all three must hold. Else the fallback more_pages rule."""
    if cd is None:
        return "the checks were not read"
    if isinstance(cd, dict) and any(k in cd for k in ("complete", "statuses_complete", "check_total")):
        runs, tot = cd.get("check_runs"), cd.get("check_total")
        if cd.get("complete") is not True or cd.get("statuses_complete") is not True:
            return "the check list is not complete (complete %s, statuses_complete %s)" % (cd.get("complete"), cd.get("statuses_complete"))
        if not isinstance(runs, list) or isinstance(tot, bool) or not isinstance(tot, int) or len(runs) != tot:
            return "only %s of %s check runs were read" % (len(runs) if isinstance(runs, list) else "?", tot)
        return "the checks show more pages although they say complete" if more_marker(res, cd) else None
    if isinstance(cd, list) and not cd:
        return "an empty answer with no flags is not proof of no checks"
    return "the checks may have more pages" if more_pages(res, cd, ("check_runs", "statuses")) else None


def comments_why(res, rd):
    """-> None when the comments read is usable, else the reason text. Real layout (last present): complete True and len(last) == count (a READ line older than the inlined ones cannot be excluded, so a partial read is never proven). Else the fallback more_pages rule."""
    if rd is None:
        return "the comments were not read"
    if isinstance(rd, dict) and "last" in rd:
        last, cnt = rd.get("last"), rd.get("count")
        if not isinstance(last, list) or isinstance(cnt, bool) or not isinstance(cnt, int):
            return "the comments layout is not readable"
        if len(last) < cnt:
            return "only the last %d of %d comments were read" % (len(last), cnt)
        if len(last) > cnt:
            return "%d comments were read but the total says %d" % (len(last), cnt)
        if rd.get("complete") is not True:
            return "the comment list is not complete (complete %s)" % rd.get("complete")
        return "the comments show more pages although they say complete" if more_marker(res, rd) else None
    if isinstance(rd, list) and not rd:
        return "an empty answer with no flags is not proof of no comments"
    return "the comments may have more pages" if more_pages(res, rd, ("comments",)) else None


def pr_list_why(res, d):
    """-> None when an open-PR list read is complete, else the reason text."""
    if d is None:
        return "the open PR list was not read"
    if isinstance(d, dict) and any(k in d for k in ("complete", "result_rows_cut")):
        prs, cnt = d.get("prs"), d.get("count")
        if d.get("complete") is not True or d.get("result_rows_cut") is not False:
            return "the open PR list is not complete (complete %s, result_rows_cut %s)" % (d.get("complete"), d.get("result_rows_cut"))
        if not isinstance(prs, list) or (isinstance(cnt, int) and not isinstance(cnt, bool) and cnt != len(prs)):
            return "the open PR list was not read in full"
        return "the open PR list shows more pages although it says complete" if more_marker(res, d) else None
    return "the open PR list may have more pages" if more_pages(res, d, ("prs",)) else None


def _reads(d, pr):
    """-> the issue-comment objects that are READ lines (APPROVE, CHANGES or RETRACTED, the retraction by live_gates.parse_retraction) of this PR (empty list = read, none found), or None when the comments were not read. A RETRACTED comment is kept whole (same fields) so the tick can cancel the APPROVE it names; a consumer that cannot use it ignores it."""
    items = d.get("last") if isinstance(d, dict) and "last" in d else d.get("comments") if isinstance(d, dict) else d
    if not isinstance(items, list):
        return None
    out = []
    for c in items:
        body = c.get("body") if isinstance(c, dict) else None
        p = read_record.parse_read_line(body) or live_gates.parse_retraction(body)
        if p is None and read_record.tolerant_changes(body) is not None:
            tc = read_record.tolerant_changes(body)
            p = {"pr": tc[0]}      # a tolerant CHANGES line (7 to 40 hex or bold head) is kept too: it labels the PR (row 1893 AP3)
        if p is None and read_record.headless_nonascii_changes(body) is not None:
            p = {"pr": read_record.headless_nonascii_changes(body)}      # kept, not blocking: the read tick reports it NOT CHECKED (row 2084)
        if p is not None and p["pr"] == str(pr):
            out.append(c)
    return out


def _byeyes(d, pr):
    """-> the issue-comment objects whose first line is a BYEYE line (row 1891 part B, read_record.parse_byeye_line) of this PR (empty list = read, none found), or None when the comments were not read."""
    items = d.get("last") if isinstance(d, dict) and "last" in d else d.get("comments") if isinstance(d, dict) else d
    if not isinstance(items, list):
        return None
    out = []
    for c in items:
        p = read_record.parse_byeye_line(c.get("body") if isinstance(c, dict) else None)
        if p is not None and p["pr"] == str(pr):
            out.append(c)
    return out


def _last_value(runs, names):
    """'pass'|'fail' of the newest completed run of one of names by ts (ties: the worst), or NC. Only for the approvals text."""
    rs = [r for r in (runs or []) if r[0] in names]
    ts = [gh_state_writer._ts(r[2]) for r in rs]
    if not rs or any(t is None for t in ts):
        return NC
    top = max(ts)
    val = []
    for r, t in zip(rs, ts):
        if t == top:
            val.append("pass" if r[1] == "success" else NC if r[1] in ("queued", "in_progress", "pending", "waiting", "requested") else "fail" if r[1] else NC)      # a run that is not completed is not read
    return NC if NC in val else "fail" if "fail" in val else "pass"


PRE_CI_AUTHORS_FILE = "~/wo/state/pre-ci-authors.txt"      # defect 2215: one login per line, the logins whose `PRE-CI <sha8> pass` comment counts (the owner of the box fills it; no login is named here)
_PRE_CI_LINE = re.compile(r"PRE-CI ([0-9a-f]{8}) (pass|fail)\Z")
_PRE_CI_MAX = 200      # a record line is 17 characters; a longer comment is never one
_AUTHORS_MAX = 4096


def read_pre_ci_authors(path=None):
    """-> (logins, None) or (None, why). Reads ONLY the authors file: a regular file (no symlink, directory, FIFO), at most 4096 bytes, UTF-8, one GitHub login per line (read_record.clean_name), blank lines skipped.
    Anything else (missing, empty, odd line, unreadable) is (None, 'not checked: ...'): FAILS CLOSED, no author is trusted. path=None is PRE_CI_AUTHORS_FILE under the HOME of the process. This is the one file read of this module and it is only called by the caller that wires it."""
    why = "not checked: the pre-CI authors file %s " % PRE_CI_AUTHORS_FILE
    try:
        p = os.path.expanduser(PRE_CI_AUTHORS_FILE) if path is None else path
        if not isinstance(p, str) or not p or "\0" in p:
            return None, why + "has no usable path"
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None, why + "is not a regular file"
            raw = os.read(fd, _AUTHORS_MAX + 1)
        finally:
            os.close(fd)
        if len(raw) > _AUTHORS_MAX:
            return None, why + "is too large"
        out = [read_record.clean_name(ln) if ln.strip() else "" for ln in raw.decode("utf-8").split("\n")]
        if any(x is None for x in out):
            return None, why + "has a line that is not a login"
        out = [x for x in out if x]
        return (out, None) if out else (None, why + "is empty")
    except (OSError, UnicodeError, ValueError, TypeError) as e:
        return None, why + "was not read (%s)" % type(e).__name__


def pre_ci_record(comments, head, authors):
    """PURE. -> 'pass' | 'fail' | None: the pre-CI record of the EXACT head from issue comments [{user: {login}, body}]. Only a body that is exactly `PRE-CI <head sha8> pass|fail` counts, only from a login in authors
    (a non-empty list/tuple/set of text, compared casefolded; none or empty = nothing is trusted). A comment of another sha8 (a push voids it), junk and other logins are skipped; a fail on the head beats a pass. None = no record."""
    if not isinstance(head, str) or not _SHA40.match(head) or not isinstance(comments, list):
        return None
    if not isinstance(authors, (list, tuple, set, frozenset)) or not authors:
        return None
    ok = {a.casefold() for a in authors if isinstance(a, str) and a}
    seen = set()
    for c in comments:
        u = c.get("user") if isinstance(c, dict) else None
        login, body = (u.get("login") if isinstance(u, dict) else None), (c.get("body") if isinstance(c, dict) else None)
        if not isinstance(login, str) or login.casefold() not in ok or not isinstance(body, str) or len(body) > _PRE_CI_MAX:
            continue
        m = _PRE_CI_LINE.match(body)
        if m and m.group(1) == head[:8]:
            seen.add(m.group(2))
    return "fail" if "fail" in seen else "pass" if seen else None


BOT_LOGINS = ("dume", "insyncalan")   # same casefolded list as live_gates.RELAY_LOGINS: a bot account is never a builder name


_BUILT_LINE = re.compile(r"\ABuilt by:(.*)\Z", re.I | re.S)
_NAME_END = re.compile(r"\(|,| and ", re.I)


def _name_of_line(line):
    """The name in one counted line: the text after 'Built by:' (case-insensitive) up to the first '(' or ',' or ' and ' (case-insensitive), stripped, case kept as written. An entry without the 'Built by:' prefix is an already-extracted name and is only stripped."""
    t = line.strip()
    m = _BUILT_LINE.match(t)
    if not m:
        return t
    rest = m.group(1)
    e = _NAME_END.search(rest)
    return (rest[:e.start()] if e else rest).strip()


def _body_lines(body):
    """The counted lines of a whole body: a line counts only if it STARTS with 'Built by:' (case-insensitive, after trimming). Lines inside a fenced code block (``` or ~~~), quotes ('> Built by:') and mid-line text do not count."""
    out, fence = [], None
    for ln in body.splitlines():
        t = ln.strip()
        if t.startswith("```") or t.startswith("~~~"):
            mark = t[:3]
            fence = None if fence == mark else (fence or mark)
            continue
        if fence is None and _BUILT_LINE.match(t):
            out.append(t)
    return out


def _built_by_author(pr):
    """(pr_author or None, reason or None). The builder is the SELF-DECLARED text of the PR body ('Built by: NAME'): a builder can write another name, so this is ONE factor only; the KV row owner is the second. Exactly one counted line gives the name; none, or two or more (even equal), is NOT CHECKED. detail.pr.built_by = the RAW trimmed counted lines of the full body (bare names also accepted). The GitHub login (user_login, user.login) is never used here."""
    def pick(lines):
        lines = [v for v in lines if v.strip()]
        if not lines:
            return None, "the PR body has no Built by line"
        if len(lines) > 1:
            return None, "the PR body has %d Built by lines" % len(lines)
        n = _name_of_line(lines[0])
        if n and read_record.fold_text(n).casefold() in BOT_LOGINS:
            return None, "the Built by name is a bot login (%s), not a person" % n
        return (n, None) if n else (None, "the PR body has a Built by line with no name")
    if "built_by" in pr:
        bb = pr["built_by"]
        if not (isinstance(bb, list) and all(isinstance(v, str) for v in bb)):
            return None, "the PR read built_by is not a list of strings"
        return pick(bb)
    head, blen = pr.get("body_head"), pr.get("body_len")
    if isinstance(head, str) and isinstance(blen, int) and not isinstance(blen, bool) and blen <= len(head):
        return pick(_body_lines(head))
    return None, "the PR read does not give the whole body (body_len %s, head %s): built_by is missing" % (
        blen if isinstance(blen, int) and not isinstance(blen, bool) else "not given", len(head) if isinstance(head, str) else 0)


def full_comments(res, rd, why, full_list):
    """-> (rd, why). Row 1902: a reply that shows fewer comments than it counts is replaced by the full list full_list(rd) -> (items, why) reads from the store the reply names (injected; None = no reader, today's text stays). A reply not complete or with a next/truncated marker is not sent to the store. A failed read keeps the text and adds '; full list not read: <reason>'."""
    if not (full_list and isinstance(rd, dict) and isinstance(rd.get("last"), list) and isinstance(rd.get("count"), int) and not isinstance(rd.get("count"), bool) and len(rd["last"]) < rd["count"]):
        return rd, why
    if rd.get("complete") is not True or more_marker(res, rd):
        return rd, why
    items, w = full_list(rd)
    if w:
        return rd, "%s; full list not read: %s" % (why, w)
    return {"last": items, "count": len(items), "complete": True}, None


def facts_of(pr_res, checks_res, comments_res, read_at, repo_name=None, full_list=None, pre_ci_authors=None):
    """PURE (full_list is the injected store reader, row 1902). -> ONE facts dict, or None when the PR itself was not read (no head, no ticket: nothing can be named). read_at = ISO time text of the read, given by the caller."""
    pr = detail_of(pr_res)
    if not isinstance(pr, dict):
        return None
    nc = []

    def need(key, val):
        if val in (None, "", [], {}):
            nc.append(key)
            return NC
        return val
    pr = pr.get("pr") if isinstance(pr.get("pr"), dict) else {}
    head = pr.get("head_sha")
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
    why = {}
    cd = detail_of(checks_res)
    w = checks_why(checks_res, cd)
    if w:
        why["checks"] = w
        cd = None      # not shown complete: NOT CHECKED
    if cd is not None:
        psha = cd.get("sha") if isinstance(cd, dict) else None
        if psha != head:
            why["checks"] = "the checks are for another commit (payload sha %s, PR head %s)" % (psha, head)
            cd = None
    runs, sts = _runs(cd)
    repo = repo_name or (gh_state_writer.BIFROST_REPO if _get(pr, "base", "repo", "full_name") == gh_state_writer.BIFROST_REPO else None)
    table = CHECK_NAMES.get(repo, {})
    seen = sorted({r[0] for r in runs}) if runs is not None else []
    source = {}
    if runs is not None and table:
        for r in runs:
            if r[0] in table:
                source[table[r[0]]] = r[0]
                r[0] = table[r[0]]
    rd = detail_of(comments_res)
    rd, w = full_comments(comments_res, rd, comments_why(comments_res, rd), full_list)
    if w:
        why["reads"] = w
        rd = None
    reads = _reads(rd, number) if rd is not None else None
    author, aw = _built_by_author(pr)
    if aw:
        why["pr_author"] = aw
    f = {"ticket": need("ticket", ticket), "pr": number, "head_sha": head, "head8": head[:8], "read_at": read_at,
         "pr_state": "merged" if merged else pr.get("state") if pr.get("state") in ("open", "closed") else need("pr_state", None),
         "merge_state": need("merge_state", ms), "pr_author": need("pr_author", author if isinstance(author, str) else None),
         "checks": need("checks", {"runs": runs, "statuses": sts} if runs is not None else None),
         "reads": reads if reads is not None else NC,
         "byeyes": _byeyes(rd, number) if rd is not None else NC}
    if reads is None:
        nc.append("reads")
    login = pr.get("user_login")      # the GitHub login (a shared account name): kept apart, never the builder
    if isinstance(login, str) and login.strip():
        f["pr_login"] = login.strip()
    if repo_name or _get(pr, "base", "repo", "full_name") == gh_state_writer.BIFROST_REPO:
        f["repo"] = repo_name or gh_state_writer.BIFROST_REPO
    if source:
        f["check_source_names"] = source
    f["gh_state"] = {"pr": number, "merged_at": merged_at, "head_sha": head, "merge_sha": msha, "checks": runs}
    if merged and ticket and msha and _epoch(merged_at) and isinstance(_get(pr, "merged_by", "login"), str):
        f["merge"] = {"pr": number, "sha": msha, "merged_by": pr["merged_by"]["login"], "ts": _epoch(merged_at), "ticket": ticket}
    ra = NC
    if reads is not None:
        # a line whose named reader is the PR author never counts (the row owner is not known here: live_gates compares it); on this head CHANGES beats APPROVE
        # CHANGES: read_record.tolerant_changes (7 to 40 hex or bold head, the queue tick's rule); APPROVE: the strict line, cancelled by a RETRACTED by its reader on this head (live_gates.retraction_entry / cancelled: one rule with the gate)
        now = _epoch(read_at)
        not_author = lambda by: not (isinstance(author, str) and (read_record.clean_name(by or "") or "").casefold() == author.casefold())
        chg, apv, ret, unread = False, [], [], set()
        for c in reads:
            body = c.get("body")
            tc = read_record.tolerant_changes(body)
            if tc is not None:
                if tc[1] is not None and head.lower().startswith(tc[1]) and not_author(tc[2]):
                    chg = True
                continue
            p = read_record.parse_read_line(body)
            if p is not None:
                if p["sha8"] == head[:8] and not_author(p["by"]):
                    if p["verdict"] == "CHANGES":
                        chg = True
                    else:
                        apv.append((live_gates._key(p["by"]), read_record.at_value(c.get("created_at"))))
                continue
            t = live_gates.parse_retraction(body)
            if t is not None and t["pr"] == str(number) and t["sha8"] == head[:8]:
                u = c.get("user")
                lg = read_record.clean_name(u.get("login")) if isinstance(u, dict) else None
                at = read_record.at_value(c.get("created_at"))
                r = live_gates.retraction_entry(t, lg, at, now) if now is not None else None
                if r is not None:
                    ret.append(r)
                elif (lg is None or at is None) and live_gates._key(t["by"]) is not None:
                    unread.add(live_gates._key(t["by"]))      # row 1934 AP6: a retraction whose time or commenter is unreadable cannot be ordered: that reader's APPROVE is not checked (stricter than the gate on purpose)
        live = [a for a in apv if a[0] not in unread and not (a[1] is not None and live_gates.cancelled(a[0], a[1], ret))]
        ra = "CHANGES" if chg else "APPROVE" if live else NC
    tests = _last_value(runs, ("Tests passed", gh_state_writer.BIFROST_CHECK))
    if tests == NC and pre_ci_authors and rd is not None:      # defect 2215: no tests check run on this head -> the PRE-CI comment of an authors-file login on the exact head; a check run, pass or fail, is never overridden
        items = rd.get("last") if isinstance(rd, dict) and "last" in rd else rd.get("comments") if isinstance(rd, dict) else rd
        tests = pre_ci_record(items, head, pre_ci_authors) or NC
    f["approvals"] = {"pr": number, "sha": head, "tests": tests, "scan": _last_value(runs, ("Scan",)), "read_approve_head": ra}
    if f["approvals"]["scan"] == NC and runs is not None and repo == gh_state_writer.BIFROST_REPO and not any(r[0] == "Scan" for r in runs):
        why["approvals.scan"] = "no Scan check run on this commit (bifrost has only: %s)" % ", ".join(seen)
    for k, v in f["approvals"].items():
        if v == NC:
            nc.append("approvals." + k)
    f["not_checked"] = sorted(set(nc))
    f["not_checked_why"] = {k: v for k, v in why.items() if k in f["not_checked"]}
    return f
