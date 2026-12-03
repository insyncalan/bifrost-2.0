#!/usr/bin/env python3
"""ledger_guard.py: the ONE write path to the ledger bucket ITEMS (Wanda 22-11; Alan 22-11: "every ledger write must go through the fix log, and I add a guard so a direct write is refused").
Cause: /tmp/rb.py (16:11 Dubai) wrote ITEMS with b.update and left no trace; keeper's stage8_pass logged only to state/keeper.log.

write(b, key, new, by=, cmd=, mode=update|put|create, last=, old=, reason=)  the single function; every writer calls it:
  - `by` (who) is required and refused when empty: DirectWriteRefused. ledger.kv() hands out a GuardedKV whose put/update/create/delete/purge raise DirectWriteRefused.
  - after the write it appends ONE line to state/ledger-fixes.log (item rows) or state/ledger-keys.log (non-item keys _keeper_*): Dubai time, cmd, row, by, changed fields old -> new, reason, new revision.
  - the log can never make the write fail (the write is done; a missing log line is exactly what audit() flags).
audit(b, now) (called by views_check every 5 min): every revision of every key since the last audit must have a log line (key, revision). A revision without one, older than 90 s, is UNLOGGED:
  someone wrote through raw nats, bypassing this module. Flagged for 24 h in state/ledger-unlogged.json and views_check turns FAIL. The first run only records the baseline (older writes are not audited).
Limits: a script that opens its own nats connection can still write (NATS credentials are shared); it is detected, not prevented. KV history is 10 per key, so more than 10 unlogged writes to one key between two audits are not all seen.
No GitHub call. Never prints secrets."""
import asyncio, json, os, re, time
H = os.path.expanduser("~"); LOG = H + "/wo/state/ledger-fixes.log"; KEYLOG = H + "/wo/state/ledger-keys.log"
BASE = H + "/wo/state/ledger-guard-base.json"; FLAGS = H + "/wo/state/ledger-unlogged.json"
GRACE = 90; FLAG_TTL = 86400
class DirectWriteRefused(Exception): pass
class GuardedKV:
    """what ledger.kv() returns: reads pass through, writes are refused (use ledger_guard.write)."""
    def __init__(self, raw): self._raw = raw
    def __getattr__(self, n): return getattr(self._raw, n)
    def _no(self, *a, **k): raise DirectWriteRefused("direct write to ledger bucket ITEMS refused: use ledger_guard.write(b, key, new, by=NAME, cmd=...) so it is logged in state/ledger-fixes.log")
    put = update = create = delete = purge = _no
def raw(b): return b._raw if isinstance(b, GuardedKV) else b
def dubai(now=None): return time.strftime("%d-%m-%Y %H:%M:%S", time.gmtime((now or time.time()) + 14400)) + " Dubai"
def _s(v, n=80):
    t = v if isinstance(v, str) else json.dumps(v, sort_keys=True, default=str)
    return t if len(t) <= n else t[:n] + "..."
def diff(old, new):
    """changed fields as 'f old -> new' text; gh_state one level deep; fix_log by name only."""
    old, new = old or {}, new or {}; out = []
    for k in sorted(set(old) | set(new)):
        a, c = old.get(k), new.get(k)
        if a == c: continue
        if k == "fix_log": out.append("fix_log entry added"); continue
        if k == "gh_state" and isinstance(a, dict) and isinstance(c, dict):
            for g in sorted(set(a) | set(c)):
                if a.get(g) != c.get(g): out.append("gh_state.%s %s -> %s" % (g, _s(a.get(g), 40), _s(c.get(g), 40)))
            continue
        out.append("%s %s -> %s" % (k, _s(a, 60), _s(c, 60)))
    return "; ".join(out) or "(no field change)"
def key_names(old, new):
    old, new = old if isinstance(old, dict) else {}, new if isinstance(new, dict) else {}
    ch = [k for k in sorted(set(old) | set(new)) if old.get(k) != new.get(k) and k != "at"]
    return "changed " + (",".join(ch) or "at only")
