#!/usr/bin/env python3
"""dume_queue.py: shared parts of the Dum-E WRITE SIDE (Wanda helper 22-11, Alan order 22-11). Stdlib + nats-py (venv/bin/python only).
Schema, validation, NATS JetStream publish/wait/result lookup, the switch file. No GitHub call is made here.
Subjects (prefix DUME_PREFIX, default 'dume'; stream DUME_STREAM, default 'DUME'): <p>.write (requests), <p>.result.<key> (one result per idempotency key).
Request: {v:1, key, op, repo, target, payload, requester, reason, ts}. Result: {key, status, op, repo, target, requester, detail, error, attempts, mode, ts, ms}.
status: done | noop (already true) | failed (final) | conflict (final, never overwrites) | dry_run (not final) | held (internal, never published as final)."""
import asyncio, hashlib, json, os, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
H = os.path.expanduser("~"); ST = H + "/wo/state"
STREAM = os.environ.get("DUME_STREAM", "DUME"); PFX = os.environ.get("DUME_PREFIX", "dume")
SUBJ_W = PFX + ".write"; SUBJ_R = PFX + ".result."
REPOS = {"plan": "insyncalan/clark-plan", "code": "insyncalan/clark"}
READ_ONLY_REPOS = {"shield": "insyncalan/S.H.I.E.L.D", "bifrost": "insyncalan/bifrost-2.0"}   # 22-11 (Wanda): readers (bifrost) fetch S.H.I.E.L.D files; READ_ONLY_OPS only, every write op is refused for these repos
READ_ONLY_OPS = ("git.fetch", "pr.diff", "pr.list", "pr.get", "run.list", "run.get", "run.jobs", "run.log", "commit.checks", "issue.comments.list", "events.list", "commit.get", "refs.list")
OPS = ["issue.create", "issue.comment", "issue.label.add", "issue.label.remove", "issue.close", "issue.reopen", "issue.body.edit", "issue.title.edit",
       "project.item.add", "project.field.set", "board.archive", "project.item.unarchive", "git.ref.create", "batch",
       "issue.get", "issue.get.many",
       "pr.merge", "pr.create", "pr.close", "pr.retarget", "pr.ready", "branch.push", "run.rerun", "run.cancel",
       "run.list", "run.jobs", "pr.list", "pr.reviews.get",
       "git.fetch", "pr.diff", "ruleset.get", "ruleset.raw", "ruleset.update_required_checks",   # D1 (22-11, Alan): READ ops. git.fetch = read-only fetch of a branch/ref into a local mirror dir; pr.diff = PR files + patches through the shared transport
       "ledger.release", "ledger.own", "ledger.correct", "ledger.sizereason", "ledger.mirrorpr", "ledger.epic_split",
       "ledger.setpr", "ledger.remove", "ledger.dispose", "ledger.report", "ledger.create", "ledger.entered",   # row 2309 entered; row 2261 create; row 2275 report; row 2264 setpr; row 2263 (8-12, Alan: every ledger move goes through the queue): remove and dispose are queued ops; the consumer runs ledger_remove.run and ledger_cmds.run
       "project.items.list", "events.list", "refs.list",
       "run.get", "pr.get", "commit.checks", "issue.comments.list", "issue.comment.edit",
       "issue.list", "release.list", "commit.list", "pr.search",
       "issue.timeline", "repo.get", "commit.get", "release.assets", "run.log", "release.create_draft", "release.asset_upload", "workflow.run", "app.get", "git.commit.files", "git.ref.delete", "release.delete_draft", "run.artifact.download"]   # 24-11 git.commit.files: WRITE, one commit of <=8 allow-listed files on a NEW release-vX.Y.Z branch via the Git Data API (jarvis, wanda)   # 24-11 app.get: READ, GET /apps/{slug} public, id/slug/name/owner only (jarvis, wanda)   # 24-11 workflow.run: WRITE, dispatch a workflow (jarvis, wanda)   # 24-11 (Wanda): WRITE ops, DRAFT releases only; publish is NOT covered   # 23-11 run.log (READ: failed step log tails + failing test names); D7c release.assets (22-11, Wanda: check_release_assets); reads4 (22-11, Wanda): READ ops issue.timeline, repo.get, commit.get; pr.get payload.reviews
#   reads3 (22-11, Wanda): READ ops issue.list, release.list, commit.list, pr.search (Mac callers)
#   reads2 (22-11, Wanda): READ ops run.get, pr.get, commit.checks, issue.comments.list (+ run.list status filter, pr.list state form); WRITE op issue.comment.edit (jarvis, wanda)   # D7 (22-11, Alan): READ op, items of project #N (default 3) with all fields, paged; full list stored under ISSUEBODY key project.items.<N>, result is a summary
#   D2 (22-11, Alan): ledger decision ops; they run ledger_cmds/ledger_guard (writer = the requester id), no GitHub call   # run.list / run.jobs: READ-ONLY GET ops (22-11, Alan: confirm macOS smoke)   # PR/CI ops (22-11, Alan): merge needs the expected head sha; the op never judges readiness   # read ops (22-11): fetch body + labels + state + ALL comments into the ledger/ISSUEBODY store
FINAL = ("done", "noop", "failed", "conflict")
# D6 request model (22-11): every request has an ID (= key: client-supplied, else generated from the content). Status values on <p>.result.<key>:
#   queued (accepted, not run yet, or a failed step that will be retried: detail.reason says why), running, done / noop / failed / conflict (final),
#   github_done_ledger_pending (an irreversible GitHub change is made, the ledger step failed: retried with the SAME id until it succeeds; GitHub is never repeated), dry_run (not final).
STATUSES = ("queued", "running", "done", "noop", "failed", "conflict", "dry_run", "github_done_ledger_pending")
PENDING = "github_done_ledger_pending"
LEDGER_OPS = ("ledger.release", "ledger.own", "ledger.correct", "ledger.sizereason", "ledger.mirrorpr", "ledger.epic_split", "ledger.remove", "ledger.dispose", "ledger.setpr", "ledger.report", "ledger.create", "ledger.entered")
SETPR_REPOS = ("insyncalan/clark", "insyncalan/bifrost-2.0")   # the PR numbers collide between the two repos: payload.repo says which one
DISPOSE_KINDS = ("superseded", "not-planned", "duplicate", "shipped")   # same list as ledger_cmds.KINDS
TEAM = ("cap", "banner", "stark", "lang", "wanda", "romanoff", "friday", "jarvis", "hill", "parker", "tower")
OWNERS = TEAM[:-1] + ("hawkeye",)   # names ledger.own accepts as a row owner; hawkeye is not in TEAM, so no default requester list changes
ALLOW_DEFAULT = {op: TEAM for op in ("git.fetch", "pr.diff") + LEDGER_OPS}   # per-requester allow list for the new ops; state/dume-allow.json {"op": ["requester", ...]} replaces an entry
ALLOW_DEFAULT["ledger.create"] = ("feed-intake",)   # row 2261: only intake creates rows (Alan 08-12 ~11:30); no TEAM name is on it
ALLOW_DEFAULT["ruleset.get"] = TEAM
ALLOW_DEFAULT["git.commit.files"] = ("jarvis", "wanda")   # 24-11
ALLOW_DEFAULT["app.get"] = ("jarvis", "wanda")   # 24-11: read-only
ALLOW_DEFAULT["ruleset.raw"] = ("jarvis", "wanda")   # 24-11: full ruleset JSON, read-only
ALLOW_DEFAULT["project.items.list"] = TEAM   # D7: team-wide read, like the other reads
ALLOW_DEFAULT["refs.list"] = TEAM   # 28-11: READ, GET repos/<repo>/git/matching-refs/<prefix> (does a tag/branch exist), team-wide like the other reads
ALLOW_DEFAULT["events.list"] = TEAM   # 28-11 (Cap's poller): READ, conditional GET of repos/<repo>/events, team-wide like the other reads
ALLOW_DEFAULT["ruleset.update_required_checks"] = ("jarvis", "wanda")
for _op in ("run.get", "pr.get", "commit.checks", "issue.comments.list", "issue.list", "release.list", "commit.list", "pr.search", "issue.timeline", "repo.get", "commit.get", "release.assets"): ALLOW_DEFAULT[_op] = TEAM   # reads2: team-wide reads; scripts are added in state/dume-allow.json
ALLOW_DEFAULT["release.create_draft"] = ALLOW_DEFAULT["release.asset_upload"] = ("jarvis", "wanda")   # 24-11: draft release writers (Jarvis and Wanda only)
ALLOW_DEFAULT["git.ref.delete"] = ALLOW_DEFAULT["release.delete_draft"] = ("jarvis", "wanda")   # rehearsal cleanup WRITE ops (rehearsal- names only, enforced in the validator and again in the consumer)
ALLOW_DEFAULT["run.artifact.download"] = ("jarvis", "wanda", "parker")   # READ of GitHub, writes one local file under the consumer's fixed artifact dir
ALLOW_DEFAULT["pr.ready"] = ("jarvis", "wanda")   # 25-11: WRITE, mark an open draft PR of clark ready for review (Jarvis and Wanda only; never undo)
ALLOW_DEFAULT["branch.push"] = ("jarvis", "wanda")   # 25-11: WRITE, plain push of a non-default branch of clark from a bundle on the tower (Jarvis and Wanda only; never force)
ALLOW_DEFAULT["pr.retarget"] = ("jarvis", "wanda")   # 25-11: WRITE, retarget an open PR of clark to base main (Jarvis and Wanda only)
ALLOW_DEFAULT["workflow.run"] = ("jarvis", "wanda")   # 24-11: workflow_dispatch of one workflow file on a branch/tag (Jarvis and Wanda only)
ALLOW_DEFAULT["run.log"] = ("wanda", "jarvis", "romanoff", "wo-sub-in")   # 23-11: READ op, step log tails of a run
ALLOW_DEFAULT["project.item.unarchive"] = ("jarvis", "wanda")   # 24-11: unarchive the project item of one issue (mirror of board.archive)
ALLOW_DEFAULT["board.archive"] = ("jarvis", "wanda")   # 23-11: archive the project item of one issue (Jarvis and Wanda only)
ALLOW_DEFAULT["issue.title.edit"] = ("jarvis", "wanda")   # 25-11: WRITE, issue title only (Jarvis and Wanda only)
ALLOW_DEFAULT["issue.comment.edit"] = ("jarvis", "wanda")   # reads2: the one new write op   # 22-11: the ruleset writer is Jarvis and Wanda only
OPEN_READS = ("issue.get", "issue.get.many", "run.list", "run.jobs", "pr.list", "pr.reviews.get")   # 26-11: read-only ops that have always been open to any requester (keeper, guards, collectors call them); the ONLY ops open without an entry
def allowed(op, requester, path=None):
    """D1/D2 per-requester allow list. 26-11 fail closed: an op needs an entry in state/dume-allow.json or in ALLOW_DEFAULT (OPEN_READS excepted); a missing/unreadable/invalid dume-allow.json, or an op with no entry, is REFUSED (allow_reason() says why)."""
    return allow_reason(op, requester, path) is None
