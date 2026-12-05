#!/usr/bin/env python3
"""ledger_verify.py: `ledger.py verify` and `ledger.py fixes` (Wanda build 21-11, Alan approved; plan gates/ledger-clean-plan-21-11.md).
READ-ONLY. Reads bucket ITEMS (b.keys, b.get only), uses ONLY ledger-stored state (gh_state, pr, stage, src ...). No GitHub call, no write, no put/update/delete in this file.
  verify [--scope v13|all] [--json] [--rows 1,2,3] [--ignore-file PATH] [--explain] [--no-strict]   exit 0 = zero violations and nothing NOT CHECKED, 1 = violations or any invariant NOT CHECKED, 2 = ledger unreadable (not checked)
  --strict is the DEFAULT (Alan 21-11 ~18:10); --no-strict opts out (NOT CHECKED invariants then do not change the exit code); --strict is still accepted.
  fixes  [same flags]   DRY RUN: prints the exact proposed fix command per violation, executes nothing.
Default scope = rows of releases 1.3.4 and later (see scope_of). --scope v13 = open rows labelled v1.3* plus rows with an open PR. --scope all = every row.
OPTIONAL row fields (21-11, not in FIELDS, never required by I2; code default when absent, see OPT): parent int|None, children [int], lint 'pass'|'fail'|'legacy'|None, ap_count int|None, dod bool|None,
pin {stage,by,ts,reason}|None, disposition {kind,ref,reason,by,ts}|None, verdict {value DONE|PARTIAL,by,ref,ts}|None, hold_reason str, fix_log [{cmd,by,ts,reason,old,new}].
I18 and I21 are RETIRED (W9-4d, Keeper off): not run, not listed. I19, I20, I22 are NOT CHECKED (never 'clean') until at least one row carries a populated (non-default) value of their field(s); with the default --strict that keeps the exit at 1."""
import asyncio, json, os, re, sys, time
H = os.path.expanduser("~")
FIELDS = ["row", "stage", "release", "title", "owner", "pr", "hold", "src", "by", "ts", "signed_by", "order_source", "via_script", "script_owner", "gh_state", "last_synced", "dirty"]
NAMES = {"I1": "key is int == row, record parses", "I2": "schema fields, stage 0..8, ts ints, title set", "I3": "dirty null or fresh (<1h)",
 "I4": "stage 3-6 => open PR in gh_state", "I5": "stage 7 => merged evidence", "I6": "stage 8 => issue closed and tag set", "I7": "closed issue below 7 => disposition",
 "I8": "stage 8 never open issue; stage 7 open only within grace", "I9": "stage 0-2 => no open PR", "I10": "stage>=3 => pr set and == gh_state.pr",
 "I11": "stage 3/7/8 src verifiable", "I12": "stage 7/8 row with its own PR still open (possible PARTIAL)", "I13": "release set for stage>=2 / labelled rows",
 "I14": "release 1.3 <=> label v1.3", "I15": "owner set (stage 2-6, open v1.3 rows)", "I16": "hold is empty or a lead name, with reason", "I17": "no duplicate titles",
 "I19": "parent/child links resolve", "I20": "point map / lint", "I22": "pinned corrections hold"}
OPT = dict(parent=None, children=[], lint=None, ap_count=None, dod=None, pin=None, disposition=None, verdict=None, hold_reason=None, fix_log=[], size_reason=None)
def opt(d, k): return d.get(k) if d.get(k) is not None else (list(OPT[k]) if isinstance(OPT[k], list) else OPT[k])
ORDER = ["I%d" % i for i in range(1, 23) if i not in (18, 21)]  # I18 and I21 retired (W9-4d, Keeper off): they read only _keeper_prs / _keeper_meta
LEADS = {"cap", "banner", "stark", "lang", "wanda", "romanoff", "friday", "jarvis", "hill", "parker", "hawkeye"}
GRACE = 7200  # board_cleanup closes Merged issues hourly (plan I8): stage 7 + open issue is a failure only after this many seconds
def iso(s):
    try: return int(time.mktime(time.strptime(s, "%Y-%m-%dT%H:%M:%SZ"))) - time.timezone
    except Exception: return None
