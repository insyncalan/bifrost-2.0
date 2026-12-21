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
# 09-12 ~22:02 (Alan typed, relayed by Wanda 22:03: "Yes: for row 2296 only, Wanda's independent done-check (Hawkeye and Jarvis already signed) satisfies the gate; Jarvis amends the stage-5 check for this row and logs it"): the marker 'APPROVE-DONECHECK <sha8> by Wanda' also counts on exactly row 2296 (Romanoff wrote its patch, so she cannot sign). Every other condition is unchanged. TO REMOVE: set this to set().
DONECHECK_WANDA_ROWS = {2296}
# 16-12 ~22:5x (Alan typed, relayed by Wanda WO-M71005: "Wanda: move 2349 and 2351 to Merged now, waive the done-check gate for these two, live proof follows"): the done-check MARKER is waived for rows 2349 and 2351 ONLY; Tests passed and Scan must still be success. Logged in comms/Jarvis decisions.
DONECHECK_WAIVED_ROWS = {2349, 2351}
# 16-12 ~22:1x (Alan typed, relayed by Wanda WO-M70932: "Wanda: your done-check counts for every Bifrost row; Jarvis amends the gate to accept by Wanda and logs it"): 'APPROVE-DONECHECK <head8> by Wanda' also counts on every row whose checks.repo is bifrost-2.0 (see donecheck_approve); clark rows unchanged.
def donecheck_names(release, row=None):
    """the names a done-check marker may carry for this row: Romanoff always; Cap only when donecheck_cap_reason() gives a reason."""
    return ["Romanoff"] + ([DONECHECK_CAP_EXCEPTION_1_3["name"]] if donecheck_cap_reason(release, row) else []) + (["Wanda"] if str(row).isdigit() and int(row) in DONECHECK_WANDA_ROWS else [])
BIFROST_REPO = "insyncalan/bifrost-2.0"
def bf_repo(g, ck):
    """1-12: a bifrost-2.0 row (gh_state.repo or checks.repo): its one check 'Bifrost CI' counts as the 'Tests passed' input ONLY; 'Scan' stays required. Clark rows are unchanged."""
    return BIFROST_REPO in (g.get("repo") if isinstance(g, dict) else None, ck.get("repo") if isinstance(ck, dict) else None)
def donecheck_approve(row, head, ck, pr, alt=None, newer=None, release=None):
    """23-11 (Alan ~19:19): a done-check file state/donechecks-23-11/<row>.md with the line 'APPROVE-DONECHECK <head8> by Romanoff' (head8 = first 8 of the PR's final/merged head) counts as the read APPROVE when gh_state.checks shows 'Tests passed' AND 'Scan' both success. Returns (ok, why)."""
    if not row or not head: return False, "done-check: row or head sha not known (not checked)"
    f = "%s/%s.md" % (DONECHECK_DIR, row); h8 = head[:8]
    if newer: return False, "done-check: a newer merged PR %s names row %s, the marker must be for the LAST merged PR (its row pr/gh_state must be that PR first)" % (newer, row)   # 26-11: never for the older PR once a newer merged one exists
    ok8 = [h8] + ([alt[:8]] if alt else [])   # 26-11: the marker may name the final head or the merge sha of the (last) merged PR
    try: lines = open(f, errors="replace").read().splitlines()
    except Exception: return False, "done-check: no file %s (marker 'APPROVE-DONECHECK %s by Romanoff' missing)" % (f, h8)
    ms = [l.strip() for l in lines if l.strip().startswith("APPROVE-DONECHECK ")]
    who = next((n for n in (donecheck_names(release, row) + (["Wanda"] if bf_repo({}, ck) and "Wanda" not in donecheck_names(release, row) else [])) for l in ms for h in ok8 if l.split()[:4] == ["APPROVE-DONECHECK", h, "by", n]), None)   # 26-11: same exact form for every accepted name
    if not who and str(row).isdigit() and int(row) in DONECHECK_WAIVED_ROWS: who = "waived by Alan via Wanda WO-M71005"
    xn = (DONECHECK_CAP_EXCEPTION_1_3 or {}).get("name")
    if not who and xn and any(l.split()[:4] == ["APPROVE-DONECHECK", h, "by", xn] for l in ms for h in ok8):
        return False, "done-check: %s is signed 'by %s', accepted only on a release 1.3 row%s; row %s has ledger release %r" % (f, xn, (" or on rows %s" % ", ".join(str(r) for r in sorted(DONECHECK_CAP_EXTRA_ROWS))) if DONECHECK_CAP_EXTRA_ROWS else "", row, release)
    if not who:
        return False, "done-check: %s has no line 'APPROVE-DONECHECK %s by Romanoff'%s" % (f, h8, ("; marker is for another head (%s)" % ", ".join(l.split()[1] for l in ms if len(l.split()) > 1)) if ms else " (marker missing)")
    def st(n):
        r = [x for x in ((ck or {}).get("runs") or []) if isinstance(x, (list, tuple)) and x and (x[0] in ("Tests passed", "Bifrost CI") if n == "Tests passed" and bf_repo({}, ck) else x[0] == n)]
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
def _cut(v, n=40):
    """2238: the bad value as a short one-line text (a huge int, a deep dict or a control character never crashes or floods the line)."""
    try: t = repr(v)
    except Exception: t = "<%s>" % type(v).__name__
    return t[:n] + ("..." if len(t) > n else "")