def line(key, cmd, by, desc, reason, rev, now=None):
    label = "row %s" % key if str(key).isdigit() else "key %s" % key
    return "%s\t%s\t%s\tby %s\t%s\treason: %s\tAPPLIED\trev %s" % (dubai(now), cmd, label, by, desc.replace("\n", " ").replace("\t", " ")[:1200], (reason or "-").replace("\n", " ").replace("\t", " ")[:200], rev if rev else "?")
class StageGateRefused(DirectWriteRefused): pass
class Stage7GateRefused(StageGateRefused): pass
KEEPER_STATE = H + "/wo/state/keeper-state.json"
NOPLAN = ("not-planned", "not_planned", "duplicate", "superseded", "shipped")
SENT_LOG = H + "/wo/state/replies.jsonl"; PR_COMMITS = H + "/wo/state/pr-commits.json"
WORX = re.compile(r"^(?:[^\n]{0,40}?\s)?READ (\d+) ([0-9a-f]{8}) (APPROVE|CHANGES)\b")
MAINMERGE = re.compile(r"^Merge (?:remote-tracking )?branch '(?:origin/)?main'")
def wo_reads(pr, path=None):
    """READ lines given as WO messages ('READ <pr> <sha8> APPROVE|CHANGES ...' as the start of a lead's message, logged in state/replies.jsonl) -> [(ts, sha8, verdict, sender)]. Unreadable log = []."""
    out = []; key = "READ %s " % pr
    try:
        with open(path or SENT_LOG, errors="replace") as f:
            for l in f:
                if key not in l: continue
                try: j = json.loads(l)
                except Exception: continue
                m = WORX.match((j.get("text") or "").strip()) if isinstance(j, dict) else None
                if m and m.group(1) == str(pr) and j.get("from"): out.append((int(j.get("ts") or 0), m.group(2), m.group(3), str(j["from"])))
    except Exception: return []
    return out
def merge_only_chain(commits, head, sha8, depth=6):
    """Rule 20: [head8, ..., sha8] when every commit from head back to the read sha is a two-parent 'Merge branch main' commit (a merge of main adds no PR code); else None. commits = {sha40: {parents, message}} from pr_commits.py (Dum-E commit.get)."""
    c = (commits or {}).get(head or "")
    if not c or depth <= 0 or len(c.get("parents") or []) != 2 or not MAINMERGE.match(str(c.get("message") or "")): return None
    for q in c["parents"]:
        if q[:8] == sha8: return [head[:8], sha8]
        r = merge_only_chain(commits, q, sha8, depth - 1)
        if r: return [head[:8]] + r
    return None
DONECHECK_DIR = H + "/wo/state/donechecks-23-11"
# 26-11 EXCEPTION, release 1.3 only (Alan 26-11 ~13:50 Dubai: "H1. CAP signs the 1.3 done-checks; change the gate to accept CAPs name just for this exception now"): the marker 'APPROVE-DONECHECK <sha8> by Cap' counts like 'by Romanoff' on a row whose ledger release is 1.3 or 1.3.x. Every other condition is unchanged. TO REMOVE the exception: set this to None.
# 26-11 ~14:05, same exception, second part (Alan 26-11 ~13:49: "where Cap writes a fix, Cap WILL also give the read on it.. and close it to Merged State"; "Cap is capable of his own reads and fixes close 1.3 asap"): own_read_allowed() below lets Cap's own READ line count in keeper_reads.derive (stages 4-6) on a release 1.3 row that Cap owns. None here removes both parts.
DONECHECK_CAP_EXCEPTION_1_3 = dict(name="Cap", release=r"1\.3(\.\d+)*$")
def own_read_allowed(release, owner, reader):
    """True only when the exception is on AND the row's ledger release is 1.3 or 1.3.x AND owner and reader are both the excepted name (Cap). Every other owner/reader pair: False (the owner's own read does not count)."""
    x = DONECHECK_CAP_EXCEPTION_1_3
    return bool(x and isinstance(release, str) and re.match(x["release"], release) and str(owner).lower() == str(reader).lower() == x["name"].lower())
