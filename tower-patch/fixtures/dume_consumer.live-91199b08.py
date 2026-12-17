#!/usr/bin/env python3
"""dume_consumer.py: the ONE writer to GitHub (Dum-E write side, Wanda helper 22-11). Reads requests from the NATS JetStream write queue (dume_queue.py),
executes each op idempotently with `gh api` as the tower gh identity, records the result on the queue (<p>.result.<key>), appends a fix_log line to the ledger row
(plan-repo issue with a row, live and done only) and one audit line per request to state/dume-audit.jsonl.
NEVER throttles, caps or budgets calls. At rate limit 0 (or a secondary limit with Retry-After) the request is NAKed with the wait time and the consumer stops
fetching until the reset: the queue holds, nothing is dropped, work resumes at reset. A failed call is retried with a back-off (6 tries), then recorded as failed.
pr.merge (22-11, Alan order): only with the expected head sha, refused (conflict) if the head differs; readiness gates stay with Jarvis; ledger stage>=5 is a WARNING in the audit only. Never deletes a ref, never updates a ref, never force anything.
Mode: state/dume-mode 'live' or anything else/missing = DRY RUN: zero GitHub calls (not even reads), logs what it WOULD do.
22-11 (Alan: one door): D1 read ops git.fetch (mirror dir) and pr.diff; D2 ledger decision ops ledger.release/own/correct/sizereason/mirrorpr (run ledger_cmds + ledger_guard, writer = requester); D6 request model: key = request ID, statuses
queued/running/done/failed (+noop/conflict) and github_done_ledger_pending. Order for a live request that has a ledger step: ledger preflight (row readable) -> GitHub -> ledger step. If a step fails: a change with an inverse (label add/remove, issue close, body edit)
is reverted and the request goes back to queued with the reason (nothing applied); a change GitHub cannot undo (merge, comment, ...) stays done and the request shows github_done_ledger_pending, the ledger step is retried with the SAME key until it succeeds (GitHub is never repeated).
Usage: dume_consumer.py init | once | loop [--max-seconds N] | status.  Cron (proposed, not installed): * * * * * cd ~/wo && flock -n state/dume.lock venv/bin/python dume_consumer.py loop --max-seconds 58"""
import asyncio, hashlib, json, os, re, subprocess, sys, time, urllib.parse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dume_queue as Q
import gh_shared
import ledger_guard
MIRROR = os.environ.get("DUME_MIRROR") or (os.path.expanduser("~") + "/wo/mirror")
H = Q.H; ST = Q.ST; AUDIT = ST + "/dume-audit.jsonl"; STATE = ST + "/dume-state.json"; LOGF = ST + "/dume.log"
BACKOFF = [5, 30, 120, 600, 1800, 3600]; MAXTRY = 6
class RateLimit(Exception):
    def __init__(s, wait, why=""): super().__init__(why); s.wait = max(1, int(wait))
class Transient(Exception): pass
class Fatal(Exception):
    def __init__(s, status, msg, where=""): super().__init__(msg); s.status = status; s.where = where   # D6 failure visibility: where = 'METHOD path' of the failed call (no body, no token)
class Conflict(Exception): pass
def now(): return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(time.time() + 14400))   # Dubai
def log(m):
    with open(LOGF, "a") as f: f.write(now() + " " + m + "\n")
def load():
    try: return json.load(open(STATE))
    except Exception: return dict(attempts={}, hold_until=0, hold_why="")
def save(s): json.dump(s, open(STATE + ".tmp", "w")); os.replace(STATE + ".tmp", STATE)
def gh_call(method, path, body=None):
    """real transport: the shared gh_shared.gh_raw (one transport for Keeper and Dum-E, 22-11). returns (status, parsed_body). Raises RateLimit / Transient / Fatal. No sleeps."""
    esc = ["--allow-escape-sequences"] if path.split("?")[0].endswith("/logs") else []   # 24-11: job logs hold terminal escape sequences; gh refuses them without this flag (the op returned empty text)
    try: t = gh_shared.gh_raw(esc + ["-X", method, path] + (["--input", "-"] if body is not None else []), input_text=json.dumps(body) if body is not None else None, timeout=120)
    except subprocess.TimeoutExpired: raise Transient("gh timeout")
    st, hd, rest = t["status"], t["headers"], t["body_text"]; gh_call.link = hd.get("link", "")
    if st < 400 and path.split("?")[0].endswith("/logs"):   # 23-11 run.log: a job log is plain text, not JSON; a 3xx answer carries the signed log URL (no token needed, none is sent)
        loc = hd.get("location", "")
        if 300 <= st < 400 and loc.startswith("https://"):
            import urllib.request
            try:
                with urllib.request.urlopen(urllib.request.Request(loc), timeout=60) as rsp: rest = rsp.read(30000000).decode("utf-8", "replace"); st = 200
            except Exception as e: raise Transient("log download: " + type(e).__name__)
        gh_call.status = st; return st, rest   # D7: Link header of the last answer, for paged project reads (op_project_items_list)
    try: data = json.loads(rest) if rest.strip() else None
    except Exception: data = None
    msg = ((data or {}).get("message") if isinstance(data, dict) else "") or (t["stderr"] or "")[:160]
    if st in (403, 429):
        if hd.get("retry-after"): raise RateLimit(int(hd["retry-after"]) + 1, "retry-after")
        if hd.get("x-ratelimit-remaining") == "0": raise RateLimit(int(hd.get("x-ratelimit-reset", time.time() + 60)) - time.time() + 1, "limit 0")
        if "rate limit" in (msg or "").lower() or "abuse" in (msg or "").lower(): raise RateLimit(60, "secondary: " + msg[:60])
        if st == 429: raise RateLimit(60, "bare 429: " + (msg or "")[:60])
    if st == 0 or st >= 500: raise Transient("HTTP %s %s" % (st, msg[:100]))
    if st >= 400: raise Fatal(st, "HTTP %s %s" % (st, msg[:140]), "%s %s" % (method, path.split("?")[0][:150]))
    return st, data
gh_call.link = ""
def git_run(args, timeout=300):
    """real git transport for git.fetch (read only on the GitHub side): dume_git.git_run. Timeout -> Transient. No sleeps."""
    import dume_git
    try: return dume_git.git_run(args, timeout)
    except subprocess.TimeoutExpired: raise Transient("git timeout")
class Ctx:
    """per-request context: reads and writes go through here so dry mode makes no GitHub call at all."""
    def __init__(s, key, dry, call, redelivered=False, req_ts=0, git=None): s.key, s.dry, s.call, s.redelivered, s.req_ts, s.would, s.calls, s.gitf = key, dry, call, redelivered, req_ts, [], 0, git or git_run
    def git(s, args, check=False):
        """git command: dry mode only records it. check=True raises on a non-zero exit (mapped like gh errors)."""
        if s.dry: s.would.append("git " + " ".join(args)); return 0, "", ""
        s.calls += 1; rc, out, err = s.gitf(args)
        if check and rc != 0:
            e = (err or out or "").strip()[:160]
            if re.search(r"could not resolve|unable to access|timed out|connection|early eof|rpc failed|HTTP 5\d\d", e, re.I): raise Transient("git: " + e)
            if re.search(r"couldn't find remote ref|not found", e, re.I): raise Fatal(404, "git: " + e)
            raise Fatal(400, "git: " + e)
        return rc, out, err
    def read(s, path):
        if s.dry: return None
        s.calls += 1; return s.call("GET", path)[1]
    def write(s, method, path, body=None):
        if s.dry: s.would.append("%s %s %s" % (method, path, json.dumps(body)[:300] if body is not None else "")); return {}
        s.calls += 1; return s.call(method, path, body)[1] or {}
def need(p, k):
    if p.get(k) in (None, ""): raise Fatal(400, "payload.%s missing" % k)
    return p[k]
def labels_of(i): return {l["name"] if isinstance(l, dict) else l for l in (i or {}).get("labels") or []}
def op_comment(c, repo, n, p):
    body = need(p, "body"); marker = "<!-- dume:%s -->" % c.key
    if c.redelivered:   # a crash between post and result record must not double-post
        since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(max(c.req_ts - 86400, 0)))
        got = c.read("repos/%s/issues/%s/comments?per_page=100&since=%s" % (repo, n, since))
        for cm in (got if isinstance(got, list) else []):
            if marker in (cm.get("body") or ""): return "noop", dict(comment_id=cm.get("id"), note="found by marker")
    out = c.write("POST", "repos/%s/issues/%s/comments" % (repo, n), {"body": body + "\n" + marker})
    return "done", dict(comment_id=out.get("id"), url=out.get("html_url"))
def op_issue_create(c, repo, n, p):
    """22-11 (Alan): create one issue. Idempotent by request key: the key is embedded as a hidden marker; a redelivered request (crash between create and result record) first looks for the marker among recent issues and returns it instead of creating a second one. A finished key is also skipped by handle()."""
    title = need(p, "title"); marker = "<!-- dume:%s -->" % c.key
    if c.redelivered:
        since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(max(c.req_ts - 86400, 0)))
        got = c.read("repos/%s/issues?state=all&per_page=100&since=%s" % (repo, since))
        for i in (got if isinstance(got, list) else []):
            if marker in (i.get("body") or ""): return "noop", dict(number=i.get("number"), url=i.get("html_url"), note="found by marker")
    b = {"title": title, "body": (p.get("body") or "") + "\n\n" + marker}
    if p.get("labels"): b["labels"] = list(p["labels"])
    if p.get("assignees"): b["assignees"] = list(p["assignees"])
    out = c.write("POST", "repos/%s/issues" % repo, b)
    return "done", dict(number=out.get("number"), url=out.get("html_url"))
def op_label(c, repo, n, p, add):
    want = set(need(p, "labels")); cur = labels_of(c.read("repos/%s/issues/%s" % (repo, n)))
    if not c.dry:
        todo = (want - cur) if add else (want & cur)
        if not todo: return "noop", dict(labels=sorted(cur))
    else: todo = want
    if add: c.write("POST", "repos/%s/issues/%s/labels" % (repo, n), {"labels": sorted(todo)})
    else:
        for l in sorted(todo): c.write("DELETE", "repos/%s/issues/%s/labels/%s" % (repo, n, urllib.parse.quote(l, safe="")))
    return "done", dict(changed=sorted(todo), _undo=dict(op="issue.label.remove" if add else "issue.label.add", payload=dict(labels=sorted(todo))))
def op_state(c, repo, n, p, close):
    cur = c.read("repos/%s/issues/%s" % (repo, n)); target = "closed" if close else "open"
    if cur and cur.get("state") == target: return "noop", dict(state=target)
    b = {"state": target}
    if close: b["state_reason"] = p.get("reason", "completed")
    elif p.get("reason"): b["state_reason"] = "reopened"
    if b.get("state_reason") not in (None, "completed", "not_planned", "reopened"): raise Fatal(400, "bad state_reason")
    c.write("PATCH", "repos/%s/issues/%s" % (repo, n), b); return "done", dict(state=target, **(dict(_undo=dict(op="issue.reopen", payload={})) if close else {}))
def op_body(c, repo, n, p):
    body = p.get("body"); 
    if body is None: raise Fatal(400, "payload.body missing")
    cur = c.read("repos/%s/issues/%s" % (repo, n))
    if cur is not None and (cur.get("body") or "") == body: return "noop", dict(updated_at=cur.get("updated_at"))
    out = c.write("PATCH", "repos/%s/issues/%s" % (repo, n), {"body": body}); return "done", dict(updated_at=out.get("updated_at"), **(dict(_undo=dict(op="issue.body.edit", payload=dict(body=cur.get("body") or ""))) if cur is not None else {}))
def op_title(c, repo, n, p):
    """25-11 WRITE op (jarvis, wanda): PATCH issues/<n> with only {"title": ...}. Same title = noop; the previous title is returned as the undo."""
    title = p.get("title")
    if not isinstance(title, str) or not title.strip(): raise Fatal(400, "payload.title missing or empty")
    if len(title) > 256: raise Fatal(400, "payload.title over 256 characters")
    cur = c.read("repos/%s/issues/%s" % (repo, n))
    if cur is not None and (cur.get("title") or "") == title: return "noop", dict(title=title)
    out = c.write("PATCH", "repos/%s/issues/%s" % (repo, n), {"title": title}); return "done", dict(updated_at=(out or {}).get("updated_at"), **(dict(_undo=dict(op="issue.title.edit", payload=dict(title=cur.get("title") or ""))) if cur is not None and (cur.get("title") or "").strip() else {}))
ITEM_ADD_PQ = "query($o:String!,$n:Int!){user(login:$o){projectV2(number:$n){id}}}"
ITEM_ADD_M = "mutation($p:ID!,$c:ID!){addProjectV2ItemById(input:{projectId:$p,contentId:$c}){item{id}}}"
def op_item_add(c, repo, n, p):
    """25-11: add issue #n to project p.project (default 3) by GraphQL addProjectV2ItemById. The classic project-only token cannot see private repos, so the REST add returned 404: (a) the issue node id is read
    with the DEFAULT login (the path has no projectV2 text, so gh_shared keeps the old login), (b) the project node id and (c) the mutation carry projectV2 text and use the project-board token. Already on the board = noop with the item id.
    Any other GraphQL failure (Fatal) falls back to the old REST add; rate limit / transient errors propagate for the normal retry."""
    o, _, rn = repo.partition("/"); proj = int(p.get("project", 3))
    if c.dry: c.would.append("graphql add issue %s to project %d (node id read, project id read, addProjectV2ItemById)" % (n, proj)); return "done", {}
    try:
        iss = c.read("repos/%s/issues/%s" % (repo, n)); nid = (iss or {}).get("node_id") if isinstance(iss, dict) else None
        if not nid: raise Fatal(404, "issue %s node id not found in %s" % (n, repo))
        pid = (((gql(c, ITEM_ADD_PQ, {"o": o, "n": proj}).get("user") or {}).get("projectV2")) or {}).get("id")
        if not pid: raise Fatal(404, "project %d not found for %s" % (proj, o))
        try: d = gql(c, ITEM_ADD_M, {"p": pid, "c": nid})
        except Fatal as e:
            if "already exist" not in str(e).lower(): raise
            its = [x for x in ((((gql(c, ARCH_Q, {"o": o, "r": rn, "n": int(n)}).get("repository") or {}).get("issue") or {}).get("projectItems") or {}).get("nodes") or []) if x and (x.get("project") or {}).get("number") == proj]
            return "noop", dict(item_id=its[0]["id"] if its else None, project=proj, note="already on board")
        return "done", dict(item_id=(((d.get("addProjectV2ItemById") or {}).get("item")) or {}).get("id"))
    except Fatal as e:
        if "already exist" in str(e).lower(): raise
        log("item.add graphql path failed (%s), falling back to REST: %s" % (str(e)[:100], c.key))
    out = c.write("POST", "users/%s/projectsV2/%d/items" % (o, proj), {"type": "Issue", "owner": o, "repo": rn, "number": int(n)})
    return "done", dict(item_id=out.get("id"))
def gql(c, query, variables):
    """GraphQL through the one transport (POST graphql). A 200 with an errors list is a failure (Fatal 400)."""
    c.calls += 1; d = c.call("POST", "graphql", {"query": query, "variables": variables})[1]
    if not isinstance(d, dict) or d.get("errors") or not isinstance(d.get("data"), dict): raise Fatal(400, "graphql: " + json.dumps((d or {}).get("errors") if isinstance(d, dict) else d)[:140])
    return d["data"]
ARCH_Q = "query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){issue(number:$n){id projectItems(first:50,includeArchived:true){nodes{id isArchived project{id number}}}}}}"
ARCH_M = "mutation($p:ID!,$i:ID!){archiveProjectV2Item(input:{projectId:$p,itemId:$i}){item{id isArchived}}}"
def op_item_archive(c, repo, n, p):
    """23-11: archive the project item of issue #n in project p.project (default 3). Item not in the project / issue unknown = Fatal 404. Already archived = noop. payload.dry_run=true: the read runs, the mutation does not."""
    o, _, rn = repo.partition("/"); proj = int(p.get("project", 3))
    if c.dry: c.would.append("graphql archive item of issue %s in project %d (read, then archiveProjectV2Item)" % (n, proj)); return "done", {}   # global dry mode: no GitHub call at all
    d = gql(c, ARCH_Q, {"o": o, "r": rn, "n": int(n)})
    iss = ((d.get("repository") or {}).get("issue"))
    if not iss: raise Fatal(404, "issue %s not found in %s" % (n, repo))
    its = [x for x in ((iss.get("projectItems") or {}).get("nodes") or []) if x and (x.get("project") or {}).get("number") == proj]
    if not its: raise Fatal(404, "issue %s has no item in project %d" % (n, proj))
    it = its[0]
    if it.get("isArchived"): return "noop", dict(item_id=it["id"], project=proj, archived=True, note="already archived")
    if p.get("dry_run"): return "done", dict(item_id=it["id"], project=proj, archived=False, would="archiveProjectV2Item", note="payload.dry_run: nothing archived")
    gql(c, ARCH_M, {"p": it["project"]["id"], "i": it["id"]})
    return "done", dict(item_id=it["id"], project=proj, archived=True)
UNARCH_M = "mutation($p:ID!,$i:ID!){unarchiveProjectV2Item(input:{projectId:$p,itemId:$i}){item{id isArchived}}}"
def op_item_unarchive(c, repo, n, p):
    """24-11: unarchive the project item of issue #n in project p.project (default 3); mirror of op_item_archive. Not archived = noop. payload.dry_run=true: the read runs, the mutation does not."""
    o, _, rn = repo.partition("/"); proj = int(p.get("project", 3))
    if c.dry: c.would.append("graphql unarchive item of issue %s in project %d (read, then unarchiveProjectV2Item)" % (n, proj)); return "done", {}
    d = gql(c, ARCH_Q, {"o": o, "r": rn, "n": int(n)})
    iss = ((d.get("repository") or {}).get("issue"))
    if not iss: raise Fatal(404, "issue %s not found in %s" % (n, repo))
    its = [x for x in ((iss.get("projectItems") or {}).get("nodes") or []) if x and (x.get("project") or {}).get("number") == proj]
    if not its: raise Fatal(404, "issue %s has no item in project %d" % (n, proj))
    it = its[0]
    if not it.get("isArchived"): return "noop", dict(item_id=it["id"], project=proj, archived=False, note="not archived")
    if p.get("dry_run"): return "done", dict(item_id=it["id"], project=proj, archived=True, would="unarchiveProjectV2Item", note="payload.dry_run: nothing unarchived")
    gql(c, UNARCH_M, {"p": it["project"]["id"], "i": it["id"]})
    return "done", dict(item_id=it["id"], project=proj, archived=False)