def stage_problem(old, nd):
    """2238: None when every stage present on the OLD and the NEW row is an int (not a bool) in range, else ONE named line (field and bad value) for the refusal. Range: 0..6 under stage_numbering 2, 0..8 under 1 or an unknown numbering (the numbering gate refuses an unknown one itself). A row without a `stage` key is not checked here."""
    for f, r in (("old stage", old), ("new stage", nd)):
        if not isinstance(r, dict) or "stage" not in r: continue
        v = r["stage"]; top = 6 if stage_numbering_of(r) == 2 else 8
        if type(v) is not int or not 0 <= v <= top: return "%s %s is not an int 0..%d (never skipped)" % (f, _cut(v), top)
    return None
def merge_gate(old, nd):
    """1-12 (row 1878): does the stage 7 gate apply to this write? 'yes' = the NEW row ends at engine stage Merged or Released (numbering 1: stage 7 or 8; numbering 2: stage 5 or 6) and the OLD row is below it (numbering 1: stage < 7; numbering 2: stage < 5); 'no' = not a move into Merged/Released, or the old row is already there; 'unknown' = a numbering that is not 1 or 2 on a row that could end at Merged or Released (refused, not checked). Numbering 1 on both rows decides exactly as before."""
    if isinstance(old, dict) and stage_problem(old, nd): return "invalid"   # 2238: a bad old or new stage is refused with a named line, never skipped
    if not (isinstance(old, dict) and isinstance(old.get("stage"), int)): return "no"
    on, nn, ns = stage_numbering_of(old), stage_numbering_of(nd), nd.get("stage")
    if nn == 2 and ns in (7, 8): return "invalid"   # numbering 2 ends at 6 Released: a raw 7/8 is no valid target, refused (never skipped)
    if not (ns in (7, 8) if nn == 1 else ns in (5, 6) if nn == 2 else ns in (5, 6, 7, 8)): return "no"
    if nn is None or on is None: return "unknown"
    return ("yes" if old["stage"] < 7 else "no") if on == 1 else ("yes" if old["stage"] < 5 else "no" if old["stage"] <= 6 else "unknown")
def rr_fold(s):
    """1892: the fold of a name text: NFKC, format characters (Cf) removed, trimmed, casefold. Same as engine/bifrost/read_record.py fold_text + casefold."""
    import unicodedata
    t = unicodedata.normalize("NFKC", "".join(c for c in s if unicodedata.category(c) != "Cf"))
    return "".join(c for c in t if unicodedata.category(c) != "Cf").strip().casefold()