# 26-11 ~15:55, named rows (Alan 26-11 ~15:55 Dubai: "D1. Cap signs the done-checks for rows 1678, 1620 and 1627, same rule as his 1.3 rows"): the 'by Cap' marker also counts on exactly these row numbers, whatever their ledger release. Every other condition is unchanged; own_read_allowed() is NOT widened. TO REMOVE: set this to set(). (DONECHECK_CAP_EXCEPTION_1_3 = None also switches it off.)
DONECHECK_CAP_EXTRA_ROWS = {1678, 1620, 1627}
def donecheck_cap_reason(release, row=None):
    """why a 'by Cap' marker counts on this row, or None when it does not: a release 1.3 / 1.3.x row, or one of DONECHECK_CAP_EXTRA_ROWS."""
    x = DONECHECK_CAP_EXCEPTION_1_3
    if not x: return None
    if isinstance(release, str) and re.match(x["release"], release): return "release 1.3 exception, Alan 26-11 ~13:50"
    if str(row).isdigit() and int(row) in DONECHECK_CAP_EXTRA_ROWS: return "named-row exception (rows %s), Alan 26-11 ~15:55" % ", ".join(str(r) for r in sorted(DONECHECK_CAP_EXTRA_ROWS))
    return None
def donecheck_names(release, row=None):
    """the names a done-check marker may carry for this row: Romanoff always; Cap only when donecheck_cap_reason() gives a reason."""
    return ["Romanoff"] + ([DONECHECK_CAP_EXCEPTION_1_3["name"]] if donecheck_cap_reason(release, row) else [])
def donecheck_approve(row, head, ck, pr, alt=None, newer=None, release=None):
    """23-11 (Alan ~19:19): a done-check file state/donechecks-23-11/<row>.md with the line 'APPROVE-DONECHECK <head8> by Romanoff' (head8 = first 8 of the PR's final/merged head) counts as the read APPROVE when gh_state.checks shows 'Tests passed' AND 'Scan' both success. Returns (ok, why)."""
    if not row or not head: return False, "done-check: row or head sha not known (not checked)"
    f = "%s/%s.md" % (DONECHECK_DIR, row); h8 = head[:8]
    if newer: return False, "done-check: a newer merged PR %s names row %s, the marker must be for the LAST merged PR (its row pr/gh_state must be that PR first)" % (newer, row)   # 26-11: never for the older PR once a newer merged one exists
    ok8 = [h8] + ([alt[:8]] if alt else [])   # 26-11: the marker may name the final head or the merge sha of the (last) merged PR
    try: lines = open(f, errors="replace").read().splitlines()
    except Exception: return False, "done-check: no file %s (marker 'APPROVE-DONECHECK %s by Romanoff' missing)" % (f, h8)
    ms = [l.strip() for l in lines if l.strip().startswith("APPROVE-DONECHECK ")]
    who = next((n for n in donecheck_names(release, row) for l in ms for h in ok8 if l.split()[:4] == ["APPROVE-DONECHECK", h, "by", n]), None)   # 26-11: same exact form for every accepted name
    xn = (DONECHECK_CAP_EXCEPTION_1_3 or {}).get("name")
    if not who and xn and any(l.split()[:4] == ["APPROVE-DONECHECK", h, "by", xn] for l in ms for h in ok8):
        return False, "done-check: %s is signed 'by %s', accepted only on a release 1.3 row%s; row %s has ledger release %r" % (f, xn, (" or on rows %s" % ", ".join(str(r) for r in sorted(DONECHECK_CAP_EXTRA_ROWS))) if DONECHECK_CAP_EXTRA_ROWS else "", row, release)
    if not who:
        return False, "done-check: %s has no line 'APPROVE-DONECHECK %s by Romanoff'%s" % (f, h8, ("; marker is for another head (%s)" % ", ".join(l.split()[1] for l in ms if len(l.split()) > 1)) if ms else " (marker missing)")
    def st(n):
        r = [x for x in ((ck or {}).get("runs") or []) if isinstance(x, (list, tuple)) and x and x[0] == n]
        return r[-1][1] if r else None
    bad = [n for n in ("Tests passed", "Scan") if st(n) != "success"]
    if bad: return False, "done-check marker present but %s not success on PR %s (%s)" % (" and ".join(bad), pr, ", ".join("%s=%s" % (n, st(n)) for n in bad))
    return True, who   # 26-11: on success the second value is the signer's name
