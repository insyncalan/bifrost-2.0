#!/usr/bin/env python3
"""bifrost_feed.py (Wanda helper, 21-11): builds ~/www/bifrost/feed.json for the Bifrost board and keeps movements.jsonl.
Runs on the tower every 15 min (cron) and on the Refresh button. Reads only local files the tower already refreshes (ledger.json, release.json,
rel/pr_open.json, rel/pr_merged.json, live/prs.json) plus ONE REST call per run for new READ lines on plan issue #1491.
STAGE, RELEASE LINE AND PR NUMBER COME FROM THE LEDGER ROW ONLY (Alan 22-11: "it BETTER be the LEDGER state because this should be the most up to date with Dum-E on board"; Wanda 22-11).
GitHub-derived files (open/merged PR lists, CI, READ lines) are display extras (head, CI, read state, blocked reason, gates) and NEVER change the stage.
Stage 0 (Ticket review) is now a ledger stage (22-11): ledger stage 0 shows as 0. FALLBACK kept on purpose until Jarvis has set the rows: a ledger stage 1 row whose board Status is "0 Ticket review" still shows as 0 (basis says so). Each item carries ledger_stage so feed and ledger can be compared row by row.
Board Status (project #3, via release.json) is a secondary column with a mismatch flag. A field that cannot be derived
is the string "not checked". The 24 h stuck threshold (stages 3-5) and default release 1.3 were approved by Alan 21-11.
Stage meanings: playbook-draft.md section 3 (0 Ticket review ... 8 Released)."""
import json, os, re, subprocess, sys, time, datetime, tempfile, fcntl
sys.path.insert(0, os.path.expanduser("~/wo")); import stage7, ledger_guard
H = os.path.expanduser("~"); OUT = H + "/www/bifrost"; ST = H + "/wo/state/bifrost"
TEST = os.environ.get("FEED_TEST_DIR")  # test run: writes only under this dir (OUT=dir/out, ST=dir/st), no gh call
if TEST: OUT = TEST + "/out"; ST = TEST + "/st"
os.makedirs(OUT, exist_ok=True); os.makedirs(ST + "/snapshots", exist_ok=True)
try:
    from zoneinfo import ZoneInfo; DUBAI = ZoneInfo("Asia/Dubai")
except Exception:
    DUBAI = datetime.timezone(datetime.timedelta(hours=4))
NOW = time.time()
def hm(t): return datetime.datetime.fromtimestamp(t, DUBAI).strftime("%H:%M")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import stage_hist  # 23-11 Alan: full Dubai date+time and actor on every move (display only)
LEDROWS = {}
try:
    sys.path.insert(0, H + "/wo"); import ledger_read; LEDROWS = ledger_read.snapshot().get("rows") or {}
except Exception: LEDROWS = None   # not checked: item hist shows no ledger moves
def jl(p, d=None):
    try: return json.load(open(p))
    except Exception: return d
def jsave(p, o):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(p)); os.write(fd, json.dumps(o, separators=(",", ":")).encode()); os.close(fd); os.replace(tmp, p); os.chmod(p, 0o644)
def iso(s):
    try: return datetime.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).timestamp()
    except Exception: return None
def age_of(p):
    try: return max(0, round(NOW - os.path.getmtime(p)))
    except Exception: return None
NC = "not checked"
STAGES = [
 (0, "Ticket review", "Dev lead reads the points and writes REVIEW APPROVE; FINAL mock-ups only"),
 (1, "Not started", "Qualified, waiting for a builder"),
 (2, "Building", "Builder writes code and tests against the points"),
 (3, "PR open", "PR offered with its point map; CI runs"),
 (4, "In reads", "A reader who is not the builder checks the points"),
 (5, "Reads passed", "READ APPROVE on the exact head"),
 (6, "Merge ready", "Read on head + Tests passed + merge state CLEAN"),
 (7, "Merged", "On main; done-check and Romanoff APPROVE before close"),
 (8, "Released", "Closed and release-tagged; tag check of every point"),
]
GATES = [  # id, label, Bifrost 2.0 stage 1-6 (row 2120; wording approved in ticket comment 20:08)
 ("lint", "Ticket passes the ready lint", 1),
 ("stamp", "Review stamp is current", 1),
 ("clash", "No file clash with open work", 1),
 ("branch", "Branch row-N exists", 2),
 ("prcite", "PR names the row and who built it", 2),
 ("ci_scan", "Scan passed", 2),
 ("ci", "Engine job passed", 3),
 ("closes", "Closes guard passed", 3),
 ("pointmap", "Point map passed", 3),
 ("testexists", "Test-exists check passed", 3),
 ("relabel", "Release label check passed", 3),
 ("read", "READ APPROVE on this exact head", 4),
 ("merge", "Merge state is clean", 4),
 ("donecheck", "Done-check approved by Romanoff", 5),
 ("tag", "Release tag is on it", 6),
]
GATE_WORDS = {"pass": "Pass", "fail": "Fail", "not checked": "Not checked"}   # the three states of the ticket page, in these words only
OLD_TO_20 = {0: 0, 1: 1, 2: 2, 3: 3, 4: 3, 5: 3, 6: 4, 7: 5, 8: 6}   # ledger stage of the old numbering -> Bifrost 2.0 stage
def gate_state(v): return v if v in ("pass", "fail") else "not checked"   # anything the engine did not read (wait, legacy, missing, other text) is Not checked, never Pass
def row_live_gates(row):
    """-> (states {gate id: pass|fail|not checked} for every gate in GATES, at or None) from the ledger row's live_gates {gates, at}; an unreadable or absent record = all not checked."""
    lg = row.get("live_gates") if isinstance(row, dict) else None
    gs = lg.get("gates") if isinstance(lg, dict) and isinstance(lg.get("gates"), dict) else {}
    at = lg.get("at") if isinstance(lg, dict) and isinstance(lg.get("at"), (int, float)) and not isinstance(lg.get("at"), bool) else None
    return {g[0]: gate_state(gs.get(g[0])) for g in GATES}, at