def vtuple(rel):
    return tuple(int(x) for x in rel.split(".")) if re.match(r"^\d+(\.\d+)*$", rel or "") else None
def intish(x): return isinstance(x, int) and not isinstance(x, bool)
def G(d): return d.get("gh_state") or {}
def labels(d): return [l for l in (G(d).get("labels") or []) if isinstance(l, str)]
def v13_open(d): return G(d).get("issue_state") == "open" and any(re.match(r"v1\.3(\.|$)", l) for l in labels(d))
def has_owner(r, d, keys):
    """I15: owner = ledger owner, or state/rows_owner.json entry, or gh_state.head_ref team-<cap|banner|stark|hawkeye>-<row>[-<row>...]-..."""
    if (d.get("owner") or "").strip(): return True
    ro = keys.get("_rows_owner")
    if isinstance(ro, dict) and str(ro.get(str(r)) or "").strip(): return True
    m = re.match(r"team-(?:cap|banner|stark|hawkeye)-((?:\d+-)*\d+)(?:-|$)", G(d).get("head_ref") or "")
    return bool(m) and str(r) in m.group(1).split("-")
def t134(keys):
    for r in ((keys.get("_keeper_rel") or {}).get("releases") or []):
        if r.get("tag_name") == "v1.3.4": return iso(r.get("published_at") or "")
    return None
def scope_of(d, T134):
    """(in_default_scope, how determined). Release 1.3.4+ is read from the row's release field; rows whose release is only '1.3' or 'none' are placed by the
    event date in gh_state (merged_at / closed_at) against the v1.3.4 publish time in _keeper_rel; open v1.3 rows and open-PR rows are in."""
    rel = str(d.get("release") or ""); g = G(d); vt = vtuple(rel)
    if rel == "1.10": return False, "release label 1.10 ambiguous (probably 1.1.0): out, listed in Not checked"
    if vt and vt >= (1, 3, 4): return True, "release field %s >= 1.3.4" % rel
    if g.get("pr_state") == "open": return True, "open PR"
    if v13_open(d): return True, "open row labelled v1.3"
    if vt is None or vt == (1, 3):
        ev = iso(g.get("merged_at") or "") or iso(g.get("closed_at") or "")
        if ev is None:
            return (vt == (1, 3) and g.get("issue_state") != "closed"), ("open row, release 1.3" if vt == (1, 3) else "open row, release none/unknown: backlog, out")
        if T134 is None: return False, "v1.3.4 publish time unknown"
        return ev >= T134, "event %s vs v1.3.4 publish %s" % (time.strftime("%d-%m %H:%M", time.gmtime(ev + 14400)), time.strftime("%d-%m %H:%M", time.gmtime(T134 + 14400)))
    return False, "release %s below 1.3.4" % rel
BAND_LOW, BAND_HIGH = 400, 800  # Alan 22-11, rule 4: <400 normal, 400..800 needs size_reason, >800 split
def size_of(d, keys):
    """changed lines (additions + deletions) of the row's open PR from what the Keeper holds: gh_state first, then the _keeper_prs open entry. None = not held (NOT CHECKED, never a guess)."""
    g = G(d)
    for src in (g, next((p for p in ((keys.get("_keeper_prs") or {}).get("open") or []) if p.get("number") == g.get("pr")), None) if g.get("pr") else None):
        if isinstance(src, dict) and intish(src.get("additions")) and intish(src.get("deletions")): return src["additions"] + src["deletions"]
    return None
def size_check(rows, keys):
    """rows = [(row, record)] with an open PR. -> dict(over=[(row, n)], noreason=[(row, n)], nodata=[row], checked=int)"""
    res = dict(over=[], noreason=[], nodata=[], checked=0)
    for r, d in rows:
        if G(d).get("pr_state") not in ("open", "open draft"): continue
        n = size_of(d, keys)
        if n is None: res["nodata"].append(r); continue
        res["checked"] += 1
        if n > BAND_HIGH: res["over"].append((r, n))
        elif n >= BAND_LOW and not (d.get("size_reason") or "").strip(): res["noreason"].append((r, n))
    return res