def stage_numbering_of(row):
    """1-12 (row 1878): the stage numbering a KV row is read by: 1 = the OLD numbers (field `stage_numbering` absent or 1: 7 Merged, 8 Released), 2 = the NEW numbers (stage = engine stage: 5 Merged, 6 Released), None = not checked (not a dict, or any other value). Same rule as kv_ledger.numbering_of in the engine."""
    if not isinstance(row, dict): return None
    if "stage_numbering" not in row: return 1
    n = row["stage_numbering"]
    return n if isinstance(n, int) and not isinstance(n, bool) and n in (1, 2) else None
def merge_gate(old, nd):
    """1-12 (row 1878): does the stage 7 gate apply to this write? 'yes' = the NEW row ends at engine stage Merged or Released (numbering 1: stage 7 or 8; numbering 2: stage 5 or 6) and the OLD row is below it (numbering 1: stage < 7; numbering 2: stage < 5); 'no' = not a move into Merged/Released, or the old row is already there; 'unknown' = a numbering that is not 1 or 2 on a row that could end at Merged or Released (refused, not checked). Numbering 1 on both rows decides exactly as before."""
    if not (isinstance(old, dict) and isinstance(old.get("stage"), int)): return "no"
    on, nn, ns = stage_numbering_of(old), stage_numbering_of(nd), nd.get("stage")
    if not (ns in (7, 8) if nn == 1 else ns in (5, 6) if nn == 2 else ns in (5, 6, 7, 8)): return "no"
    if nn is None or on is None: return "unknown"
    return ("yes" if old["stage"] < 7 else "no") if on == 1 else ("yes" if old["stage"] < 5 else "no" if old["stage"] <= 6 else "unknown")