def numeric_item(c, o, proj, item):
    """23-11 (Alan: fix the 404 on project.field.set): the REST PATCH users/<o>/projectsV2/<N>/items/<id> takes the NUMERIC item id; the PVTI_ node id gives 404. A PVTI_ id is mapped to the numeric id through the items list (node_id, paged by the Link cursor like project.items.list); a numeric id passes."""
    item = str(item)
    if item.isdigit(): return item
    after = None
    for _ in range(PROJ_MAX_PAGES):
        got = c.read("users/%s/projectsV2/%d/items?per_page=100%s" % (o, proj, ("&after=" + after) if after else ""))
        if not isinstance(got, list): break
        for x in got:
            if isinstance(x, dict) and x.get("node_id") == item: return str(x["id"])
        link = getattr(getattr(c, "call", None), "link", None)
        m = re.search(r'<[^>]*[?&]after=([^&>]+)[^>]*>;\s*rel="next"', link or "")
        if not m: break
        after = m.group(1)
    raise Fatal(404, "item %s is not on project %d (no numeric id found)" % (item, proj))
def _nm(x):
    return str((x.get("raw") if isinstance(x, dict) else x) or "").strip().lower()
def resolve_field_names(c, o, proj, p):
    """25-11-c: payload may name the field and option instead of ids: {field:"Holds", value:"cap"} or fields:[{field:"Team", option:"Cap"}]. Names are matched case-insensitively against GET users/<o>/projectsV2/<N>/fields (project-board token via gh_shared). Single select: value = option id; other types: value passes as given. Unknown name = Fatal 404 listing the known names, nothing guessed. Entries that already carry id+value are untouched."""
    ents = p.get("fields") or ([dict(field=p["field"], value=p.get("value"))] if p.get("field") and not p.get("field_id") else None)
    if not ents or not any(isinstance(e, dict) and e.get("field") and "id" not in e for e in ents): return p
    fl = c.read("users/%s/projectsV2/%d/fields?per_page=100" % (o, proj))
    if not isinstance(fl, list) or not fl: raise Fatal(404, "project %d: no fields returned" % proj)
    out = []
    for e in ents:
        if not (isinstance(e, dict) and e.get("field") and "id" not in e): out.append(e); continue
        f = next((x for x in fl if _nm(x.get("name")) == _nm(e["field"])), None)
        if not f: raise Fatal(404, "project %d: no field named %r (known: %s)" % (proj, e["field"], ", ".join(str(x.get("name")) for x in fl)))
        v = e.get("option", e.get("value"))
        if f.get("options") is not None and v is not None:
            op = next((x for x in f["options"] if _nm(x.get("name")) == _nm(v) or str(x.get("id")) == str(v)), None)
            if not op: raise Fatal(404, "field %s: no option named %r (known: %s)" % (f.get("name"), v, ", ".join(_nm(x.get("name")) for x in f["options"])))
            v = op["id"]
        out.append(dict(id=f["id"], value=v))
    q = dict(p); q["fields"] = out; return q
def op_field_set(c, repo, n, p):
    p = resolve_field_names(c, repo.partition("/")[0], int(p.get("project", 3)), p)
    if not re.fullmatch(r"(PVTI_[A-Za-z0-9_-]+|[0-9]{3,})", str(p.get("item_id") or "")): raise Fatal(400, "refused: item id must be a PVTI_ node id or the numeric item id (got empty or unexpanded variable)")   # 23-11 auto-heal, second guard (batch steps)
    o = repo.partition("/")[0]; proj = int(p.get("project", 3)); item = need(p, "item_id"); item = numeric_item(c, o, proj, item); fields = p.get("fields") or ([dict(id=need(p, "field_id"), value=None)] if p.get("clear") is True else [dict(id=need(p, "field_id"), value=need(p, "value"))])   # D7: payload.clear=true sets the field empty (value null)
    if not all(isinstance(f, dict) and "id" in f and "value" in f for f in fields): raise Fatal(400, "fields need id and value")
    c.write("PATCH", "users/%s/projectsV2/%d/items/%s" % (o, proj, item), {"fields": fields}); return "done", dict(item_id=item, fields=len(fields))   # setting a field to its current value is a GitHub no-op change
def op_ref(c, repo, n, p):
    ref = need(p, "ref"); sha = need(p, "sha")
    if not re.fullmatch(r"refs/(heads|tags)/[A-Za-z0-9._/-]+", ref) or ref == "refs/heads/main" or ".." in ref: raise Fatal(400, "ref not allowed (create refs/heads/* or refs/tags/*, never main)")
    if not re.fullmatch(r"[0-9a-f]{40}", sha): raise Fatal(400, "sha must be 40 hex")
    try: cur = c.read("repos/%s/git/ref/%s" % (repo, ref[5:]))
    except Fatal as e:
        if e.status != 404: raise
        cur = None
    if cur and not c.dry:
        have = (cur if isinstance(cur, dict) else {}).get("object", {}).get("sha")
        if have == sha: return "noop", dict(ref=ref, sha=sha)
        raise Conflict("%s exists at %s, not %s: Dum-E never moves or deletes a ref" % (ref, str(have)[:10], sha[:10]))
    c.write("POST", "repos/%s/git/refs" % repo, {"ref": ref, "sha": sha}); return "done", dict(ref=ref, sha=sha)
def fetch_issue_full(c, repo, n):
    """READ op body (22-11): issue + ALL comments (paginated, 100 per page). Returns the store document. Rate limit / transient errors propagate to the caller (hold + NAK, no throttle)."""
    iss = c.read("repos/%s/issues/%s" % (repo, n))
    if not isinstance(iss, dict) or "number" not in iss: raise Fatal(404, "issue %s not returned" % n)
    if iss.get("pull_request"): raise Fatal(400, "#%s is a pull request, not an issue" % n)
    cms = []; page = 1
    while True:
        got = c.read("repos/%s/issues/%s/comments?per_page=100&page=%d" % (repo, n, page))
        if not isinstance(got, list): break
        cms += [dict(id=x.get("id"), user=(x.get("user") or {}).get("login"), created_at=x.get("created_at"), body=x.get("body") or "") for x in got]
        if len(got) < 100: break
        page += 1
    body = iss.get("body") or ""
    return dict(row=int(n), repo=repo, title=iss.get("title") or "", state=iss.get("state"), labels=sorted(labels_of(iss)), body=body, comments=cms,
                body_sha=hashlib.sha1(body.encode("utf-8")).hexdigest(), fetched_at=int(time.time()))
def op_get(c, repo, n, p):
    d = fetch_issue_full(c, repo, n); return "done", dict(rows=[summ(d)], _data={str(n): d})
def op_get_many(c, repo, n, p):
    data = {}; rows = []; errs = {}
    for r in p["rows"]:
        try: d = fetch_issue_full(c, repo, r)
        except Fatal as e: errs[str(r)] = str(e)[:100]; continue   # one bad row (404, a PR) never stops the rest; rate limit / transient still abort the whole message and redo it
        data[str(r)] = d; rows.append(summ(d))
    return ("done" if data else "failed"), dict(rows=rows, errors=errs, _data=data, **({} if data else dict(error="no row could be read: " + json.dumps(errs)[:200])))
def summ(d): return dict(row=d["row"], state=d["state"], body_len=len(d["body"]), comments=len(d["comments"]), body_sha=d["body_sha"][:12])
def pr_get(c, repo, n):
    pr = c.read("repos/%s/pulls/%s" % (repo, n))
    if not c.dry and (not isinstance(pr, dict) or "number" not in pr): raise Fatal(404, "PR %s not returned" % n)
    return pr or {}
def op_pr_merge(c, repo, n, p):
    """sha match is the ONLY gate here (readiness stays with Jarvis). GitHub also enforces the sha (409 if the head moved between read and merge)."""
    sha = p["sha"]; method = p.get("method", "squash"); pr = pr_get(c, repo, n)
    if not c.dry:
        if pr.get("merged"): return "noop", dict(merged=True, merge_sha=pr.get("merge_commit_sha"))
        if pr.get("state") != "open": raise Fatal(400, "PR %s is %s, not open" % (n, pr.get("state")))
        have = (pr.get("head") or {}).get("sha")
        if have != sha: raise Conflict("head sha differs: PR head is %s, expected %s; nothing merged" % (str(have)[:10], sha[:10]))
        if pr.get("draft"): raise Fatal(400, "PR %s is a draft" % n)
    subj = p.get("subject") or ("Merge pull request #%s" % n if method == "merge" else "%s (#%s)" % ((pr.get("title") or "PR"), n))
    body = {"sha": sha, "merge_method": method, "commit_title": subj}
    if p.get("message") is not None: body["commit_message"] = p["message"]
    out = c.write("PUT", "repos/%s/pulls/%s/merge" % (repo, n), body)
    return "done", dict(merged=out.get("merged"), merge_sha=out.get("sha"), method=method, head_sha=sha)
def op_pr_create(c, repo, n, p):
    head, base = p["head"], p.get("base") or "main"; o = repo.partition("/")[0]
    if repo == Q.READ_ONLY_REPOS["bifrost"]:   # row 2315: only a DRAFT from a same-repo jarvis-2315-feedtestX branch into main
        _guard(Q.feedtest_branch, head)
        if p.get("draft") is not True or base != "main": raise Fatal(400, "pr.create refused: on bifrost-2.0 only a draft into main")
    ex = c.read("repos/%s/pulls?state=open&head=%s:%s&base=%s" % (repo, o, urllib.parse.quote(head, safe=""), urllib.parse.quote(base, safe="")))
    if isinstance(ex, list) and ex: return "noop", dict(number=ex[0].get("number"), url=ex[0].get("html_url"), note="open PR for this head/base already exists")
    out = c.write("POST", "repos/%s/pulls" % repo, {"title": p["title"], "head": head, "base": base, "body": p.get("body") or "", "draft": bool(p.get("draft"))})
    return "done", dict(number=out.get("number"), url=out.get("html_url"), draft=bool(p.get("draft")), head_sha=(out.get("head") or {}).get("sha"))
def op_pr_close(c, repo, n, p):
    pr = pr_get(c, repo, n)
    if repo == Q.READ_ONLY_REPOS["bifrost"] and not c.dry:   # row 2315: only a PR whose head is a same-repo jarvis-2315-feedtestX branch
        _guard(Q.feedtest_branch, ((pr.get("head") or {}).get("ref")))
        if ((pr.get("head") or {}).get("repo") or {}).get("full_name") != repo: raise Fatal(400, "pr.close refused: PR %s head is not a branch of %s" % (n, repo))
    if not c.dry and pr.get("state") != "open": return "noop", dict(state=pr.get("state"), merged=pr.get("merged"))
    if p.get("comment"): op_comment(c, repo, n, dict(body=p["comment"]))
    c.write("PATCH", "repos/%s/pulls/%s" % (repo, n), {"state": "closed"})   # branch is kept: no ref delete exists in Dum-E
    return "done", dict(state="closed", branch_kept=True)
READY_M = "mutation($id:ID!){markPullRequestReadyForReview(input:{pullRequestId:$id}){pullRequest{isDraft}}}"
def op_pr_ready(c, repo, n, p):
    """25-11 WRITE op: mark an OPEN draft PR ready for review (same call as gh pr ready N, GraphQL markPullRequestReadyForReview). Read first; not a draft = noop; read again to confirm. Never undoes (no convert-to-draft)."""
    if p: raise Fatal(400, "pr.ready takes no payload")
    if repo not in ("insyncalan/clark", Q.READ_ONLY_REPOS["bifrost"]): raise Fatal(400, "pr.ready refused: repo must be insyncalan/clark")
    pr = pr_get(c, repo, n)
    if repo != "insyncalan/clark" and not c.dry: _guard(Q.feedtest_branch, ((pr.get("head") or {}).get("ref"))); (((pr.get("head") or {}).get("repo") or {}).get("full_name") == repo) or (_ for _ in ()).throw(Fatal(400, "pr.ready refused: PR %s head is not a branch of %s" % (n, repo)))   # row 2315: on bifrost-2.0 only a PR from jarvis-2315-feedtestX
    if not c.dry and pr.get("state") != "open": raise Fatal(409, "pr.ready refused: PR %s is %s, only an OPEN PR can be marked ready" % (n, pr.get("state")))
    if not c.dry and not pr.get("draft"): return "noop", dict(result="already ready", draft=False)
    if c.dry: c.would.append("graphql markPullRequestReadyForReview PR %s" % n); return "done", {}
    if not pr.get("node_id"): raise Fatal(502, "pr.ready: PR %s has no node_id" % n)
    gql(c, READY_M, {"id": pr["node_id"]})
    now_draft = (c.read("repos/%s/pulls/%s" % (repo, n)) or {}).get("draft")
    if now_draft: raise Fatal(502, "pr.ready: PR %s is still a draft after the write" % n)
    return "done", dict(result="marked ready", draft=False)
def bp_redact(t):
    """25-11: nothing that looks like a token or a credentialed URL ever leaves branch.push (errors, logs, results)."""
    t = re.sub(r"(gh[pousr]_|github_pat_)[A-Za-z0-9_]+", "***", str(t or "")); return re.sub(r"https://[^/\s@]+@", "https://***@", t)
def bp_git(c, args, what, ok=(0,)):
    rc, out, err = c.git(args)
    if rc not in ok:
        e = bp_redact((err or out or "").strip())[:200]
        if re.search(r"could not resolve|unable to access|timed out|connection|early eof|rpc failed|HTTP 5\d\d", e, re.I): raise Transient("git %s: %s" % (what, e))
        raise Fatal(400, "branch.push: git %s failed: %s" % (what, e))
    return out
BP_CRED = ["-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential"]   # same auth route as git.fetch: the tower gh identity, no token on the command line
def bp_remote_head(c, repo, branch):
    out = bp_git(c, BP_CRED + ["ls-remote", "https://github.com/%s.git" % repo, "refs/heads/" + branch], "ls-remote")
    for ln in out.splitlines():
        sha, _, ref = ln.partition("\t")
        if ref.strip() == "refs/heads/" + branch: return sha.strip()
    return ""
def op_branch_push(c, repo, n, p):
    """25-11 WRITE op (jarvis, wanda): plain push (NEVER --force) of branch n of insyncalan/clark from a git bundle on the tower. Refuses main/master/default branch. Remote already at payload.head = noop.
    Steps: validate, read default branch, read remote head (noop if equal), fresh bare repo, fetch bundle, rev-parse must equal head, push, re-read remote head, must equal head."""
    import shutil, tempfile
    if repo not in ("insyncalan/clark", Q.READ_ONLY_REPOS["bifrost"]): raise Fatal(400, "branch.push refused: repo must be insyncalan/clark")
    if repo != "insyncalan/clark": _guard(Q.feedtest_branch, n)   # row 2315
    try: branch = Q.bp_branch_check(n); bundle = Q.bp_bundle_check(p.get("bundle")); head = str(p.get("head") or "")
    except Q.Invalid as e: raise Fatal(400, str(e))
    if not re.fullmatch(r"[0-9a-f]{40}", head): raise Fatal(400, "branch.push refused: payload.head must be the full 40-hex sha")
    dflt = (c.read("repos/%s" % repo) or {}).get("default_branch") if not c.dry else "main"
    if not dflt: raise Fatal(502, "branch.push: default branch not readable, nothing pushed")
    if branch == dflt: raise Fatal(400, "branch.push refused: %r is the default branch" % branch)
    if not c.dry and bp_remote_head(c, repo, branch) == head: return "noop", dict(result="remote already at head", branch=branch, head=head)
    tmp = tempfile.mkdtemp(prefix="dume-bp-") if not c.dry else "/tmp/dume-bp-DRY"
    try:
        c.git(["init", "--bare", "-q", tmp], check=True)
        rc, out, err = c.git(["-C", tmp, "fetch", "--no-tags", "-q", bundle, "refs/heads/%s:refs/heads/%s" % (branch, branch)])
        if rc != 0 and re.search(r"prerequisite|missing|bad object|did not receive", (err or out or ""), re.I):   # thin bundle: get the default branch objects first, then retry
            bp_git(c, ["-C", tmp] + BP_CRED + ["fetch", "--no-tags", "-q", "https://github.com/%s.git" % repo, "refs/heads/%s:refs/heads/%s" % (dflt, dflt)], "fetch base")
            rc, out, err = c.git(["-C", tmp, "fetch", "--no-tags", "-q", bundle, "refs/heads/%s:refs/heads/%s" % (branch, branch)])
        if rc != 0: raise Fatal(400, "branch.push: git fetch of the bundle failed: %s" % bp_redact((err or out or "").strip())[:200])
        got = c.git(["-C", tmp, "rev-parse", "--verify", "refs/heads/" + branch])[1].strip() if not c.dry else head
        if got != head: raise Fatal(409, "branch.push refused: bundle branch %s is at %s, expected %s; nothing pushed" % (branch, got[:12], head[:12]))
        bp_git(c, ["-C", tmp] + BP_CRED + ["push", "https://github.com/%s.git" % repo, "refs/heads/%s:refs/heads/%s" % (branch, branch)], "push")
        after = bp_remote_head(c, repo, branch) if not c.dry else head
        if after != head: raise Fatal(502, "branch.push: remote %s is at %s after the push, expected %s" % (branch, (after or "none")[:12], head[:12]))
    finally:
        if not c.dry: shutil.rmtree(tmp, ignore_errors=True)
    return "done", dict(result="pushed", branch=branch, head=head, remote_head=head)
def op_pr_retarget(c, repo, n, p):
    """25-11 WRITE op: set the base of an OPEN PR to main (gh pr edit N --base main = PATCH pulls/N {base}). Read first, write only if the base differs, read again for the new base. Nothing else is touched."""
    if p.get("base") != "main": raise Fatal(400, "pr.retarget refused: base must be 'main' (got %r)" % (p.get("base"),))
    if repo != "insyncalan/clark": raise Fatal(400, "pr.retarget refused: repo must be insyncalan/clark")
    pr = pr_get(c, repo, n)
    if not c.dry and pr.get("state") != "open": raise Fatal(409, "pr.retarget refused: PR %s is %s, only an OPEN PR can be retargeted" % (n, pr.get("state")))
    old = (pr.get("base") or {}).get("ref")
    if not c.dry and old == "main": return "noop", dict(result="already main", old_base="main", new_base="main", draft=bool(pr.get("draft")))
    c.write("PATCH", "repos/%s/pulls/%s" % (repo, n), {"base": "main"})
    new = ((c.read("repos/%s/pulls/%s" % (repo, n)) or {}).get("base") or {}).get("ref")
    if not c.dry and new != "main": raise Fatal(502, "pr.retarget: PR %s base is %r after the write, not main" % (n, new))
    return "done", dict(result="retargeted", old_base=old, new_base=new, draft=bool(pr.get("draft")))