def gates_shown(stage, gates, at=None):
    """The gates of the row's Bifrost 2.0 stage and the stages before it (1..stage), each with its state, the page word and the engine's time; stage below 1 shows none."""
    out = []
    for gid, label, st in GATES:
        if isinstance(stage, int) and not isinstance(stage, bool) and 1 <= st <= stage:
            v = gate_state((gates or {}).get(gid)); out.append({"id": gid, "label": label, "stage": st, "state": v, "word": GATE_WORDS[v], "at": at if v != "not checked" else None})
    return out
lock = open(ST + "/lock", "w")
try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except Exception: sys.exit(0)

# ---------- sources
led = {}; LED_SRC = "ledger.py list --json (ITEMS, live)"
try:
    _r = subprocess.run([H + "/wo/venv/bin/python", H + "/wo/ledger.py", "list", "--json"], capture_output=True, text=True, timeout=45, cwd=H + "/wo")
    led = json.loads(_r.stdout) if _r.returncode == 0 else {}
except Exception: led = {}
if not led.get("rows"):
    led = jl(H + "/www/live/ledger.json", {}) or {}; LED_SRC = "ledger.json snapshot (live read failed)"
rel = jl(H + "/wo/web/data/release.json", {}) or {}
popen = jl(H + "/wo/rel/pr_open.json", []) or []
pmerged = jl(H + "/wo/rel/pr_merged.json", []) or []
prsj = jl(H + "/www/live/prs.json", {}) or {}
train = jl(H + "/wo/state/train.json", {}) or {}
# ---------- gate results written on the tower by gates_push.py (ticket-lint, ci_scan need the private plan repo): used only when under 30 min old
GRP = H + "/wo/state/gate_results.json"; GR = jl(GRP, None) or {}
GR_AGE = round(NOW - GR["at"]) if isinstance(GR.get("at"), (int, float)) else None
GR_OK = GR_AGE is not None and 0 <= GR_AGE < 1800
GMAP = {"PASS": "pass", "FAIL": "fail", "LEGACY": "legacy", "NOT_CHECKED": NC}
src_status = {
 "ledger (stage, release, PR: the only stage source)": {"age_s": (max(0, round(NOW - led["at"])) if isinstance(led.get("at"), (int, float)) else None), "ok": bool(led.get("rows")), "via": LED_SRC},
 "release.json (board Status, secondary)": {"age_s": age_of(H + "/wo/web/data/release.json"), "ok": bool(rel)},
 "pr_open.json": {"age_s": age_of(H + "/wo/rel/pr_open.json"), "ok": bool(popen)},
 "pr_merged.json": {"age_s": age_of(H + "/wo/rel/pr_merged.json"), "ok": bool(pmerged)},
 "prs.json (CI)": {"age_s": age_of(H + "/www/live/prs.json"), "ok": bool(prsj.get("prs"))},
}
board = {}; board_owner = {}
for line, its in (rel.get("rels") or {}).items():
    for it in its:
        board[it["id"]] = it.get("status"); board_owner[it["id"]] = it.get("owner") or ""