def stage7_check(old, nd, ks=None, by="?", now=None, wo=None, commits=None):
    """23-11 (Alan: "if they are not 100% ready they should never move from stage 6 to 7.. never."): a move from below 7 into 7 or 8 needs the evidence record.
    Returns (None, None) when the gate does not apply, else (record or None, [missing items]). PR path: the row has a PR that is merged AND the PR's Tests (run 'Tests passed' in gh_state.checks, for the head sha) is success AND a read APPROVE exists on that head (Keeper reads; the latest verdict for that head is APPROVE) AND the merge commit sha is recorded (gh_state.merge_sha or Keeper closed_prs). No-PR path: an explicit disposition not-planned|duplicate|superseded with a reason, never 'merged'. Cancelled/null/pending Tests = 'not checked' = refused."""
    gate = merge_gate(old, nd)   # 1-12: by ENGINE stage and the rows' stage_numbering, not by the raw number
    if gate == "no": return None, None
    if gate == "unknown": return None, ["stage_numbering %r (old row) / %r (new row) is not 1 or 2: a move that could end at Merged or Released is not checked, so it is refused" % ((old or {}).get("stage_numbering"), nd.get("stage_numbering"))]
    g = dict(old.get("gh_state") or {}); g.update(nd.get("gh_state") or {}); pr = nd.get("pr") or old.get("pr") or g.get("pr")
    disp = nd.get("disposition") or old.get("disposition")
    if not pr:
        if isinstance(disp, dict) and disp.get("kind") in NOPLAN and (disp.get("reason") or "").strip(): return dict(disposition=disp.get("kind"), reason=disp.get("reason"), ts=int(now or time.time()), by=by), []
        return None, ["no PR on the row and no disposition (not-planned|duplicate|superseded|shipped with a stated reason): a row with no PR cannot be 'merged'"]
    miss = []
    if g.get("pr") and str(g["pr"]) != str(pr): miss.append("row pr %s differs from gh_state.pr %s: PR not checked" % (pr, g["pr"]))
    elif (g.get("pr_state") or "").split(" ")[0] != "merged" or not g.get("merged_at"): miss.append("PR %s is not merged (gh_state.pr_state %r)" % (pr, g.get("pr_state")))
    head = g.get("head_sha"); ck = g.get("checks")
    if not head: miss.append("PR %s head sha not recorded" % pr)
    runs = [r for r in ((ck or {}).get("runs") or []) if isinstance(r, (list, tuple)) and r and r[0] == "Tests passed"]
    if not isinstance(ck, dict): miss.append("Tests on PR %s: not checked (no check data on the row)" % pr)
    elif not runs: miss.append("Tests on PR %s: no 'Tests passed' run recorded (not checked)" % pr)
    elif runs[-1][1] != "success": miss.append("Tests on PR %s is %s, not success" % (pr, runs[-1][1]))
    ks_given = ks is not None
    if ks is None:
        try: ks = json.load(open(KEEPER_STATE))
        except Exception: ks = None
    sha = None; verdict = None; rule20 = None; donecheck = None
    if ks is None: miss.append("read APPROVE: Keeper data not readable (not checked)")
    else:
        hs = (head or "")[:8]; rs = []; owner = str(nd.get("owner") or old.get("owner") or "").lower()   # rs: (rank, order, sha8, verdict)
        for cid, ls in ((ks.get("reads") or {}).get("by_cid") or {}).items():
            for l in ls or []:
                if isinstance(l, (list, tuple)) and len(l) >= 3 and str(l[0]) == str(pr): rs.append((0, int(cid) if str(cid).isdigit() else 0, str(l[1])[:8], l[2]))
        for ts, s8, v, who in (wo if wo is not None else ([] if ks_given else wo_reads(pr))):   # 23-11: reads posted as WO lines count like Keeper reads; the row owner never reads his own PR
            if who.lower() != owner: rs.append((1, ts, s8, v))
        last = lambda s8: (sorted(r for r in rs if r[2] == s8) or [None])[-1]
        lh = last(hs) if hs else None; rule20 = None
        if lh is not None:
            if lh[3] != "APPROVE": miss.append("latest read on head %s of PR %s is %s, not APPROVE" % (hs, pr, lh[3]))
            else: verdict = "APPROVE"
        else:
            if commits is None:
                try: commits = (json.load(open(PR_COMMITS)) or {}).get(str(pr)) or {}
                except Exception: commits = {}
            for s8 in sorted({r[2] for r in rs}):
                lr = last(s8); ch = merge_only_chain(commits, head, s8) if lr[3] == "APPROVE" else None
                if ch: verdict = "APPROVE"; rule20 = dict(read_sha=s8, chain=ch, note="Rule 20: every commit after the read is a two-parent merge of main; other parent on main and conflict-free: not verified"); break
            drow = nd.get("row") or old.get("row"); alt = g.get("merge_sha") or ((ks.get("closed_prs") or {}).get(str(pr)) or {}).get("merge_sha"); newer = None
            try:
                import ledger_cmds
                mine = g.get("merged_at") or ((ks.get("closed_prs") or {}).get(str(pr)) or {}).get("merged_at") or ""
                newer = next((n for n, x in sorted((ks.get("closed_prs") or {}).items()) if str(n) != str(pr) and x.get("merged_at") and mine and str(x["merged_at"]) > str(mine) and drow in ledger_cmds.pr_names_rows(x)), None)
            except Exception: newer = None
            rel = old.get("release") if nd.get("release", old.get("release")) == old.get("release") else None   # 26-11: the release of the STORED row; a write that changes the release in the same step gets no exception
            dc_ok, dc_why = (False, "") if rule20 else donecheck_approve(drow, head, ck, pr, alt, newer, rel)
            if dc_ok: verdict = "APPROVE"; rule20 = None; donecheck = dict(file="donechecks-23-11/%s.md" % (nd.get("row") or old.get("row")), head8=hs, by=dc_why, note="done-check APPROVE by %s on the final head, Tests passed and Scan success (Alan 23-11 ~19:19%s)" % (dc_why, "" if dc_why == "Romanoff" else "; %s" % donecheck_cap_reason(rel, drow)))
            elif not rule20:
                if dc_why: miss.append(dc_why)
                miss.append("read on the final head %s of PR %s: none recorded" % (hs or "?", pr) + ("; reads exist on earlier head(s) %s but the merge-only link to the final head is not recorded (run pr_commits.py refresh %s HEAD40 READSHA8)" % (",".join(sorted({r[2] for r in rs})), pr) if rs else ""))
        sha = g.get("merge_sha") or ((ks.get("closed_prs") or {}).get(str(pr)) or {}).get("merge_sha")
        if not sha: miss.append("merge commit sha of PR %s not recorded" % pr)
    if miss: return None, miss
    rec = dict(tests="success", read=verdict, merge_sha=sha, pr=int(pr), head_sha=head, ts=int(now or time.time()), by=by)
    if rule20: rec["rule20"] = rule20
    if donecheck: rec["donecheck"] = donecheck
    return rec, []