def op_run(c, repo, n, p, rerun):
    run = c.read("repos/%s/actions/runs/%s" % (repo, n))
    if not c.dry and not isinstance(run, dict): raise Fatal(404, "run %s not returned" % n)
    run = run or {}; done = run.get("status") == "completed"
    if not c.dry:
        if rerun and not done: raise Fatal(400, "run %s is %s: only a completed run can be rerun" % (n, run.get("status")))
        if not rerun and done: return "noop", dict(status="completed", conclusion=run.get("conclusion"))
    if rerun: c.write("POST", "repos/%s/actions/runs/%s/%s" % (repo, n, "rerun-failed-jobs" if p.get("failed_only") else "rerun"))
    else: c.write("POST", "repos/%s/actions/runs/%s/cancel" % (repo, n))
    return "done", dict(run=int(n), action="rerun" if rerun else "cancel", failed_only=bool(p.get("failed_only")))
def op_workflow_run(c, repo, n, p):
    """24-11 WRITE op: POST repos/{repo}/actions/workflows/{file}/dispatches {ref, inputs} (HTTP 204 = dispatched). Then reads the newest workflow_dispatch run of that workflow and ref (it may still be the previous run if GitHub has not created the new one yet: compare created_at with dispatched_at)."""
    wf, ref, inputs = str(n), need(p, "ref"), p.get("inputs") or {}
    body = {"ref": ref}
    if inputs: body["inputs"] = dict(inputs)
    c.write("POST", "repos/%s/actions/workflows/%s/dispatches" % (repo, urllib.parse.quote(wf, safe="")), body)
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    det = dict(workflow=wf, ref=ref, inputs=dict(inputs), http=204, dispatched_at=at)
    d = c.read("repos/%s/actions/workflows/%s/runs?event=workflow_dispatch&branch=%s&per_page=1" % (repo, urllib.parse.quote(wf, safe=""), urllib.parse.quote(ref, safe="")))
    rs = (d or {}).get("workflow_runs") if isinstance(d, dict) else None
    if rs: x = rs[0]; det["latest_run"] = dict(id=x.get("id"), status=x.get("status"), created_at=x.get("created_at"), html_url=x.get("html_url"), head_sha=x.get("head_sha"))
    return "done", det
def op_run_list(c, repo, n, p):
    """READ op (22-11): GET /repos/{repo}/actions/workflows/{file}/runs. Nothing is written."""
    q = "per_page=%d" % int(p.get("per_page", 10))
    for k in ("branch", "event", "created", "status"):   # reads2 (22-11): status = queued|in_progress|completed|failure|success
        if p.get(k): q += "&%s=%s" % (k, p[k])
    if p.get("page"): q += "&page=%d" % int(p["page"])
    wf = p.get("workflow")   # reads2: no workflow = the repo-wide list (GET actions/runs)
    d = c.read("repos/%s/actions/%s/runs?%s" % (repo, ("workflows/" + wf) if wf else "", q) if wf else "repos/%s/actions/runs?%s" % (repo, q))
    if not c.dry and not isinstance(d, dict): raise Fatal(404, "no runs returned for %s" % (wf or "the repo"))
    runs = [run_row(x) for x in ((d or {}).get("workflow_runs") or [])]
    return "done", dict(workflow=wf, status=p.get("status"), total=(d or {}).get("total_count"), runs=runs)
def run_row(x):
    return dict(id=x.get("id"), created_at=x.get("created_at"), conclusion=x.get("conclusion"), status=x.get("status"), event=x.get("event"), head_sha=x.get("head_sha"), run_started_at=x.get("run_started_at"), updated_at=x.get("updated_at"), run_attempt=x.get("run_attempt"),
                name=x.get("name"), workflow_id=x.get("workflow_id"), head_branch=x.get("head_branch"), path=x.get("path"), html_url=x.get("html_url"))
def op_run_get(c, repo, n, p):
    """reads2 READ op (22-11): GET /repos/{repo}/actions/runs/{id}, one run. Nothing is written."""
    x = c.read("repos/%s/actions/runs/%s" % (repo, n))
    if c.dry: return "done", {}
    if not isinstance(x, dict) or x.get("id") is None: raise Fatal(404, "run %s not returned" % n)
    return "done", dict(run=run_row(x))
def op_run_jobs(c, repo, n, p):
    """READ op (22-11): GET /repos/{repo}/actions/runs/{id}/jobs. Nothing is written."""
    d = c.read("repos/%s/actions/runs/%s/jobs?per_page=100" % (repo, n))
    if not c.dry and not isinstance(d, dict): raise Fatal(404, "no jobs returned for run %s" % n)
    jobs = [dict(id=x.get("id"), name=x.get("name"), conclusion=x.get("conclusion"), status=x.get("status"), started_at=x.get("started_at"), completed_at=x.get("completed_at"), html_url=x.get("html_url"), steps=[dict(name=s.get("name"), conclusion=s.get("conclusion")) for s in (x.get("steps") or []) if isinstance(s, dict)]) for x in ((d or {}).get("jobs") or [])]
    return "done", dict(run=int(n), jobs=jobs)
LOG_TAIL = 80; LOG_CAP = 20000; FAIL_RE = re.compile(r"FAILED|ERROR|AssertionError")
SECRET_RES = [re.compile(p) for p in (r"gh[pousr]_[A-Za-z0-9]{20,}", r"github_pat_[A-Za-z0-9_]{20,}", r"AKIA[0-9A-Z]{16}", r"sk-[A-Za-z0-9_\-]{20,}", r"xox[abprs]-[A-Za-z0-9\-]{10,}", r"eyJ[A-Za-z0-9_\-]{15,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{5,}", r"-----BEGIN [A-Z ]*PRIVATE KEY-----")]
KV_RE = re.compile(r"(?i)((?:authorization|bearer|token|secret|password|passwd|api[_-]?key)[\"']?\s*[:=]\s*[\"']?(?:bearer\s+)?)[^\s\"',;]{6,}")
TS_RE = re.compile(r"^\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ?")
def mask(t):
    """23-11: secrets masked in anything run.log returns."""
    for r in SECRET_RES: t = r.sub("***", t)
    return KV_RE.sub(lambda m: m.group(1) + "***", t)
def log_view(text, tail=LOG_TAIL):
    """-> (tails, failing). tails = last `tail` lines of each log step (steps start at ##[group]) that holds an ##[error] line; the last `tail` lines of the whole log when no step does. failing = FAILED|ERROR|AssertionError lines, de-duplicated."""
    lines = [TS_RE.sub("", l.rstrip("\r")) for l in str(text or "").split("\n")]
    segs, cur, name = [], [], "(start)"
    for l in lines:
        if l.startswith("##[group]"):
            segs.append((name, cur)); name, cur = l[9:].strip()[:120], []
        else: cur.append(l)
    segs.append((name, cur))
    bad = [(n, s) for n, s in segs if any(x.startswith("##[error]") for x in s)]
    if not bad: bad = [("(log end)", lines)]
    tails = [dict(step=mask(n), lines=[mask(x)[:400] for x in s[-tail:]]) for n, s in bad]
    seen, fl = set(), []
    for l in lines:
        if FAIL_RE.search(l):
            l = mask(l.strip())[:300]
            if l not in seen: seen.add(l); fl.append(l)
    return tails, fl[:80]
RUNLOGS = ST + "/runlogs"
def save_run_log(run, job_id, text):
    """masked whole job log -> RUNLOGS/<run>/job-<job id>.log. Both names are checked digits by the caller; no caller-supplied path. Atomic replace, so a repeat overwrites. -> (path, bytes)."""
    d = os.path.join(RUNLOGS, run); os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "job-%s.log" % job_id); data = text.encode("utf-8", "replace")
    with open(path + ".tmp", "wb") as f: f.write(data)
    os.replace(path + ".tmp", path)
    return path, len(data)
def run_log_full(c, repo, n, p, jobs, total):
    """26-11 run.log payload.full: the whole log of each chosen job, mask()ed, saved on the tower. The result holds paths and counts only, never log text. OK/FAIL counts are lines starting "OK " / "FAIL " after the timestamp."""
    run = str(n)
    if not re.fullmatch(r"[0-9]+", run): raise Fatal(400, "run.log full: target must be a run id (digits)")
    out = []
    for j in jobs:
        row = dict(id=j.get("id"), name=mask(str(j.get("name"))), conclusion=j.get("conclusion")); out.append(row)
        jid = str(j.get("id"))
        if not re.fullmatch(r"[0-9]+", jid): row["error"] = "job id is not digits: log not fetched"; continue
        try: text = c.read("repos/%s/actions/jobs/%s/logs" % (repo, jid))
        except Fatal as e: row["error"] = str(e)[:140]; continue
        if not isinstance(text, str) or not text.strip(): row["error"] = "no log text returned (HTTP %s)" % getattr(c.call, "status", "?"); continue
        text = mask(text); lines = text.split("\n")
        if lines[-1] == "": lines.pop()
        try: path, size = save_run_log(run, jid, text)
        except OSError as e: row["error"] = "save failed: %s" % type(e).__name__; continue
        bare = [TS_RE.sub("", l) for l in lines]
        row.update(path=path, bytes=size, lines=len(lines), ok_lines=sum(l.startswith("OK ") for l in bare), fail_lines=sum(l.startswith("FAIL ") for l in bare))
    return "done", dict(run=int(n), jobs_total=total, jobs_shown=len(out), failed_only=bool(p.get("failed_only")), full=True, jobs=out)