def check(raw, keys, now, scope="default", only=None, exceptions=None):
    """raw = {key(str): record dict | None (unparseable)}; keys = {'_keeper_rel', '_rows_owner': dict|None} (any _keeper_prs/_keeper_meta are ignored). Returns dict(viol={I: [rows]}, notchecked=[I], scopeinfo={row: how}, ...)."""
    viol = {i: [] for i in ORDER}; notchecked = []; L = {}; bad = []
    for k, rec in raw.items():
        try: n = int(k)
        except Exception: bad.append(k); continue
        if not isinstance(rec, dict) or rec.get("row") != n or str(n) != str(k): bad.append(n); continue
        L[n] = rec
    viol["I1"] = bad[:]
    T = t134(keys); info = {}; sel = {}
    for r, d in L.items():
        ok, how = scope_of(d, T); info[r] = how
        if scope == "all": ok = True
        elif scope == "v13": ok = v13_open(d) or G(d).get("pr_state") == "open"
        if only is not None: ok = r in only
        if not isinstance(d.get("stage"), int) or not d.get("release") and d.get("release") != "": ok = True  # malformed rows are never hidden by scope
        sel[r] = ok
    def S(): return [(r, d) for r, d in sorted(L.items()) if sel[r]]
    def add(i, r): viol[i].append(r)
    names = {}
    for r, d in S():
        st = d.get("stage"); g = G(d); pr = d.get("pr"); src = d.get("src") or ""; ps = g.get("pr_state"); iss = g.get("issue_state")
        miss = [f for f in FIELDS if f not in d]
        if miss or not (intish(st) and 0 <= st <= 8) or not intish(d.get("ts")) or not (d.get("title") or "").strip() or (d.get("last_synced") is not None and not intish(d.get("last_synced"))): add("I2", r)
        if not (intish(st) and 0 <= st <= 8): continue
        dy = d.get("dirty")
        if dy is not None and (not isinstance(dy, dict) or "fields" not in dy or not intish(dy.get("at")) or now - dy["at"] > 3600): add("I3", r)
        if 3 <= st <= 6 and ps != "open": add("I4", r)
        if st == 7 and not (ps == "merged" or g.get("merged_at") or re.match(r"PR \d+ merged$", src) or src == "release.json"): add("I5", r)
        if st == 8 and not (iss == "closed" and g.get("tag")): add("I6", r)
        if iss == "closed" and st < 7 and not d.get("disposition"): add("I7", r)
        if iss == "open" and (st == 8 or (st == 7 and now - (iso(g.get("merged_at") or "") or g.get("last_synced") or d.get("ts") or 0) > GRACE)): add("I8", r)
        if st in (0, 1, 2) and ps == "open": add("I9", r)
        if st >= 3 and (not pr or (g.get("pr") and pr != g.get("pr"))): add("I10", r)
        if st in (3, 7, 8):
            m = re.match(r"PR (\d+) (merged|open)$", src)
            gm = g.get("pr_state") == "merged" and g.get("pr") and re.search(r"\bPR %s\b" % g["pr"], src) and st <= 7  # gh_state records the merged PR and src names it (e.g. "corrected by ...: PR 2011 merged")
            if not (src == "release.json" or gm or (m and ((m.group(2) == "merged" and st <= 7) or (m.group(2) == "open" and st <= 3)))): add("I11", r)
        if st in (7, 8) and ps == "open" and (opt(d, "verdict") or {}).get("value") != "DONE": add("I12", r)
        rel = d.get("release")
        dsp = opt(d, "disposition"); dk = dsp.get("kind") if isinstance(dsp, dict) else None
        if dk in ("not-planned", "superseded") or g.get("state_reason") == "not_planned": pass  # I13 skips rows disposed not-planned/superseded, or closed not_planned on GitHub (Wanda 21-11 19:30)
        elif (st >= 2 and rel in (None, "", "none")) or (rel in (None, "", "none") and any(re.match(r"v\d", l) for l in labels(d))): add("I13", r)
        if (rel == "1.3") != ("v1.3" in labels(d)) and not (st == 8 and g.get("tag") and (rel or "").startswith("1.3.") and "v1.3" in labels(d)): add("I14", r)  # 22-11: a released row (stage 8, tag set) may still carry v1.3 until Jarvis sets v1.3.x after the tag check (policy line 42); not a mismatch
        if (2 <= st <= 6 or (st < 7 and v13_open(d))) and not has_owner(r, d, keys): add("I15", r)  # stage 7/8 rows are I8/I12/I5 business, not owner problems
        h = d.get("hold")
        if h not in (None, "") and (not isinstance(h, str) or h.lower() not in LEADS or ("hold_reason" in d and not (d.get("hold_reason") or "").strip())): add("I16", r)
        t = re.sub(r"\s+", " ", (d.get("title") or "").strip().lower())
        if t: names.setdefault(t, []).append(r)
        lt = opt(d, "lint")
        if lt is not None and lt != "pass" and lt != "legacy": add("I20", r)
        elif lt != "legacy" and (opt(d, "ap_count") is not None and not (intish(d["ap_count"]) and d["ap_count"] >= 1) or opt(d, "dod") is False): add("I20", r)
        pn = opt(d, "pin")
        if pn is not None and (not isinstance(pn, dict) or not all(k in pn for k in ("stage", "by", "ts", "reason")) or pn.get("stage") != st): add("I22", r)
    for t, rs in names.items():
        if len(rs) > 1: viol["I17"].extend(rs)
    viol["I17"].sort()
    if not any((opt(d, "parent") or opt(d, "children")) for d in L.values()): notchecked.append("I19")
    else:
        for r, d in S():
            kids = opt(d, "children") if isinstance(opt(d, "children"), list) else [None]
            for x in ([d["parent"]] if d.get("parent") else []) + kids:
                if x not in L or x == r: add("I19", r); break
    if not any((opt(d, "lint") is not None or opt(d, "ap_count") is not None or opt(d, "dod") is not None) for d in L.values()): notchecked.append("I20")
    if not any(opt(d, "pin") is not None for d in L.values()): notchecked.append("I22")
    # signed exceptions: lines "row,INV,who,epoch,reason"
    excepted = []; stale_exc = 0
    for (row, inv, who, ep, why) in (exceptions or []):
        if row in viol.get(inv, []):
            viol[inv].remove(row); excepted.append((row, inv, who, ep, why))
            if now - ep > 86400: stale_exc += 1; viol[inv].append(row)
    size = size_check(S(), keys)
    return dict(size=size, viol=viol, notchecked=notchecked, scopeinfo=info, selected=[r for r in sorted(L) if sel[r]], total=len(L), excepted=excepted, stale_exc=stale_exc, now=now)