def rr_owner_names(owner):
    """1892: the folded names of a row owner written as one text or a list of texts: split at , ; & / U+3001 and the word 'and' OUTSIDE parentheses (an unclosed '(' ends at the next separator); a piece gives its whole and the part before '('; a relay login or the text 'not checked' is no name. Same result as engine/bifrost/read_record.py owner_names (a differential test keeps them equal). -> set (maybe empty)."""
    out, bad, seps = set(), ("dume", "insyncalan", "not checked"), ",;&/、"
    for o in (owner if isinstance(owner, (list, tuple)) else [owner]):
        if not isinstance(o, str): continue
        f = rr_fold(o); n = len(f); st = []; ok = set(); pcs = []; dep = 0; start = 0; i = 0
        for j, ch in enumerate(f):
            if ch == "(": st.append(j)
            elif ch == ")" and st: ok.add(st.pop())
        edge = lambda k: k < 0 or k >= n or f[k].isspace() or f[k] in seps
        while i < n:
            c = f[i]
            if dep == 0:
                w = 1 if c in seps else 3 if c == "a" and f.startswith("and", i) and edge(i - 1) and edge(i + 3) else 0
                if w: pcs.append(f[start:i]); i += w; start = i; continue
            if c == "(" and i in ok: dep += 1
            elif c == ")" and dep: dep -= 1
            i += 1
        pcs.append(f[start:])
        for p in (x.strip() for x in pcs):
            head = p.split("(", 1)[0].strip()
            if p and head and p not in bad and head not in bad: out.add(p); out.add(head)
    return out
def rr_name(s):
    """30-11 read_record names: NFKC, format characters (Cf: ZWSP, ZWNJ, ZWJ, BOM ...) removed, casefold; None unless the name is ASCII and a GitHub login (^[a-z0-9](?:[a-z0-9-]{0,38})$). Same rule as engine/bifrost/read_record.py norm_name."""
    import unicodedata
    if not isinstance(s, str): return None
    t = unicodedata.normalize("NFKC", "".join(c for c in s if unicodedata.category(c) != "Cf")); t = "".join(c for c in t if unicodedata.category(c) != "Cf").strip()
    return t.casefold() if t.isascii() and re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})", t) else None
def rr_counts(rr, owner, now):
    """the row's read_record counts as a read only if: 8-char sha8, verdict APPROVE|CHANGES, `by` and `commenter` valid names (rr_name) and EQUAL, `by` is not the row owner, an APPROVE `by` is not a relay login (dume, insyncalan: a CHANGES still counts and blocks whoever signed it, even a `by` that is not a plain login or is a relay login whatever the commenter), `at` a finite number (not bool) > 0 and <= now."""
    if not (isinstance(rr, dict) and isinstance(rr.get("sha8"), str) and len(rr["sha8"]) == 8 and rr.get("verdict") in ("APPROVE", "CHANGES")): return False
    by = rr_name(rr.get("by")); com = rr_name(rr.get("commenter")); at = rr.get("at"); okat = isinstance(at, (int, float)) and not isinstance(at, bool) and at == at and 0 < at <= (now if now is not None else time.time())
    return bool((okat or rr.get("verdict") == "CHANGES") and ((by and by == com and (rr.get("verdict") == "CHANGES" or by not in ("dume", "insyncalan")) and (by != (rr_name(owner) or owner) if rr.get("verdict") == "CHANGES" else by not in rr_owner_names(owner))) or (rr.get("verdict") == "CHANGES" and (by is None or by in ("dume", "insyncalan")))))   # 1892: any CHANGES blocks, also by a `by` that is not a plain login (dume[bot]); a CHANGES with no readable (or a future, zero, negative) `at` is a BLOCKER (sorted last: a later WO APPROVE does not pass); an APPROVE needs a readable `at` and a plain, non-relay, non-owner `by` equal to the commenter