def op_run_log(c, repo, n, p):
    """23-11 READ op: GET actions/runs/N/jobs, then GET actions/jobs/ID/logs of the chosen jobs (payload.failed_only = only failed jobs; payload.job = id or name part). Returns the last 80 lines of each failed log step and the failing test lines, secrets masked, at most ~20 KB. Nothing is written to GitHub. payload.full (26-11): see run_log_full."""
    d = c.read("repos/%s/actions/runs/%s/jobs?per_page=100" % (repo, n))
    if c.dry: return "done", {}
    if not isinstance(d, dict): raise Fatal(404, "no jobs returned for run %s" % n)
    jobs = list(d.get("jobs") or []); want = p.get("job")
    if want is not None: jobs = [j for j in jobs if str(j.get("id")) == str(want)] or [j for j in jobs if str(want).lower() in str(j.get("name") or "").lower()]   # an exact job id wins over a name part
    if p.get("failed_only"): jobs = [j for j in jobs if j.get("conclusion") in ("failure", "timed_out", "cancelled")]
    if p.get("full"): return run_log_full(c, repo, n, p, jobs, len(d.get("jobs") or []))
    out, allfail, used, trunc = [], [], 0, False
    for j in jobs:
        row = dict(id=j.get("id"), name=mask(str(j.get("name"))), conclusion=j.get("conclusion"), failed_steps=[mask(str(s.get("name"))) for s in (j.get("steps") or []) if s.get("conclusion") == "failure"])
        try: text = c.read("repos/%s/actions/jobs/%s/logs" % (repo, j.get("id")))
        except Fatal as e: row["error"] = str(e)[:140]; out.append(row); continue
        if not isinstance(text, str) or not text.strip(): row["error"] = "no log text returned (HTTP %s)" % getattr(c.call, "status", "?"); out.append(row); continue
        tails, fl = log_view(text if isinstance(text, str) else ""); row["steps"] = tails; row["failing"] = fl; allfail += [x for x in fl if x not in allfail]; out.append(row)
    def size(): return len(json.dumps(out))
    while size() > LOG_CAP:   # cap: shrink the tails (every step in turn), the failing lines stay
        trunc = True; big = max(((len(r_["lines"]), r_) for r in out for r_ in r.get("steps", [])), key=lambda x: x[0], default=None)
        if not big or big[0] <= 3:
            for r in out: r["failing"] = r.get("failing", [])[:20]
            if size() > LOG_CAP:
                for r in out: r["steps"] = []
            break
        big[1]["lines"] = big[1]["lines"][-max(3, big[0] // 2):]
    return "done", dict(run=int(n), jobs_total=len(d.get("jobs") or []), jobs_shown=len(out), failed_only=bool(p.get("failed_only")), truncated=trunc, jobs=out, failing=allfail[:80])
def get_paged(c, path):
    """GET a list endpoint, 100 per page, until a short page. Rate limit / transient errors propagate (hold + NAK, no throttle)."""
    out = []; page = 1; sep = "&" if "?" in path else "?"
    while True:
        got = c.read("%s%sper_page=100&page=%d" % (path, sep, page))
        if not isinstance(got, list): break
        out += got
        if len(got) < 100: break
        page += 1
    return out
def op_pr_list(c, repo, n, p):
    if p.get("state"): return op_pr_list_state(c, repo, n, p)
    """READ op (22-11): newest N MERGED PRs by merged_at (default 20). GET pulls?state=closed sorted by updated, paged until no unseen PR can be newer. Nothing is written."""
    want = int(p.get("n", 20)); merged = []; page = 1
    while True:
        got = c.read("repos/%s/pulls?state=closed&sort=updated&direction=desc&per_page=100&page=%d" % (repo, page))
        if not isinstance(got, list) or not got: break
        merged += [x for x in got if x.get("merged_at")]
        merged.sort(key=lambda x: x["merged_at"], reverse=True)
        if len(merged) >= want and (got[-1].get("updated_at") or "") < merged[want - 1]["merged_at"]: break
        if len(got) < 100: break
        page += 1
    prs = [dict(number=x.get("number"), title=x.get("title"), merged_at=x.get("merged_at"), merge_sha=x.get("merge_commit_sha"), head_sha=(x.get("head") or {}).get("sha")) for x in merged[:want]]
    return "done", dict(n=want, prs=prs)
# ---- reads2 (22-11, Wanda; Mac callers): paged reads with ONE request per page, the Link header (gh_call.link) decides whether another page exists
def tag_of(repo): return repo.partition("/")[2] or repo   # store keys carry the repo name: pr.clark.12 and pr.clark-plan.12 are different things
def read_pages(c, path, key=None, max_pages=10, limit=None, since=None, since_key="updated_at"):
    """GET a list endpoint (100 per page) page by page while the Link header has rel="next". key = name of the list inside an object answer (check-runs).
    -> (items, pages, complete, total_count). complete = False when max_pages or limit stopped it while more existed. A full page and no Link header from the transport = Fatal (cannot page, nothing guessed)."""
    out = []; page = 1; sep = "&" if "?" in path else "?"; total = None
    while True:
        got = c.read("%s%sper_page=100&page=%d" % (path, sep, page))
        if c.dry: return [], 0, True, None
        if key and isinstance(got, dict): total = got.get("total_count", total); got = got.get(key)
        if not isinstance(got, list): raise Fatal(404, "page %d of %s not returned" % (page, path.split("?")[0]))
        out += got; link = getattr(c.call, "link", None)
        more = bool(re.search(r'rel="next"', link or ""))
        if link is None and len(got) >= 100: raise Fatal(500, "%s: a full page and the transport gives no Link header, cannot page" % path.split("?")[0])
        if since and got and all(isinstance(x, dict) and isinstance(x.get(since_key), str) for x in got) and min(x[since_key] for x in got) < since:   # newest-updated first: this page reached back past since, the rest is older
            return [x for x in out if (x.get(since_key) or "") >= since], page, True, total
        if limit and len(out) >= limit: return out[:limit], page, (not more and len(out) <= limit), total
        if not more: return out, page, True, total
        if page >= max_pages: return out, page, False, total
        page += 1
def fit_text(rows, shrink):
    """JSON text of rows for the ISSUEBODY store (limit below 1 MB). Too big: shrink(row) drops the long fields once (shrink may be a list of such steps, tried in order); still too big = Fatal. -> (text, truncated)
    truncated is True whenever any step was applied, never silent. (Part D 22-11: a list of steps so pr.list closed/all of 1000 rows still fits.)"""
    t = json.dumps(rows, separators=(",", ":"))
    if len(t) <= 800000: return t, False
    for sh in (shrink if isinstance(shrink, (list, tuple)) else [shrink]):
        t = json.dumps([sh(r) for r in rows], separators=(",", ":"))
        if len(t) <= 800000: return t, True
    raise Fatal(500, "result too big for the store even without bodies (%d rows)" % len(rows))
PR_SLIM_KEYS = ("number", "title", "state", "head_ref", "merged_at", "created_at", "labels", "head_sha", "base_ref", "merge_commit_sha", "updated_at", "closed_at", "draft")
def pr_min(r): return dict({k: r.get(k) for k in ("number", "state", "head_sha", "merged_at", "updated_at", "draft")}, title=(r.get("title") or "")[:60], labels=[str(x)[:30] for x in (r.get("labels") or [])[:6]])   # D6: last shrink step so a 1000-row pr.list still fits the store
def pr_slim(r): return {k: (r.get(k) if k != "title" else (r.get(k) or "")[:100]) for k in PR_SLIM_KEYS}
def read_doc(repo, n, title, body, comments=None, **extra):
    return dict(dict(row=int(n) if str(n or "").isdigit() else 0, repo=repo, title=title, state="read", labels=[], body=body, comments=comments or [], body_sha=hashlib.sha1(body.encode("utf-8")).hexdigest(), fetched_at=int(time.time())), **extra)
def pr_row(x, body=True):
    r = dict(number=x.get("number"), title=x.get("title"), state=x.get("state"), draft=x.get("draft"), head_sha=(x.get("head") or {}).get("sha"), head_ref=(x.get("head") or {}).get("ref"), base_ref=(x.get("base") or {}).get("ref"),
             mergeable=x.get("mergeable"), mergeable_state=x.get("mergeable_state"), created_at=x.get("created_at"), labels=sorted(labels_of(x)), updated_at=x.get("updated_at"), closed_at=x.get("closed_at"), merged_at=x.get("merged_at"), merge_commit_sha=x.get("merge_commit_sha"), html_url=x.get("html_url"))
    if body: r["body"] = x.get("body") or ""
    return r
def op_pr_list_state(c, repo, n, p):
    """reads2 READ op: payload.state open|closed|all, newest updated first, one request per page (Link header), up to payload.max_pages (default 10 = 1000 PRs) and optional payload.n. Fields: number, title, body, head_sha, base_ref, mergeable_state, updated_at, merged_at, merge_commit_sha.
    NOTE: GitHub's LIST endpoint does not compute mergeable / mergeable_state (they are null here); pr.get returns them. Full rows with bodies go to the store (key prs.<repo>.<state>); the result has the rows without bodies (body_len instead)."""
    st = p["state"]; got, pages, complete, _ = read_pages(c, "repos/%s/pulls?state=%s&sort=updated&direction=desc" % (repo, st), max_pages=int(p.get("max_pages", 10)), limit=None if p.get("since") else p.get("n"), since=p.get("since"))   # since (ISO): page until a row older than it, complete=True when reached back; n is not applied then
    if c.dry: return "done", {}
    rows = [pr_row(x) for x in got]; ms = p.get("merged_since")   # row 2305: payload.merged_since (ISO, state closed, checked in dume_queue) keeps the rows merged at or after it, BEFORE the store and the cut check; a PR not merged has merged_at None and goes
    n_read = len(rows)
    if ms is not None: rows = [r for r in rows if isinstance(r.get("merged_at"), str) and r["merged_at"] >= ms]
    text, trunc = fit_text(rows, [lambda r: dict(r, body=(r["body"] or "")[:500]), pr_slim, pr_min]); key = "prs.%s.%s" % (tag_of(repo), st)
    slimmed = bool(trunc and rows and "body" not in json.loads(text)[0])   # step 2 (pr_slim) dropped the body and the other long fields: said in the result, never silent
    slim = [dict({k: v for k, v in r.items() if k != "body"}, body_len=len(r["body"] or "")) for r in rows]
    cut = len(json.dumps(slim, separators=(",", ":"))) > 700000   # the result message must stay far below the 1 MB NATS limit: the store has all rows
    return "done", dict(state=st, count=len(rows), pages=pages, complete=complete, mergeable_state_note="null in lists: use pr.get", store=key, truncated_bodies=trunc, fields_trimmed=bool(slimmed), trimmed_fields_kept=list(PR_SLIM_KEYS) if slimmed else None, rows_shown=min(len(slim), SHOW_ROWS) if cut else len(slim), result_rows_cut=cut, prs=slim[:SHOW_ROWS] if cut else slim, **({"merged_since": ms, "rows_read": n_read} if ms is not None else {}), _data={key: read_doc(repo, 0, "PR list %s of %s" % (st, repo), text, truncated=trunc)})
def review_summary(c, repo, n):
    """reads4: latest review state per reviewer (GET pulls/N/reviews, paged) and a DERIVED decision. GitHub's own reviewDecision exists only in GraphQL (not used here): this is derived from reviews only, it does not know required-review rules."""
    got, pages, complete, _ = read_pages(c, "repos/%s/pulls/%s/reviews" % (repo, n), max_pages=5)
    last = {}
    for x in sorted(got, key=lambda x: x.get("submitted_at") or ""):
        if x.get("state") in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"): last[(x.get("user") or {}).get("login")] = x["state"]
        elif x.get("state") == "COMMENTED": last.setdefault((x.get("user") or {}).get("login"), "COMMENTED")
    sts = set(last.values()); dec = "CHANGES_REQUESTED" if "CHANGES_REQUESTED" in sts else ("APPROVED" if "APPROVED" in sts else None)
    return dict(reviews_latest=last, review_decision_derived=dec, reviews_complete=complete, review_decision_note="derived from reviews; GitHub reviewDecision (GraphQL) is not read")
def built_by_lines(body):
    """Row 1881 piece d (Jarvis 01-12, Cap/Hawkeye matcher): the RAW trimmed lines of the full PR body that START with 'Built by:' (case-insensitive after trim); lines inside a fenced code block and lines starting with '>' are skipped; [] if none. The collector extracts the name and counts."""
    out, fenced = [], False
    for ln in (body or "").splitlines():
        s = ln.strip()
        if s.startswith("```") or s.startswith("~~~"): fenced = not fenced; continue
        if fenced or s.startswith(">"): continue
        if s.lower().startswith("built by:"): out.append(s)
    return out
def op_pr_get(c, repo, n, p):
    """reads2 READ op: one PR by number (GET pulls/N): the same fields as pr.list plus merged and the computed mergeable / mergeable_state. The body goes to the store (key pr.<repo>.<n>), the result has body_len and the first 300 characters."""
    x = pr_get(c, repo, n)
    if c.dry: return "done", {}
    row = pr_row(x); b = row.pop("body"); row.update(built_by=built_by_lines(b), user_login=(x.get("user") or {}).get("login"), merged=bool(x.get("merged") or x.get("merged_at")), body_len=len(b), body_head=b[:300], store="pr.%s.%s" % (tag_of(repo), n))
    if p.get("reviews"): row.update(review_summary(c, repo, n))
    return "done", dict(pr=row, store=row["store"], _data={row["store"]: read_doc(repo, n, x.get("title") or "", b, head_sha=row["head_sha"], pr_state=row["state"], pr_merged=row["merged"])})
def op_commit_checks(c, repo, n, p):
    """reads2 READ op: check-runs (paged, Link header) and the combined commit status of payload.sha. Nothing is written."""
    sha = p["sha"]; runs, pages, complete, total = read_pages(c, "repos/%s/commits/%s/check-runs" % (repo, sha), key="check_runs", max_pages=int(p.get("max_pages", 5)))
    st = c.read("repos/%s/commits/%s/status?per_page=100" % (repo, sha))
    if c.dry: return "done", {}
    if not isinstance(st, dict): raise Fatal(404, "combined status of %s not returned" % sha[:10])
    cr = [dict(name=x.get("name"), status=x.get("status"), conclusion=x.get("conclusion"), started_at=x.get("started_at"), completed_at=x.get("completed_at"), app=(x.get("app") or {}).get("slug"), details_url=x.get("details_url")) for x in runs]
    ss = [dict(context=x.get("context"), state=x.get("state"), description=x.get("description"), target_url=x.get("target_url"), updated_at=x.get("updated_at")) for x in (st.get("statuses") or [])]
    by = {}
    for x in cr: k = x["conclusion"] or x["status"]; by[k] = by.get(k, 0) + 1
    return "done", dict(sha=sha, check_runs=cr, check_total=total, pages=pages, complete=complete, by_result=by, all_completed=all(x["status"] == "completed" for x in cr) if cr else None,
                        combined_state=st.get("state"), status_total=st.get("total_count"), statuses=ss, statuses_complete=len(ss) >= int(st.get("total_count") or 0))
def op_comments_list(c, repo, n, p):
    """reads2 READ op: ALL comments of issue/PR n, one request per page (Link header), oldest first, optional payload.since. Full list in the store (key comments.<repo>.<n>); the result has the ids and the last 3 (text cut to 300)."""
    got, pages, complete, _ = read_pages(c, "repos/%s/issues/%s/comments%s" % (repo, n, ("?since=" + p["since"]) if p.get("since") else ""), max_pages=int(p.get("max_pages", 10)))
    if c.dry: return "done", {}
    ents = [dict(id=x.get("id"), user=(x.get("user") or {}).get("login"), created_at=x.get("created_at"), updated_at=x.get("updated_at"), body=x.get("body") or "", url=x.get("html_url")) for x in got]; key = "comments.%s.%s" % (tag_of(repo), n)
    cut = lambda b: b if len(b) <= 300 else b[:300] + "...[truncated, full text in store %s]" % key
    return "done", dict(issue=int(n), count=len(ents), pages=pages, complete=complete, store=key, ids=[e["id"] for e in ents][:500], last=[dict(e, body=cut(e["body"])) for e in ents[-3:]], _data={key: read_doc(repo, n, "comments of %s#%s" % (repo, n), "", ents, complete=complete)})
def op_comment_edit(c, repo, n, p):
    """reads2 WRITE op (jarvis, wanda): PATCH issues/comments/<comment id> with payload.body. Reads the comment first: same text = noop. The previous text is kept in the store (key commentprev.<repo>.<id>) before the edit."""
    body = need(p, "body"); cur = c.read("repos/%s/issues/comments/%s" % (repo, n)); prev = ""
    if not c.dry:
        if not isinstance(cur, dict) or cur.get("id") is None: raise Fatal(404, "comment %s not returned (wrong id or repo)" % n)
        prev = cur.get("body") or ""
        if prev == body: return "noop", dict(comment_id=int(n), note="body already equal")
    out = c.write("PATCH", "repos/%s/issues/comments/%s" % (repo, n), {"body": body})
    pk = "commentprev.%s.%s" % (tag_of(repo), n)
    return "done", dict(comment_id=int(n), url=(out or {}).get("html_url"), previous_len=len(prev), previous_sha=hashlib.sha1(prev.encode("utf-8")).hexdigest()[:12], previous_store=pk, _data={pk: read_doc(repo, n, "previous text of comment %s" % n, prev)})
# ---- reads3 (22-11, Wanda; Mac callers): issue.list, release.list, commit.list, pr.search. READ only, one request per page (Link header), full rows in the store, no ledger step.
def phash(p): return hashlib.sha1(Q.canon(p).encode("utf-8")).hexdigest()[:10]
def store_list(repo, key, title, rows, shrink, **extra):
    """rows -> (store doc, truncated). The doc body is the JSON text of the rows (like prs.<repo>.<state>)."""
    text, trunc = fit_text(rows, shrink); return read_doc(repo, 0, title, text, truncated=trunc, **extra), trunc
SHOW_ROWS = 300   # rows kept in the result message; the store has all of them
def issue_row(x): return dict(number=x.get("number"), title=x.get("title"), state=x.get("state"), labels=sorted(labels_of(x)), updated_at=x.get("updated_at"), closed_at=x.get("closed_at"), assignees=[(a or {}).get("login") for a in (x.get("assignees") or [])])
def op_issue_list(c, repo, n, p):
    """reads3 READ op: issues of the repo (pull requests, which the issues endpoint mixes in, are skipped and counted), newest updated first. payload: labels [..], labels_match all (default: GitHub's AND) | any (one paged read per label, merged by number),
    state open (default) | closed | all, max_pages (default 10), n (cap on issues, applied after the PRs are skipped). Full rows in the store (key issues.<repo>.<hash of the payload>)."""
    st = p.get("state", "open"); labs = list(p.get("labels") or []); mode = p.get("labels_match", "all"); mp = int(p.get("max_pages", 10)); lim = p.get("n")
    qs = [labs] if (mode == "all" or len(labs) <= 1) else [[l] for l in labs]; base = "repos/%s/issues?state=%s&sort=updated&direction=desc" % (repo, st)
    seen = {}; prs = set(); pages = 0; complete = True
    for ls in qs:
        got, pg, comp, _ = read_pages(c, base + (("&labels=" + ",".join(urllib.parse.quote(l, safe="") for l in ls)) if ls else ""), max_pages=mp)
        if c.dry: return "done", {}
        pages += pg; complete = complete and comp
        for x in got:
            if x.get("pull_request"): prs.add(x.get("number")); continue
            seen[x.get("number")] = x
    rows = sorted((issue_row(x) for x in seen.values()), key=lambda r: r["updated_at"] or "", reverse=True)
    if lim and len(rows) > lim: rows = rows[:lim]; complete = False
    key = "issues.%s.%s" % (tag_of(repo), phash(p)); doc, trunc = store_list(repo, key, "issue list of %s" % repo, rows, lambda r: dict(number=r["number"], title=(r["title"] or "")[:80], state=r["state"], updated_at=r["updated_at"]))
    return "done", dict(state=st, labels=labs, labels_match=mode if labs else None, count=len(rows), pages=pages, complete=complete, skipped_pull_requests=len(prs), store=key, truncated=trunc, rows_shown=min(len(rows), SHOW_ROWS), issues=rows[:SHOW_ROWS], _data={key: doc})
def op_release_list(c, repo, n, p):
    """reads3 READ op: releases (GET releases), newest first, paged by the Link header, payload.max_pages (default 10), optional payload.n. Store key releases.<repo>."""
    got, pages, complete, _ = read_pages(c, "repos/%s/releases" % repo, max_pages=int(p.get("max_pages", 10)), limit=p.get("n"))
    if c.dry: return "done", {}
    rows = [dict(tag_name=x.get("tag_name"), name=x.get("name"), draft=x.get("draft"), prerelease=x.get("prerelease"), published_at=x.get("published_at"), target_commitish=x.get("target_commitish"), html_url=x.get("html_url")) for x in got]
    key = "releases.%s" % tag_of(repo); doc, trunc = store_list(repo, key, "release list of %s" % repo, rows, lambda r: dict(r, name=(r["name"] or "")[:80]))
    return "done", dict(count=len(rows), pages=pages, complete=complete, store=key, truncated=trunc, rows_shown=min(len(rows), SHOW_ROWS), releases=rows[:SHOW_ROWS], _data={key: doc})
def op_release_assets(c, repo, n, p):
    """D7c READ op (22-11, Wanda; check_release_assets): releases (GET releases) newest first with body and assets (id, name, size, state, digest, created_at). Paged by the Link header, max_pages default 10, optional n. Metadata only: asset BYTES are never fetched. Full rows (body kept) in the store key releaseassets.<repo>; if too big the bodies are cut and truncated says so."""
    got, pages, complete, _ = read_pages(c, "repos/%s/releases" % repo, max_pages=int(p.get("max_pages", 10)), limit=p.get("n"))
    if c.dry: return "done", {}
    rows = [dict(tag_name=x.get("tag_name"), name=x.get("name"), body=x.get("body") or "", draft=x.get("draft"), prerelease=x.get("prerelease"), published_at=x.get("published_at"), created_at=x.get("created_at"),
                 assets=[dict(id=a.get("id"), name=a.get("name"), size=a.get("size"), state=a.get("state"), digest=a.get("digest"), created_at=a.get("created_at")) for a in (x.get("assets") or [])]) for x in got]
    key = "releaseassets.%s" % tag_of(repo); doc, trunc = store_list(repo, key, "release assets of %s" % repo, rows, lambda r: dict(r, body=(r["body"] or "")[:300]))
    return "done", dict(count=len(rows), pages=pages, complete=complete, store=key, truncated=trunc, rows_shown=min(len(rows), SHOW_ROWS), releases=[dict(tag_name=r["tag_name"], assets=[a["name"] for a in r["assets"]]) for r in rows[:SHOW_ROWS]], _data={key: doc})
NOTES_MAX = 200000; UPLOAD_MAX = 500 * 1024 * 1024
def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()
def gh_upload(repo, release_id, name, path):
    """real transport for release.asset_upload: POST the file bytes to uploads.github.com through `gh api --input` (token stays inside gh). -> (status, parsed body). Raises RateLimit / Transient / Fatal like gh_call."""
    url = "https://uploads.github.com/repos/%s/releases/%s/assets?name=%s" % (repo, release_id, urllib.parse.quote(name, safe=""))
    try: t = gh_shared.gh_raw(["-X", "POST", "-H", "Content-Type: application/octet-stream", "--input", path, url], timeout=1800)
    except subprocess.TimeoutExpired: raise Transient("gh upload timeout")
    st = t["status"]; hd = t["headers"]
    try: data = json.loads(t["body_text"]) if t["body_text"].strip() else None
    except Exception: data = None
    msg = ((data or {}).get("message") if isinstance(data, dict) else "") or (t["stderr"] or "")[:160]
    if st in (403, 429) and (hd.get("retry-after") or hd.get("x-ratelimit-remaining") == "0" or "rate limit" in (msg or "").lower()): raise RateLimit(60, "upload limit")
    if st == 0 or st >= 500: raise Transient("HTTP %s %s" % (st, msg[:100]))
    if st >= 400: raise Fatal(st, "HTTP %s %s" % (st, msg[:140]), "POST uploads/releases/%s/assets" % release_id)
    return st, data
def gh_download_sha(repo, asset_id):
    """download-back check: GET the asset bytes (Accept octet-stream, gh follows the redirect) and return (sha256 hex, size). Bytes are hashed in a stream, never stored or printed."""
    p = subprocess.Popen(["gh", "api", "-H", "Accept: application/octet-stream", "repos/%s/releases/assets/%s" % (repo, asset_id)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    h = hashlib.sha256(); n = 0
    for b in iter(lambda: p.stdout.read(1 << 20), b""): h.update(b); n += len(b)
    err = p.stderr.read().decode("utf-8", "replace")[:160]; rc = p.wait()
    if rc != 0: raise Transient("download-back failed: " + err)
    return h.hexdigest(), n
UPLOAD = gh_upload; DOWNLOAD = gh_download_sha   # tests replace these
def op_release_create_draft(c, repo, n, p):
    """24-11 (Wanda) WRITE op: a DRAFT release for an EXISTING tag. draft is always true (never published, never a payload switch); refuses when the tag does not exist; never creates or moves a tag (target_commitish is not sent). Same tag already has a draft = noop with its id."""
    tag = p["tag"]; nf = p["notes_file"]
    if not os.path.isfile(nf) or os.path.getsize(nf) > NOTES_MAX: raise Fatal(400, "notes_file missing or over %d bytes" % NOTES_MAX)
    notes = open(nf, encoding="utf-8").read()
    try: ref = c.read("repos/%s/git/ref/tags/%s" % (repo, urllib.parse.quote(tag, safe="")))
    except Fatal as e:
        if e.status == 404: raise Fatal(404, "tag %s does not exist: Dum-E never creates or moves tags" % tag)
        raise
    if not c.dry and not (isinstance(ref, dict) and ref.get("ref") == "refs/tags/" + tag): raise Fatal(404, "tag %s does not exist: Dum-E never creates or moves tags" % tag)
    got, _, _, _ = read_pages(c, "repos/%s/releases" % repo, max_pages=10, limit=None)
    for x in (got or []):
        if x.get("tag_name") == tag: return "noop", dict(release_id=x.get("id"), tag=tag, draft=bool(x.get("draft")), url=x.get("html_url"), note="a release for this tag already exists; nothing created")
    out = c.write("POST", "repos/%s/releases" % repo, {"tag_name": tag, "name": p["title"], "body": notes, "draft": True, "prerelease": bool(p.get("prerelease"))})
    if c.dry: return "done", {}
    if not out.get("draft"): raise Fatal(500, "GitHub did not return a draft: stop and look (release id %s)" % out.get("id"))
    return "done", dict(release_id=out.get("id"), tag=tag, draft=True, prerelease=bool(out.get("prerelease")), url=out.get("html_url"))
def op_release_asset_upload(c, repo, n, p):
    """24-11 (Wanda) WRITE op: upload one file to a DRAFT release only (a published release is refused). Returns asset id, size, sha256 of the uploaded asset and a download-back check (the bytes read back from GitHub hash to the local sha256). Same name already there with the same size = noop; different = conflict (never replaces or deletes)."""
    rid, path = p["release_id"], p["file"]; name = p.get("name") or os.path.basename(path)
    if not os.path.isfile(path): raise Fatal(400, "file not found on the tower")
    size = os.path.getsize(path)
    if size == 0 or size > UPLOAD_MAX: raise Fatal(400, "file empty or over %d bytes" % UPLOAD_MAX)
    rel = c.read("repos/%s/releases/%s" % (repo, rid))
    if not c.dry:
        if not isinstance(rel, dict) or rel.get("id") != rid: raise Fatal(404, "release %s not found" % rid)
        if rel.get("draft") is not True: raise Fatal(400, "release %s is not a draft: Dum-E uploads to drafts only" % rid)
    local = file_sha256(path)
    for a in ((rel or {}).get("assets") or []):
        if a.get("name") == name:
            if a.get("size") == size and a.get("state") == "uploaded":
                sha, got = DOWNLOAD(repo, a["id"])
                if sha == local: return "noop", dict(asset_id=a["id"], name=name, size=size, sha256=sha, verified_download=True, note="same asset already uploaded")
            raise Conflict("asset %s already on release %s with different content: Dum-E never replaces or deletes assets" % (name, rid))
    if c.dry: c.would.append("UPLOAD %s (%d bytes) to release %s as %s" % (os.path.basename(path), size, rid, name)); return "done", {}
    c.calls += 1; st, out = UPLOAD(repo, rid, name, path)
    if not isinstance(out, dict) or not out.get("id"): raise Fatal(500, "upload gave no asset id")
    if out.get("size") != size: raise Fatal(500, "uploaded size %s differs from local %s: asset %s kept, look at it" % (out.get("size"), size, out.get("id")))
    sha, got = DOWNLOAD(repo, out["id"]); c.calls += 1
    if sha != local or got != size: raise Fatal(500, "download-back digest differs (local %s, back %s): asset %s kept, look at it" % (local[:12], sha[:12], out.get("id")))
    api = str(out.get("digest") or "")
    return "done", dict(asset_id=out["id"], name=name, size=size, sha256=local, api_digest=api or None, api_digest_matches=(api == "sha256:" + local) if api else None, verified_download=True, state=out.get("state"))
def _guard(fn, v):
    try: return fn(v)
    except Q.Invalid as e: raise Fatal(400, "not allowed: " + str(e))
def op_ref_delete(c, repo, n, p):
    """rehearsal cleanup WRITE op: DELETE git/refs/<tags|heads>/rehearsal-X. Only refs/tags/rehearsal-* and refs/heads/rehearsal-* (v* tags, main and every real branch are refused). Reads the ref first; missing = noop."""
    short = _guard(Q.feedtest_ref if repo == Q.READ_ONLY_REPOS["bifrost"] else Q.rehearsal_ref, p.get("ref"))   # row 2315: bifrost-2.0 takes only heads/jarvis-2315-feedtestX
    try: cur = c.read("repos/%s/git/ref/%s" % (repo, short))
    except Fatal as e:
        if e.status != 404: raise
        return "noop", dict(ref="refs/" + short, note="ref does not exist")
    c.write("DELETE", "repos/%s/git/refs/%s" % (repo, short)); return "done", dict(ref="refs/" + short, deleted_sha=((cur or {}).get("object") or {}).get("sha") if isinstance(cur, dict) else None)
def op_release_delete_draft(c, repo, n, p):
    """rehearsal cleanup WRITE op: delete the DRAFT release(s) of tag rehearsal-X (looked up by tag in the releases list). A published release with that tag refuses the whole op; none = noop."""
    tag = _guard(Q.rehearsal_tag, p.get("tag"))
    got, _, _, _ = read_pages(c, "repos/%s/releases" % repo, max_pages=10, limit=None)
    mine = [x for x in (got or []) if x.get("tag_name") == tag]
    if c.dry: return "done", {}
    if not mine: return "noop", dict(tag=tag, note="no release with this tag")
    if any(x.get("draft") is not True for x in mine): raise Fatal(400, "release for tag %s is not a draft (published): Dum-E deletes drafts only" % tag)
    ids = []
    for x in mine:
        rid = x.get("id"); cur = c.read("repos/%s/releases/%s" % (repo, rid))   # re-read just before the delete: it may have been published meanwhile
        if not (isinstance(cur, dict) and cur.get("draft") is True and cur.get("tag_name") == tag): raise Fatal(400, "release %s is not a draft any more: nothing deleted" % rid)
        c.write("DELETE", "repos/%s/releases/%s" % (repo, rid)); ids.append(rid)
    return "done", dict(tag=tag, release_ids=ids)
ARTIFACT_DIR = os.environ.get("DUME_ARTIFACT_DIR") or os.path.join(os.path.expanduser("~"), "wo", "state", "artifacts")   # consumer config; the caller never supplies a path
ARTIFACT_MAX = 500 * 1024 * 1024
def gh_artifact_download(repo, artifact_id, dest):
    """real transport: GET actions/artifacts/<id>/zip (gh follows the redirect) streamed to dest, hashed on the way. -> (sha256 hex, size)."""
    pr = subprocess.Popen(["gh", "api", "repos/%s/actions/artifacts/%s/zip" % (repo, artifact_id)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    h = hashlib.sha256(); n = 0
    with open(dest, "wb") as f:
        for b in iter(lambda: pr.stdout.read(1 << 20), b""):
            n += len(b); h.update(b); f.write(b)
            if n > ARTIFACT_MAX: pr.kill(); raise Fatal(400, "artifact over %d bytes" % ARTIFACT_MAX)
    err = pr.stderr.read().decode("utf-8", "replace")[:160]
    if pr.wait() != 0: raise Transient("artifact download failed: " + err)
    return h.hexdigest(), n
ARTIFACT_DL = gh_artifact_download   # tests replace this
def op_run_artifact_download(c, repo, n, p):
    """READ op (GitHub is only read): list the artifacts of run n, download the one named payload.name into ARTIFACT_DIR as run<id>-<name>.zip. Returns file name, size, sha256. Expired = refused; the directory is not caller-controlled."""
    name = _guard(Q.artifact_name, p.get("name")); rid = int(n)
    d = c.read("repos/%s/actions/runs/%d/artifacts?per_page=100&name=%s" % (repo, rid, urllib.parse.quote(name, safe="")))
    if c.dry: c.would.append("DOWNLOAD artifact %s of run %s to %s" % (name, rid, ARTIFACT_DIR)); return "done", {}
    if not isinstance(d, dict): raise Fatal(404, "no artifact list returned for run %s" % rid)
    a = next((x for x in (d.get("artifacts") or []) if x.get("name") == name), None)
    if not a: raise Fatal(404, "run %s has no artifact named %s" % (rid, name))
    if a.get("expired"): raise Fatal(400, "artifact %s of run %s has expired" % (name, rid))
    os.makedirs(ARTIFACT_DIR, exist_ok=True); fn = "run%d-%s.zip" % (rid, name); dest = os.path.join(ARTIFACT_DIR, fn); tmp = dest + ".part"
    try:
        c.calls += 1; sha, size = ARTIFACT_DL(repo, a["id"], tmp)
        if a.get("size_in_bytes") is not None and size != a["size_in_bytes"]: raise Fatal(500, "downloaded %d bytes, GitHub lists %s: file removed" % (size, a["size_in_bytes"]))
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp): os.remove(tmp)
    return "done", dict(file=fn, dir=ARTIFACT_DIR, size=size, sha256=sha, artifact_id=a["id"], run=rid)
def op_commit_list(c, repo, n, p):
    """reads3 READ op: commits of payload.ref (default: the default branch) with optional since / until (ISO) and path. Rows: sha, date, author (login only, never an email), message (first line). Paged by the Link header, max_pages default 10, optional n. Store key commits.<repo>.<hash>."""
    q = [(k, p[k]) for k in ("ref", "since", "until", "path") if p.get(k)]; qs = "&".join(("sha" if k == "ref" else k) + "=" + urllib.parse.quote(str(v), safe="") for k, v in q)
    got, pages, complete, _ = read_pages(c, "repos/%s/commits%s" % (repo, ("?" + qs) if qs else ""), max_pages=int(p.get("max_pages", 10)), limit=p.get("n"))
    if c.dry: return "done", {}
    rows = [dict(sha=x.get("sha"), date=((x.get("commit") or {}).get("author") or {}).get("date"), author=(x.get("author") or {}).get("login"), message=((x.get("commit") or {}).get("message") or "").split("\n", 1)[0]) for x in got]
    key = "commits.%s.%s" % (tag_of(repo), phash(p)); doc, trunc = store_list(repo, key, "commit list of %s" % repo, rows, lambda r: dict(r, message=(r["message"] or "")[:80]))
    return "done", dict(ref=p.get("ref"), count=len(rows), pages=pages, complete=complete, store=key, truncated=trunc, rows_shown=min(len(rows), SHOW_ROWS), commits=rows[:SHOW_ROWS], _data={key: doc})
def op_pr_search(c, repo, n, p):
    """reads3 READ op: PR search by text in title/body through the search API (GET search/issues, repo-scoped, is:pr in:title,body), payload.state open|closed|all, payload.merged true (is:merged) | false (is:unmerged), payload.n, max_pages 1-10 (the API stops at 1000 results; total_count is returned).
    Rows have the pr.list state form fields; the search API does not return head_sha, base_ref, mergeable_state or merge_commit_sha: those are null (use pr.get). Store key prsearch.<repo>.<hash>."""
    q = "%s repo:%s is:pr in:title,body" % (p["query"].strip(), repo)
    if p.get("state") in ("open", "closed"): q += " is:" + p["state"]
    if p.get("merged") is True: q += " is:merged"
    elif p.get("merged") is False: q += " is:unmerged"
    got, pages, complete, total = read_pages(c, "search/issues?q=%s&sort=updated&order=desc" % urllib.parse.quote(q, safe=""), key="items", max_pages=min(int(p.get("max_pages", 10)), 10), limit=p.get("n"))
    if c.dry: return "done", {}
    if total is not None and total > len(got): complete = False
    rows = [dict(number=x.get("number"), title=x.get("title"), state=x.get("state"), draft=x.get("draft"), head_sha=None, head_ref=None, base_ref=None, mergeable=None, mergeable_state=None, updated_at=x.get("updated_at"),
                 merged_at=(x.get("pull_request") or {}).get("merged_at"), merge_commit_sha=None, html_url=x.get("html_url"), body=x.get("body") or "") for x in got]
    key = "prsearch.%s.%s" % (tag_of(repo), phash(p)); doc, trunc = store_list(repo, key, "PR search of %s" % repo, rows, lambda r: dict(r, body=(r["body"] or "")[:500]))
    slim = [dict({k: v for k, v in r.items() if k != "body"}, body_len=len(r["body"] or "")) for r in rows]
    return "done", dict(query=p["query"], state=p.get("state"), merged=p.get("merged"), count=len(rows), total_count=total, pages=pages, complete=complete, note="head_sha, base_ref, mergeable_state, merge_commit_sha are null in search results: use pr.get", store=key, truncated_bodies=trunc, rows_shown=min(len(slim), SHOW_ROWS), prs=slim[:SHOW_ROWS], _data={key: doc})
# ---- reads4 (22-11, Wanda): issue.timeline, repo.get, commit.get. READ only.
def timeline_row(x):
    r = dict(event=x.get("event"), created_at=x.get("created_at") or x.get("submitted_at"), actor=((x.get("actor") or x.get("user") or {}).get("login")))
    src = ((x.get("source") or {}).get("issue")) or None
    if x.get("event") == "cross-referenced" and src: r.update(source_number=src.get("number"), source_type="pr" if src.get("pull_request") else "issue", source_state=src.get("state"), source_merged=bool((src.get("pull_request") or {}).get("merged_at")), source_repo=(src.get("repository") or {}).get("full_name"), source_title=(src.get("title") or "")[:100])
    if x.get("label"): r["label"] = (x["label"] or {}).get("name")
    if x.get("commit_id"): r["commit_id"] = x["commit_id"]
    if x.get("event") in ("commented", "reviewed"): r["id"] = x.get("id")
    return r
def op_issue_timeline(c, repo, n, p):
    """reads4 READ op: timeline events of issue/PR n (GET issues/N/timeline), paged by the Link header, max_pages default 10, optional n. Cross-reference events carry source_number, source_type (pr|issue), source_state, source_merged, source_repo. Store key timeline.<repo>.<n>."""
    got, pages, complete, _ = read_pages(c, "repos/%s/issues/%s/timeline" % (repo, n), max_pages=int(p.get("max_pages", 10)), limit=p.get("n"))
    if c.dry: return "done", {}
    rows = [timeline_row(x) for x in got]; key = "timeline.%s.%s" % (tag_of(repo), n); doc, trunc = store_list(repo, key, "timeline of %s#%s" % (repo, n), rows, lambda r: {k: r[k] for k in r if k != "source_title"})
    by = {}
    for r in rows: by[r["event"]] = by.get(r["event"], 0) + 1
    xr = [r for r in rows if r["event"] == "cross-referenced"]
    return "done", dict(issue=int(n), count=len(rows), pages=pages, complete=complete, by_event=by, store=key, truncated=trunc, cross_references=xr[:SHOW_ROWS], rows_shown=min(len(rows), SHOW_ROWS), events=rows[:SHOW_ROWS], _data={key: doc})
def op_repo_get(c, repo, n, p):
    """reads4 READ op: GET repos/<repo>: name, private, default_branch, archived, visibility."""
    x = c.read("repos/%s" % repo)
    if c.dry: return "done", {}
    if not isinstance(x, dict) or "name" not in x: raise Fatal(404, "repo %s not returned" % repo)
    return "done", dict(name=x.get("name"), full_name=x.get("full_name"), private=x.get("private"), default_branch=x.get("default_branch"), archived=x.get("archived"), visibility=x.get("visibility") or ("private" if x.get("private") else "public"))
def op_commit_get(c, repo, n, p):
    """reads4 READ op: GET commits/<payload.ref> (tag, branch or sha): sha, date, author (login only, never an email), message (first line)."""
    x = c.read("repos/%s/commits/%s" % (repo, urllib.parse.quote(p["ref"], safe="/")))
    if c.dry: return "done", {}
    if not isinstance(x, dict) or not x.get("sha"): raise Fatal(404, "commit %s not returned" % p["ref"])
    cm = x.get("commit") or {}
    return "done", dict(ref=p["ref"], sha=x["sha"], date=(cm.get("author") or {}).get("date"), committer_date=(cm.get("committer") or {}).get("date"), author=(x.get("author") or {}).get("login"), message=(cm.get("message") or "").split("\n", 1)[0], parents=[q.get("sha") for q in (x.get("parents") or []) if q.get("sha")])   # 23-11 Wanda: parents so the stage 7 gate can check a merge-only head (Rule 20)
def is_coderabbit(x): return "coderabbitai" in str((x.get("user") or {}).get("login") or "").lower()
def op_pr_reviews_get(c, repo, n, p):
    """READ op (22-11): reviews + inline review comments + issue comments of PR n, only author coderabbitai[bot]. Full entries go to the ISSUEBODY store (key prreviews.<n>, field comments); the result is a summary. Nothing is written."""
    ents = []
    for kind, path, tcol in (("review", "repos/%s/pulls/%s/reviews" % (repo, n), "submitted_at"), ("inline", "repos/%s/pulls/%s/comments" % (repo, n), "created_at"), ("issue", "repos/%s/issues/%s/comments" % (repo, n), "created_at")):
        for x in get_paged(c, path):
            if is_coderabbit(x): ents.append(dict(kind=kind, id=x.get("id"), user=(x.get("user") or {}).get("login"), path=x.get("path"), line=x.get("line") or x.get("original_line"), body=x.get("body") or "", created_at=x.get(tcol) or x.get("created_at"), state=x.get("state")))
    doc = dict(row=int(n), repo=repo, title="coderabbit reviews of PR %s" % n, state="read", labels=[], body="", comments=ents, body_sha=hashlib.sha1(json.dumps(ents, sort_keys=True).encode("utf-8")).hexdigest(), fetched_at=int(time.time()))
    cut = lambda b: b if len(b) <= 600 else b[:600] + "...[truncated, full text in store prreviews.%s]" % n
    skipped = any("review skipped" in e["body"].lower() or "review failed" in e["body"].lower() for e in ents)
    return "done", dict(pr=int(n), coderabbit_entries=len(ents), reviews=sum(e["kind"] == "review" for e in ents), inline=sum(e["kind"] == "inline" for e in ents), issue_comments=sum(e["kind"] == "issue" for e in ents),
                        states=sorted({e["state"] for e in ents if e["state"]}), skipped=skipped, store="prreviews.%s" % n, sample=[dict(e, body=cut(e["body"])) for e in ents[:3]], _data={"prreviews.%s" % n: doc})
PROJ_MAX_PAGES = 100   # loop guard only (100 items per page = 10000 items); a project that big is reported as failed, never cut short
def proj_val(v):
    """text of one REST Projects v2 field value: str, {name: str|{raw}}, {title: str|{raw}}, number, or ''. Never guesses: an unknown shape gives ''."""
    if isinstance(v, dict):
        n = v.get("name", v.get("title"))
        if isinstance(n, dict): n = n.get("raw") or n.get("text")
        return n or ""
    return v if isinstance(v, (str, int, float)) and not isinstance(v, bool) else ""
def events_call(path, etag=None):
    """28-11 events.list transport: the shared gh_shared.gh_raw (same one as gh_call) with an optional If-None-Match. -> (status, headers, parsed body|None). 200 and 304 are returned; every other answer raises like gh_call (RateLimit / Transient / Fatal). No sleeps."""
    try: t = gh_shared.gh_raw((["-H", "If-None-Match: " + etag] if etag else []) + ["-X", "GET", path], timeout=120)
    except subprocess.TimeoutExpired: raise Transient("gh timeout")
    st, hd = t["status"], t["headers"]
    if st == 304: return 304, hd, None
    try: data = json.loads(t["body_text"]) if t["body_text"].strip() else None
    except Exception: data = None
    msg = ((data or {}).get("message") if isinstance(data, dict) else "") or (t["stderr"] or "")[:160]
    if st in (403, 429):
        if hd.get("retry-after"): raise RateLimit(int(hd["retry-after"]) + 1, "retry-after")
        if hd.get("x-ratelimit-remaining") == "0": raise RateLimit(int(hd.get("x-ratelimit-reset", time.time() + 60)) - time.time() + 1, "limit 0")
        if st == 429 or "rate limit" in (msg or "").lower() or "abuse" in (msg or "").lower(): raise RateLimit(60, "rate limited: " + (msg or "")[:60])
    if st == 0 or st >= 500: raise Transient("HTTP %s %s" % (st, msg[:100]))
    if st >= 400: raise Fatal(st, "HTTP %s %s" % (st, msg[:140]), "GET %s" % path.split("?")[0][:150])
    return st, hd, data
def _slim_event(e):
    if not isinstance(e, dict): return e
    pl = dict(e.get("payload") or {})
    if isinstance(pl.get("commits"), list): pl["commits"] = [{"sha": (x or {}).get("sha"), "message": str((x or {}).get("message") or "")[:100]} for x in pl["commits"][:20]]
    for k in ("pull_request", "issue", "comment", "release"):
        if isinstance(pl.get(k), dict): pl[k] = {kk: (vv[:300] if isinstance(vv, str) else vv) for kk, vv in pl[k].items() if not isinstance(vv, (dict, list)) or kk in ("labels",)}
    return dict(e, payload=pl)
def op_events_list(c, repo, n, p):
    """28-11 READ op events.list (Cap's poller): ONE page of GET repos/<payload.repo>/events?per_page=<payload.per_page, 1-100, default 30>&page=N with optional If-None-Match (payload.etag). Nothing is written.
    Result: status 200|304, etag (new one; on 304 the one sent), poll_interval (X-Poll-Interval header, else 60), per_page (as used), items (raw event objects; [] on 304), next_page (N+1 when the Link header has rel="next", else null). An error is a failed result, never a guessed 304."""
    page = p.get("page", 1); sent = p.get("etag"); per = p.get("per_page", 30)
    if not isinstance(per, int) or isinstance(per, bool) or not 1 <= per <= 100: raise Fatal(400, "events.list: payload.per_page must be an integer 1-100", "GET repos/%s/events" % p.get("repo"))
    if c.dry: return "done", {}
    c.calls += 1
    st, hd, data = events_call("repos/%s/events?per_page=%d&page=%d" % (p["repo"], per, page), sent)
    hd = {str(k).lower(): v for k, v in (hd or {}).items()}
    try: poll = int(hd.get("x-poll-interval"))
    except (TypeError, ValueError): poll = 60
    if st == 304:
        if not sent: raise Fatal(502, "events.list: HTTP 304 without a sent etag", "GET repos/%s/events" % p["repo"])
        return "done", dict(status=304, etag=sent, poll_interval=poll, per_page=per, items=[], next_page=None)
    if st != 200 or not isinstance(data, list): raise Fatal(502, "events.list: unexpected answer (HTTP %s, %s)" % (st, type(data).__name__), "GET repos/%s/events" % p["repo"])
    nxt = page + 1 if re.search(r'rel="next"', hd.get("link") or "") else None
    out = dict(status=200, etag=hd.get("etag") or "", poll_interval=poll, per_page=per, items=data, next_page=nxt)
    if len(json.dumps(out, separators=(",", ":"))) > 600000:   # slim first (commits to sha, long text cut), 413 only if still too big
        out["items"] = [_slim_event(x) for x in data]; out["slimmed"] = True
    if len(json.dumps(out, separators=(",", ":"))) > 600000: raise Fatal(413, "events.list: 413 page too large for one reply (over 600000 bytes): not checked", "GET repos/%s/events" % p["repo"])   # 28-11: a reply over the 1 MB NATS limit crashed put_result and stalled the queue
    return "done", out
def op_refs_list(c, repo, n, p):
    """28-11 READ op refs.list: GET repos/<repo>/git/matching-refs/<payload.prefix>?per_page=100 through the one transport. Nothing is written.
    Result: refs [{ref, sha}] (sha = object.sha; first 100 only), count, truncated (more than 100 existed), complete (= not truncated). An EMPTY list is a normal answer (done, count 0: the ref does not exist). An error is a failed result, never a guessed empty list."""
    got = c.read("repos/%s/git/matching-refs/%s?per_page=100" % (repo, p["prefix"]))
    if c.dry: return "done", {}
    if not isinstance(got, list): raise Fatal(502, "refs.list: unexpected answer (%s), not checked" % type(got).__name__, "GET repos/%s/git/matching-refs" % repo)
    more = bool(re.search(r'rel="next"', getattr(c.call, "link", None) or ""))
    rows = [dict(ref=x.get("ref"), sha=(x.get("object") or {}).get("sha")) for x in got if isinstance(x, dict)]
    trunc = len(rows) > 100 or more
    out = dict(refs=rows[:100], count=len(rows[:100]), truncated=trunc, complete=not trunc)
    if len(json.dumps(out, separators=(",", ":"))) > 600000: raise Fatal(413, "refs.list: reply too large (over 600000 bytes): not checked", "GET repos/%s/git/matching-refs" % repo)
    return "done", out
def op_project_items_list(c, repo, n, p):
    """D7 READ op (22-11, Alan one door): items of project #N (payload.project, default 3) of the repo owner with ALL fields, 100 per page by the Link cursor. Nothing is written.
    GET users/<owner>/projectsV2/<N>/fields, then GET .../items?per_page=100&fields[]=<id>...&after=<cursor>. The full list (shape of `gh project item-list --format json`: id, status, release, state, holds, content{number,type,repository,title,url}) goes to the ISSUEBODY store
    (key project.items.<N>, field body = JSON text); the result is a summary. A page that cannot be paged (no Link header from the transport) or a project that does not answer = failed, nothing guessed."""
    o = repo.partition("/")[0]; proj = int(p.get("project", 3))
    fl = c.read("users/%s/projectsV2/%d/fields?per_page=100" % (o, proj))
    if c.dry: return "done", {}
    if not isinstance(fl, list) or not fl: raise Fatal(404, "project %d: no fields returned" % proj)
    fields = {str(f["name"]): dict(id=f.get("id"), type=f.get("data_type"), options={str(x.get("name") if not isinstance(x.get("name"), dict) else (x["name"].get("raw") or "")): x.get("id") for x in (f.get("options") or [])}) for f in fl if f.get("name") and f.get("id") is not None}
    q = "&".join("fields[]=%s" % f["id"] for f in fields.values()); items = []; pages = 0; after = None
    while True:
        got = c.read("users/%s/projectsV2/%d/items?per_page=100&%s%s" % (o, proj, q, ("&after=" + after) if after else "")); pages += 1
        if not isinstance(got, list): raise Fatal(404, "project %d: items page %d not returned" % (proj, pages))
        items += got
        link = getattr(c.call, "link", None)
        m = re.search(r'<[^>]*[?&]after=([^&>]+)[^>]*>;\s*rel="next"', link or "")
        if not m:
            if len(got) >= 100 and link is None: raise Fatal(500, "project %d: a full page and the transport gives no Link header, cannot page" % proj)
            break
        after = m.group(1)
        if pages >= PROJ_MAX_PAGES: raise Fatal(500, "project %d: more than %d pages" % (proj, PROJ_MAX_PAGES))
    out = []
    for it in items:
        ct = it.get("content") or {}; url = str(ct.get("html_url") or ct.get("url") or ""); ctype = it.get("content_type") or ct.get("type") or ("PullRequest" if "/pull/" in url else "Issue" if "/issues/" in url else None)   # the REST item has no content_type here: taken from the url
        row = {"id": it.get("node_id") or str(it.get("id")), "item_id": it.get("id"), "type": ctype, "content": {}}
        if ct:
            ru = str(ct.get("repository_url") or ""); row["content"] = dict(number=ct.get("number"), type=ctype, title=ct.get("title"), url=ct.get("html_url") or ct.get("url"), state=ct.get("state"),
                                                                              repository=("/".join(ru.rstrip("/").split("/")[-2:]) if ru else None))
        for fv in it.get("fields") or []:
            if fv.get("name"): k = str(fv["name"]).lower(); row[("field_" + k) if k in ("id", "item_id", "type", "content") else k] = proj_val(fv.get("value"))   # a project field named like one of our keys is kept as field_<name>
        out.append(row)
    text = json.dumps(out, separators=(",", ":")); stat = sum(1 for r in out if r.get("status"))
    doc = dict(row=proj, repo=repo, title="project %d items" % proj, state="read", labels=[], body=text, comments=[], body_sha=hashlib.sha1(text.encode("utf-8")).hexdigest(), fetched_at=int(time.time()), project=proj, count=len(out), fields=fields)
    return "done", dict(project=proj, count=len(out), with_status=stat, pages=pages, fields=sorted(fields), store="project.items.%d" % proj, fetched_at=doc["fetched_at"], sample=[{k: v for k, v in r.items() if k != "content"} | dict(number=r["content"].get("number")) for r in out[:3]], _data={"project.items.%d" % proj: doc})
PREV = Q.ST + "/dume-ruleset-prev.json"   # previous required-check lists, keyed by the request key: the restore source (payload.restore_key)
def prev_load():
    try:
        with open(PREV) as f: return json.load(f)
    except Exception: return {}
def prev_save_once(key, rec):
    """store the value BEFORE the write; a redelivery of the same key never overwrites it (it would then hold the already-new list)."""
    d = prev_load()
    if key in d: return False
    d[key] = rec
    with open(PREV + ".tmp", "w") as f: json.dump(d, f, indent=1)
    os.replace(PREV + ".tmp", PREV); return True
def rs_rule(rs):
    for x in (rs or {}).get("rules") or []:
        if x.get("type") == "required_status_checks": return x
    return None
def rs_checks(rule): return list(((rule or {}).get("parameters") or {}).get("required_status_checks") or [])
def rs_names(rule): return [x.get("context") for x in rs_checks(rule)]
def rs_refs(rs):
    r = ((rs.get("conditions") or {}).get("ref_name") or {}); return dict(include=r.get("include") or [], exclude=r.get("exclude") or [])
def rs_summary(rs):
    rule = rs_rule(rs); par = (rule or {}).get("parameters") or {}
    return dict(id=rs.get("id"), name=rs.get("name"), target=rs.get("target"), enforcement=rs.get("enforcement"), refs=rs_refs(rs), rule_types=sorted({x.get("type") for x in rs.get("rules") or []}),
                required_checks=rs_names(rule) if rule else None, check_sources=[x.get("integration_id") for x in rs_checks(rule)] if rule else None,
                strict=par.get("strict_required_status_checks_policy"), do_not_enforce_on_create=par.get("do_not_enforce_on_create"), bypass_actors=len(rs.get("bypass_actors") or []), updated_at=rs.get("updated_at"))
def op_ruleset_get(c, repo, n, p):
    """READ op (22-11): GET /repos/{repo}/rulesets (+ each ruleset), the effective rules per branch (GET rules/branches/<b>) and the classic branch protection of each branch. Nothing is written."""
    lst = c.read("repos/%s/rulesets?per_page=100&includes_parents=false" % repo)
    if not c.dry and not isinstance(lst, list): raise Fatal(404, "no ruleset list returned")
    sets = []
    for x in lst or []:
        rs = c.read("repos/%s/rulesets/%s" % (repo, x.get("id")))
        if isinstance(rs, dict): sets.append(rs_summary(rs))
    br = {}
    for b in p.get("branches") or ["main"]:
        q = urllib.parse.quote(b, safe="")
        eff = c.read("repos/%s/rules/branches/%s" % (repo, q)); d = dict(effective_required_checks=[dict(ruleset_id=x.get("ruleset_id"), checks=rs_names(x)) for x in (eff if isinstance(eff, list) else []) if x.get("type") == "required_status_checks"], effective_rule_types=sorted({x.get("type") for x in (eff if isinstance(eff, list) else [])}))
        try:
            pr = c.read("repos/%s/branches/%s/protection" % (repo, q)); rsc = (pr or {}).get("required_status_checks") if isinstance(pr, dict) else None
            d["classic_protection"] = None if pr is None else dict(required_checks=[x.get("context") for x in (rsc or {}).get("checks") or []] or (rsc or {}).get("contexts") or [], strict=(rsc or {}).get("strict"))
        except Fatal as e: d["classic_protection"] = "none (%s)" % str(e)[:60]
        br[b] = d
    return "done", dict(rulesets=sets, branches=br)
def op_commit_files(c, repo, n, p):
    """WRITE op (24-11): one commit of allow-listed files on a NEW release-vX.Y.Z branch (Git Data API: blobs, tree on the base commit's tree, commit with the base as only parent, then ref). Refuses when the ref exists (conflict); never touches main or an existing ref; a failure before the ref step leaves only unreferenced objects."""
    import base64
    try: Q.validate_commit_files(dict(repo=repo), p)
    except Q.Invalid as e: raise Fatal(400, str(e))
    sha, br = p["base_sha"], p["branch"]
    mf = p["message_file"]
    if not os.path.isfile(mf) or os.path.getsize(mf) > 20000: raise Fatal(400, "message_file missing or over 20000 bytes")
    msg = open(mf, encoding="utf-8").read().strip()
    if not msg or re.search(r"co-authored-by|signed-off-by|@\w", msg, re.I): raise Fatal(400, "commit message empty or holds names (Co-Authored-By, Signed-off-by, @name)")
    blobs = []
    for rp, src in sorted(p["files"].items()):
        if not os.path.isfile(src) or os.path.islink(src): raise Fatal(400, "source for %s not found (or a symlink)" % rp)
        if os.path.getsize(src) > Q.CF_MAX_BYTES: raise Fatal(400, "source for %s over %d bytes" % (rp, Q.CF_MAX_BYTES))
        blobs.append((rp, open(src, "rb").read()))
    ref = "heads/" + br
    try: cur = c.read("repos/%s/git/ref/%s" % (repo, ref))
    except Fatal as e:
        if e.status != 404: raise
        cur = None
    cur_sha = str((cur if isinstance(cur, dict) else {}).get("object", {}).get("sha") or "")
    upd = p.get("update") is True   # 24-11 --update: NON-FORCE fast-forward of an existing release-vX.Y.Z branch, only when its head is base_sha
    if cur and not c.dry and not upd: raise Conflict("refs/%s already exists at %s: Dum-E never moves or overwrites a ref (use update for a fast-forward from its head)" % (ref, cur_sha[:10]))
    if upd and not c.dry:
        if not cur: raise Conflict("refs/%s does not exist: update needs an existing branch" % ref)
        if cur_sha != sha: raise Conflict("refs/%s is at %s, not at base_sha %s: no update" % (ref, cur_sha[:10], sha[:10]))
    base = c.read("repos/%s/git/commits/%s" % (repo, sha))
    tree_sha = ((base or {}).get("tree") or {}).get("sha") if isinstance(base, dict) else None
    if not c.dry and not tree_sha: raise Fatal(404, "base commit %s not found" % sha[:10])
    entries = []
    for rp, data in blobs:
        b = c.write("POST", "repos/%s/git/blobs" % repo, {"content": base64.b64encode(data).decode(), "encoding": "base64"})
        if not c.dry and not b.get("sha"): raise Fatal(500, "blob for %s: no sha returned" % rp)
        entries.append({"path": rp, "mode": "100644", "type": "blob", "sha": b.get("sha")})
    t = c.write("POST", "repos/%s/git/trees" % repo, {"base_tree": tree_sha, "tree": entries})
    if not c.dry and not t.get("sha"): raise Fatal(500, "tree: no sha returned")
    cm = c.write("POST", "repos/%s/git/commits" % repo, {"message": msg, "tree": t.get("sha"), "parents": [sha]})
    if not c.dry and not cm.get("sha"): raise Fatal(500, "commit: no sha returned")
    if upd: c.write("PATCH", "repos/%s/git/refs/%s" % (repo, ref), {"sha": cm.get("sha"), "force": False})
    else: c.write("POST", "repos/%s/git/refs" % repo, {"ref": "refs/" + ref, "sha": cm.get("sha")})
    return "done", dict(commit_sha=cm.get("sha"), branch=br, ref="refs/" + ref, parent=sha, tree=t.get("sha"), files=sorted(p["files"]))
def op_app_get(c, repo, n, p):
    """READ op (24-11): GET apps/<slug> (public endpoint). Returns id, slug, name, owner login only; nothing is written."""
    slug = p.get("slug")
    if not isinstance(slug, str) or not re.fullmatch(r"[a-z0-9-]{1,40}", slug): raise Fatal(400, "payload.slug invalid")
    x = c.read("apps/%s" % slug)
    if c.dry: return "done", {}
    if not isinstance(x, dict) or "id" not in x: raise Fatal(404, "app %s not returned" % slug)
    return "done", dict(id=x.get("id"), slug=x.get("slug"), name=x.get("name"), owner=(x.get("owner") or {}).get("login"))
def op_ruleset_raw(c, repo, n, p):
    """READ op (24-11): the FULL ruleset JSON (GET only): bypass_actors, conditions, every rule with its parameters. payload.ruleset_id = one ruleset, else all of the repo. Nothing is written."""
    if p.get("ruleset_id"): ids = [p["ruleset_id"]]
    else:
        lst = c.read("repos/%s/rulesets?per_page=100&includes_parents=false" % repo)
        if not c.dry and not isinstance(lst, list): raise Fatal(404, "no ruleset list returned")
        ids = [x.get("id") for x in lst or []]
    sets = []
    for i in ids:
        rs = c.read("repos/%s/rulesets/%s" % (repo, i))
        if not c.dry and not isinstance(rs, dict): raise Fatal(404, "ruleset %s not returned" % i)
        if isinstance(rs, dict): sets.append(rs)
    return "done", dict(rulesets=sets)
def op_ruleset_update(c, repo, n, p, req):
    """22-11: edit the required status checks of ONE ruleset. Reads the ruleset, computes the new list (set | add/remove | restore_key), PUTs only {rules} (every other field of the ruleset is untouched), re-checks the answer.
    payload.dry_run = true: reads live, computes, writes NOTHING (status dry_run, detail.would_change). The previous list is stored (state/dume-ruleset-prev.json, key = request key) BEFORE the write; restore = a new request with payload.restore_key = that key."""
    why = str(req.get("reason") or "").strip()
    if len(why) < 8: raise Fatal(400, "a stated reason is required")
    rec = None
    if p.get("restore_key"):
        rec = prev_load().get(p["restore_key"])
        if not rec: raise Fatal(404, "no stored previous value for key %s" % p["restore_key"])
        if rec.get("repo") != repo: raise Fatal(400, "stored value belongs to another repo")
    rid = p.get("ruleset_id") or (rec or {}).get("ruleset_id")
    if not rid:
        lst = c.read("repos/%s/rulesets?per_page=100&includes_parents=false" % repo)
        if c.dry: lst = []
        if not isinstance(lst, list): raise Fatal(404, "no ruleset list returned")
        cand = []
        for x in lst:
            if p.get("ruleset_name") and x.get("name") != p["ruleset_name"]: continue
            rs = c.read("repos/%s/rulesets/%s" % (repo, x.get("id")))
            if isinstance(rs, dict) and rs_rule(rs) and rs.get("target") == "branch" and (p.get("ruleset_name") or any(i in ("~DEFAULT_BRANCH", "refs/heads/main", "~ALL") for i in rs_refs(rs)["include"])): cand.append(rs)
        if len(cand) != 1 and not c.dry: raise Fatal(400, "%d candidate rulesets with required checks (%s): give payload.ruleset_id" % (len(cand), ", ".join("%s=%s" % (x.get("id"), x.get("name")) for x in cand)))
        rid = cand[0]["id"] if cand else "<id>"
    rs = c.read("repos/%s/rulesets/%s" % (repo, rid))
    if c.dry: rs = rs or {"rules": []}
    if not isinstance(rs, dict): raise Fatal(404, "ruleset %s not returned" % rid)
    rule = rs_rule(rs)
    if not rule and not c.dry: raise Fatal(400, "ruleset %s has no required_status_checks rule (adding the rule is not supported)" % rid)
    cur = rs_checks(rule); cn = [x.get("context") for x in cur]
    if rec: new = list(rec["checks"])
    elif p.get("set") is not None:
        byname = {x.get("context"): x for x in cur}; new = [byname.get(nm) or dict(context=nm) for nm in p["set"]]
    else:
        rm = set(p.get("remove") or []); new = [x for x in cur if x.get("context") not in rm]
        new += [dict(context=nm) for nm in (p.get("add") or []) if nm not in cn]
    nn = [x.get("context") for x in new]
    removed = [x for x in cn if x not in nn]; added = [x for x in nn if x not in cn]; absent = [x for x in (p.get("remove") or []) if x not in cn]
    det = dict(ruleset_id=rid, ruleset_name=rs.get("name"), refs=rs_refs(rs) if not c.dry else None, previous=cn, new=nn, removed=removed, added=added, remove_not_present=absent, restore_with="payload.restore_key=%s" % req["key"])
    det["audit"] = dict(ruleset_id=rid, removed=removed, added=added, reason=why[:120], dry_run=bool(p.get("dry_run")))
    if not nn and not c.dry: raise Fatal(400, "refused: the result would have no required checks at all (use the GitHub settings page to switch the rule off)")
    if p.get("dry_run") and not c.dry: det["would_change"] = bool(nn != cn); det["note"] = "dry_run requested: ruleset read live, nothing written"; return "dry_run", det
    if not c.dry and nn == cn: return "noop", det
    if not c.dry: prev_save_once(req["key"], dict(repo=repo, ruleset_id=rid, checks=cur, names=cn, at=now(), requester=req["requester"], reason=why[:200]))
    rules = [dict(x, parameters=dict(x.get("parameters") or {}, required_status_checks=new)) if x.get("type") == "required_status_checks" else x for x in (rs.get("rules") or [])]
    out = c.write("PUT", "repos/%s/rulesets/%s" % (repo, rid), {"rules": rules})
    if not c.dry:
        got = rs_names(rs_rule(out)) if isinstance(out, dict) else None
        if got != nn: raise Fatal(502, "GitHub answered with checks %s, expected %s: read the ruleset again before any retry" % (got, nn))
        det["_undo"] = dict(op="ruleset.update_required_checks", payload=dict(restore_key=req["key"]))
    return "done", det
def ruleset_audit(res): return (res.get("detail") or {}).get("audit") or {} if str(res.get("op", "")).startswith("ruleset.") else {}
def mirror_dir(repo): return os.path.join(MIRROR, repo.replace("/", "__") + ".git")
def fetch_map(ref):
    """ref -> (source refspec side, local mirror ref). pull/N/head -> refs/pull/N/head : refs/mirror/pull/N; branch -> refs/heads/B : refs/mirror/heads/B."""
    if ref.startswith("pull/"): return "refs/" + ref, "refs/mirror/" + ref.rsplit("/", 1)[0]
    if ref.startswith("refs/tags/"): return ref, "refs/mirror/tags/" + ref[len("refs/tags/"):]   # D7 (22-11): a release tag, fetched into the mirror like a branch
    b = ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ref; return "refs/heads/" + b, "refs/mirror/heads/" + b
def op_git_fetch_many(c, repo, n, p):
    """D1 multi-ref READ op (22-11): payload.refs (max 120) fetched with ONE `git fetch` and several refspecs into the mirror. Same safety as the single form: fetch only, no push, no --prune, no tags, no FETCH_HEAD.
    Per-ref result in detail.refs. One ref missing on the remote makes git (and so the whole request) fail: nothing is guessed."""
    d = mirror_dir(repo); maps = []; seen = set()
    for ref in p["refs"]:
        src, dst = fetch_map(ref)
        if dst not in seen: seen.add(dst); maps.append((ref, src, dst))
    if len(maps) > Q.GIT_FETCH_MAX_REFS: raise Fatal(400, "git.fetch: more than %d refs" % Q.GIT_FETCH_MAX_REFS)
    if c.dry or not os.path.isfile(os.path.join(d, "HEAD")):
        if not c.dry: os.makedirs(MIRROR, exist_ok=True)
        c.git(["init", "--bare", "-q", d], check=True)
    rev = lambda dst: (c.git(["-C", d, "rev-parse", "--verify", "-q", dst])[1].strip() if not c.dry else "")
    before = {dst: rev(dst) for _, _, dst in maps}
    c.git(["-C", d, "-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential", "fetch", "--no-tags", "--no-write-fetch-head", "-q", "https://github.com/%s.git" % repo] + ["+%s:%s" % (s, t) for _, s, t in maps], check=True)
    out = []
    for ref, src, dst in maps:
        tip = rev(dst) if not c.dry else ""
        out.append(dict(ref=ref, local_ref=dst, sha=tip, previous=before[dst] or None, status="noop" if (not c.dry and before[dst] and before[dst] == tip) else "done"))
    return ("noop" if (not c.dry and all(x["status"] == "noop" for x in out)) else "done"), dict(mirror=d, count=len(out), changed=sum(x["status"] == "done" for x in out), refs=out)
def op_git_fetch(c, repo, n, p):
    if p.get("refs") is not None: return op_git_fetch_many(c, repo, n, p)
    """D1 READ op (22-11): fetch one branch (or pull/N/head) of the repo into the local bare mirror under ~/wo/mirror. GitHub is only read: no push, no ref change on the remote, no --prune, no delete.
    The fetched tip lands in the mirror as refs/mirror/heads/<branch> (or refs/mirror/pull/<n>). payload.sha (optional) = the tip the caller expects: a different tip is a conflict."""
    ref = need(p, "ref"); d = mirror_dir(repo)
    src, dst = fetch_map(ref)
    if c.dry or not os.path.isfile(os.path.join(d, "HEAD")):
        if not c.dry: os.makedirs(MIRROR, exist_ok=True)
        c.git(["init", "--bare", "-q", d], check=True)
    before = c.git(["-C", d, "rev-parse", "--verify", "-q", dst])[1].strip() if not c.dry else ""
    c.git(["-C", d, "-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential", "fetch", "--no-tags", "--no-write-fetch-head", "-q", "https://github.com/%s.git" % repo, "+%s:%s" % (src, dst)], check=True)
    tip = c.git(["-C", d, "rev-parse", "--verify", dst])[1].strip() if not c.dry else ""
    if not c.dry and p.get("sha") and tip != p["sha"]: raise Conflict("fetched tip of %s is %s, expected %s" % (ref, tip[:10], str(p["sha"])[:10]))
    det = dict(ref=ref, mirror=d, local_ref=dst, sha=tip, previous=before or None)
    return ("noop" if (not c.dry and before and before == tip) else "done"), det
def op_pr_diff(c, repo, n, p):
    """D1 READ op (22-11): head sha + files (with patches) of PR n through the shared transport (gh_shared.gh_raw, via c.read). The combined unified diff goes to the ISSUEBODY store (key prdiff.<n>, body); the result is a summary. Nothing is written."""
    pr = pr_get(c, repo, n); files = get_paged(c, "repos/%s/pulls/%s/files" % (repo, n)); cap = int(p.get("max_chars", 400000)); parts = []
    for f in files:
        nm, old = f.get("filename") or "", f.get("previous_filename") or f.get("filename") or ""
        parts.append("diff --git a/%s b/%s\n--- a/%s\n+++ b/%s\n%s\n" % (old, nm, old, nm, f.get("patch") if f.get("patch") is not None else "(no patch: binary file or too large for the API)"))
    text = "".join(parts); trunc = len(text) > cap; text = text[:cap]
    meta = [dict(filename=f.get("filename"), status=f.get("status"), additions=f.get("additions"), deletions=f.get("deletions"), changes=f.get("changes"), has_patch=f.get("patch") is not None, previous_filename=f.get("previous_filename")) for f in files]
    adds = sum(int(f.get("additions") or 0) for f in files); dels = sum(int(f.get("deletions") or 0) for f in files); head = (pr.get("head") or {}).get("sha")
    doc = dict(row=int(n), repo=repo, title="diff of PR %s" % n, state="read", labels=[], body=text, comments=meta, body_sha=hashlib.sha1(text.encode("utf-8")).hexdigest(), fetched_at=int(time.time()), head_sha=head, truncated=trunc,
               pr_state=pr.get("state"), pr_merged=bool(pr.get("merged") or pr.get("merged_at")), pr_body=pr.get("body") or "", pr_updated_at=pr.get("updated_at"))   # D3 (22-11): done_check reads the PR state, merged flag, body and head sha from this doc
    return "done", dict(pr=int(n), head_sha=head, files=len(files), additions=adds, deletions=dels, changed_lines=adds + dels, truncated=trunc, store="prdiff.%s" % n, file_list=meta[:100], _data={"prdiff.%s" % n: doc})
def run_op(c, req):
    op, repo, n, p = req["op"], req["repo"], req.get("target"), req.get("payload") or {}
    if op == "issue.create": return op_issue_create(c, repo, n, p)
    if op == "issue.comment": return op_comment(c, repo, n, p)
    if op == "issue.label.add": return op_label(c, repo, n, p, True)
    if op == "issue.label.remove": return op_label(c, repo, n, p, False)
    if op == "issue.close": return op_state(c, repo, n, p, True)
    if op == "issue.reopen": return op_state(c, repo, n, p, False)
    if op == "issue.body.edit": return op_body(c, repo, n, p)
    if op == "issue.title.edit": return op_title(c, repo, n, p)
    if op == "project.item.add": return op_item_add(c, repo, n, p)
    if op == "project.field.set": return op_field_set(c, repo, n, p)
    if op == "board.archive": return op_item_archive(c, repo, n, p)
    if op == "project.item.unarchive": return op_item_unarchive(c, repo, n, p)
    if op == "git.ref.create": return op_ref(c, repo, n, p)
    if op == "git.ref.delete": return op_ref_delete(c, repo, n, p)
    if op == "release.delete_draft": return op_release_delete_draft(c, repo, n, p)
    if op == "run.artifact.download": return op_run_artifact_download(c, repo, n, p)
    if op == "pr.merge": return op_pr_merge(c, repo, n, p)
    if op == "pr.create": return op_pr_create(c, repo, n, p)
    if op == "pr.close": return op_pr_close(c, repo, n, p)
    if op == "pr.retarget": return op_pr_retarget(c, repo, n, p)
    if op == "pr.ready": return op_pr_ready(c, repo, n, p)
    if op == "branch.push": return op_branch_push(c, repo, n, p)
    if op == "run.rerun": return op_run(c, repo, n, p, True)
    if op == "run.cancel": return op_run(c, repo, n, p, False)
    if op == "run.list": return op_run_list(c, repo, n, p)
    if op == "run.jobs": return op_run_jobs(c, repo, n, p)
    if op == "workflow.run": return op_workflow_run(c, repo, n, p)
    if op == "run.log": return op_run_log(c, repo, n, p)
    if op == "pr.list": return op_pr_list(c, repo, n, p)
    if op == "pr.reviews.get": return op_pr_reviews_get(c, repo, n, p)
    if op == "run.get": return op_run_get(c, repo, n, p)
    if op == "pr.get": return op_pr_get(c, repo, n, p)
    if op == "commit.checks": return op_commit_checks(c, repo, n, p)
    if op == "issue.comments.list": return op_comments_list(c, repo, n, p)
    if op == "issue.comment.edit": return op_comment_edit(c, repo, n, p)
    if op == "issue.timeline": return op_issue_timeline(c, repo, n, p)
    if op == "repo.get": return op_repo_get(c, repo, n, p)
    if op == "commit.get": return op_commit_get(c, repo, n, p)
    if op == "issue.list": return op_issue_list(c, repo, n, p)
    if op == "release.list": return op_release_list(c, repo, n, p)
    if op == "release.assets": return op_release_assets(c, repo, n, p)
    if op == "release.create_draft": return op_release_create_draft(c, repo, n, p)
    if op == "release.asset_upload": return op_release_asset_upload(c, repo, n, p)
    if op == "commit.list": return op_commit_list(c, repo, n, p)
    if op == "pr.search": return op_pr_search(c, repo, n, p)
    if op == "git.fetch": return op_git_fetch(c, repo, n, p)
    if op == "pr.diff": return op_pr_diff(c, repo, n, p)
    if op == "ruleset.get": return op_ruleset_get(c, repo, n, p)
    if op == "app.get": return op_app_get(c, repo, n, p)
    if op == "git.commit.files": return op_commit_files(c, repo, n, p)
    if op == "ruleset.raw": return op_ruleset_raw(c, repo, n, p)
    if op == "project.items.list": return op_project_items_list(c, repo, n, p)
    if op == "events.list": return op_events_list(c, repo, n, p)
    if op == "refs.list": return op_refs_list(c, repo, n, p)
    if op == "ruleset.update_required_checks": return op_ruleset_update(c, repo, n, p, req)
    if op == "issue.get": return op_get(c, repo, n, p)
    if op == "issue.get.many": return op_get_many(c, repo, n, p)
    if op == "batch":   # steps in order, stop at the first failure; "$prev.field" in a payload value = field of the previous step's detail
        last = {}; steps = []; worst = "noop"
        for i, s in enumerate(p["steps"]):
            sp = {k: (last.get(v[6:]) if isinstance(v, str) and v.startswith("$prev.") else v) for k, v in (s.get("payload") or {}).items()}
            sub = dict(req, op=s["op"], target=str(s.get("target", n or "")), payload=sp, key="%s#%d" % (req["key"], i + 1))
            k0 = c.key; c.key = sub["key"]
            try: st, det = run_op(c, sub)
            finally: c.key = k0
            steps.append(dict(op=s["op"], status=st)); last = {k: v for k, v in (det or {}).items() if k != "_undo"}   # a batch is never undone as a whole
            if st == "done": worst = "done"
        return worst, dict(steps=steps, last=last)
    raise Fatal(400, "unknown op")
def classify(err, status=0):
    """D6 failure visibility: one short cause for a failed result (detail.kind, audit.kind). Pure.
    target_locked = GitHub refuses writes to that issue (2500+ comments, locked); not_found = 404 (stale id, deleted item, wrong number); bad_payload = 400/422 or a missing payload field; too_big = result over the store limit; permission = 401/403; other."""
    e = str(err or "")
    if re.search(r"disabled on issues|more than \d+ comments|has been locked|is locked", e, re.I): return "target_locked"
    if re.search(r"too big for the store", e): return "too_big"
    if status == 404 or re.search(r"HTTP 404|not returned", e): return "not_found"
    if status in (400, 422) or re.search(r"HTTP (400|422)|payload\.\w+ missing|not allowed|bad |must be", e): return "bad_payload"
    if status in (401, 403) or re.search(r"HTTP (401|403)", e): return "permission"
    return "other"
def execute(req, dry, call=gh_call, redelivered=False, attempts=0, git=None):
    """-> result dict (status in done/noop/failed/conflict/dry_run) or raises RateLimit / Transient. Pure apart from `call`."""
    t0 = time.time(); c = Ctx(req["key"], dry, call, redelivered, req.get("ts", 0), git)
    res = dict(key=req["key"], op=req["op"], repo=req["repo"], target=req.get("target"), requester=req["requester"], reason=req.get("reason", ""), mode="dry" if dry else "live", attempts=attempts + 1)
    try: st, det = run_op(c, req)
    except Conflict as e: st, det = "conflict", dict(error=str(e))
    except Fatal as e: st, det = "failed", dict(error=str(e), kind=classify(str(e), getattr(e, "status", 0)), **({"call": e.where} if getattr(e, "where", "") else {}))
    if dry: st, det = "dry_run", dict(would=c.would, note="dry run: no GitHub call made")
    res.update(status=st, detail=det, ts=int(time.time()), ms=int((time.time() - t0) * 1000), gh_calls=c.calls); return res
STORE_MAX = 900000   # NATS max payload is 1 MB: oldest comments are dropped (marked truncated) rather than failing the row
async def store_rows(data, res):
    """write each fetched issue to the ISSUEBODY store, then CAS-update the small fields on its ledger row (same compare-and-set loop as ledger_note/fix_log, 5 tries). Raises on store failure."""
    import dume_store, ledger
    nc, sb = await dume_store.open_bucket(create=True); nc2, b = await ledger.kv()
    try:
        for k, d in data.items():
            blob = json.dumps(d)
            while len(blob) > STORE_MAX and d["comments"]: d["comments"] = d["comments"][1:]; d["truncated"] = True; blob = json.dumps(d)
            await sb.put(k, blob.encode())
            small = {"_keeper_title": d["title"], "_keeper_body_sha": d["body_sha"], "_keeper_body_len": len(d["body"]), "_keeper_comments_n": len(d["comments"]), "_keeper_state": d["state"],
                     "_keeper_labels": d["labels"], "_keeper_body_store": dume_store.BUCKET, "body_fetched_at": d["fetched_at"]}
            for _ in range(5):
                try: e = await b.get(k); row = json.loads(e.value)
                except Exception: break   # not a ledger row (e.g. a plain issue): the store copy is still written
                before = dict(row); row.update(small)
                try: await ledger_guard.write(b, k, row, by="dume-consumer", cmd="dume:body-fields", last=e.revision, old=before); break
                except Exception: await asyncio.sleep(0.2)
            else: log("ledger CAS failed after 5 tries: row %s (store copy written)" % k)
    finally: await nc.close(); await nc2.close()
async def live_opener():
    import ledger; return await ledger.kv()
def ledger_row(req):
    """the ledger row a request's ledger step belongs to, or None (no ledger step). Reads and run/ledger/git ops have none; pr.merge uses payload.row; the others use a plan-repo issue number."""
    op, p = req["op"], req.get("payload") or {}
    if op in ("issue.get", "issue.get.many", "pr.list", "pr.reviews.get", "pr.diff", "git.fetch", "run.list", "run.jobs", "project.items.list", "events.list", "refs.list", "commit.checks", "issue.comments.list", "issue.comment.edit", "issue.title.edit", "issue.list", "release.list", "commit.list", "pr.search", "issue.timeline", "repo.get", "commit.get", "release.assets") or op.startswith(("ledger.", "app.", "run.", "ruleset.", "release.", "workflow.")): return None
    if op == "pr.merge": return str(p["row"]) if str(p.get("row") or "").isdigit() else None
    if op.startswith("pr.") or req["repo"] != Q.REPOS["plan"] or not str(req.get("target") or "").isdigit(): return None
    return str(req["target"])
async def ledger_step(req, res=None, opener=None, log_path=None, check_only=False):
    """D6: the ledger step of one request. -> (ok, error text). Appends one fix_log entry (compare-and-set, 5 tries) carrying the request key, written through ledger_guard (writer = requester). Idempotent: an entry with this key is never added twice,
    so a retry after a crash or a failed earlier try is safe. check_only = preflight (the row can be read and is writable: only a read). A row that does not exist is not a ledger row: nothing to do, ok. Never raises."""
    row = ledger_row(req)
    if row is None: return True, ""
    try: nc, b = await (opener or live_opener)()
    except BaseException as ex: return False, "ledger could not be opened (%s)" % str(ex)[:80]
    try:
        for _ in range(5):
            try: e = await b.get(row); d = json.loads(e.value)
            except Exception as ex:
                if isinstance(ex, KeyError) or "not found" in str(ex).lower(): return True, ""
                return False, "ledger row %s could not be read (%s)" % (row, str(ex)[:80])
            if check_only: return True, ""
            lg = list(d.get("fix_log") or [])
            if any(isinstance(x.get("new"), dict) and x["new"].get("key") == req["key"] for x in lg): return True, ""
            r = res or {}; lg.append(dict(cmd="dume:" + req["op"], by=req["requester"], ts=r.get("ts") or int(time.time()), reason=(req.get("reason") or "")[:120], old={}, new=dict(key=req["key"]))); nd = dict(d, fix_log=lg[-10:])
            try: await ledger_guard.write(b, row, nd, by=req["requester"], cmd="dume:" + req["op"], last=e.revision, old=d, reason=(req.get("reason") or "")[:120], log_path=log_path); return True, ""
            except Exception: await asyncio.sleep(0.05); continue
        return False, "ledger row %s changed 5 times while writing" % row
    except BaseException as ex: return False, "ledger step failed (%s)" % str(ex)[:80]
    finally:
        try: await nc.close()
        except Exception: pass
def setpr_reader(call):
    """row 2264: -> a reader (repo, n, row, by) -> (open dict, closed dict) of the PR n, read with THIS consumer's own GitHub transport. ledger_cmds' default reader starts dume_cli and waits for the consumer's answer: inside the consumer that is a wait on itself. Anything unexpected raises ledger_pr_read.NotRead (the op fails, nothing is written).
    Row 2286: the row's CURRENT PR is read too, from the same repo, like ledger_pr_read.pr_data (replace_merged needs it; the first-only path stops before any read when the row has a PR)."""
    import ledger_pr_read as P
    def one(repo, k):
        read.calls += 1   # row 2281: counted for the result line
        try: st, x = call("GET", "repos/%s/pulls/%d" % (repo, k))
        except (RateLimit, Transient): raise
        except Exception as e: raise P.NotRead("PR %d of %s not read, NOT CHECKED (%s)" % (k, repo, type(e).__name__))
        if st != 200 or not isinstance(x, dict) or type(x.get("number")) is not int or x.get("number") != k or not isinstance(x.get("title"), str) or x.get("state") not in ("open", "closed"): raise P.NotRead("PR %d of %s not read, NOT CHECKED (status %s)" % (k, repo, st))
        return dict(number=k, title=x["title"], body=x.get("body") or "", state=x["state"], merged_at=x.get("merged_at"))
    def read(repo, n, d, by):
        if repo not in P.REPOS: raise P.NotRead("--repo is required, one of %s (PR numbers collide between the repos)" % " | ".join(P.REPOS))
        g = d.get("gh_state") or {}
        ck = g.get("checks") or {} if isinstance(g, dict) else None
        if not isinstance(g, dict) or not isinstance(ck, dict): raise P.NotRead("the row's gh_state is not a table: not replaced")   # row 2281: a malformed row is refused, not an AttributeError
        for have in (g.get("repo"), ck.get("repo")):   # row 2281: the same repo check the CLI reader (ledger_pr_read.pr_data) makes
            if have and have != repo: raise P.NotRead("the row's gh_state names repo %s, not %s: not replaced" % (have, repo))
        cur = d.get("pr")
        if cur and type(cur) is not int: raise P.NotRead("old PR %r is not a number, NOT CHECKED" % (cur,))
        op, cl = {}, {}
        for k in [n] + ([cur] if cur and cur != n else []):
            rec = one(repo, k); (op if rec["state"] == "open" else cl)[k] = rec
        return op, cl
    read.calls = 0
    return read
NOOP_TEXT = re.compile(r"REFUSED: (?:row \d+: )?row \d+ (?:is already at stage \d+, nothing to change|already has pr \d+|size_reason is already null|is already owned by [^ |]+|is already release [^ |]+|already has entered \d+, left as it is)")   # row 2281: the exact ledger_cmds texts of 'the wanted value is already in the row'; the word 'already' in a title is not one
async def execute_ledger(req, dry, opener=None, log_path=None, now=None, attempts=0, call=None):
    """D2 (22-11): ledger.release / own / correct / sizereason / mirrorpr. Runs the SAME code as the CLI (ledger_cmds.run: validation, exact-version rule of correct at stage 8, compare-and-set, fix_log line, ledger_guard fixes log), writer = the requester id.
    No GitHub call. Idempotent: 'already ...' (the wanted value is in the row) = noop. A refusal is final (failed); an unreadable ledger or a CAS conflict raises Transient (retried with the same key)."""
    import ledger_cmds, ledger_remove
    cmd = req["op"].split(".", 1)[1]; p = req.get("payload") or {}; by = req["requester"]; a = [str(req["target"])]
    why = str(p.get("reason") or req.get("reason") or "").strip(); tag = " [dume %s]" % req["key"][:12]
    if cmd == "release": a.append(str(p["release"]))
    elif cmd == "own": a.append(str(p["owner"]).lower())
    elif cmd == "correct": a.append(str(int(p["stage"])))
    elif cmd == "epic_split": a += ["--title", p["title"], "--parts", ",".join(str(x) for x in p["parts"])]   # row 1726
    elif cmd == "dispose": a += [str(p["kind"]), "--ref", str(p["ref"])]   # row 2263: ledger_cmds dispose ROW KIND --ref R
    elif cmd == "setpr": a += [str(p["pr"]), "--repo", str(p["repo"])] + (["--replace-closed", "--merged-only"] if p.get("replace_closed") is True else ["--replace-merged", "--merged-only"] if p.get("replace_merged") is True else ["--first-only"])   # row 2264: the first PR of a row only, no --replace-merged, no body override
    elif cmd == "create": a += ["--title", str(p["title"]), "--src", str(p["src"])] + (["--ts", str(p["ts"])] if "ts" in p else [])   # row 2261
    elif cmd == "entered": a += ["--entered", str(int(p["entered"])), "--if-rev", str(int(p["if_rev"]))]   # row 2309
    elif cmd == "report": a += ["--branch", str(p["branch"]), "--head", str(p["head"]), "--tests", str(p["tests"])] + (["--waiting-on", str(p["waiting_on"])] if p.get("waiting_on") else [])   # row 2275
    clear = cmd == "sizereason" and p.get("clear") is True   # 22-11: --clear sets size_reason to null, no reason text
    reason = "" if clear else why if cmd == "sizereason" else (why + tag).strip()
    a += ["--by", by] + (["--reason", reason] if reason else []) + (["--pin"] if cmd == "correct" and p.get("pin") else []) + (["--clear"] if clear else []) + ([] if dry else ["--apply"])
    lines = []; t0 = time.time()
    reader = setpr_reader(call or gh_call) if cmd == "setpr" else None
    ledger_cmds.PR_READER = reader   # row 2264
    try: rc = await (ledger_remove.run if cmd == "remove" else ledger_cmds.run)(cmd, a, opener=opener, out=lines.append, log_path=log_path, now=now)   # row 2263: remove has its own module (a test forbids a delete in ledger_cmds)
    finally: ledger_cmds.PR_READER = None
    out = " | ".join(lines)[:500]
    res = dict(key=req["key"], op=req["op"], repo=req["repo"], target=req.get("target"), requester=by, reason=req.get("reason", ""), mode="dry" if dry else "live", attempts=attempts + 1, ts=int(time.time()), ms=int((time.time() - t0) * 1000), gh_calls=reader.calls if reader else 0)   # row 2281: the PR reads a setpr made
    if rc in (2, 3): raise Transient("ledger: " + out)
    if rc == 0 and dry: st, det = "dry_run", dict(would=lines, note="dry run: nothing written")
    elif rc == 0: st, det = "done", dict(output=out, row=int(req["target"]))
    elif NOOP_TEXT.fullmatch(out): st, det = "noop", dict(output=out, row=int(req["target"]))
    else: st, det = "failed", dict(error=out)
    res.update(status=st, detail=det); return res
def audit(res, extra=None):
    d = dict(at=now(), **{k: res.get(k) for k in ("key", "op", "repo", "target", "requester", "status", "mode", "attempts", "gh_calls", "ms")})
    d["err"] = ((res.get("detail") or {}).get("error") or "")[:160]
    if res.get("status") in ("failed", "conflict"): d["kind"] = (res.get("detail") or {}).get("kind") or classify(d["err"])
    if (res.get("detail") or {}).get("call"): d["call"] = res["detail"]["call"]
    d.update(extra or {})
    with open(AUDIT, "a") as f: f.write(json.dumps(d) + "\n")
async def merge_warning(req, opener=None):
    """pr.merge only: WARNING text if payload.row is missing or its ledger stage is below 5. Never blocks. Read of NATS only, no GitHub call."""
    row = (req.get("payload") or {}).get("row")
    if not row: return "no ledger row given (payload.row): stage>=5 not checked"
    try:
        nc, b = await (opener or live_opener)()
        try: d = json.loads((await b.get(str(row))).value)
        finally: await nc.close()
        return "" if int(d.get("stage", -1)) >= 5 else "ledger row %s is at stage %s, below 5" % (row, d.get("stage"))
    except Exception as ex: return "ledger row %s not checked: %s" % (row, str(ex)[:60])
def short(req, status, n, **kw): return dict(key=req["key"], op=req["op"], repo=req["repo"], target=req.get("target"), requester=req["requester"], status=status, mode="live", attempts=n, **kw)
async def requeue(js, msg, st, req, n, why):
    """D6: a step failed and nothing is applied (or the GitHub change was reverted): the request goes back to queued with the reason and is retried with the same key; after MAXTRY tries it is failed with the reason."""
    n += 1; st["attempts"][req["key"]] = n
    if n >= MAXTRY:
        res = dict(short(req, "failed", n), detail=dict(error="gave up after %d tries: %s" % (n, why)), ts=int(time.time())); await Q.put_result(js, res); audit(res); log("FAILED %s %s: %s" % (req["op"], req["key"], why)); st["attempts"].pop(req["key"], None); save(st); await msg.ack(); return False
    await Q.put_result(js, dict(short(req, "queued", n), detail=dict(reason=why), ts=int(time.time()))); save(st)
    audit(short(req, "retry", n), dict(err=why[:100], delay=BACKOFF[n - 1])); log("QUEUED again %s %s: %s" % (req["op"], req["key"], why)); await msg.nak(delay=BACKOFF[n - 1]); return False
async def finish_pending(js, msg, st, req, prior, opener=None, log_path=None):
    """D6: GitHub was done earlier (github_done_ledger_pending): only the ledger step is retried, with the same key, until it succeeds. GitHub is never called again."""
    n = st["attempts"].get(req["key"], 0); ok, err = await ledger_step(req, prior, opener, log_path); det = dict(prior.get("detail") or {})
    if ok:
        gs = det.pop("github_status", "done"); det.pop("ledger_error", None); res = dict(prior, status=gs, detail=det, ts=int(time.time()))
        await Q.put_result(js, res); audit(res, dict(note="ledger step done after pending")); log("%s %s %s: ledger step done, was github_done_ledger_pending" % (gs, req["op"], req["key"])); st["attempts"].pop(req["key"], None); save(st); await msg.ack(); return False
    n += 1; st["attempts"][req["key"]] = n; det["ledger_error"] = err; await Q.put_result(js, dict(prior, detail=det)); save(st)
    audit(short(req, Q.PENDING, n), dict(err=err[:100], delay=BACKOFF[min(n, len(BACKOFF)) - 1])); await msg.nak(delay=BACKOFF[min(n, len(BACKOFF)) - 1]); return False
async def handle(js, msg, st, opener=None, log_path=None, call=gh_call, git=None):
    """one queue message. Returns True if the consumer should stop fetching (held at limit)."""
    try: req = Q.validate(json.loads(msg.data))
    except Exception as e:
        raw = {}
        try: raw = json.loads(msg.data); raw = raw if isinstance(raw, dict) else {}
        except Exception: raw = {}
        rk = str(raw.get("key") or ""); ok_key = bool(rk) and len(rk) <= 120 and all(ch.isalnum() or ch in "-_.:" for ch in rk)   # D6: an invalid request is answered under ITS OWN key (the client sees the reason at once) and the audit names op and requester
        res = dict(key=rk if ok_key else "invalid-%d" % int(time.time()), op=str(raw.get("op") or "?")[:40], repo=str(raw.get("repo") or "?")[:60], target=raw.get("target"), requester=str(raw.get("requester") or "?")[:40], status="failed", mode="-", attempts=1, detail=dict(error="invalid request: %s" % str(e)[:120], kind="bad_payload"), ts=int(time.time()))
        if ok_key:
            try:
                pr0 = await Q.get_result(js, rk)
                if not (pr0 and pr0.get("status") in Q.FINAL): await Q.put_result(js, res)
            except Exception as ex: log("invalid result not recorded %s: %s" % (rk, str(ex)[:60]))
        audit(res); log("INVALID dropped: " + str(e)[:100]); await msg.term(); return False
    key = req["key"]; prior = await Q.get_result(js, key)
    if prior and prior.get("status") in Q.FINAL: log("skip %s already %s" % (key, prior["status"])); audit(dict(prior, status="duplicate")); await msg.ack(); return False
    dry = Q.mode() != "live"; n = st["attempts"].get(key, 0); redel = msg.metadata.num_delivered > 1
    if prior and prior.get("status") == Q.PENDING and not dry: return await finish_pending(js, msg, st, req, prior, opener, log_path)
    if not dry:
        ok, err = await ledger_step(req, None, opener, log_path, check_only=True)   # preflight: the ledger step must be possible before GitHub is touched
        if not ok: return await requeue(js, msg, st, req, n, "ledger not ready, nothing applied: " + err)
        await Q.put_result(js, dict(short(req, "running", n + 1), detail={}, ts=int(time.time())))
    try: res = await execute_ledger(req, dry, opener, log_path, attempts=n) if req["op"] in Q.LEDGER_OPS else execute(req, dry, call, redel, n, git)
    except RateLimit as e:
        st["hold_until"] = int(time.time()) + e.wait; st["hold_why"] = str(e) or "rate limit"; save(st)
        audit(dict(key=key, op=req["op"], repo=req["repo"], target=req.get("target"), requester=req["requester"], status="held", mode="live", attempts=n), dict(wait=e.wait)); log("HELD at limit %ss (%s): queue holds, resumes at reset" % (e.wait, e)); await Q.put_result(js, dict(short(req, "queued", n), detail=dict(reason="held at GitHub rate limit, resumes at reset"), ts=int(time.time()))); await msg.nak(delay=e.wait); return True
    except Transient as e:
        return await requeue(js, msg, st, req, n, str(e)[:100])
    und = (res.get("detail") or {}).pop("_undo", None)   # inverse of a reversible GitHub change (D6)
    data = (res.get("detail") or {}).pop("_data", None)   # read ops: big text goes to the store, never into the result message
    if data and res["mode"] == "live" and res["status"] == "done":
        try: await store_rows(data, res)
        except Exception as ex: res["status"] = "failed"; res["detail"]["error"] = "store write failed: %s" % str(ex)[:120]; log("store_rows failed %s: %s" % (key, ex))
    warn = await merge_warning(req, opener) if req["op"] == "pr.merge" else ""
    if warn: res.setdefault("detail", {})["warning"] = warn; log("WARNING " + warn)
    if res["mode"] == "live" and res["status"] == "done":
        ok, err = await ledger_step(req, res, opener, log_path)
        if not ok:
            if und and req["op"] != "batch":   # reversible: take the GitHub change back so neither side is applied
                try:
                    r2 = execute(dict(req, op=und["op"], payload=und["payload"], key=key + "#undo"), False, call, False, 0, git)
                    if r2["status"] in ("done", "noop"): log("REVERTED %s %s after ledger failure" % (req["op"], key)); return await requeue(js, msg, st, req, n, "ledger step failed, the GitHub change was reverted, nothing applied: " + err)
                except Exception as ex: log("REVERT FAILED %s: %s" % (key, str(ex)[:80]))
            res["status"] = Q.PENDING; res["detail"] = dict(res.get("detail") or {}, github_status="done", ledger_error=err)   # irreversible (or the revert failed): GitHub stays done, only the ledger step is retried
            n += 1; st["attempts"][key] = n; save(st); await Q.put_result(js, res); audit(res, dict(err=err[:100])); log("%s %s %s: GitHub done, ledger pending: %s" % (Q.PENDING, req["op"], key, err))
            await msg.nak(delay=BACKOFF[min(n, len(BACKOFF)) - 1]); return False
    await Q.put_result(js, res); audit(res, dict(dict(warn=warn) if warn else {}, **ruleset_audit(res)) or None); log("%s %s %s %s #%s by %s" % (res["status"], res["mode"], res["op"], res["repo"], res.get("target"), res["requester"]))
    st["attempts"].pop(key, None); save(st); await msg.ack(); return False
async def loop(max_seconds, once):
    nc, js = await Q.connect()
    try:
        await Q.ensure_stream(js); sub = await js.pull_subscribe(Q.SUBJ_W, durable="dume-writer", stream=Q.STREAM)
        end = time.time() + max_seconds; st = load()
        while True:
            if st.get("hold_until", 0) > time.time(): log("hold until %s (%s)" % (st["hold_until"], st.get("hold_why"))); return
            try: msgs = await sub.fetch(5, timeout=2)
            except Exception: msgs = []
            for m in msgs:
                if await handle(js, m, st): return
            if once or time.time() >= end: return
    finally: await nc.close()
async def status():
    nc, js = await Q.connect()
    try: print(json.dumps(dict(mode=Q.mode(), stream=Q.STREAM, queue=await Q.queue_depth(js), state=load()), indent=1))
    finally: await nc.close()
async def init():
    nc, js = await Q.connect()
    try: await Q.ensure_stream(js); print("stream", Q.STREAM, "ready, subjects", Q.SUBJ_W, Q.SUBJ_R + "*")
    finally: await nc.close()
if __name__ == "__main__":
    a = sys.argv[1:]; cmd = a[0] if a else "status"
    if cmd == "init": asyncio.run(init())
    elif cmd == "status": asyncio.run(status())
    elif cmd in ("once", "loop"):
        try: import dume_keeper_poll as _kp; kt = _kp.start()   # 22-11 D5: Keeper polling inside this process; switch state/dume-keeper-inside.json, default OFF = returns None, nothing runs
        except Exception as e: kt = None; log("keeper-inside not started: %s" % str(e)[:100])
        asyncio.run(loop(int(a[a.index("--max-seconds") + 1]) if "--max-seconds" in a else 58, cmd == "once"))
        if kt is not None: _kp.finish(kt)
    else: sys.exit("usage: dume_consumer.py init|once|loop [--max-seconds N]|status")
