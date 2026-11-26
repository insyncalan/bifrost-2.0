#!/usr/bin/env python3
"""facts_build.py: rebuilds the GitHub facts file ~/wo/web/data/release.json from the ledger only (Wanda helper 22-11, Alan 22-11: Dum-E / Keeper is the only GitHub caller).
Reads: ledger bucket ITEMS (rows' gh_state written by Keeper, keys _keeper_prs, _keeper_rel, _keeper_meta) and state/keeper-snap-board.json (project #3 Status, Keeper). NO GitHub call, no gh, no git.
Writes release.json in the schema ledger.facts(), bifrost_feed.py and board_sync.py read (rels{line:[row]}, at, asOf, tags); one row per ledger row; gh_stage None = GitHub gives no fact for it.
Rule: refuses to write (exit 1, file keeps its age) when Keeper's last OK run (_keeper_meta.last_ok) is older than 10 min: the file is never stamped fresh over stale data.
Merged PR on main (gh_state) -> 7, or 8 only when the issue is closed and the release is an exact patch release (x.y.z) whose tag exists (a bare minor never promotes to 8). A closed issue with no merged PR gives no stage fact (never raised to Merged). Open non-draft PR (open_pr_rows rules) -> 3. Reads stages 4-6 are not derived here (they come from `ledger.py set`).
Run: ~/wo/venv/bin/python facts_build.py [--out PATH] [--dry]"""
import asyncio, json, os, re, sys, tempfile, time
H = os.path.expanduser("~"); W = H + "/wo"; sys.path.insert(0, W)
OUT = W + "/web/data/release.json"; SNAP = W + "/state/keeper-snap-board.json"
MAXAGE = 600; SNAP_MAXAGE = 900
PHASES = ["Not started", "Building", "PR open", "In reads", "Reads passed", "Merge ready", "Merged", "Released"]
CARRY = ("train", "contra", "status_use")   # parts only the old Live builder made: kept as they were, listed in carried_stale

def line_of(rel):
    m = re.match(r"^v?(\d+\.\d+)", str(rel or "")); return m.group(1) if m else "none"

def derive(L, rel, prs, proj, now):
    """pure. L {row: ledger row}, rel _keeper_rel dict, prs _keeper_prs dict, proj {str(row): [item id, status, ...]} or {}. Returns {line: [row dicts]}."""
    import ledger, ledger_cmds
    tags = list((rel or {}).get("tags") or [])
    shaped = [dict(number=p["number"], title=p.get("title") or "", body="", draft=bool(p.get("draft")), head=dict(ref=p.get("head_ref")), base=dict(ref=p.get("base") or "main")) for p in ((prs or {}).get("open") or [])]
    openpr = {}
    for n, pn in ledger.open_pr_rows(shaped): openpr.setdefault(n, pn)
    rels = {}
    for row, d in sorted(L.items()):
        if not isinstance(row, int): continue
        g = d.get("gh_state") or {}; relname = d.get("release") or ""
        known = bool(g.get("issue_state")); closed = g.get("issue_state") == "closed"
        pst = (g.get("pr_state") or "").split()[0] if g.get("pr_state") else ""
        exact = bool(re.match(r"^\d+\.\d+\.\d+$", str(relname)))
        tag = ledger_cmds.match_tag(relname, tags) if exact else None
        merged = pst == "merged" and (g.get("base") or "main") == "main" and bool(g.get("pr"))
        gs, src, prn = None, "release.json", g.get("pr") or d.get("pr")
        if merged: gs, src = (8, "release.json") if (closed and tag) else (7, "PR %d merged" % g["pr"])
        elif closed: gs = None   # closed with no merged PR (not planned, duplicate, test issue): GitHub gives no stage fact, never raised to Merged
        elif row in openpr: gs, src, prn = 3, "PR %d open" % openpr[row], openpr[row]
        elif known: gs = 1
        pj = (proj or {}).get(str(row))
        rels.setdefault(line_of(relname), []).append(dict(
            id=row, title=((g.get("title_full") or d.get("title") or ""))[:140], stage=d.get("stage"), owner=d.get("owner") or "", pr=prn or "", prs=[prn] if prn else [],
            closed=closed, gh_stage=gs, tagged=bool(tag), src=src, status=(pj[1] if pj and len(pj) > 1 else None), in_project=bool(pj), release=relname))
    return rels

def build(L, keys, snap, now, old=None):
    """-> release.json dict, or raises RuntimeError('NOT CHECKED: ...')"""
    meta = (keys or {}).get("_keeper_meta") or {}
    age = now - int(meta.get("last_ok") or 0)
    if not meta.get("last_ok") or age > MAXAGE: raise RuntimeError("NOT CHECKED: Keeper's last OK run is %s old (limit %d min); facts file left as it was" % ("%d min" % (age // 60) if meta.get("last_ok") else "never", MAXAGE // 60))
    if not (keys.get("_keeper_prs") and keys.get("_keeper_rel")): raise RuntimeError("NOT CHECKED: _keeper_prs / _keeper_rel missing in the ledger")
    proj = {}; board_at = None
    if snap and now - int(snap.get("project_at") or 0) <= SNAP_MAXAGE: proj = snap.get("project") or {}; board_at = snap.get("project_at")
    rels = derive(L, keys["_keeper_rel"], keys["_keeper_prs"], proj, now)
    out = dict(at=now, asOf=time.strftime("%H:%M", time.gmtime(now + 14400)) + " Dubai", rels=rels, phases=PHASES, tags=sorted(keys["_keeper_rel"].get("tags") or [])[-12:],
               source="ledger ITEMS (Keeper reads, Dum-E ops); no direct GitHub call", keeper_last_ok=meta.get("last_ok"), board_at=board_at,
               meta={k: {"base": ""} for k in rels})
    stale = []
    for k in CARRY:
        if old and k in old: out[k] = old[k]; stale.append(k)
    if stale: out["carried_stale"] = dict(keys=stale, from_at=(old or {}).get("at"), why="built only by the stopped Live builder (livedata.py, direct gh); not refreshed")
    return out

def save(path, obj):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path)); os.write(fd, json.dumps(obj).encode()); os.close(fd); os.chmod(tmp, 0o644); os.replace(tmp, path)

async def load():
    import ledger
    nc, b = await ledger.kv(); L = await ledger.allrows(b); keys = {}
    for k in ("_keeper_prs", "_keeper_rel", "_keeper_meta"):
        try: keys[k] = json.loads((await b.get(k)).value)
        except Exception: keys[k] = None
    await nc.close(); return L, keys

def main(a):
    out = a[a.index("--out") + 1] if "--out" in a else OUT
    try: L, keys = asyncio.run(load())
    except BaseException as e: print("NOT CHECKED: ledger unreadable (%s)" % str(e)[:100]); return 2
    try: snap = json.load(open(SNAP))
    except Exception: snap = None
    try: old = json.load(open(out))
    except Exception: old = None
    try: doc = build(L, keys, snap, int(time.time()), old)
    except RuntimeError as e: print(e); return 1
    n = sum(len(v) for v in doc["rels"].values()); gs = sum(1 for v in doc["rels"].values() for r in v if r["gh_stage"] is not None)
    if "--dry" not in a: save(out, doc)
    print("facts_build: %d rows, %d with a GitHub fact, board status for %d%s" % (n, gs, sum(1 for v in doc["rels"].values() for r in v if r["status"]), " (dry, nothing written)" if "--dry" in a else ""))
    return 0
if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