def allow_reason(op, requester, path=None):
    f = path or ST + "/dume-allow.json"; why = ""
    try:
        over = json.load(open(f))
        if not isinstance(over, dict): raise ValueError("not a JSON object")
    except Exception as e: over = None; why = "%s is missing, unreadable or invalid (%s)" % (f, type(e).__name__)
    lst = over.get(op) if over is not None and isinstance(over.get(op), list) else ALLOW_DEFAULT.get(op)
    if lst is None:
        if op in OPEN_READS: return None
        return why or "op %s has no entry in %s" % (op, f)
    return None if str(requester).lower() in [str(x).lower() for x in lst] else "requester %r is not on the allow list for %s" % (requester, op)
class Invalid(ValueError): pass
BUNDLE_DIR = ST + "/bundles"   # 25-11 branch.push: the only folders a bundle may come from are ~/wo/state and below (bundles go to ~/wo/state/bundles)
def bp_branch_check(b):
    """branch.push branch-name rules (shared by the validator and the consumer). Returns the name or raises Invalid. The repo default branch is checked by the consumer (needs a read)."""
    b = str(b or "")
    if not b or not re.fullmatch(r"[A-Za-z0-9._/-]+", b): raise Invalid("branch.push refused: branch %r must match ^[A-Za-z0-9._/-]+$" % b[:80])
    if b.startswith("-"): raise Invalid("branch.push refused: branch must not start with '-'")
    if ".." in b: raise Invalid("branch.push refused: branch must not contain '..'")
    if b.lower() in ("main", "master", "head") or b.endswith(("/", ".lock", ".")) or b.startswith(("/", "refs/")): raise Invalid("branch.push refused: branch %r is protected or malformed (main, master, HEAD, refs/ are never pushed)" % b)
    return b
def bp_bundle_check(path):
    path = str(path or "")
    if not path or "\0" in path: raise Invalid("branch.push refused: payload.bundle missing")
    real = os.path.realpath(path); base = os.path.realpath(ST) + os.sep
    if not real.startswith(base): raise Invalid("branch.push refused: bundle must be under %s (got %s)" % (ST, path[:120]))
    if not os.path.isfile(real): raise Invalid("branch.push refused: bundle file does not exist: %s" % path[:120])
    return real
def bp_check(branch, bundle, head):
    bp_branch_check(branch); bp_bundle_check(bundle)
    if not re.fullmatch(r"[0-9a-f]{40}", str(head or "")): raise Invalid("branch.push refused: payload.head must be the full 40-hex sha")
def canon(x): return json.dumps(x, sort_keys=True, separators=(",", ":"))
def make_key(op, repo, target, payload, requester, nonce=""):
    return hashlib.sha256(canon([op, repo, str(target), payload, requester, nonce]).encode()).hexdigest()[:24]