LAST_LINT_OUT = ""
def gate_needed(old, nd):
    """23-11 (Alan: row 1516 went straight to building): the Stage 0 gate covers EVERY move from stage 0 to stage 1, 2 or 3 and higher. Only a stage-0 row that is closed on GitHub and carries a disposition may go to 7/8 without it (closed as not planned / shipped)."""
    if not (isinstance(old, dict) and old.get("stage") == 0): return False
    st = nd.get("stage")
    if not isinstance(st, int) or st < 1: return False
    if st in (7, 8):
        g = nd.get("gh_state") or old.get("gh_state") or {}
        if str(g.get("issue_state") or "").lower() == "closed" and (nd.get("disposition") or old.get("disposition")): return False
    return True
def gate0_record(row, by, now=None):
    """the record stored on the row when the gate let a stage 0 move through: what the lint said, the stamp state, the hash it was current for."""
    import re
    m = re.search(r"current hash v([0-9a-f]+)", LAST_LINT_OUT or "")
    return dict(lint="READY-FOR-REVIEW", stamp="CURRENT", body_sha=m.group(1) if m else None, ts=int(now or time.time()), by=by)
def gate0_view(d):
    """-> (gate value, detail text) for the tower card from the stored record, or None when the row has none."""
    r = (d or {}).get("gate0")
    if not isinstance(r, dict) or not r.get("lint"): return None
    return "pass", "lint %s; REVIEW stamp %s at the stage 0 move (hash v%s, by %s, %s); recorded by the ledger gate" % (r.get("lint"), r.get("stamp"), r.get("body_sha") or "?", r.get("by") or "?", dubai(r.get("ts")) if r.get("ts") else "?")
def closed_still(d):
    """23-11 report-only: the GitHub issue is closed but the ledger stage is still 1..6 (stage 0 and 7/8 are handled elsewhere). Returns the note or None. Never changes the stage."""
    g = (d or {}).get("gh") or (d or {}).get("gh_state") or {}
    st = (d or {}).get("stage")
    if str(g.get("issue_state") or "").lower() == "closed" and isinstance(st, int) and 1 <= st <= 6: return "closed-issue, still stage %d" % st
    return None
def stage0_lint(row):
    """Bifrost Stage 0 gate (Wanda 22-11, Alan: do the Bifrost check): run the live ticket lint on the STORED ticket copy (no GitHub call) and return (ok, text).
    ok only when the lint says READY-FOR-REVIEW and the posted REVIEW APPROVE stamp is CURRENT (matches the current body hash)."""
    import subprocess, sys
    try:
        r = subprocess.run([sys.executable, "-W", "ignore", H + "/wo/gates/ticket_lint.py", "--row", str(row)], capture_output=True, text=True, timeout=90, cwd=H + "/wo"); out = (r.stdout or "") + (r.stderr or "")
    except Exception as e: return False, "lint not run: %s" % e
    ok = "READY-FOR-REVIEW" in out and "REVIEW stamp: CURRENT" in out
    global LAST_LINT_OUT; LAST_LINT_OUT = out
    return ok, ("" if ok else " | ".join(l.strip() for l in out.splitlines() if ("FAIL" in l or "REVIEW stamp" in l or "fetched" in l or "READY" in l))[:400])