def read_exceptions(path):
    out = []
    try:
        for l in open(path):
            p = [x.strip() for x in l.split(",", 4)]
            if len(p) == 5 and p[0].isdigit() and p[3].isdigit(): out.append((int(p[0]), p[1], p[2], int(p[3]), p[4]))
    except Exception: pass
    return out
def render(res, strict=False, explain=False):
    v = res["viol"]; lines = []; failing = 0; affected = set()
    lines.append("scope rows: %d of %d in ledger" % (len(res["selected"]), res["total"]))
    for i in ORDER:
        if i in res["notchecked"]: lines.append("%-4s NOT CHECKED  (no row carries the field yet)  %s" % (i, NAMES[i])); continue
        rs = v[i]
        if rs: failing += 1; affected |= {x for x in rs if isinstance(x, int)}
        lines.append("%-4s %s %d  %s%s" % (i, "FAIL" if rs else "PASS", len(rs), rs if rs else "", ("  # " + NAMES[i]) if rs else ""))
    sz = res.get("size") or {}
    for r, n in sz.get("over", []): failing += 1; affected.add(r); lines.append("SIZE FAIL row %s: %d changed lines, over %d: split the PR (rule 4)" % (r, n, BAND_HIGH))
    for r, n in sz.get("noreason", []): failing += 1; affected.add(r); lines.append("SIZE FAIL row %s: %d changed lines, 400 to 800 needs a stated reason: ledger.py sizereason %s --reason TEXT --by NAME --apply" % (r, n, r))
    if sz.get("nodata"): lines.append("SIZE not checked rows %s: the Keeper holds no additions/deletions for the open PR (does not change the exit code)" % sz["nodata"])
    lines.append("SIZE bands: %d open PRs checked (under 400 pass, 400 to 800 need size_reason, over 800 split)" % sz.get("checked", 0))
    for e in res["excepted"]: lines.append("EXCEPTION row %s %s by %s at %s: %s" % e)
    lines.append("VERIFY: %d invariants checked, %d failing, %d not checked (%s), %d rows affected, %d exceptions older than 24h" % (
        len(ORDER) - len(res["notchecked"]), failing, len(res["notchecked"]), " ".join(res["notchecked"]) or "none", len(affected), res["stale_exc"]))
    if explain:
        for r in res["selected"]: lines.append("scope row %d: %s" % (r, res["scopeinfo"].get(r, "malformed row, always included")))
    return lines, failing, (failing > 0 or (strict and bool(res["notchecked"])))