def nocode_donecheck(row):
    """2408: True when state/donechecks-23-11/<row>.md holds the line `APPROVE-DONECHECK nocode by Romanoff` (the literal word nocode, exactly these four words, only the name Romanoff: none of the Cap, Wanda or waived-row exceptions of donecheck_approve applies to a no-code row)."""
    try: lines = open("%s/%s.md" % (DONECHECK_DIR, row), errors="replace").read().splitlines()
    except Exception: return False
    return any(l.split() == ["APPROVE-DONECHECK", "nocode", "by", "Romanoff"] for l in lines)
def no_code_change(old, nd):
    """2408: the refusal text when the row field `no_code` (the marker of a no-code row, written only by the #2392 route at its 2 to 3 move) differs between the stored row and the new row and the stored row is at stage 4 or higher under stage_numbering 2; else None."""
    if not (isinstance(old, dict) and isinstance(old.get("stage"), int) and not isinstance(old.get("stage"), bool) and old["stage"] >= 4 and stage_numbering_of(old) == 2): return None
    if old.get("no_code") == nd.get("no_code") and type(old.get("no_code")) is type(nd.get("no_code")): return None
    return "the row field no_code is %s on the stored row and %s on the new row: it is not set or changed at stage 4 or higher" % (_cut(old.get("no_code")), _cut(nd.get("no_code")))