ci_by_pr = {p["n"]: p for p in prsj.get("prs", [])}
src_status["gate_results.json (tower)"] = {"age_s": GR_AGE, "ok": GR_OK}
if GR_AGE is not None and not GR_OK: src_status["gate_results.json (tower)"]["err"] = "stale %d min" % (GR_AGE // 60) if GR_AGE >= 1800 else "timestamp in the future"
if GR_AGE is None: src_status["gate_results.json (tower)"]["err"] = "missing or no at"

# ---------- reads on #1491: ledger key _keeper_reads (Wanda 22-11, Alan: Dum-E only). feeds_cycle.py enqueues one Dum-E issue.get of #1491 per 5 min and writes the parsed READ/READY lines there.
RP = ST + "/reads.json"; rd = {"ev": []}; reads_ok = True
try:
    if TEST: raise RuntimeError("test run: reads skipped")
    sys.path.insert(0, H + "/wo"); import ledger_read
    _kr = (ledger_read.snapshot().get("keys") or {}).get("_keeper_reads")
    if not _kr or not isinstance(_kr.get("ev"), list) or not _kr.get("at"): raise RuntimeError("NOT CHECKED: ledger key _keeper_reads missing (feeds_cycle.py / Dum-E issue.get of #1491 has not run)")
    _ra = max(0, round(NOW - _kr["at"]))
    if _ra > 600: raise RuntimeError("NOT CHECKED: _keeper_reads is %d min old (Dum-E read of #1491)" % (_ra // 60))
    rd = {"ev": _kr["ev"]}; jsave(RP, dict(rd, at=_kr["at"]))
except Exception as e:
    reads_ok = False; src_status["reads #1491"] = {"age_s": (max(0, round(NOW - _kr["at"])) if "_kr" in dir() and _kr and _kr.get("at") else age_of(RP)), "ok": False, "err": str(e)[:100]}
if reads_ok: src_status["reads #1491"] = {"age_s": _ra, "ok": True, "events": len(rd["ev"]), "via": "ledger key _keeper_reads (Dum-E issue.get #1491)"}
ev_by_pr = {}
for e in rd["ev"]: ev_by_pr.setdefault(e["pr"], []).append(e)

# ---------- published releases (REST, cached 10 min)
RL = ST + "/releases.json"; rl = jl(RL, None)
if not TEST:   # Wanda 22-11 (Alan: Dum-E is the only process that reads GitHub): releases come from the ledger key _keeper_rel (Keeper); no gh call. Draft releases are not in the ledger (drafts stay empty, listed as not checked).
    try:
        sys.path.insert(0, H + "/wo"); import ledger_read
        _sn = ledger_read.snapshot()
        if ledger_read.keys_fresh(_sn) and (_sn["keys"]["_keeper_rel"] or {}).get("releases"):
            rl = {"at": NOW, "rel": [{"tag": x["tag_name"], "draft": False, "pre": bool(x.get("prerelease")), "at": x.get("published_at")} for x in _sn["keys"]["_keeper_rel"]["releases"]]}; jsave(RL, rl)
    except Exception: pass
published = [x for x in (rl or {}).get("rel", []) if not x["draft"]]
drafts = [x["tag"] for x in (rl or {}).get("rel", []) if x["draft"]]
src_status["releases (REST)"] = {"age_s": age_of(RL), "ok": bool(rl)}

# ---------- PR index: which PR cites which plan row
def cites(p, n):
    t = p.get("title") or ""; b = p.get("headRefName") or ""; body = p.get("body") or ""
    if re.search(r"\bRows?\s*#?%d(?!\d)" % n, t): return True
    if re.search(r"(?<!\d)%d(?!\d)" % n, b): return True
    return bool(re.search(r"(?:Closes|Part of|Fixes|Refs|Row)\s*:?\s*(?:insyncalan/clark-plan)?#?%d(?!\d)" % n, body[:3000]))
open_prs = [p for p in popen if p.get("baseRefName") == "main"]
def prs_for(n, lst): return [p for p in lst if cites(p, n)]

# ---------- merged / released gates
def merged_gates(rec, pr, stage):
    """Wanda 26-11: gates of a stage 7/8 row from ledger evidence only (gate7 + gh_state). {} unless gate7.pr is the row's PR; a gate with no recorded evidence is left out (stays not checked)."""
    g7 = (rec or {}).get("gate7")
    if not (isinstance(g7, dict) and pr and str(g7.get("pr")) == str(pr)): return {}
    head = str(g7.get("head_sha") or ""); gs = rec.get("gh_state") or {}
    g = gs if (head and str(gs.get("pr")) == str(pr) and gs.get("head_sha") == head) else {}   # checks of another PR or head prove nothing
    ck = g.get("checks") or {}
    def last(key, name):
        r = [x[1] for x in (ck.get(key) or []) if isinstance(x, (list, tuple)) and len(x) > 1 and x[0] == name]
        return {"success": "pass", "failure": "fail"}.get(r[-1]) if r else None
    out = {"ci_scan": last("runs", "Scan"), "pointmap": last("runs", "bifrost-point-map"),
           "ci": last("runs", "Tests passed") or ("pass" if g7.get("tests") == "success" else None)}
    if head and g7.get("read") == "APPROVE" and not g7.get("rule20"): out["read"] = "pass"   # rule20 = the APPROVE names an earlier head, not this one
    if str(g.get("pr_state") or "").startswith("merged") and g.get("merged_at") and g7.get("merge_sha") and ck.get("state") == "success" and ck.get("failed") == 0 and ck.get("pending") == 0: out["merge"] = "pass"
    dc = g7.get("donecheck")
    if isinstance(dc, dict) and head and dc.get("head8") == head[:8]: out["donecheck"] = "pass"
    elif stage == 7: out["donecheck"] = "due before close"
    if stage == 7 and not gs.get("tag"): out["tag"] = "due before release"
    return {k: v for k, v in out.items() if v}

def nc_merged(items):
    """Wanda 26-11: Sources panel lines for the stage 7/8 gates, counted from this run's cards."""
    out = ["point-map, done-check and tag check on rows below stage 7 (computed for merged rows only)"]
    if not LEDROWS: return out + ["all gates of stage 7 and 8 rows from merge evidence (full ledger rows not read this run)"]
    by = {s: [i for i in items if i["stage"] == s] for s in (7, 8)}
    miss = {s: sum(1 for i in v if not (i["pr"] and str(((LEDROWS.get(i["row"]) or {}).get("gate7") or {}).get("pr")) == str(i["pr"]))) for s, v in by.items()}
    out.append("rows without a gate7 record matching the row's PR (no merge evidence used): stage 7 %d of %d, stage 8 %d of %d" % (miss[7], len(by[7]), miss[8], len(by[8])))
    for gid, name in (("ci_scan", "ci_scan"), ("pointmap", "point-map check"), ("ci", "Tests passed (CI)"), ("read", "READ APPROVE"), ("merge", "merge"), ("donecheck", "done-check"), ("tag", "tag check of every point")):
        c = {s: sum(1 for i in v if i["gates"][gid] == NC) for s, v in by.items()}; due = sum(1 for i in by[7] if i["gates"][gid].startswith("due"))
        if c[7] or c[8] or due: out.append("%s: not checked on %d of %d stage 7 rows%s and %d of %d stage 8 rows" % (name, c[7], len(by[7]), (" (%d more show due)" % due) if due else "", c[8], len(by[8])))
    return out

# ---------- derive
rows = led.get("rows") or []
prev = jl(ST + "/prev.json", None); baseline = prev is None; prev = prev or {}
moves = []; items = []
excluded_closed0 = []   # Alan 22-11 ~00:00: Stage 0 counts skip rows whose GitHub issue is closed
def nm(s): return STAGES[s][1]
for d in rows:
    n = d["row"]; ls = int(d["stage"]); title = d.get("title") or ""
    if ls == 0 and (((d.get("gh") or d.get("gh_state")) or {}).get("issue_state") or "").lower() == "closed": excluded_closed0.append(n); continue
    lpr = d.get("pr")
    if not lpr:
        m_ = re.search(r"(?:^|corrected by [^:]*:\s*)PR\s+#?(\d+)", str(d.get("src") or "")); lpr = int(m_.group(1)) if m_ else None
    lpr = int(lpr) if lpr else None  # PR number: ledger row only (pr field, else the first "PR N" in the ledger src text, also after "corrected by X:"); never a GitHub/board value (Alan 22-11 02:33)
    ops = [p for p in open_prs if lpr and p.get("number") == lpr]; mps = [p for p in pmerged if lpr and p.get("number") == lpr]  # display lookup by that number only
    pr = None; stage = ls; basis = ""; gates = {g[0]: NC for g in GATES}; lint_detail = None; blocked = None; since = d.get("ts"); since_src = "ledger row time (approximate)"
    rd_state = None; ci = None; mstate = None; head8 = None
    if ls == 8: basis = "ledger stage 8 Released (src: %s); tag content: %s" % (d.get("src"), NC)
    elif ls == 7: basis = "ledger stage 7 Merged (src: %s)" % d.get("src"); pr = mps[0] if mps else ({"number": lpr} if lpr else None)
    elif ls >= 3:
        basis = "ledger stage %d %s (src: %s)" % (ls, nm(ls), d.get("src"))
        if ops:  # display extras only: PR facts never change the stage
            pr = ops[0]; ci_row = ci_by_pr.get(pr["number"], {}); head8 = (pr.get("headRefOid") or "")[:8]
            ci = ci_row.get("ci") or None; mstate = pr.get("mergeStateStatus") or ci_row.get("state")
            evs = [e for e in ev_by_pr.get(pr["number"], []) if e["sha"] == head8]
            reads = [e for e in evs if e["k"] == "READ" and e["v"] != "RETRACTED"]
            retr = any(e["k"] == "READ" and e["v"] == "RETRACTED" for e in evs)
            last_read = max(reads, key=lambda e: e["t"]) if reads else None
            if last_read and not retr and (last_read["v"].startswith("APPROVE") or last_read["v"] == "PASS"): rd_state = "approve"
            elif last_read and last_read["v"] in ("CHANGES", "FAIL", "BLOCK"): rd_state = "changes"
            elif evs: rd_state = "ready"
            else:
                old = [e for e in ev_by_pr.get(pr["number"], []) if e["k"] == "READ" and e["v"].startswith("APPROVE")]
                if old: rd_state = "stale"
            basis += "; PR #%d CI %s, merge %s, read %s (display only)" % (pr["number"], ci or NC, mstate or NC, rd_state or "none")
            gates["ci"] = {"green": "pass", "red": "fail", "running": "wait"}.get(ci, NC)
            gates["read"] = {"approve": "pass", "changes": "fail", "ready": "wait", "stale": "fail"}.get(rd_state, "wait" if stage in (3, 4) else NC)
            gates["merge"] = ("pass" if (ci == "green" and mstate == "CLEAN" and rd_state == "approve") else "fail" if (mstate in ("DIRTY", "BEHIND") or ci == "red") else "wait")
            c = ci_row.get("created"); u = iso(pr.get("updatedAt") or "")
            since = c or u or since; since_src = "PR opened (stage entry not recorded yet)"
            if ci == "red": blocked = {"why": "CI red on head %s" % head8, "since": ci_row.get("updated") or since}
            elif mstate == "DIRTY": blocked = {"why": "merge conflict with main", "since": u or since}
            elif rd_state == "changes": blocked = {"why": "READ CHANGES on head %s; builder fixes and re-pushes" % head8, "since": last_read["t"]}
            elif rd_state == "stale": blocked = {"why": "head moved: older APPROVE is void, needs a new read", "since": u or since}
        elif lpr: pr = {"number": lpr}; basis += "; PR #%d not in the open-PR list (display only)" % lpr
    elif ls == 2: basis = "ledger stage 2 Building (src: %s)" % d.get("src")
    elif ls == 0: basis = "ledger stage 0 Ticket review (src: %s); lint and approval: %s" % (d.get("src"), NC)
    else:
        basis = "ledger stage 1 Not started (src: %s)" % d.get("src")   # Alan 22-11 23:1x: the ledger is the only stage source; the board-Status FALLBACK is removed
    g0 = ledger_guard.gate0_view(d)   # 23-11: the gate record stored on the row when stage 0 was left; gate_results (fresher) override it below
    if g0: gates["lint"], lint_detail = g0
    cs = ledger_guard.closed_still(d)   # 23-11 report-only: issue closed but the ledger stage was not updated; the stage is NOT changed here
    if cs and not blocked: blocked = {"why": "issue closed, stage not updated (ledger stage %d)" % ls, "since": since}
    if GR_OK:
        lr = (GR.get("lint") or {}).get(str(n))
        if lr and not (g0 and GMAP.get(lr.get("v"), NC) == NC):
            gates["lint"] = GMAP.get(lr.get("v"), NC)
            lint_detail = ("lint %s; failing: %s; REVIEW stamp %s (current hash v%s, approval v%s)" % (lr.get("v"), ",".join(lr.get("fails") or []) or "none", lr.get("stamp", NC), lr.get("cur_hash") or NC, lr.get("appr_hash") or "none")) if lr.get("stamp") else ("lint %s: %s" % (lr.get("v"), lr.get("why") or NC))
        if pr and stage < 7:
            cr = (GR.get("ci_scan") or {}).get(str(pr["number"]))
            if cr and cr.get("head") in (None, "", head8): gates["ci_scan"] = GMAP.get(cr.get("v"), NC)
    if stage in (7, 8): gates.update(merged_gates((LEDROWS or {}).get(n), lpr, stage))
    bs = board.get(n); bnum = int(bs[0]) if bs and bs[:1].isdigit() else None
    board_txt = bs if bs else NC
    mismatch = ("board says %s; GitHub facts say %d %s" % (bs, stage, nm(stage))) if (bnum is not None and bnum != stage) else None
    lg_st, lg_at = row_live_gates(d)   # row 2120: the engine's live_gates on the ledger row decide; a gate it did not write keeps the other evidence above or says not checked
    for _g, _v in lg_st.items():
        if _v != NC: gates[_g] = _v
    gates = {k: gate_state(v) for k, v in gates.items()}   # three states only: pass, fail, not checked
    pv = prev.get(str(n)); mv = {"t": round(NOW), "hm": hm(NOW), "dt": stage_hist.dt_full(NOW), "row": n, "title": title[:90], "release": d.get("release"), "to": stage, "basis": basis, "pr": pr["number"] if pr else None}
    if pv and pv["stage"] == stage: since = pv["since"]; since_src = pv.get("since_src", since_src)
    elif pv: since = NOW; since_src = "moved %s (recorded by this feed)" % stage_hist.dt_full(NOW); moves.append(dict(mv, **{"from": pv["stage"]}))
    elif not baseline: since = NOW; since_src = "first seen %s" % stage_hist.dt_full(NOW); moves.append(dict(mv, **{"from": None}))
    age = round(NOW - since) if since else None
    if stage in (3, 4, 5) and not blocked and age and age > 86400: blocked = {"why": "over 24 h in stage %d (approved threshold, Alan 21-11)" % stage, "since": since}
    na = {0: "Dev lead: REVIEW APPROVE on the current hash", 1: "Assign a builder", 2: "Builder opens the PR with a point map", 3: "Fix red CI" if ci == "red" else "Post READY <PR> <sha8> on #1491",
          4: "Builder fixes the CHANGES and re-pushes" if rd_state == "changes" else "Reader posts the READ line", 5: "Wait for CI green and merge CLEAN", 6: "Jarvis merges with --match-head-commit", 7: "done-check, Romanoff APPROVE, then close", 8: "none (released)"}[stage]
    if mstate == "DIRTY": na = "Merge main into the branch"
    if cs: na = "Issue closed, stage not updated: Jarvis corrects the stage or reopens the issue"
    if pr is None and lpr: pr = {"number": lpr}  # ledger PR shown at every stage (Alan 22-11: PR from the ledger only)
    owner = d.get("owner") or NC  # ledger owner only; board owner and CI lead are no longer used (Alan 22-11 02:33)
    s7g = stage7.group_of(d.get("gh")) if (stage == 7 and "gh" in d) else None  # Wanda 22-11: stage 7 split, ledger fields only; a null gh gives "not_read"
    gh_nr = (ls == 0 and ((d.get("gh") or d.get("gh_state")) or {}).get("issue_state") is None) or s7g == "not_read"  # null ledger gh: kept and marked, never read as open
    if gh_nr: basis += "; github state not read"
    items.append({"row": n, "title": title, "release": d.get("release") or "none", "owner": owner, "stage": stage, "ledger_stage": ls, "basis": basis, "board": board_txt, "mismatch": mismatch,
        "pr": pr["number"] if pr else None, "pr_state": ("draft" if pr and pr.get("isDraft") else "open" if (ops and stage < 7) else "merged" if (pr and stage >= 7) else None),
        "head": head8, "ci": ci or (NC if stage in (3, 4, 5, 6) else None), "merge_state": mstate, "read": rd_state, "gates": gates, "gates_shown": gates_shown(OLD_TO_20.get(stage, -1), gates, lg_at), "lint_detail": lint_detail, "closed_still": cs, "since": round(since) if since else None, "since_src": since_src,
        "hist": (stage_hist.build((LEDROWS.get(n) or LEDROWS.get(str(n)) or {}).get("fix_log")) if LEDROWS is not None else None), "since_dt": stage_hist.dt_full(since) if since else None, "age_s": age, "blocked": ({"why": blocked["why"], "since": round(blocked["since"]) if blocked.get("since") else None} if blocked else None), "next": na, "s7": s7g, "gh_not_read": gh_nr})

# ---------- persist state, movements, snapshots
newprev = {str(i["row"]): {"stage": i["stage"], "since": i["since"], "since_src": i["since_src"]} for i in items}
if moves:
    with open(ST + "/movements.jsonl", "a") as f:
        for m in moves: f.write(json.dumps(m) + "\n")
jsave(ST + "/prev.json", newprev)
snap = {k: v["stage"] for k, v in newprev.items()}
last_snap = sorted(os.listdir(ST + "/snapshots"))[-1:] or [None]
ls_ = jl(ST + "/snapshots/" + last_snap[0], None) if last_snap[0] else None
if ls_ != snap: jsave(ST + "/snapshots/" + datetime.datetime.fromtimestamp(NOW, DUBAI).strftime("%Y%m%d-%H%M") + ".json", snap)
for f in sorted(os.listdir(ST + "/snapshots"))[:-400]: os.remove(ST + "/snapshots/" + f)
hist = []
try:
    for ln in open(ST + "/movements.jsonl"): hist.append(json.loads(ln))
except Exception: pass
import shutil
try:
    open(OUT + "/movements.jsonl", "w").write("".join(json.dumps(m) + "\n" for m in hist[-3000:]))
except Exception: pass
hist = hist[-60:]

# ---------- board Release per row (26-11, Alan): read-only copy of keeper-state.json snap.project (project #3 Release field, keyed by issue number); no GitHub call, keeper.py untouched
BOARD_GROUPS = ["Active Sprint", "Backlog - Priority", "Tech Debt - Priority", "Backlog - Low Priority"]
BRD = {}; BRD_OK = False; BRD_AGE = None
try:
    try:   # 29-11: board-releases.json (Dum-E project.items.list) first, keeper-state only if missing
        _br = json.load(open(H + "/wo/state/board-releases.json")); _sp = {k: {"Release": v, "Status": (_br.get("status") or {}).get(k)} for k, v in _br["items"].items()}; _pa = _br["fetched_at"]
    except Exception:
        _ks = json.load(open(H + "/wo/state/keeper-state.json")); _sp = _ks["snap"]["project"]; _pa = _ks["snap"].get("project_at")
    BRD = {str(k): v.get("Release") for k, v in _sp.items() if isinstance(v, dict)}
    BRD_OK = bool(_sp) and isinstance(_pa, (int, float)); BRD_AGE = round(NOW - _pa) if BRD_OK else None
except Exception: BRD_OK = False
for i in items: i["board_release"] = BRD.get(str(i["row"])) if BRD_OK else None

# ---------- releases
def line_of(r):
    m = re.match(r"^v?(\d+\.\d+)", r or ""); return m.group(1) if m else (r or "none")
def vkey(s):
    try: return tuple(int(a) for a in s.split("."))
    except Exception: return (9999,)
lines = {}
for i in items:
    L = line_of(i["release"]); x = lines.setdefault(L, {"id": L, "total": 0, "open": 0}); x["total"] += 1; x["open"] += 1 if i["stage"] < 8 else 0
pub_by_line = {}
for x in published: pub_by_line.setdefault(line_of(x["tag"]), []).append(x["tag"] + (" (pre-release)" if x["pre"] else ""))
for L, x in lines.items(): x["published"] = pub_by_line.get(L, [])[:3]
cands = [L for L, x in lines.items() if x["open"] > 0 and L != "none"]
tl = "1.3"; default = tl if tl in lines and lines[tl]["open"] > 0 else (sorted(cands, key=vkey)[0] if cands else None)
# dropdown (26-11, Alan): releases 1.4 and later are no longer listed; the four board groups are added; rows stay in items (All view)
REL_SHOW = [x for x in sorted(lines.values(), key=lambda x: vkey(x["id"])) if x["id"] == "none" or vkey(x["id"]) < (1, 4)]
if BRD_OK:
    for g in BOARD_GROUPS:
        _rows = [i for i in items if i.get("board_release") == g]
        REL_SHOW.append({"id": g, "total": len(_rows), "open": sum(1 for i in _rows if i["stage"] < 8), "published": [], "board": True})
S7 = stage7.from_items(items)  # {total, checked, groups:[{id,name,desc,count,rows}]}; the three counts sum to total
feed = {"at": round(NOW), "asOf": hm(NOW) + " Dubai", "baseline": baseline, "stages": [{"n": a, "name": b, "desc": c} for a, b, c in STAGES],
        "excluded_closed_stage0": excluded_closed0, "gates": [{"id": g[0], "label": g[1], "stage": g[2], "after": g[2]} for g in GATES], "gate_words": GATE_WORDS, "releases": REL_SHOW, "board": {"ok": BRD_OK, "age_s": BRD_AGE, "matched": sum(1 for i in items if i.get("board_release"))}, "default_release": default,
        "default_reason": "decided by Alan 21-11: 1.3" if default == tl else "lowest-numbered release with unreleased items",
        "drafts": drafts, "latest_published": [x["tag"] for x in published[:3]], "sources": src_status, "recent_moves": hist[::-1], "stage7": S7, "items": items,
        "not_checked": ([] if GR_OK else ["ticket-lint and ci_scan (tower gate pusher older than 30 min or missing)"]) + ["draft releases (not in the ledger)"] + nc_merged(items) + ["stage 0 from labels (board Status only)", "stage 2 from branches (ledger only)"]}

# ---------- P13 (Alan 29-11 ~06:50): Bifrost 2.0 view. Stages and items come from the ledger table ticket_state (READ-ONLY, Dum-E is the only writer); the old 9-stage feed above is overridden.
import sqlite3
B2_STAGES = [(0, "Backlog", "Not yet ready to build"), (1, "Ready for Build", "Qualified, waiting for a builder"), (2, "Build", "Builder writes code and tests"),
             (3, "QA", "PR open, CI and reads"), (4, "Ready to Merge/Rework", "Approved to merge, or sent back (sub_state Rework)"), (5, "Merged", "On main"), (6, "Released", "Released and tagged")]
try:
    _c = sqlite3.connect("file:" + H + "/wo/state/bifrost/ledger.sqlite?mode=ro", uri=True, timeout=10)
    _rows = _c.execute("select ticket,stage,sub_state,work_state,since from ticket_state").fetchall(); _c.close()
    _tpl = dict(feed["items"][0]) if feed["items"] else {}
    _items = []
    for _t, _s, _sub, _w, _since in _rows:
        if not str(_t).isdigit(): continue
        _it = {k: (NC if isinstance(v, str) else None) for k, v in _tpl.items()}
        _it.update(row=int(_t), title="Issue #%s (title not in the ledger)" % _t, release="2.0", board_release="2.0", owner=NC, stage=int(_s), ledger_stage=int(_s),
                   basis="ledger ticket_state stage %d %s%s" % (_s, B2_STAGES[_s][1] if 0 <= _s < 7 else "?", (" / " + _sub) if _sub else ""), board=None, mismatch=None, pr=None, pr_state=None,
                   gates={g[0]: NC for g in GATES}, gates_shown=gates_shown(int(_s), {}), hist=[], blocked=({"why": "work_state " + _w, "since": _since} if _w in ("hold", "escalated") else None),
                   since=_since, since_src="ledger ticket_state.since", since_dt=None, age_s=max(0, round(NOW - _since)), next=(("Rework: " if _sub else "") + B2_STAGES[_s][2]), s7=None, gh_not_read=False,
                   url="https://github.com/insyncalan/clark-plan/issues/" + str(_t))
        _items.append(_it)
    # gates fix (29-11): per-ticket lint from the issue text Dum-E stored (no GitHub call); a body that is missing/old/not open stays "not checked"
    _lint = {}
    try:
        _r = subprocess.run([H + "/wo/venv/bin/python", H + "/wo/web/bifrost_gates_lint.py"] + [str(i["row"]) for i in _items], capture_output=True, text=True, timeout=120)
        _lint = json.loads(_r.stdout)
    except Exception as _e2:
        feed["not_checked"] = list(feed.get("not_checked", [])) + ["ticket-lint (stored issue text not read: %s)" % type(_e2).__name__]
    for _it in _items:
        _lr = _lint.get(str(_it["row"])) or {}
        if _lr.get("title"): _it["title"] = _lr["title"][:140]
        _it["gates"]["lint"] = {"PASS": "pass", "FAIL": "fail", "LEGACY": "legacy"}.get(_lr.get("v"), NC)
        _it["lint_detail"] = (("lint %s; failing: %s; REVIEW stamp %s (current hash v%s, approval v%s); issue text read %s" % (_lr.get("v"), ",".join(_lr.get("fails") or []) or "none", _lr.get("stamp"), _lr.get("cur_hash") or NC, _lr.get("appr_hash") or "none", stage_hist.dt_full(_lr["fetched_at"]))) if _lr.get("v") in ("PASS", "FAIL", "LEGACY") else ("lint not checked: " + (_lr.get("why") or "no result")))
    # stage moves from the ledger event_log (read-only): from = the ticket's previous stage
    _mv = []
    try:
        _c2 = sqlite3.connect("file:" + H + "/wo/state/bifrost/ledger.sqlite?mode=ro", uri=True, timeout=10)
        _prev = {}; _ti = {i["row"]: i for i in _items}
        for _tk, _kd, _st, _ts, _td in _c2.execute("select ticket,kind,stage,ts,time_dubai from event_log where stage is not null order by id").fetchall():
            if not str(_tk).isdigit(): continue
            _pv = _prev.get(_tk); _prev[_tk] = _st
            if _pv is None or _pv == _st: continue
            _it = _ti.get(int(_tk), {})
            _mv.append({"t": _ts, "hm": _td[-5:], "dt": _td, "row": int(_tk), "title": (_it.get("title") or "")[:90], "release": "2.0", "from": _pv, "to": _st, "basis": "ledger event " + _kd, "pr": None})
        _c2.close()
    except Exception as _e3:
        feed["not_checked"] = list(feed.get("not_checked", [])) + ["stage moves (ledger event_log read failed: %s)" % type(_e3).__name__]
    # release dropdown (29-11, Alan): the GitHub board Release values from the last board cache (keeper-state.json snap.project, no gh call); tickets not in the ledger carry stage -1 = "not in ledger"
    _bc = {}; _bt = None
    try:
        try:   # 29-11: board-releases.json first (Dum-E read), keeper-state.json fallback
            _br2 = json.load(open(H + "/wo/state/board-releases.json")); _bc = {str(k): {"Release": v, "Status": (_br2.get("status") or {}).get(k)} for k, v in _br2["items"].items()}; _bt = _br2["fetched_at"]
            if not _bc: raise ValueError("empty")
        except Exception:
            _ks2 = json.load(open(H + "/wo/state/keeper-state.json")); _bc = {str(k): v for k, v in _ks2["snap"]["project"].items() if isinstance(v, dict)}; _bt = _ks2["snap"].get("project_at")
    except Exception as _e4:
        feed["not_checked"] = list(feed.get("not_checked", [])) + ["board Release list (cache unreadable: %s)" % type(_e4).__name__]
    _bhm = (time.strftime("%H:%M", time.gmtime(_bt + 4 * 3600)) + " Dubai " + time.strftime("%d-%m", time.gmtime(_bt + 4 * 3600))) if isinstance(_bt, (int, float)) else "unknown time"
    _have = {i["row"] for i in _items}
    for _it in _items: _it["board_release"] = (_bc.get(str(_it["row"])) or {}).get("Release") or "Active Sprint"
    for _t, _v in _bc.items():
        if not _t.isdigit() or int(_t) in _have: continue
        _it = {k: (NC if isinstance(v, str) else None) for k, v in _tpl.items()}
        _it.update(row=int(_t), title="Issue #%s" % _t, release=_v.get("Release") or "none", board_release=_v.get("Release") or "Unscheduled", owner=NC, stage=-1, ledger_stage=-1,
                   basis="not in ledger (board Release %s, board Status %s, board cache %s)" % (_v.get("Release"), _v.get("Status"), _bhm), board=_v.get("Status"), mismatch=None, pr=None, pr_state=None,
                   gates={g[0]: NC for g in GATES}, gates_shown=[], hist=[], blocked=None, since=None, since_src=NC, since_dt=None, age_s=None,
                   next="not in ledger: no stage", s7=None, gh_not_read=False, url="https://github.com/insyncalan/clark-plan/issues/" + _t)
        _items.append(_it)
    _cnt = {}
    for _it in _items: _cnt[_it["board_release"]] = _cnt.get(_it["board_release"], 0) + 1
    _pref = ["Active Sprint", "Backlog - Features - Priority", "Backlog - Tech Debt - Priority", "Backlog - Low", "Backlog - MacOS Defects", "Backlog - Uncategorised Yet"]
    _vk = lambda r: [-int(x) if x.isdigit() else 0 for x in r.lstrip("v").split(".")] if r.startswith("v") else [0]
    _names = [r for r in _pref if r in _cnt] + sorted(r for r in _cnt if r.startswith("Backlog") and r not in _pref) + (["Unscheduled"] if "Unscheduled" in _cnt else []) + sorted((r for r in _cnt if r not in _pref and not r.startswith("Backlog") and r != "Unscheduled"), key=_vk)
    _rels = [{"id": r, "total": _cnt[r], "open": (sum(1 for i in _items if i["board_release"] == r and 0 <= i["stage"] < 6) if r == "Active Sprint" else _cnt[r]), "published": [], "board": True} for r in _names]
    _bnote = "board Release counts as of %s (last board cache; no live GitHub read)" % _bhm
    if _items:
        feed["stages"] = [{"n": a, "name": b, "desc": c} for a, b, c in B2_STAGES]; feed["items"] = _items; feed["gates"] = [{"id": g[0], "label": g[1], "stage": g[2], "after": g[2]} for g in GATES]; feed["gate_words"] = GATE_WORDS; feed["recent_moves"] = sorted(_mv, key=lambda m: m["t"], reverse=True)[:60]; feed["stage7"] = {"total": 0, "checked": 0, "groups": []}
        feed["releases"] = _rels; feed["board_note"] = _bnote; feed["default_release"] = "Active Sprint"; feed["default_reason"] = "Bifrost 2.0 ledger (ticket_state) = Active Sprint"
        feed["baseline"] = False; feed["not_checked"] = ["owner, PR and the gates (live_gates is not in the ledger table read here; shown as not checked)"]
        feed["sources"] = {"ledger.sqlite ticket_state (read-only)": {"age_s": 0, "ok": True, "rows": len(_have)}, "board Release cache (board-releases.json)": {"age_s": (round(NOW - _bt) if isinstance(_bt, (int, float)) else None), "ok": bool(_bc)}}
        feed["counts"] = {B2_STAGES[n][1]: sum(1 for i in _items if i["stage"] == n) for n in range(7)}  # Wanda 30-11 (Alan): ALL ledger rows by stage, sums to ledger row count
except Exception as _e:
    feed["not_checked"] = list(feed.get("not_checked", [])) + ["Bifrost 2.0 ledger read failed: %s (page shows the old feed)" % str(_e)[:80]]
jsave(OUT + "/feed.json", feed)
print(hm(NOW), "rows", len(items), "moves", len(moves), "default", default, "baseline" if baseline else "")