def fix_lines(inv, row, d):
    """exact proposed command(s). Real commands only (ledger_cmds.py, 21-11); a line says NOT YET AVAILABLE only where no tool exists (I1)."""
    N = "NOT YET AVAILABLE: "; d = d or {}; st = d.get("stage"); g = G(d); r = row
    if inv == "SIZE": return ["over 800: split the PR; 400 to 800: ledger.py sizereason %s --reason TEXT --by NAME --apply" % r]
    if inv == "I1": return [N + "no tool; inspect with: ledger.py get %s (key and record row must be the same integer)" % r]
    if inv == "I2": return ["ledger.py correct %s %s --reason \"repair missing fields\" --by Jarvis --apply   (dry run without --apply)" % (r, st)]
    if inv == "I3": return ["ledger.py publish --apply   (GitHub write; only after the GraphQL/REST bucket resets; clears nothing by itself: check dirty on row %s)" % r]
    if inv == "I4": return ["ledger.py correct %s %s --reason \"no open PR\" --pin --by Jarvis --apply   (dry run without --apply)" % (r, 7 if g.get("pr_state") == "merged" else 2)]
    if inv == "I5": return ["ledger.py correct %s 2 --reason \"no merged evidence\" --pin --by Jarvis --apply" % r]
    if inv == "I6": return ["NOTE for Wanda (keeper.py is not edited here): fix the Keeper tag matcher (release '%s' vs tag v%s.x), then: keeper.py once" % (d.get("release"), d.get("release"))]
    if inv == "I7": return ["ledger.py dispose %s superseded|not-planned|duplicate|shipped --ref <row/PR> --reason \"...\" --by Jarvis --apply   (Jarvis picks the kind per row)" % r]
    if inv == "I8": return ["wait: board_cleanup (cron hourly) closes merged issues; if it does not, close issue %s (GitHub write, not before the bucket resets)" % r] if st == 7 else ["ledger.py correct %s 7 --reason \"stage 8 with open issue\" --pin --by Jarvis --apply" % r]
    if inv == "I9": return ["automatic: cron `ledger.py sync` raises row %s to 3 from the open PR; nothing to run (a pinned row is skipped by sync: ledger.py unpin %s first)" % (r, r)]
    if inv == "I10": return ["ledger.py mirrorpr %s --by Jarvis --apply   (sets pr = gh_state.pr %s; dry run without --apply)" % (r, g.get("pr"))] if g.get("pr") else ["ledger.py correct %s 2 --reason \"stage %s but no PR on GitHub\" --pin --by Jarvis --apply   (gh_state has no PR to mirror; Jarvis confirms the stage)" % (r, st)]
    if inv == "I11": return ["ledger.py correct %s %s --reason \"src not verifiable\" --pin --by Jarvis --apply" % (r, st)]
    if inv == "I12": return ["ledger.py verdict %s DONE|PARTIAL --by Romanoff --ref gates/<check>.md --apply" % r, "ledger.py correct %s 2 --reason \"PARTIAL\" --pin --by Jarvis --apply   (only if PARTIAL)" % r]
    if inv == "I13": return ["ledger.py release %s <rel> --by Jarvis --apply   (Jarvis rules the release)" % r]
    if inv == "I14": return ["ledger.py release %s <rel> --by Jarvis --apply   (or fix the label on GitHub later: release %s, labels %s)" % (r, d.get("release"), labels(d))]
    if inv == "I15": return ["ledger.py own %s <cap|banner|stark|hawkeye> --by Jarvis --apply" % r]
    if inv == "I16": return ["ledger.py hold %s clear" % r]
    if inv == "I17": return ["ledger.py dispose %s duplicate --ref <other row> --reason \"duplicate title\" --by Jarvis --apply" % r]
    if inv == "I19": return ["fix parent/children of row %s (a link must name an existing row, not itself)" % r]
    if inv == "I20": return ["lead adds the AP lines / DoD on the issue (GitHub write, later); Keeper sets lint/ap_count/dod from the issue body (not built)"]
    if inv == "I22": return ["a sync or set moved a pinned row: re-run ledger.py correct %s <pin stage> --pin --by <who> --apply, or ledger.py unpin %s --by <who> --reason ... --apply" % (r, r)]
    return [N + "no fix defined for %s" % inv]