def stage7_check(old, nd, ks=None, by="?", now=None, wo=None, commits=None, key=None):
    """23-11 (Alan: "if they are not 100% ready they should never move from stage 6 to 7.. never."): a move from below 7 into 7 or 8 needs the evidence record.
    Returns (None, None) when the gate does not apply, else (record or None, [missing items]). PR path: the row has a PR that is merged AND the PR's Tests (run 'Tests passed' in gh_state.checks, for the head sha) is success AND a read APPROVE exists on that head (Keeper reads; the latest verdict for that head is APPROVE) AND the merge commit sha is recorded (gh_state.merge_sha or Keeper closed_prs). No-PR path: an explicit disposition not-planned|duplicate|superseded with a reason, never 'merged'. Cancelled/null/pending Tests = 'not checked' = refused."""
    gate = merge_gate(old, nd)   # 1-12: by ENGINE stage and the rows' stage_numbering, not by the raw number
    if gate == "no": return None, None
    if gate == "invalid" and stage_problem(old, nd): return None, [stage_problem(old, nd)]
    if gate == "invalid": return None, ["stage %r under stage_numbering 2 is not a valid target (numbering 2 ends at 6 Released): refused" % nd.get("stage")]
    if gate == "unknown": return None, ["stage_numbering %r (old row) / %r (new row) is not 1 or 2: a move that could end at Merged or Released is not checked, so it is refused" % ((old or {}).get("stage_numbering"), nd.get("stage_numbering"))]
    for src in (old, nd):   # 2238: a gh_state that is not a dict, or a pr_state the guard does not know, is a named refusal, never an exception
        if src.get("gh_state") is not None and not isinstance(src["gh_state"], dict): return None, ["gh_state %s is not a dict: refused" % _cut(src["gh_state"])]
    g = dict(old.get("gh_state") or {}); g.update(nd.get("gh_state") or {}); pr = nd.get("pr") or old.get("pr") or g.get("pr")
    if g.get("pr_state") is not None and not (isinstance(g["pr_state"], str) and g["pr_state"].split(" ")[0] in ("open", "merged", "closed")): return None, ["gh_state.pr_state %s is not known (open|merged|closed): refused" % _cut(g["pr_state"])]
    disp = nd.get("disposition") or old.get("disposition")
    if not pr:
        if stage_numbering_of(nd) == 2 and old.get("no_code") is True and nd.get("no_code") is True and nocode_donecheck(key or nd.get("row") or old.get("row")): return dict(kind="no-code done-check", signer="Romanoff", ts=int(now or time.time()), by=by), []   # 2408: a no-code row (the field on the stored AND the new row) with the signed done-check needs no PR
        if stage_numbering_of(nd) == 2: return None, [MERGED_PR_FIRST % (key or nd.get("row") or old.get("row") or "?", nd.get("stage"))]   # 2298: Merged/Released under numbering 2 needs a merged PR, no disposition (shipped, not-planned, duplicate, superseded) replaces it
        if isinstance(disp, dict) and disp.get("kind") in NOPLAN and (disp.get("reason") or "").strip(): return dict(disposition=disp.get("kind"), reason=disp.get("reason"), ts=int(now or time.time()), by=by), []
        return None, ["no PR on the row and no disposition (not-planned|duplicate|superseded|shipped with a stated reason): a row with no PR cannot be 'merged'"]
    miss = []
    if g.get("pr") and str(g["pr"]) != str(pr): miss.append("row pr %s differs from gh_state.pr %s: PR not checked" % (pr, g["pr"]))
    elif (g.get("pr_state") or "").split(" ")[0] != "merged" or not g.get("merged_at"): miss.append(("%s: " % (MERGED_PR_FIRST % (key or nd.get("row") or old.get("row") or "?", nd.get("stage"))) if stage_numbering_of(nd) == 2 else "") + "PR %s is not merged (gh_state.pr_state %r)" % (pr, g.get("pr_state")))
    head = g.get("head_sha"); ck = g.get("checks")
    if not head: miss.append("PR %s head sha not recorded" % pr)
    bf = bf_repo(g, ck); runs = [r for r in ((ck or {}).get("runs") or []) if isinstance(r, (list, tuple)) and r and r[0] in (("Tests passed", "Bifrost CI") if bf else ("Tests passed",))]
    if not isinstance(ck, dict): miss.append("Tests on PR %s: not checked (no check data on the row)" % pr)
    elif not runs: miss.append("Tests on PR %s: no 'Tests passed' run recorded (not checked)" % pr)
    elif runs[-1][1] != "success": miss.append("Tests on PR %s is %s, not success" % (pr, runs[-1][1]))
    if bf and isinstance(ck, dict):   # 1-12: Scan stays required for a bifrost row
        sc = [r for r in (ck.get("runs") or []) if isinstance(r, (list, tuple)) and r and r[0] == "Scan"]
        if not sc: miss.append("Scan on PR %s: no 'Scan' run recorded (not checked)" % pr)
        elif sc[-1][1] != "success": miss.append("Scan on PR %s is %s, not success" % (pr, sc[-1][1]))
    ks_given = ks is not None
    if ks is None:
        try: ks = json.load(open(KEEPER_STATE))
        except Exception: ks = None
    sha = None; verdict = None; rule20 = None; donecheck = None
    if ks is None: miss.append("read APPROVE: Keeper data not readable (not checked)")
    else:
        g0 = old.get("gh_state") if isinstance(old.get("gh_state"), dict) else {}; hs = (head or "")[:8]; rs = []; owner = str(old.get("owner") or "").lower(); authors = set().union(*(rr_owner_names(x) for x in (old.get("lead"), old.get("owner"), g0.get("pr_author"), g0.get("author"))))   # 1-12: the owner/lead/author are taken from the STORED row (old) ONLY, never from the write (nd): an owner swap in the same write must not make the author a reader. Each may be a list or a list text: every listed name is excluded (rr_owner_names, 1892). rs: (rank, order, sha8, verdict)
        for cid, ls in ((ks.get("reads") or {}).get("by_cid") or {}).items():
            for l in ls or []:
                if isinstance(l, (list, tuple)) and len(l) >= 3 and str(l[0]) == str(pr): rs.append((0, int(cid) if str(cid).isdigit() else 0, str(l[1])[:8], l[2]))
        for ts, s8, v, who in (wo if wo is not None else ([] if ks_given else wo_reads(pr))):   # 23-11: reads posted as WO lines count like Keeper reads; the row owner never reads his own PR
            if who.lower() != owner: rs.append((1, ts, s8, v))
        rr = old.get("read_record")   # 30-11: the READ verdict kept IN the row (engine/bifrost/read_record.py), taken from the OLD row ONLY (the row as it stood before this write; never nd: the row being written must not carry its own APPROVE). Same rank as a WO read (1), ordered by the numeric `at` like their ts. KEEPER CHANGES RULE as implemented: among the rank-1 reads on the head (WO lines and this record) the LATEST `at` decides, EQUAL at: CHANGES sorts after APPROVE so CHANGES wins; an APPROVE therefore counts only while no CHANGES by any such reader has at >= its at. keeper state reads (rank 0) carry no time and never beat a rank-1 read by order, BUT (ruling (a), safe side, no time needed) ANY rank-0 keeper CHANGES on the same final head (same sha8) blocks a record APPROVE whatever its `at`: the row does not pass stage 7 on the strength of a record APPROVE (a keeper APPROVE still counts for nothing newer than a rank-1 CHANGES). Counts only per rr_counts: `by` and `commenter` valid names (rr_name) and equal, not the owner, `at` finite, > 0 and <= now
        rrt = (1, rr["at"] if isinstance(rr.get("at"), (int, float)) and not isinstance(rr.get("at"), bool) and rr["at"] == rr["at"] and 0 < rr["at"] <= (now if now is not None else time.time()) else float("inf"), rr["sha8"], rr["verdict"]) if rr_counts(rr, owner, now) and (rr.get("verdict") != "APPROVE" or (rr_name(rr.get("by")) not in authors and rr_name(rr.get("commenter")) not in authors)) else None
        if rrt: rs.append(rrt)
        last = lambda s8: (sorted(r for r in rs if r[2] == s8) or [None])[-1]
        lh = last(hs) if hs else None; rule20 = None
        if lh is not None:
            if lh[3] != "APPROVE": miss.append("latest read on head %s of PR %s is %s, not APPROVE" % (hs, pr, lh[3]))
            elif lh[0] == 1 and any(r[0] == 0 and r[2] == hs and r[3] == "CHANGES" for r in rs): miss.append("latest read on head %s of PR %s is a record APPROVE but a keeper CHANGES on the same head blocks it (ruling (a))" % (hs, pr))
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
STAGE_EVENT_STORE = None   # row 1879 AP4: the store: stage_events_store.LazyAppender() (below), or an object with an async append(subject, payload, msg_id) -> True stored / False duplicate (the ENGINE_EVENTS stream); None = no event log yet, nothing is published
try:   # row 1879 AP4: wired on the tower, OFF under unittest and pytest (a test never opens a NATS connection); a missing module or any error leaves it None = no event log, the write is unchanged
    if "unittest" not in __import__("sys").modules and "pytest" not in __import__("sys").modules:
        import stage_events_store; STAGE_EVENT_STORE = stage_events_store.LazyAppender()