def validate(r):
    """raises Invalid; returns the request. Closed allow-list: nothing outside OPS, only our two repos. No merge op exists."""
    if not isinstance(r, dict) or r.get("v") != 1: raise Invalid("v must be 1")
    for k in ("key", "op", "repo", "requester"):
        if not r.get(k) or not isinstance(r[k], str): raise Invalid("missing " + k)
    if len(r["key"]) > 120 or not all(ch.isalnum() or ch in "-_.:" for ch in r["key"]): raise Invalid("key must be letters, digits, - _ . : (max 120)")
    if r["op"] not in OPS: raise Invalid("op %r not allowed (allowed: %s)" % (r["op"], ", ".join(OPS)))
    if r["repo"] not in REPOS.values() and r["repo"] not in READ_ONLY_REPOS.values(): raise Invalid("repo %r not allowed" % r["repo"])
    if r["repo"] == READ_ONLY_REPOS["bifrost"] and r["op"] == "git.ref.create" and re.fullmatch(r"refs/heads/row-[0-9]+", str((r.get("payload") or {}).get("ref", ""))): pass   # 06-12 Wanda (Alan go-live, defect clark-plan #2117): the ONE write allowed on bifrost-2.0, a new row-N branch; main, tags and every other ref refused
    elif feedtest_on(r):   # row 2315: three write ops, jarvis only, names jarvis-2315-feedtestX only (branch/ref checked below, PR head checked again in the consumer)
        if str(r["requester"]).lower() != "jarvis": raise Invalid("%s on %s is for jarvis only" % (r["op"], r["repo"]))
    elif r["repo"] in READ_ONLY_REPOS.values() and r["op"] not in READ_ONLY_OPS: raise Invalid("repo %r is read-only here: allowed ops %s" % (r["repo"], ", ".join(READ_ONLY_OPS)))
    _why = allow_reason(r["op"], r["requester"])
    if _why: raise Invalid(_why)
    if not isinstance(r.get("payload", {}), dict): raise Invalid("payload must be an object")
    if r["op"] not in ("batch", "app.get", "git.commit.files", "git.ref.create", "issue.get.many", "issue.create", "pr.create", "run.list", "pr.list", "git.fetch", "ruleset.get", "ruleset.raw", "ruleset.update_required_checks", "project.items.list", "commit.checks", "issue.list", "release.list", "commit.list", "pr.search", "repo.get", "commit.get", "release.assets", "release.create_draft", "release.asset_upload", "workflow.run", "branch.push", "git.ref.delete", "release.delete_draft", "events.list", "refs.list") and not str(r.get("target") or "").isdigit(): raise Invalid("target must be an issue number")
    if r["op"] == "issue.get.many":
        rows = (r.get("payload") or {}).get("rows")
        if not isinstance(rows, list) or not rows or len(rows) > 60 or not all(isinstance(x, int) and x > 0 for x in rows): raise Invalid("issue.get.many needs payload.rows: 1-60 issue numbers")
    p = r.get("payload") or {}
    if r["op"] == "pr.merge":
        if not re.fullmatch(r"[0-9a-f]{40}", str(p.get("sha") or "")): raise Invalid("pr.merge needs payload.sha = full 40-hex expected head sha")
        if p.get("method", "squash") not in ("squash", "merge", "rebase"): raise Invalid("method must be squash|merge|rebase")
        if re.search(r"co-authored-by|@\w", str(p.get("subject") or ""), re.I): raise Invalid("commit subject must not contain names or Co-Authored-By")
    if r["op"] == "issue.create":   # 22-11 (Alan): target is not an issue number (the issue does not exist yet)
        if not p.get("title") or not isinstance(p["title"], str) or len(p["title"]) > 256: raise Invalid("issue.create needs payload.title (string, max 256)")
        if p.get("body") is not None and not isinstance(p["body"], str): raise Invalid("issue.create payload.body must be a string")
        for k in ("labels", "assignees"):
            if p.get(k) is not None and not (isinstance(p[k], list) and all(isinstance(x, str) and x for x in p[k])): raise Invalid("issue.create payload.%s must be a list of strings" % k)
    if r["op"] == "pr.create":
        for k in ("head", "base", "title"):
            if not p.get(k) or not isinstance(p[k], str): raise Invalid("pr.create needs payload." + k)
        if feedtest_on(r):   # row 2315: a DRAFT PR from a same-repo jarvis-2315-feedtestX branch into main, nothing else
            if set(p) - {"head", "base", "title", "body", "draft"}: raise Invalid("pr.create on bifrost-2.0 takes only head, base, title, body, draft")
            if p.get("draft") is not True: raise Invalid("pr.create on bifrost-2.0 must be a draft (payload.draft true)")
            if p.get("base") != "main": raise Invalid("pr.create on bifrost-2.0: base must be 'main'")
            feedtest_branch(p.get("head"))
    if r["op"] == "pr.close" and feedtest_on(r):   # row 2315: the PR head is read and checked again in the consumer
        if set(p) - {"comment"}: raise Invalid("pr.close on bifrost-2.0 takes only payload.comment")
    if r["op"] == "branch.push":   # 25-11: target = branch name; payload.bundle (path under ~/wo/state) and payload.head (40 hex); code repo only; never force
        if r["repo"] != REPOS["code"] and not feedtest_on(r): raise Invalid("branch.push works on %s only" % REPOS["code"])
        if feedtest_on(r): feedtest_branch(r.get("target"))
        if set(p) - {"bundle", "head"}: raise Invalid("branch.push takes only payload.bundle and payload.head")
        bp_check(r.get("target"), p.get("bundle"), p.get("head"))
    if r["op"] == "pr.ready":   # 25-11: target = PR number; no payload; code repo only
        if r["repo"] != REPOS["code"] and not feedtest_on(r): raise Invalid("pr.ready works on %s only" % REPOS["code"])
        if p: raise Invalid("pr.ready takes no payload")
    if r["op"] == "pr.retarget":   # 25-11: target = PR number; payload.base must be 'main'; code repo only
        if r["repo"] != REPOS["code"]: raise Invalid("pr.retarget works on %s only" % REPOS["code"])
        if set(p) - {"base"}: raise Invalid("pr.retarget takes only payload.base")
        if p.get("base") != "main": raise Invalid("pr.retarget refused: base must be 'main' (got %r)" % (p.get("base"),))
    if r["op"] == "run.list":
        for k in ("workflow", "branch", "event"):
            if p.get(k) is not None and not re.fullmatch(r"[A-Za-z0-9_.\-/]{1,100}", str(p[k])): raise Invalid("run.list payload.%s has bad characters" % k)
        if p.get("created") is not None and not re.fullmatch(r"[0-9T:Z.\-]{4,60}", str(p["created"])): raise Invalid("run.list payload.created has bad characters")
        if p.get("status") is not None and p["status"] not in RUN_STATUSES: raise Invalid("run.list payload.status must be one of %s" % "|".join(RUN_STATUSES))
        if p.get("page") is not None and (not isinstance(p["page"], int) or isinstance(p["page"], bool) or not 1 <= p["page"] <= 1000): raise Invalid("run.list payload.page must be 1-1000")
        # reads2 (22-11): payload.workflow is optional now: without it the repo-wide run list (GET actions/runs) is read
        if not isinstance(p.get("per_page", 10), int) or not 1 <= p.get("per_page", 10) <= 100: raise Invalid("per_page must be 1-100")
    if r["op"] == "project.item.unarchive":   # WRITE: target = issue number; payload.project (default 3), payload.dry_run
        pj = p.get("project", 3)
        if not isinstance(pj, int) or isinstance(pj, bool) or not 1 <= pj <= 999: raise Invalid("project.item.unarchive payload.project must be an integer 1-999")
        if p.get("dry_run") is not None and p["dry_run"] is not True: raise Invalid("project.item.unarchive payload.dry_run must be true")
        if set(p) - {"project", "dry_run"}: raise Invalid("project.item.unarchive takes only payload.project and payload.dry_run")
    if r["op"] == "board.archive":   # WRITE: target = issue number; payload.project (default 3), payload.dry_run (true = read the item, archive nothing)
        pj = p.get("project", 3)
        if not isinstance(pj, int) or isinstance(pj, bool) or not 1 <= pj <= 999: raise Invalid("board.archive payload.project must be an integer 1-999")
        if p.get("dry_run") is not None and p["dry_run"] is not True: raise Invalid("board.archive payload.dry_run must be true")
        if set(p) - {"project", "dry_run"}: raise Invalid("board.archive takes only payload.project and payload.dry_run")
    if r["op"] == "run.log":   # 23-11 READ op: target = run id; payload.job (job id or name substring), payload.failed_only (true), payload.full (true, 26-11: save the whole masked log on the tower)
        if set(p) - {"job", "failed_only", "full"}: raise Invalid("run.log takes only payload.job, payload.failed_only and payload.full")
        if p.get("job") is not None and (not isinstance(p["job"], (str, int)) or isinstance(p["job"], bool) or not 1 <= len(str(p["job"])) <= 100): raise Invalid("run.log payload.job must be a job id or a name part (1-100 characters)")
        if p.get("failed_only") is not None and p["failed_only"] is not True: raise Invalid("run.log payload.failed_only must be true")
        if p.get("full") is not None and p["full"] is not True: raise Invalid("run.log payload.full must be true")
    if r["op"] == "project.items.list":   # D7 READ op: payload.project = project number (default 3), nothing else
        pj = p.get("project", 3)
        if not isinstance(pj, int) or isinstance(pj, bool) or not 1 <= pj <= 999: raise Invalid("project.items.list payload.project must be an integer 1-999")
        if set(p) - {"project"}: raise Invalid("project.items.list takes only payload.project")
    if r["op"] == "events.list": validate_events_list(p)
    if r["op"] == "refs.list": validate_refs_list(p)
    if r["op"] == "pr.list":   # READ op (22-11): newest N merged PRs; n is a count, not a throttle. reads2: payload.state (open|closed|all) = the paged list form with full fields
        if p.get("state") is not None and p["state"] not in ("open", "closed", "all"): raise Invalid("pr.list payload.state must be open|closed|all")
        if not isinstance(p.get("n", 20), int) or isinstance(p.get("n", 20), bool) or not 1 <= p.get("n", 20) <= (5000 if p.get("state") else 500): raise Invalid("pr.list payload.n must be an integer 1-500 (1-5000 with payload.state)")
        validate_max_pages(p, "pr.list")
        if p.get("since") is not None and (p.get("state") is None or not re.fullmatch(r"[0-9T:Z.\-]{10,40}", str(p["since"]))): raise Invalid("pr.list payload.since: an ISO time such as 2026-11-22T00:00:00Z, only with payload.state")
        if p.get("merged_since") is not None and (p.get("state") != "closed" or not isinstance(p["merged_since"], str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", p["merged_since"])): raise Invalid("pr.list payload.merged_since: an ISO time such as 2026-11-22T00:00:00Z, only with payload.state closed")   # row 2305: keep only PRs merged at or after it; send payload.since too (the paging stop)
    if r["op"] == "commit.checks":
        if not re.fullmatch(r"[0-9a-f]{40}", str(p.get("sha") or "")): raise Invalid("commit.checks needs payload.sha = full 40-hex sha")
        validate_max_pages(p, "commit.checks")
    if r["op"] == "issue.comments.list":
        if p.get("since") is not None and not re.fullmatch(r"[0-9T:Z.\-]{10,40}", str(p["since"])): raise Invalid("issue.comments.list payload.since: an ISO time such as 2026-11-22T00:00:00Z")
        validate_max_pages(p, "issue.comments.list")
    if r["op"] in READS3: validate_reads3(r["op"], p)
    if r["op"] in READS4 or r["op"] == "pr.get": validate_reads4(r["op"], p)
    if r["op"] == "issue.title.edit":   # 25-11 WRITE: target = the issue number; payload.title = the full new title
        if not isinstance(p.get("title"), str) or not p["title"].strip() or len(p["title"]) > 256: raise Invalid("issue.title.edit needs payload.title: a non-empty string, max 256")
        if set(p) - {"title"}: raise Invalid("issue.title.edit takes only payload.title")
    if r["op"] == "issue.comment.edit":   # WRITE: target = the comment id; payload.body = the full new text
        if not isinstance(p.get("body"), str) or not p["body"].strip() or len(p["body"]) > 65536: raise Invalid("issue.comment.edit needs payload.body: a non-empty string, max 65536")
        if set(p) - {"body"}: raise Invalid("issue.comment.edit takes only payload.body")
    if r["op"] == "git.fetch" and p.get("refs") is not None:   # D1 multi-ref form (22-11): payload.refs = list of 1..GIT_FETCH_MAX_REFS refs, ONE git fetch; no payload.ref / payload.sha with it
        rs = p["refs"]
        if not isinstance(rs, list) or not 1 <= len(rs) <= GIT_FETCH_MAX_REFS: raise Invalid("git.fetch payload.refs must be a list of 1-%d refs" % GIT_FETCH_MAX_REFS)
        if p.get("ref") is not None or p.get("sha") is not None: raise Invalid("git.fetch: payload.refs cannot be combined with payload.ref or payload.sha")
        for x in rs:
            if not isinstance(x, str) or not good_fetch_ref(x): raise Invalid("git.fetch payload.refs entry %r: a branch name, refs/heads/<branch> or pull/<n>/head" % (x if isinstance(x, str) else type(x).__name__))
    elif r["op"] == "git.fetch":   # D1: READ op; never writes to GitHub, never touches a remote ref. ref = branch name, refs/heads/<b>, or pull/<n>/head
        ref = str(p.get("ref") or "")
        if not good_fetch_ref(ref): raise Invalid("git.fetch needs payload.ref: a branch name, refs/heads/<branch>, pull/<n>/head or refs/tags/<tag>")
        if p.get("sha") is not None and not re.fullmatch(r"[0-9a-f]{40}", str(p["sha"])): raise Invalid("git.fetch payload.sha must be 40 hex")
    if r["op"] == "pr.diff":   # D1: READ op, target = PR number
        if p.get("max_chars") is not None and (not isinstance(p["max_chars"], int) or isinstance(p["max_chars"], bool) or not 1000 <= p["max_chars"] <= 800000): raise Invalid("pr.diff payload.max_chars must be 1000-800000")
    if r["op"] in LEDGER_OPS:   # D2: same checks as the ledger CLI (ledger_cmds.plan repeats them against the row); target = ledger row
        if r["repo"] != REPOS["plan"]: raise Invalid("ledger ops take repo clark-plan (the ledger rows are plan issues)")
        if r["op"] == "ledger.release" and not re.fullmatch(r"none|\d+(\.\d+)*", str(p.get("release") or "")): raise Invalid("ledger.release needs payload.release: a version like 1.3.5, or none")
        if r["op"] == "ledger.own" and str(p.get("owner") or "").lower() not in OWNERS: raise Invalid("ledger.own needs payload.owner: " + "|".join(OWNERS))
        if r["op"] == "ledger.correct":
            if not isinstance(p.get("stage"), int) or isinstance(p.get("stage"), bool) or not 0 <= p["stage"] <= 8: raise Invalid("ledger.correct needs payload.stage 0..8")
            if not str(p.get("reason") or r.get("reason") or "").strip(): raise Invalid("ledger.correct needs a reason (payload.reason or the request reason)")
        if r["op"] == "ledger.sizereason":
            if p.get("clear") is not None and p["clear"] is not True: raise Invalid("ledger.sizereason payload.clear must be true")
            if p.get("clear"):
                if str(p.get("reason") or "").strip(): raise Invalid("ledger.sizereason: clear and reason cannot be used together")
            elif not str(p.get("reason") or r.get("reason") or "").strip(): raise Invalid("ledger.sizereason needs a reason")
        if r["op"] == "ledger.remove":   # row 2263: target = the row; no payload; the reason is required (the archive file and the log line carry it)
            if p: raise Invalid("ledger.remove takes no payload")
            if not str(r.get("reason") or "").strip(): raise Invalid("ledger.remove needs a reason")
        if r["op"] == "ledger.dispose":   # row 2263: payload exactly {kind, ref}; same checks as ledger_cmds dispose
            if set(p) != {"kind", "ref"}: raise Invalid("ledger.dispose payload is exactly kind and ref")
            if p["kind"] not in DISPOSE_KINDS: raise Invalid("ledger.dispose payload.kind: " + "|".join(DISPOSE_KINDS))
            if not isinstance(p["ref"], str) or not p["ref"].strip() or len(p["ref"]) > 200 or "\n" in p["ref"]: raise Invalid("ledger.dispose payload.ref: one line of text, 1 to 200 characters")
            if not str(r.get("reason") or "").strip(): raise Invalid("ledger.dispose needs a reason")
        if r["op"] == "ledger.setpr":   # row 2264: payload exactly {pr, repo}; the first PR of a row only (no replace-merged, no body override: those flags are not carried)
            if not {"pr", "repo"} <= set(p) <= {"pr", "repo", "replace_merged", "replace_closed"}: raise Invalid("ledger.setpr payload is pr and repo, and the optional flags replace_merged and replace_closed")
            if "replace_merged" in p and not isinstance(p["replace_merged"], bool): raise Invalid("ledger.setpr payload.replace_merged: true or false")   # row 2286
            if "replace_closed" in p and not isinstance(p["replace_closed"], bool): raise Invalid("ledger.setpr payload.replace_closed: true or false")   # row 2296
            if p.get("replace_merged") is True and p.get("replace_closed") is True: raise Invalid("ledger.setpr: replace_merged and replace_closed cannot be used together")
            if not isinstance(p["pr"], int) or isinstance(p["pr"], bool) or p["pr"] < 1: raise Invalid("ledger.setpr payload.pr: a PR number")
            if p["repo"] not in SETPR_REPOS: raise Invalid("ledger.setpr needs --repo: " + " | ".join(SETPR_REPOS))
            if not str(r.get("reason") or "").strip(): raise Invalid("ledger.setpr needs a reason")
        if r["op"] == "ledger.create":   # row 2261: payload {title, src} plus optional by (must be the requester) and ts (whole seconds, the event time); target = a whole row number 1..999999; no stage, owner or release field
            if not {"title", "src"} <= set(p) <= {"title", "src", "by", "ts"}: raise Invalid("ledger.create payload is title and src, plus the optional by and ts")
            if not re.fullmatch(r"[1-9][0-9]{0,5}", str(r.get("target") or "")): raise Invalid("ledger.create target must be a whole row number from 1 to 999999")
            for k, n in (("title", 300), ("src", 200)):
                v = p[k]
                if not isinstance(v, str) or not v.strip() or len(v) > n or "\n" in v or v.startswith("--"): raise Invalid("ledger.create payload.%s: one line of text, 1 to %d characters, not starting with --" % (k, n))
            if "by" in p and p["by"] != r["requester"]: raise Invalid("ledger.create payload.by must be the requester")
            if "ts" in p and (not isinstance(p["ts"], int) or isinstance(p["ts"], bool) or not 1 <= p["ts"] <= 4102444800): raise Invalid("ledger.create payload.ts: whole seconds")
        if r["op"] == "ledger.entered":   # row 2309: the one-time entered backfill; payload exactly {entered, if_rev}; target = the ledger row; no stage, sub_state or other field; the request reason is required (one line)
            if set(p) != {"entered", "if_rev"}: raise Invalid("ledger.entered payload is exactly entered and if_rev")
            if not re.fullmatch(r"[1-9][0-9]{0,5}", str(r.get("target") or "")): raise Invalid("ledger.entered target must be a whole row number from 1 to 999999")
            if not isinstance(p["entered"], int) or isinstance(p["entered"], bool) or not 0 <= p["entered"] <= int(time.time()) + 60: raise Invalid("ledger.entered payload.entered: whole seconds from 0 up to now plus 60")
            if not isinstance(p["if_rev"], int) or isinstance(p["if_rev"], bool) or p["if_rev"] < 0: raise Invalid("ledger.entered payload.if_rev: the whole revision the row was read at")
            if not isinstance(r.get("reason"), str) or not r["reason"].strip() or "\n" in r["reason"] or len(r["reason"]) > 300: raise Invalid("ledger.entered needs a reason: one line, 1 to 300 characters")
        if r["op"] == "ledger.report":   # row 2275: a builder's report; payload {branch, head, tests} plus waiting_on (may be empty); target = the ledger row; no stage field (the stage rule lives in ledger_cmds)
            if not {"branch", "head", "tests"} <= set(p) <= {"branch", "head", "tests", "waiting_on"}: raise Invalid("ledger.report payload is branch, head, tests and waiting_on")
            if not str(r.get("target") or "").isdigit(): raise Invalid("ledger.report target must be the ledger row number")
            if not isinstance(p["branch"], str) or len(p["branch"]) > 200: raise Invalid("ledger.report payload.branch: a branch name of 1 to 200 characters")
            try: bp_branch_check(p["branch"])
            except Invalid as e: raise Invalid("ledger.report payload.branch: %s" % e)
            if not isinstance(p["head"], str) or not re.fullmatch(r"[0-9a-f]{40}", p["head"]): raise Invalid("ledger.report payload.head: 40 lowercase hex characters")
            if p["tests"] not in ("pass", "fail", "not_checked"): raise Invalid("ledger.report payload.tests: pass | fail | not_checked")
            w = p.get("waiting_on", "")
            if not isinstance(w, str) or len(w) > 120 or "\n" in w or w.startswith("--"): raise Invalid("ledger.report payload.waiting_on: one line of text, 0 to 120 characters, not starting with --")
        if r["op"] == "ledger.epic_split":   # row 1726: payload exactly {title, parts}; target = the epic row
            import ledger_epic_split as ES
            try: ES.check_payload(r.get("target"), p)
            except ES.Bad as e: raise Invalid("ledger.epic_split refused: %s" % e)
    if r["op"] == "workflow.run": validate_workflow_run(r, p)
    if r["op"] in ("release.create_draft", "release.asset_upload"): validate_release_write(r["op"], p)
    if r["op"] == "git.ref.delete":
        if set(p) - {"ref"}: raise Invalid("git.ref.delete takes only payload.ref")
        feedtest_ref(p.get("ref")) if feedtest_on(r) else rehearsal_ref(p.get("ref"))
    if r["op"] == "release.delete_draft":
        if set(p) - {"tag"}: raise Invalid("release.delete_draft takes only payload.tag")
        rehearsal_tag(p.get("tag"))
    if r["op"] == "run.artifact.download":
        if set(p) - {"name"}: raise Invalid("run.artifact.download takes only payload.name (the save directory is fixed by the consumer)")
        artifact_name(p.get("name"))
    if r["op"] in RULESET_OPS: validate_ruleset(r, p)
    if r["op"] == "app.get": validate_app_get(r, p)
    if r["op"] == "git.commit.files": validate_commit_files(r, p)
    if r["op"] in ("run.rerun", "run.cancel", "run.jobs", "run.get", "run.log", "run.artifact.download") and not str(r.get("target") or "").isdigit(): raise Invalid("target must be a run id")
    def bad_item(pl): return not re.fullmatch(r"(PVTI_[A-Za-z0-9_-]+|[0-9]{3,})", str(pl.get("item_id") or ""))   # 23-11 auto-heal: empty or unexpanded ($ITEM) item ids never reach GitHub
    if r["op"] == "project.field.set" and bad_item(p): raise Invalid("refused: item id must be a PVTI_ node id or the numeric item id (got empty or unexpanded variable)")
    if r["op"] == "batch":
        steps = (r.get("payload") or {}).get("steps")
        if not isinstance(steps, list) or not steps or len(steps) > 10: raise Invalid("batch needs 1-10 steps")
        for s in steps:
            if s.get("op") not in OPS or s.get("op") == "batch" or s.get("op") in LEDGER_OPS or s.get("op") == "git.fetch" or str(s.get("op")).startswith(("ruleset.", "release.", "workflow.")) or s.get("op") in ("git.commit.files", "git.ref.delete", "run.artifact.download"): raise Invalid("bad batch step op")
    return r
GIT_FETCH_MAX_REFS = 120
def validate_workflow_run(r, p):
    """24-11: workflow.run. target = workflow file (plain name ending .yml/.yaml, no slash); payload.ref = branch or tag name; payload.inputs = optional {string: string}. Nothing else."""
    wf = str(r.get("target") or "")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,98}\.ya?ml", wf) or ".." in wf: raise Invalid("workflow.run target must be a plain workflow file name ending .yml or .yaml (no slash)")
    if set(p) - {"ref", "inputs"}: raise Invalid("workflow.run takes only payload.ref and payload.inputs")
    ref = p.get("ref")
    if not (isinstance(ref, str) and re.fullmatch(r"[A-Za-z0-9._/-]{1,200}", ref) and not ref.startswith(("/", "-")) and ".." not in ref and not ref.endswith(("/", ".lock")) and "//" not in ref and not ref.startswith("refs/")): raise Invalid("workflow.run payload.ref must be a branch or tag name (letters, digits, . _ / -)")
    ins = p.get("inputs")
    if ins is not None:
        if not isinstance(ins, dict) or len(ins) > 25: raise Invalid("workflow.run payload.inputs must be an object of up to 25 string values")
        for k, v in ins.items():
            if not (isinstance(k, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]{0,99}", k)): raise Invalid("workflow.run input name %r: letters, digits, _ -" % (k if isinstance(k, str) else type(k).__name__))
            if not isinstance(v, str) or len(v) > 2000 or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", v): raise Invalid("workflow.run input %s must be a string (max 2000, no control characters)" % k)
FEEDTEST_PREFIX = "jarvis-2315-feedtest"   # row 2315 (Alan 14-12 ~11:56 Irish via Wanda): the ONLY branch names the three feedtest ops may touch on bifrost-2.0
FEEDTEST_OPS = ("branch.push", "pr.ready", "git.ref.delete", "pr.create", "pr.close")
def feedtest_on(r):
    """True when request r is a write on bifrost-2.0; only FEEDTEST_OPS from jarvis are ever allowed there (the 06-12 row-N git.ref.create stays a separate rule)."""
    return r.get("repo") == READ_ONLY_REPOS["bifrost"] and r.get("op") in FEEDTEST_OPS
def feedtest_branch(b):
    """jarvis-2315-feedtest, optionally followed by [A-Za-z0-9._-]* (no slash, no '..', no '.lock'). Returns the name or raises Invalid."""
    b = str(b or "")
    if not re.fullmatch(re.escape(FEEDTEST_PREFIX) + r"[A-Za-z0-9._-]*", b) or ".." in b or b.endswith((".lock", ".")): raise Invalid("refused: on bifrost-2.0 only branches named %sX may be touched, got %r" % (FEEDTEST_PREFIX, b[:80]))
    return b
def feedtest_ref(ref):
    """refs/heads/jarvis-2315-feedtestX (or heads/...). Returns 'heads/<name>' or raises Invalid; tags and every other ref are refused."""
    m = re.fullmatch(r"(?:refs/)?heads/([^/]+)", ref) if isinstance(ref, str) else None
    if not m: raise Invalid("refused: on bifrost-2.0 only refs/heads/%sX may be deleted, got %r" % (FEEDTEST_PREFIX, str(ref)[:80]))
    return "heads/" + feedtest_branch(m.group(1))
REHEARSAL_PREFIX = "rehearsal-"   # the ONLY ref / tag names the delete ops may touch
def rehearsal_tag(t):
    """a bare tag or branch name: rehearsal- plus letters, digits . _ - (no slash, no '..', not .lock). Returns it or raises Invalid."""
    if not (isinstance(t, str) and t.startswith(REHEARSAL_PREFIX) and len(t) <= 100 and re.fullmatch(r"rehearsal-[A-Za-z0-9._-]+", t) and ".." not in t and not t.endswith((".lock", "."))):
        raise Invalid("refused: only names starting with %r (letters, digits, . _ -, no slash) may be deleted, got %r" % (REHEARSAL_PREFIX, str(t)[:80]))
    return t
def rehearsal_ref(ref):
    """refs/tags/rehearsal-X, refs/heads/rehearsal-X (or tags/..., heads/...). Returns 'tags/rehearsal-X' or 'heads/rehearsal-X' or raises Invalid."""
    m = re.fullmatch(r"(?:refs/)?(tags|heads)/([^/]+)", ref) if isinstance(ref, str) else None
    if not m: raise Invalid("refused: only refs/tags/%sX or refs/heads/%sX may be deleted, got %r" % (REHEARSAL_PREFIX, REHEARSAL_PREFIX, str(ref)[:80]))
    return "%s/%s" % (m.group(1), rehearsal_tag(m.group(2)))
def artifact_name(n):
    if not (isinstance(n, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", n) and ".." not in n): raise Invalid("run.artifact.download needs payload.name: letters, digits, . _ - (max 100)")
    return n
def validate_release_write(op, p):
    """24-11 (Wanda): release.create_draft (payload tag, title, notes_file, prerelease=false) and release.asset_upload (payload release_id, file, optional name). Drafts only: there is no draft/publish switch in the payload; unknown keys are refused."""
    ok = {"release.create_draft": ("tag", "title", "notes_file", "prerelease"), "release.asset_upload": ("release_id", "file", "name")}[op]
    bad = [k for k in p if k not in ok]
    if bad: raise Invalid("%s: unknown payload keys %s (allowed: %s)" % (op, bad, ", ".join(ok)))
    def path_ok(v): return isinstance(v, str) and v.startswith("/") and ".." not in v.split("/") and not re.search(r"[\x00-\x1f]", v) and len(v) <= 400
    if op == "release.create_draft":
        if not (isinstance(p.get("tag"), str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", p["tag"]) and ".." not in p["tag"] and not p["tag"].endswith(".lock")): raise Invalid("release.create_draft needs payload.tag: an existing tag name")
        if not (isinstance(p.get("title"), str) and p["title"].strip() and len(p["title"]) <= 256 and not re.search(r"[\x00-\x1f]", p["title"])): raise Invalid("release.create_draft needs payload.title (one line, max 256)")
        if not path_ok(p.get("notes_file")): raise Invalid("release.create_draft needs payload.notes_file: an absolute path on the tower")
        if p.get("prerelease") is not None and not isinstance(p["prerelease"], bool): raise Invalid("release.create_draft payload.prerelease must be true or false")
    else:
        if not (isinstance(p.get("release_id"), int) and not isinstance(p.get("release_id"), bool) and p["release_id"] > 0): raise Invalid("release.asset_upload needs payload.release_id (integer)")
        if not path_ok(p.get("file")): raise Invalid("release.asset_upload needs payload.file: an absolute path on the tower")
        if p.get("name") is not None and not (isinstance(p["name"], str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", p["name"])): raise Invalid("release.asset_upload payload.name: letters, digits, . _ - (max 128)")
READS3 = ("issue.list", "release.list", "commit.list", "pr.search", "release.assets")
ISO_RE = r"[0-9T:Z.\-+]{10,40}"
def _int_in(p, k, lo, hi, op):
    if p.get(k) is not None and (not isinstance(p[k], int) or isinstance(p[k], bool) or not lo <= p[k] <= hi): raise Invalid("%s payload.%s must be an integer %d-%d" % (op, k, lo, hi))
def validate_reads3(op, p):
    """reads3 READ ops (22-11, Wanda): issue.list, release.list, commit.list, pr.search. Unknown payload keys are refused."""
    allowed_keys = dict({"issue.list": ("labels", "labels_match", "state", "n", "max_pages"), "release.list": ("n", "max_pages"), "release.assets": ("n", "max_pages"), "commit.list": ("ref", "since", "until", "path", "n", "max_pages"), "pr.search": ("query", "state", "merged", "n", "max_pages")})[op]
    bad = [k for k in p if k not in allowed_keys]
    if bad: raise Invalid("%s: unknown payload keys %s (allowed: %s)" % (op, bad, ", ".join(allowed_keys)))
    validate_max_pages(p, op); _int_in(p, "n", 1, 1000 if op == "pr.search" else 5000, op)
    if op == "pr.search" and p.get("max_pages") is not None and p["max_pages"] > 10: raise Invalid("pr.search payload.max_pages must be 1-10 (the search API stops at 1000 results)")
    if op == "issue.list":
        if p.get("state") is not None and p["state"] not in ("open", "closed", "all"): raise Invalid("issue.list payload.state must be open|closed|all")
        if p.get("labels_match") is not None and p["labels_match"] not in ("any", "all"): raise Invalid("issue.list payload.labels_match must be any|all")
        ls = p.get("labels")
        if ls is not None and (not isinstance(ls, list) or not 1 <= len(ls) <= 20 or not all(isinstance(x, str) and 1 <= len(x) <= 100 and "," not in x and x == x.strip() and not re.search(r"[\x00-\x1f]", x) for x in ls) or len(set(ls)) != len(ls)): raise Invalid("issue.list payload.labels must be 1-20 unique label names (no commas)")
        if p.get("labels_match") is not None and not ls: raise Invalid("issue.list payload.labels_match needs payload.labels")
    if op == "commit.list":
        if p.get("ref") is not None and not (isinstance(p["ref"], str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}", p["ref"]) and ".." not in p["ref"]): raise Invalid("commit.list payload.ref: a branch name, tag or sha")
        for k in ("since", "until"):
            if p.get(k) is not None and not (isinstance(p[k], str) and re.fullmatch(ISO_RE, p[k])): raise Invalid("commit.list payload.%s: an ISO time such as 2026-11-22T00:00:00Z" % k)
        if p.get("path") is not None and not (isinstance(p["path"], str) and re.fullmatch(r"[A-Za-z0-9._/ @+-]{1,300}", p["path"]) and ".." not in p["path"]): raise Invalid("commit.list payload.path: a repo-relative file or folder path")
    if op == "pr.search":
        q = p.get("query")
        if not isinstance(q, str) or not q.strip() or len(q) > 200 or re.search(r"[\x00-\x1f]", q): raise Invalid("pr.search needs payload.query: text, max 200 characters, one line")
        if re.search(r"(?i)(^|\s)-?(repo|org|user|type|is|in):", q): raise Invalid("pr.search payload.query is plain text: no repo:/org:/user:/type:/is:/in: qualifiers (use payload.state and payload.merged)")
        if p.get("state") is not None and p["state"] not in ("open", "closed", "all"): raise Invalid("pr.search payload.state must be open|closed|all")
        if p.get("merged") is not None and not isinstance(p["merged"], bool): raise Invalid("pr.search payload.merged must be true or false")
def validate_events_list(p):
    """28-11 READ op events.list: payload.repo (one of our team repos), payload.etag (str, optional), payload.page (int 1-10, default 1), payload.per_page (int 1-100, default 30; 29-11). Nothing else."""
    if set(p) - {"repo", "etag", "page", "per_page"}: raise Invalid("events.list takes only payload.repo, payload.etag, payload.page and payload.per_page")
    if p.get("repo") not in list(REPOS.values()) + [READ_ONLY_REPOS["bifrost"]]: raise Invalid("events.list payload.repo must be one of: %s" % ", ".join(list(REPOS.values()) + [READ_ONLY_REPOS["bifrost"]]))   # 02-12 Wanda (Alan 19:3x): bifrost-2.0 is read-only, events.list is a READ op, so merge_failed/merge tick can poll it
    if "etag" in p and (not isinstance(p["etag"], str) or not p["etag"] or len(p["etag"]) > 200 or not p["etag"].isprintable()): raise Invalid("events.list payload.etag must be a non-empty printable string (max 200)")
    if "page" in p and (not isinstance(p["page"], int) or isinstance(p["page"], bool) or not 1 <= p["page"] <= 10): raise Invalid("events.list payload.page must be an integer 1-10")
    if "per_page" in p and (not isinstance(p["per_page"], int) or isinstance(p["per_page"], bool) or not 1 <= p["per_page"] <= 100): raise Invalid("events.list payload.per_page must be an integer 1-100")
def validate_refs_list(p):
    """28-11 READ op refs.list: payload.prefix only (required): one line, max 100 chars of [A-Za-z0-9._/-], starting with tags/ or heads/ (e.g. tags/v1.3.16). The repo is the request's repo."""
    if set(p) - {"prefix"}: raise Invalid("refs.list takes only payload.prefix")
    x = p.get("prefix")
    if not isinstance(x, str) or not x: raise Invalid("refs.list needs payload.prefix (e.g. tags/v1.3.16)")
    if len(x) > 100 or not re.fullmatch(r"[A-Za-z0-9._/-]+", x): raise Invalid("refs.list payload.prefix: max 100 chars of letters, digits, . _ / -")
    if not x.startswith(("tags/", "heads/")): raise Invalid("refs.list payload.prefix must start with tags/ or heads/")
    if ".." in x or "//" in x: raise Invalid("refs.list payload.prefix must not contain .. or //")
READS4 = ("issue.timeline", "repo.get", "commit.get")
def validate_reads4(op, p):
    """reads4 READ ops (22-11, Wanda): issue.timeline (target = issue number), repo.get, commit.get (payload.ref = tag, branch or sha), and the optional payload.reviews on pr.get. Unknown payload keys are refused."""
    allowed_keys = {"issue.timeline": ("n", "max_pages"), "repo.get": (), "commit.get": ("ref",), "pr.get": ("reviews",)}[op]
    bad = [k for k in p if k not in allowed_keys]
    if bad: raise Invalid("%s: unknown payload keys %s (allowed: %s)" % (op, bad, ", ".join(allowed_keys) or "none"))
    if op == "issue.timeline": validate_max_pages(p, op); _int_in(p, "n", 1, 5000, op)
    if op == "pr.get" and p.get("reviews") is not None and not isinstance(p["reviews"], bool): raise Invalid("pr.get payload.reviews must be true or false")
    if op == "commit.get" and not (isinstance(p.get("ref"), str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}", p["ref"]) and ".." not in p["ref"]): raise Invalid("commit.get needs payload.ref: a tag, branch name or sha")
RUN_STATUSES = ("queued", "in_progress", "completed", "failure", "success")
def validate_max_pages(p, op):
    if p.get("max_pages") is not None and (not isinstance(p["max_pages"], int) or isinstance(p["max_pages"], bool) or not 1 <= p["max_pages"] <= 50): raise Invalid("%s payload.max_pages must be 1-50" % op)
def good_fetch_ref(ref):
    """same ref rule as the single-ref git.fetch: branch, refs/heads/<b>, pull/<n>/head, or (D7, 22-11) refs/tags/<tag> (fetched to refs/mirror/tags/<tag>). Pure."""
    if ref.startswith("refs/tags/"): return bool(re.fullmatch(r"refs/tags/[A-Za-z0-9][A-Za-z0-9._-]{0,99}", ref)) and ".." not in ref and not ref.endswith(".lock")
    return bool(re.fullmatch(r"(refs/heads/)?[A-Za-z0-9][A-Za-z0-9._/-]{0,199}|pull/[0-9]{1,7}/head", ref)) and ".." not in ref and not ref.endswith(("/", ".lock")) and "//" not in ref and not (ref.startswith("pull/") and not re.fullmatch(r"pull/[0-9]{1,7}/head", ref))
def request(op, repo, target, payload, requester, reason="", key=None, nonce=""):
    repo = REPOS.get(repo, repo)
    return dict(v=1, key=key or make_key(op, repo, target, payload, requester, nonce), op=op, repo=repo, target=str(target or ""), payload=payload or {}, requester=requester, reason=reason, ts=int(time.time()))
def switch_on(name, path=None):
    """Migration switch for one writer. state/dume-switch.json {"board_cleanup": true, ...}. Missing file or key = OFF. Wanda flips one at a time."""
    try: return bool(json.load(open(path or ST + "/dume-switch.json")).get(name))
    except Exception: return False
def mode():
    """consumer mode: 'live' only if state/dume-mode says so (and DUME_DRY is not 1). Default and any error = 'dry'."""
    if os.environ.get("DUME_DRY") == "1": return "dry"
    try: return "live" if open(ST + "/dume-mode").read().strip() == "live" else "dry"
    except Exception: return "dry"
async def connect():
    import nats, ledger
    nc = await nats.connect(ledger.URL, connect_timeout=5, max_reconnect_attempts=2, **ledger.creds()); return nc, nc.jetstream()
async def ensure_stream(js):
    from nats.js.api import StreamConfig
    try: await js.stream_info(STREAM)
    except Exception:
        await js.add_stream(StreamConfig(name=STREAM, subjects=[SUBJ_W, SUBJ_R + "*"], max_age=14 * 86400, duplicate_window=86400))
async def publish(js, req):
    """JetStream publish; Nats-Msg-Id = key so a second send inside 24 h is dropped by the server (PubAck.duplicate). D6: a request with no result yet is recorded as `queued` first (an existing result is never overwritten)."""
    validate(req)
    if not os.path.isdir(H + "/wo-venv") and await get_result(js, req["key"]) is None:   # lead boxes (~/wo-venv) may not publish result subjects: no marker from them
        try: await put_result(js, dict(key=req["key"], status="queued", op=req["op"], repo=req["repo"], target=req.get("target"), requester=req["requester"], detail={}, ts=int(time.time())))
        except Exception: pass   # 26-11 Wanda: lead-box NATS users may not publish result subjects; the queued marker is optional, the request itself must still go
    ack = await js.publish(SUBJ_W, json.dumps(validate(req)).encode(), headers={"Nats-Msg-Id": req["key"]})
    return bool(getattr(ack, "duplicate", False))
def subj_token(key):
    """24-11 (Jarvis finding): the result subject is <p>.result.<token>; the stream subject <p>.result.* matches ONE token, so a key with . (dots), space, * or > adds tokens/wildcards and js.publish fails. Every character outside [A-Za-z0-9_-] becomes -. The original key stays in the request, the Nats-Msg-Id and the result body."""
    return re.sub(r"[^A-Za-z0-9_-]", "-", str(key))
def result_subject(key): return SUBJ_R + subj_token(key)
async def get_result(js, key):
    # sanitised subject first; results stored before 24-11 sit under the raw key when it was one legal token (letters, digits, - _ :), so fall back to that. A body whose own key differs (two keys that sanitise alike) is not this key's result.
    subs = [result_subject(key)]
    if re.fullmatch(r"[A-Za-z0-9_:-]+", str(key)) and SUBJ_R + key not in subs: subs.append(SUBJ_R + key)
    for sj in subs:
        try: m = await js.get_last_msg(STREAM, sj)
        except Exception: continue
        try: r = json.loads(m.data)
        except Exception: continue
        if isinstance(r, dict) and r.get("key", key) != key: continue
        return r
    return None
async def put_result(js, res):
    await js.publish(result_subject(res["key"]), json.dumps(res).encode())
async def wait_result(js, key, wait=60, poll=0.3, final_only=True):
    end = time.time() + wait
    while True:
        r = await get_result(js, key)
        if r and (not final_only or r.get("status") in FINAL or r.get("status") == "dry_run"): return r
        if time.time() >= end: return r
        await asyncio.sleep(poll)
async def queue_depth(js):
    from nats.js.errors import NotFoundError
    try: ci = await js.consumer_info(STREAM, "dume-writer"); return dict(pending=ci.num_pending, ack_pending=ci.num_ack_pending, redelivered=ci.num_redelivered)
    except Exception as e: return dict(error=str(e)[:80])

# ruleset ops (22-11, Wanda helper, Jarvis/Wanda order): GitHub repository RULESETS of clark (REST /repos/{repo}/rulesets). ruleset.get = READ only; ruleset.update_required_checks = the ONLY ruleset write: it edits the list of
# required status checks inside the required_status_checks rule of ONE ruleset (never enforcement, bypass, targets or other rules). Requesters jarvis and wanda only (state/dume-allow.json can replace the list).
CF_BRANCH = re.compile(r"^release-v[0-9]+\.[0-9]+\.[0-9]+$")
CF_MAX_FILES = 8; CF_MAX_BYTES = 200000
def cf_allowed_paths(ver): return ["src/clark/__init__.py", "README.md", "docs/zip/README.md", "dev/release-notes/%s-plain.md" % ver, "dev/handchecks/%s-sheet.md" % ver]
def cf_abs_ok(v): return isinstance(v, str) and v.startswith("/") and ".." not in v.split("/") and not re.search(r"[\x00-\x1f]", v) and len(v) <= 400
def validate_commit_files(r, p):
    """24-11: git.commit.files = ONE commit on a NEW release branch through the Git Data API. payload: base_sha (40-hex), branch (^release-vX.Y.Z$), message_file (abs tower path), files {repo path: abs tower path} (max 8, fixed allow list). Code repo only; the ref must not exist."""
    bad = [k for k in p if k not in ("base_sha", "branch", "message_file", "files", "update")]
    if bad: raise Invalid("git.commit.files: unknown payload keys %s" % bad)
    if "update" in p and p["update"] is not True: raise Invalid("git.commit.files payload.update must be true when given (non-force fast-forward of an existing release branch whose head is base_sha)")
    if r["repo"] != REPOS["code"]: raise Invalid("git.commit.files takes repo clark (code) only")
    if not (isinstance(p.get("base_sha"), str) and re.fullmatch(r"[0-9a-f]{40}", p["base_sha"])): raise Invalid("git.commit.files payload.base_sha must be a full 40-hex sha")
    br = p.get("branch")
    if not (isinstance(br, str) and CF_BRANCH.fullmatch(br)) or br == "main": raise Invalid("git.commit.files payload.branch must match ^release-v[0-9]+\\.[0-9]+\\.[0-9]+$")
    if not cf_abs_ok(p.get("message_file")): raise Invalid("git.commit.files payload.message_file must be an absolute path on the tower")
    fl = p.get("files")
    if not isinstance(fl, dict) or not 1 <= len(fl) <= CF_MAX_FILES: raise Invalid("git.commit.files payload.files: 1-%d entries {repo path: absolute tower path}" % CF_MAX_FILES)
    ok = cf_allowed_paths(br[len("release-v"):])
    for k, v in fl.items():
        if not isinstance(k, str) or k not in ok or ".." in k.split("/") or k.startswith((".github", "/")): raise Invalid("git.commit.files: repo path %r is not on the allow list (%s)" % (k, ", ".join(ok)))
        if not cf_abs_ok(v): raise Invalid("git.commit.files: source for %s must be an absolute path on the tower" % k)
def validate_app_get(r, p):
    bad = [k for k in p if k != "slug"]
    if bad: raise Invalid("app.get: unknown payload keys %s" % bad)
    if not isinstance(p.get("slug"), str) or not re.fullmatch(r"[a-z0-9-]{1,40}", p["slug"]): raise Invalid("app.get payload.slug must match ^[a-z0-9-]{1,40}$")
RULESET_OPS = ("ruleset.get", "ruleset.raw", "ruleset.update_required_checks")
RULESET_KEYS = ("set", "add", "remove", "restore_key", "ruleset_id", "ruleset_name", "dry_run")
def validate_ruleset(r, p):
    if r["repo"] != REPOS["code"]: raise Invalid("ruleset ops take repo clark (code)")
    if r["op"] == "ruleset.raw":
        bad = [k for k in p if k != "ruleset_id"]
        if bad: raise Invalid("ruleset.raw: unknown payload keys %s" % bad)
        if p.get("ruleset_id") is not None and (not isinstance(p["ruleset_id"], int) or isinstance(p["ruleset_id"], bool) or p["ruleset_id"] <= 0): raise Invalid("payload.ruleset_id must be a positive integer")
        return
    if r["op"] == "ruleset.get":
        br = p.get("branches", ["main"])
        if not isinstance(br, list) or not 1 <= len(br) <= 10 or not all(isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,99}", x) and ".." not in x for x in br): raise Invalid("ruleset.get payload.branches: 1-10 branch names")
        return
    if len(str(r.get("reason") or "").strip()) < 8: raise Invalid("ruleset.update_required_checks needs a stated reason (request reason, at least 8 characters)")
    bad = [k for k in p if k not in RULESET_KEYS]
    if bad: raise Invalid("ruleset.update_required_checks: unknown payload keys %s" % bad)
    forms = [k for k in ("set", "add", "remove", "restore_key") if p.get(k) is not None]
    if not forms: raise Invalid("ruleset.update_required_checks needs one of payload.set | add/remove | restore_key")
    if ("restore_key" in forms or "set" in forms) and len(forms) > 1: raise Invalid("payload.set and payload.restore_key cannot be combined with other forms")
    for k in ("set", "add", "remove"):
        v = p.get(k)
        if v is None: continue
        if not isinstance(v, list) or not 1 <= len(v) <= 60 or not all(isinstance(x, str) and x and x == x.strip() and len(x) <= 120 for x in v) or len(set(v)) != len(v): raise Invalid("payload.%s must be 1-60 unique check names (no leading/trailing space)" % k)
    if set(p.get("add") or []) & set(p.get("remove") or []): raise Invalid("a check cannot be in both add and remove")
    if p.get("restore_key") is not None and not (isinstance(p["restore_key"], str) and 0 < len(p["restore_key"]) <= 120 and all(ch.isalnum() or ch in "-_.:" for ch in p["restore_key"])): raise Invalid("payload.restore_key must be the key (request ID) of an earlier update")
    if p.get("ruleset_id") is not None and (not isinstance(p["ruleset_id"], int) or isinstance(p["ruleset_id"], bool) or p["ruleset_id"] <= 0): raise Invalid("payload.ruleset_id must be a positive integer")
    if p.get("ruleset_name") is not None and not (isinstance(p["ruleset_name"], str) and p["ruleset_name"].strip()): raise Invalid("payload.ruleset_name must be a string")
    if p.get("dry_run") is not None and not isinstance(p["dry_run"], bool): raise Invalid("payload.dry_run must be true or false")