async def read_bucket(b):
    """read-only: b.keys() and b.get() only. Returns (raw, keys, now)."""
    raw = {}; keys = {}
    for k in await b.keys():
        try: v = json.loads((await b.get(k)).value)
        except Exception: v = None
        if k.startswith("_keeper_"): keys[k] = v
        else: raw[k] = v
    return raw, keys, int(time.time())
async def live_loader():
    sys.path.insert(0, os.path.join(H, "wo")); import ledger
    nc, b = await ledger.kv()
    try:
        raw, keys, now = await read_bucket(b)
        try:
            with open(os.path.join(H, "wo", "state", "rows_owner.json")) as f: keys["_rows_owner"] = json.load(f)
        except Exception: keys["_rows_owner"] = None  # not readable: only the other two sources count
        return raw, keys, now
    finally: await nc.close()
def parse(a):
    o = dict(scope="default", json="--json" in a, strict="--no-strict" not in a, explain="--explain" in a, rows=None, ignore=None)
    if "--scope" in a: o["scope"] = a[a.index("--scope") + 1]
    if "--rows" in a: o["rows"] = {int(x) for x in a[a.index("--rows") + 1].split(",") if x.strip().isdigit()}
    if "--ignore-file" in a: o["ignore"] = a[a.index("--ignore-file") + 1]
    if o["scope"] not in ("default", "v13", "all"): raise SystemExit("verify: --scope must be v13 or all (default: 1.3.4+)")
    return o
async def run(cmd, a, loader=None, out=print):
    """returns the exit code. 0 = zero violations, 1 = violations, 2 = ledger could not be read (not checked)."""
    try: o = parse(a)
    except SystemExit as e: out(str(e)); return 2
    try: raw, keys, now = await (loader or live_loader)()
    except Exception as e: out("verify: ledger could not be read, NOT CHECKED (%s)" % str(e)[:120]); return 2
    if not raw: out("verify: ledger returned no rows, NOT CHECKED"); return 2
    res = check(raw, keys, now, o["scope"], o["rows"], read_exceptions(o["ignore"]) if o["ignore"] else None)
    lines, failing, bad = render(res, o["strict"], o["explain"])
    L = {int(k): v for k, v in raw.items() if str(k).isdigit() and isinstance(v, dict)}
    if cmd == "fixes":
        out("DRY RUN: nothing is executed or written. Proposed commands per violation (scope %s):" % o["scope"])
        n = 0
        for i in ORDER:
            for r in res["viol"][i]:
                d = L.get(r) if isinstance(r, int) else {}
                for ln in fix_lines(i, r, d or {}): out("%s row %s: %s" % (i, r, ln)); n += 1
        out("FIXES: %d proposed lines, 0 executed" % n)
    if o["json"]:
        out(json.dumps(dict(counts={i: len(res["viol"][i]) for i in ORDER}, rows={i: res["viol"][i] for i in ORDER if res["viol"][i]}, notchecked=res["notchecked"], scope=o["scope"], selected=len(res["selected"]), total=res["total"], now=now)))
    else:
        for ln in lines: out(ln)
    return 1 if bad else 0

if __name__ == "__main__":  # direct run behaves like ledger.py verify (Wanda 21-11)
    sys.exit(asyncio.run(run(sys.argv[1] if len(sys.argv) > 1 else "verify", sys.argv[2:])))