except Exception: STAGE_EVENT_STORE = None
async def _stage_event(key, old, known, nd, rev, by, now):
    """one stage event per stage move, published AFTER the write succeeded. NEVER raises and never fails the write: a failure leaves one FLAGGED line in the guard log (no 'rev N' ending, so logged() does not count it as logged) that audit can find."""
    why = None
    try:
        import stage_events
        ev = stage_events.event_of(key, old, nd, rev, by, None, now if now is not None else time.time()) if known else False
        if ev is False: why = "the row before the write could not be read"
        elif ev is not None:
            r = await stage_events.arecord(STAGE_EVENT_STORE, ev)
            if r.startswith("FLAGGED"): why = r
    except Exception as e: why = "%s: %s" % (type(e).__name__, str(e)[:80])
    if why:
        try:
            os.makedirs(os.path.dirname(LOG), exist_ok=True)
            fd = os.open(LOG, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
            try: os.write(fd, ("%s\tFLAGGED stage event\trow %s\trevision %s\t%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), key, rev, why)).encode())
            finally: os.close(fd)
        except Exception: pass
MERGED_PR_FIRST = "row %s: link a merged PR first (ledger.setpr), stage %s"   # 2298: the refusal text (Romanoff 17:50: row, target stage; the reason follows)
def stage5_rows_without_pr(rows):
    """2298 AP5: PURE (reads only its argument, writes nothing anywhere). rows = an iterable of ledger row dicts -> the sorted row numbers whose stage is 5 (Merged) under stage_numbering 2 with no PR (no `pr` on the row and none in gh_state). Rows that are not dicts, have another stage or numbering, or have a PR are not listed."""
    out = []
    for r in rows or []:
        if not isinstance(r, dict) or stage_numbering_of(r) != 2 or r.get("stage") != 5 or isinstance(r.get("stage"), bool): continue
        g = r.get("gh_state") if isinstance(r.get("gh_state"), dict) else {}
        if not (r.get("pr") or g.get("pr")) and isinstance(r.get("row"), int) and not isinstance(r.get("row"), bool): out.append(r["row"])
    return sorted(out)
def log_stage_refusal(key, nd, miss, by, cmd, log_path=None, now=None):
    """2298 AP4: ONE line in the guard's own log (state/ledger-fixes.log) per refused move to Merged/Released under stage_numbering 2: row, target stage, reason. Written with line() (status REFUSED, no 'rev N' ending, so logged() and audit() do not count it as a ledger revision). NEVER raises."""
    try:
        if stage_numbering_of(nd) != 2 or nd.get("stage") not in (5, 6): return
        lp = log_path or LOG
        os.makedirs(os.path.dirname(lp) or ".", exist_ok=True)
        fd = os.open(lp, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try: os.write(fd, (line(key, cmd, by, "move to stage %s refused" % nd.get("stage"), "; ".join(str(m) for m in miss), None, now).replace("\tAPPLIED\t", "\tREFUSED\t", 1).replace("\trev ?", "", 1) + "\n").encode())
        finally: os.close(fd)
    except Exception: pass
async def write(b, key, new, *, by, cmd, mode="update", last=None, old=None, reason="", desc=None, log_path=None, now=None):
    """the single ledger write. new = dict (or bytes). mode update needs last (CAS); put overwrites; create only if absent. Returns the new revision (True when the store gives none).
    Store exceptions (wrong last sequence ...) propagate unchanged so the callers' retry loops keep working; nothing is logged for a failed write."""
    if not isinstance(by, str) or not by.strip() or by.strip().lower() in ("unknown", "none", "-"): raise DirectWriteRefused("writer id (by) is required for a ledger write (row %s, cmd %s)" % (key, cmd))
    key = str(key); rb = raw(b)
    try: data = new if isinstance(new, (bytes, bytearray)) else json.dumps(new).encode()
    except (ValueError, TypeError, RecursionError) as e: raise DirectWriteRefused("row %s: the write is refused: the row cannot be written as JSON text (%s: a value such as a stage is not storable, 2238)" % (key, type(e).__name__))
    nd = new if isinstance(new, dict) else json.loads(data)
    if isinstance(b, GuardedKV) and key.isdigit() and isinstance(nd.get("stage"), int) and nd.get("stage") >= 1:   # Stage 0 -> anything from 1 up (7/8 only with a closed issue + disposition) needs a posted lead REVIEW APPROVE that matches the current ticket (Bifrost gate, Wanda 22-11; widened 23-11)
        if old is None:
            try: old = json.loads((await rb.get(key)).value)
            except Exception: old = None
        if old is None: raise StageGateRefused("row %s stays as it is: INVALID: the old row could not be read, so the Stage 0 gate was not checked (lint not checked)" % key)   # 23-11 Alan: nothing moves unchecked
        nc7 = no_code_change(old, nd)
        if nc7: raise StageGateRefused("row %s stays as it is: %s (2408)" % (key, nc7))
        if gate_needed(old, nd):
            ok, why = stage0_lint(key)
            if not ok: raise StageGateRefused("row %s stays at stage 0. INVALID: ticket lint not READY-FOR-REVIEW or review stamp not CURRENT (no bypass): %s" % (key, why or "lint not checked"))
            nd["gate0"] = gate0_record(key, by, now); data = json.dumps(nd).encode()   # keep the proof on the row (the ledger stored none before 23-11)
        rec7, miss7 = stage7_check(old, nd, by=by, now=now, key=key)   # 23-11 stage 7 gate (Alan: never from 6 to 7 unless 100% ready)
        if miss7: log_stage_refusal(key, nd, miss7, by, cmd, log_path, now)   # 2298 AP4
        if miss7: raise Stage7GateRefused("row %s stays below stage 7: the stage 7 gate is not met, missing: %s" % (key, "; ".join(miss7)))
        if rec7: nd["gate7"] = rec7; data = json.dumps(nd).encode()
    if isinstance(b, GuardedKV) and key.isdigit() and "stage" in nd and (type(nd["stage"]) is not int or nd["stage"] < 0):   # 2238: a new stage that is no plain int (str, float, None, list, dict) or is negative enters the gate too and is refused there, never skipped
        if old is None:
            try: old = json.loads((await rb.get(key)).value)
            except Exception: old = None
        if old is None: raise StageGateRefused("row %s stays as it is: INVALID: the old row could not be read, so the stage gate was not checked" % key)
        miss_t = stage7_check(old, nd, by=by, now=now)[1]
        if miss_t: raise Stage7GateRefused("row %s stays as it is: the stage gate is not met, missing: %s" % (key, "; ".join(miss_t)))
    se_old, se_known = old, old is not None or mode == "create"   # row 1879 AP4: the row as it was before this write (the event's from)
    if STAGE_EVENT_STORE is not None and key.isdigit() and not se_known:
        try: se_old = json.loads((await rb.get(key)).value); se_known = True
        except Exception: pass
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
    if STAGE_EVENT_STORE is not None and key.isdigit(): await _stage_event(key, se_old, se_known, nd, rev, by, now)
    return rev if rev is not None else True
TEST_TITLE = "check_moves test key"
def test_key_refusal(key, by, reason, row):
    """pure rule for remove_test_key: None when the removal is allowed, else the refusal text. key must be '_test/<name>' with no further '/'; by and reason must be non-empty; row (the parsed value) must have title 'check_moves test key'."""
    key = str(key)
    if not key.startswith("_test/") or "/" in key[len("_test/"):] or len(key) == len("_test/"): return "remove_test_key refused: %r is not a single-level _test/ key" % key
    if not isinstance(by, str) or not by.strip() or by.strip().lower() in ("unknown", "none", "-"): return "remove_test_key refused: writer id (by) is required (key %s)" % key
    if not isinstance(reason, str) or not reason.strip(): return "remove_test_key refused: a reason is required (key %s)" % key
    if not isinstance(row, dict) or row.get("title") != TEST_TITLE: return "remove_test_key refused: key %s is not the check_moves test key (title differs or unreadable)" % key
    return None
async def remove_test_key(b, key, *, by, reason, log_path=None, now=None):
    """the guarded cleanup of the check_moves test key. Refuses (DirectWriteRefused) unless test_key_refusal() allows it; reads the key first. Then raw(b).delete(key): a NATS KV delete leaves a tombstone revision and the key history, it does not erase them. Logs ONE line to KEYLOG (cmd remove_test_key) like write(). Returns True."""
    key = str(key); why = test_key_refusal(key, by, reason, None if not key.startswith("_test/") else {"title": TEST_TITLE})
    if why: raise DirectWriteRefused(why)
    rb = raw(b)
    try: row = json.loads((await rb.get(key)).value)
    except Exception: row = None
    why = test_key_refusal(key, by, reason, row)
    if why: raise DirectWriteRefused(why)
    await rb.delete(key)
    lp = log_path or KEYLOG
    try:
        os.makedirs(os.path.dirname(lp) or ".", exist_ok=True)
        fd = os.open(lp, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try: os.write(fd, (line(key, "remove_test_key", by, "removed key (tombstone)", reason, None, now) + "\n").encode())
        finally: os.close(fd)
    except Exception: pass
    return True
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