async def write(b, key, new, *, by, cmd, mode="update", last=None, old=None, reason="", desc=None, log_path=None, now=None):
    """the single ledger write. new = dict (or bytes). mode update needs last (CAS); put overwrites; create only if absent. Returns the new revision (True when the store gives none).
    Store exceptions (wrong last sequence ...) propagate unchanged so the callers' retry loops keep working; nothing is logged for a failed write."""
    if not isinstance(by, str) or not by.strip() or by.strip().lower() in ("unknown", "none", "-"): raise DirectWriteRefused("writer id (by) is required for a ledger write (row %s, cmd %s)" % (key, cmd))
    key = str(key); rb = raw(b); data = new if isinstance(new, (bytes, bytearray)) else json.dumps(new).encode()
    nd = new if isinstance(new, dict) else json.loads(data)
    if key.strip().isdigit():   # 3-12 (row 1878 step 6b, AP8): every key that reads as a ticket number is an ITEMS row. The key must be plain ASCII digits (' 12', '12\\n', other-script digits are refused), the value a dict WITH `stage`, stage_numbering 2 and a stage 0..6 (the engine stages); the old numbers (7, 8, no marker) are refused. Only keys that do not read as a number (history.*, wrote.*, _keeper_prs ...) are free of this rule
        if not re.fullmatch(r"[0-9]+", key): raise DirectWriteRefused("key %r is not a plain ticket number (ASCII digits only): the write is refused (row 1878 AP8)" % (key,))
        if not isinstance(nd, dict) or "stage" not in nd: raise DirectWriteRefused("row %s: the write is refused: an ITEMS row (a digit key) is a dict with a `stage` (row 1878 AP8)" % key)
        _new2 = type(nd.get("stage_numbering")) is int and nd.get("stage_numbering") == 2 and type(nd.get("stage")) is int and 0 <= nd["stage"] <= 6
        _back = by == "stage-renumber" and cmd == "stage-renumber-back" and isinstance(old, dict) and type(old.get("stage_numbering")) is int and old["stage_numbering"] == 2 and type(nd.get("stage")) is int and 0 <= nd["stage"] <= 8 and ("stage_numbering" not in nd or (type(nd["stage_numbering"]) is int and nd["stage_numbering"] == 1))   # the ONE sanctioned writer of old-numbered rows: tools/stage_renumber.py --back restores a row it renumbered (old row = the numbering 2 row it wrote; new = the logged old values)
        if not (_new2 or _back): raise DirectWriteRefused("row %s: the write is refused: stage %r with stage_numbering %r is not the engine numbering (stage_numbering 2, stage 0..6); the old numbers are refused (row 1878 AP8)" % (key, nd.get("stage"), nd.get("stage_numbering")))
    if isinstance(b, GuardedKV) and key.isdigit() and isinstance(nd.get("stage"), int) and nd.get("stage") >= 1:   # Stage 0 -> anything from 1 up (7/8 only with a closed issue + disposition) needs a posted lead REVIEW APPROVE that matches the current ticket (Bifrost gate, Wanda 22-11; widened 23-11)
        if old is None:
            try: old = json.loads((await rb.get(key)).value)
            except Exception: old = None
        if old is None: raise StageGateRefused("row %s stays as it is: INVALID: the old row could not be read, so the Stage 0 gate was not checked (lint not checked)" % key)   # 23-11 Alan: nothing moves unchecked
        if gate_needed(old, nd):
            ok, why = stage0_lint(key)
            if not ok: raise StageGateRefused("row %s stays at stage 0. INVALID: ticket lint not READY-FOR-REVIEW or review stamp not CURRENT (no bypass): %s" % (key, why or "lint not checked"))
            nd["gate0"] = gate0_record(key, by, now); data = json.dumps(nd).encode()   # keep the proof on the row (the ledger stored none before 23-11)
        rec7, miss7 = stage7_check(old, nd, by=by, now=now)   # 23-11 stage 7 gate (Alan: never from 6 to 7 unless 100% ready)
        if miss7: raise Stage7GateRefused("row %s stays below stage 7: the stage 7 gate is not met, missing: %s" % (key, "; ".join(miss7)))
        if rec7: nd["gate7"] = rec7; data = json.dumps(nd).encode()
    if mode == "update":
        if last is None: raise DirectWriteRefused("update needs the revision read (compare-and-set), row %s" % key)
        rev = await rb.update(key, data, last=last)
    elif mode == "create": rev = await rb.create(key, data)
    elif mode == "put": rev = await rb.put(key, data)
    else: raise DirectWriteRefused("unknown write mode " + mode)
    lp = log_path or (LOG if key.isdigit() else KEYLOG)
    if log_path or isinstance(b, GuardedKV):   # an in-memory test store (not GuardedKV) writes no real log unless a path is given
        try:
            if desc is None: desc = diff(old, nd) if key.isdigit() else key_names(old, nd)
            os.makedirs(os.path.dirname(lp) or ".", exist_ok=True)
            fd = os.open(lp, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
            try: os.write(fd, (line(key, cmd, by, desc, reason, rev if isinstance(rev, int) and not isinstance(rev, bool) else None, now) + "\n").encode())
            finally: os.close(fd)
        except Exception: pass
    return rev if rev is not None else True
def logged(paths=(LOG, KEYLOG)):
    """-> set of (key, revision) found in the guard log lines."""
    s = set()
    for p in paths:
        try:
            with open(p, errors="replace") as f:
                for l in f:
                    m = re.search(r"\t(?:row|key) (\S+)\t.*\trev (\d+)\s*$", l)
                    if m: s.add((m.group(1), int(m.group(2))))
        except Exception: pass
    return s
def _load(p, dflt):
    try:
        with open(p) as f: return json.load(f)
    except Exception: return dflt
def _save(p, o):
    t = p + ".tmp"; json.dump(o, open(t, "w")); os.replace(t, p)
async def audit(b, now=None, paths=(LOG, KEYLOG), base_path=BASE, flag_path=FLAGS, grace=GRACE):
    """read-only check of the bucket against the log. -> dict(status OK|FAIL|NOT_CHECKED, detail, unlogged=[...]). Writes only its own state files."""
    now = now or time.time(); rb = raw(b)
    try: keys = await rb.keys()
    except Exception as e: return dict(status="NOT_CHECKED", detail="bucket keys not readable (%s)" % str(e)[:80], unlogged=[])
    base = _load(base_path, None); first = base is None; base = base or {}
    L = logged(paths); flags = [f for f in _load(flag_path, []) if now - f.get("seen", 0) < FLAG_TTL]; known = {(f["key"], f.get("rev")) for f in flags}; pending = 0
    for k in keys:
        try: e = await rb.get(k); cur = e.revision
        except Exception: continue
        if first: base[k] = cur; continue
        if base.get(k) == cur: continue
        try: hist = await rb.history(k)
        except Exception: hist = []
        revs = [(h.revision, getattr(h, "created", None)) for h in hist if h.revision > base.get(k, 0)] or [(cur, getattr(e, "created", None))]
        hold = False
        for rev, cr in revs:
            if (k, rev) in L or (k, rev) in known: continue
            age = now - cr.timestamp() if hasattr(cr, "timestamp") else grace + 1
            if age < grace: hold = True; pending += 1; continue
            flags.append(dict(key=k, rev=rev, seen=int(now), at=dubai(now))); known.add((k, rev))
        if not hold: base[k] = cur
    for k in [k for k in base if k not in set(keys)]:   # a key that vanished: deleted without the guard (the guard has no delete)
        if not first: flags.append(dict(key=k, rev=None, seen=int(now), at=dubai(now), what="key deleted"))
        base.pop(k)
    try: _save(base_path, base); _save(flag_path, flags)
    except Exception as ex: return dict(status="NOT_CHECKED", detail="audit state not saved (%s)" % str(ex)[:80], unlogged=flags)
    if first: return dict(status="OK", detail="baseline recorded for %d keys; writes before now are not audited" % len(base), unlogged=[])
    if flags: return dict(status="FAIL", detail="%d ledger write(s) without a fix-log line (direct write): %s" % (len(flags), ", ".join("%s@%s" % (f["key"], f.get("rev") or f.get("what")) for f in flags[:8])), unlogged=flags)
    return dict(status="OK", detail="every ledger write since the last audit has a log line%s" % (" (%d still inside the %d s grace)" % (pending, grace) if pending else ""), unlogged=[])
