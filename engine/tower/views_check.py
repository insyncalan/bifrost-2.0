#!/usr/bin/env python3
"""views_check.py (Wanda helper 22-11; Alan 22-11 ~16:05: ONE source of truth, ONE and CURRENT).
The single source is the ledger KV bucket ITEMS (rows + _keeper_prs/_keeper_rel/_keeper_meta), kept in step with GitHub by Keeper (reads) and Dum-E (writes + issue text).
Every other file is a derived view: release.json (facts_build.py), gate_results.json (gates_push.py), feed.json (bifrost_feed.py), ledger.json (ledger.py list --json),
keeper-snap-*.json (keeper_snap.py, from Keeper). This script reads only; it makes no gh call.
Check 1 (views): each view must be younger than 600 s and agree with the ledger. Check 2 (two-way): ledger gh_state against the Keeper/Dum-E snapshots
(_keeper_prs, keeper-snap-board prs, ISSUEBODY state). Writes state/views_check.json (temp+mv). Exit 0 all ok, 1 any FAIL/NOT CHECKED. Never prints secrets.
Usage: venv/bin/python views_check.py [--json]
NEW SOURCE (P10, reads only, no network, writes nothing): views_check.py --db LEDGER.db --views DIR checks DIR/release.json and DIR/panel.json (built by views_build.py) against the new ledger
database: each younger than 600 s, and each equal to what the read side of the ledger gives now. Exit 0 all OK, 1 any FAIL or NOT CHECKED (ledger or view unreadable). The old mode above is unchanged."""
import json, os, sys, time, asyncio
W = os.path.expanduser("~/wo"); H = os.path.expanduser("~"); MAX = 600
FEED_MAX = 1000   # Wanda 22-11: bifrost_feed.py runs every 15 min (cron */15 = 900 s) so a healthy feed view is up to ~900 s old: 900 s + 100 s margin. Feed view only; every other view keeps MAX.
VIEWS = dict(release=W + "/web/data/release.json", gate_results=W + "/state/gate_results.json", feed=H + "/www/bifrost/feed.json",
             ledger_json=H + "/www/live/ledger.json", snap_board=W + "/state/keeper-snap-board.json", snap_cut=W + "/state/keeper-snap-cut.json",
             pr_open=W + "/rel/pr_open.json", pr_merged=W + "/rel/pr_merged.json", prs_ci=H + "/www/live/prs.json")   # Wanda 22-11: the three Bifrost PR/CI files (feeds_cycle.py), each under 600 s
def jl(p):
    try: return json.load(open(p))
    except Exception: return None
def gh_of(r):
    """the row's GitHub fact: gh_state (old rows) or gh (new exporter). None when the key holds null."""
    return r.get("gh_state") if "gh_state" in r else r.get("gh")
def gh_null(r):
    """True when the row says its GitHub state was NOT READ: the key is present and null, or a dict whose every value is null (new exporter: gh = {issue_state: null, pr_state: null, tag: null}).
    A missing key or an empty dict is the old 'no fact' and is not counted here."""
    if "gh_state" not in r and "gh" not in r: return False
    g = gh_of(r)
    return g is None or (isinstance(g, dict) and bool(g) and all(v is None for v in g.values()))
def summarise_two_way(cnt):
    """-> dict(status, detail) for the two-way check: rows whose gh is null were not read, so the check is NOT_CHECKED, never OK."""
    if cnt.get("not_read"): return dict(status="NOT_CHECKED", detail="%d ledger rows hold a null GitHub state (not read): checked %s, mismatches %s" % (cnt["not_read"], cnt.get("checked"), cnt.get("mismatches")))
    if cnt.get("mismatches"): return dict(status="FAIL", detail="%s mismatches of %s checked" % (cnt["mismatches"], cnt.get("checked")))
    return dict(status="OK", detail="")
def view_age(p, d, now):
    """age s from the file's own 'at' (epoch) when it has one, else the mtime; None = file missing."""
    try: m = os.path.getmtime(p)
    except Exception: return None
    at = d.get("at") if isinstance(d, dict) else None
    t = at if isinstance(at, (int, float)) and at > 1e9 else m
    return max(0, int(now - t))
def check_views(rows, keys, docs, ages, now):
    """-> list of dict(view, status OK|FAIL|NOT_CHECKED, age_s, detail)"""
    out = []
    for n, a in sorted(ages.items()):
        if a is None or docs.get(n) is None: out.append(dict(view=n, status="FAIL", age_s=a, detail="missing or unreadable"))
        elif a > (FEED_MAX if n == "feed" else MAX): out.append(dict(view=n, status="FAIL", age_s=a, detail="older than %d s" % (FEED_MAX if n == "feed" else MAX)))
        else: out.append(dict(view=n, status="OK", age_s=a, detail=""))
    # agreement with the ledger
    rel = docs.get("release") or {}; byid = {}
    for line, lst in (rel.get("rels") or {}).items():
        for r in lst: byid[r.get("id")] = r
    bad = [i for i, r in byid.items() if r.get("gh_stage") is not None and int(i) in rows and rows[int(i)].get("stage", 0) < int(r["gh_stage"]) and not rows[int(i)].get("pinned")]
    missing = [i for i in rows if isinstance(i, int) and i not in byid and (rows[i].get("gh_state") or {}).get("issue_state")]   # a null gh is not a fact: it is reported by gh_not_read below
    unread = sorted(i for i, r in rows.items() if isinstance(i, int) and gh_null(r))
    if unread: out.append(dict(view="gh_not_read", status="NOT_CHECKED", age_s=None, detail="ledger rows with a null GitHub state (not read, never a match): %d %s" % (len(unread), unread[:8])))
    out.append(dict(view="release_vs_ledger", status="OK" if not missing else "FAIL", age_s=None,
                    detail="ledger rows with a GitHub fact missing from release.json: %d %s; rows below the facts stage (ledger sync raises them): %d" % (len(missing), missing[:8], len(bad))))
    lj = (docs.get("ledger_json") or {}).get("rows")
    if lj is not None:
        n_led = len([k for k in rows if isinstance(k, int)]); n_js = len(lj)
        out.append(dict(view="ledger_json_vs_ledger", status="OK" if abs(n_led - n_js) <= 3 else "FAIL", age_s=None, detail="rows %d in ledger, %d in ledger.json" % (n_led, n_js)))
    fd = docs.get("feed") or {}; s7 = fd.get("stage7")   # Wanda 22-11: the three Stage 7 groups must sum to the Stage 7 total (Alan 22-11)
    if s7 is not None:
        tot = sum(g.get("count", 0) for g in s7.get("groups", [])); n_items = len([i for i in fd.get("items", []) if i.get("stage") == 7])
        n_led = len([r for r in rows.values() if r.get("stage") == 7]) if rows else None
        if not s7.get("checked", True): out.append(dict(view="stage7_split", status="NOT_CHECKED", age_s=None, detail="feed built without ledger gh fields"))
        else: out.append(dict(view="stage7_split", status="OK" if tot == s7.get("total") == n_items else "FAIL", age_s=None,
                              detail="groups %s sum %d, stage 7 total %s, feed stage 7 items %d, ledger now %s" % ([g.get("count") for g in s7.get("groups", [])], tot, s7.get("total"), n_items, n_led)))
    gr = docs.get("gate_results") or {}
    lint_ids = {int(k) for k in (gr.get("lint") or {}) if str(k).isdigit()} if isinstance(gr.get("lint"), dict) else set()
    return out
def two_way(rows, keys, snap_board, bodies, now):
    """Ledger gh_state against Keeper/Dum-E snapshots. -> (mismatch list, counts)"""
    mism = []; kp = (keys.get("_keeper_prs") or {}); kopen = {p["number"]: p for p in (kp.get("open") or []) if "number" in p}
    sprs = {p["number"]: p for p in ((snap_board or {}).get("prs") or []) if "number" in p}
    checked = 0; not_read = 0
    for i, r in sorted(rows.items()):
        if not isinstance(i, int): continue
        if gh_null(r): not_read += 1; continue   # null gh: not read, neither a match nor a mismatch
        g = r.get("gh_state") or {}
        if not g: continue
        pr = g.get("pr"); ps = g.get("pr_state")
        if pr and ps:
            checked += 1
            if ps == "open" and pr not in kopen: mism.append(dict(row=i, field="pr_state", ledger="open", other="PR %s not in _keeper_prs open list" % pr))
            if ps != "open" and pr in kopen: mism.append(dict(row=i, field="pr_state", ledger=ps, other="PR %s open in _keeper_prs" % pr))
            if ps == "open" and sprs and pr not in sprs: mism.append(dict(row=i, field="pr_state", ledger="open", other="PR %s not in keeper-snap-board" % pr))
            if ps == "open" and pr in sprs and g.get("head_sha") and sprs[pr].get("head_sha") and not (sprs[pr]["head_sha"].startswith(g["head_sha"][:8]) or g["head_sha"].startswith(sprs[pr]["head_sha"][:8])):
                mism.append(dict(row=i, field="head_sha", ledger=g["head_sha"][:8], other=sprs[pr]["head_sha"][:8]))
        b = bodies.get(i)
        if b and g.get("issue_state") and b.get("state") and b["state"] != g["issue_state"]:
            checked += 1; mism.append(dict(row=i, field="issue_state", ledger=g["issue_state"], other="ISSUEBODY says %s" % b["state"]))
        elif b and g.get("issue_state"): checked += 1
    return mism, dict(checked=checked, mismatches=len(mism), not_read=not_read)
async def load():
    sys.path.insert(0, W); import ledger, dume_store, ledger_guard
    nc, b = await ledger.kv(); rows = await ledger.allrows(b); keys = {}
    try: keys["_guard"] = await ledger_guard.audit(b)   # 22-11: every ledger write must have a fix-log line; a revision without one = a direct write
    except Exception as ex: keys["_guard"] = dict(status="NOT_CHECKED", detail="audit failed: %s" % str(ex)[:100], unlogged=[])
    for k in ("_keeper_prs", "_keeper_rel", "_keeper_meta", "_keeper_reads"):
        try: keys[k] = json.loads((await b.get(k)).value)
        except Exception: keys[k] = None
    await nc.close()
    try: bodies = await dume_store.get_many([i for i in rows if isinstance(i, int)])
    except Exception: bodies = {}
    return rows, keys, {k: v for k, v in (bodies or {}).items() if v}
def run(now=None):
    now = now or time.time(); rows, keys, bodies = asyncio.run(load()); docs = {n: jl(p) for n, p in VIEWS.items()}
    ages = {n: view_age(p, docs[n], now) for n, p in VIEWS.items()}
    kr = keys.get("_keeper_reads"); docs["reads_1491"] = kr; ages["reads_1491"] = max(0, int(now - kr["at"])) if isinstance(kr, dict) and kr.get("at") else None   # ledger key _keeper_reads (Dum-E issue.get #1491)
    kmeta = keys.get("_keeper_meta") or {}; ka = int(now - kmeta["last_ok"]) if kmeta.get("last_ok") else None
    if ka is None or ka > MAX: v = [dict(view="keeper_last_ok", status="NOT_CHECKED", age_s=ka, detail="Keeper has not read GitHub within %d s: the two-way check is not valid" % MAX)]
    else: v = [dict(view="keeper_last_ok", status="OK", age_s=ka, detail="")]
    v += check_views(rows, keys, docs, ages, now)
    g = keys.get("_guard") or dict(status="NOT_CHECKED", detail="ledger write audit did not run")
    v.append(dict(view="ledger_writes_logged", status=g["status"], age_s=None, detail=g["detail"]))
    mism, cnt = two_way(rows, keys, (docs.get("snap_board") or {}), bodies, now) if v[0]["status"] == "OK" else ([], dict(checked=0, mismatches=None))
    if cnt.get("not_read"): v.append(dict(view="two_way", age_s=None, **summarise_two_way(cnt)))
    res = dict(at=int(now), source="ledger KV ITEMS", views=v, two_way=dict(cnt, items=mism[:40]), ok=all(x["status"] == "OK" for x in v) and cnt["mismatches"] == 0 and not cnt.get("not_read"))
    return res
def main_new(argv, now=None, out=print):
    """P10: the views of views_build.py against the new ledger. -> exit code 0 (all OK) or 1 (any FAIL / NOT CHECKED)."""
    a = list(argv); db = a[a.index("--db") + 1] if "--db" in a else None; vdir = a[a.index("--views") + 1] if "--views" in a else None
    if not db or not vdir: out("usage: views_check.py --db LEDGER.db --views DIR"); return 1
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import views_build
    now = now if now is not None else time.time(); res = []; docs = {}
    for n in ("release", "panel"):
        p = os.path.join(vdir, n + ".json"); d = jl(p); docs[n] = d; age = view_age(p, d, now)
        if age is None or d is None: res.append(dict(view=n, status="FAIL", age_s=age, detail="missing or unreadable"))
        elif age > MAX: res.append(dict(view=n, status="FAIL", age_s=age, detail="older than %d s" % MAX))
        else: res.append(dict(view=n, status="OK", age_s=age, detail=""))
    try:
        rel = views_build.build_release(db, (docs["release"] or {}).get("at") or now); pan = views_build.build_panel(db, (docs["panel"] or {}).get("at") or now, (docs["panel"] or {}).get("required") or ())
    except views_build.NotChecked as e:
        res.append(dict(view="vs_ledger", status="NOT_CHECKED", age_s=None, detail=str(e)))
    else:
        if not pan["tickets"]: res.append(dict(view="ledger_tickets", status="NOT_CHECKED", age_s=None, detail="the ledger holds no ticket: nothing to compare is not a pass"))
        if docs["release"] is not None:
            have, want = views_build._by_id(docs["release"]), views_build._by_id(rel)
            bad = sorted(str(i) for i in set(have) | set(want) if have.get(i) != want.get(i))
            res.append(dict(view="release_vs_ledger", status="OK" if not bad else "FAIL", age_s=None, detail="rows %d in the ledger, %d in the view; rows that differ: %d %s" % (len(want), len(have), len(bad), bad[:8])))
        if docs["panel"] is not None:
            have, want = docs["panel"].get("tickets") or {}, pan["tickets"]
            bad = sorted(str(i) for i in set(have) | set(want) if have.get(i) != want.get(i))
            res.append(dict(view="panel_vs_ledger", status="OK" if not bad else "FAIL", age_s=None, detail="tickets %d in the ledger, %d in the panel; tickets that differ: %d %s" % (len(want), len(have), len(bad), bad[:8])))
    for x in res: out("%-24s %-11s age %s %s" % (x["view"], x["status"], x["age_s"], x["detail"]))
    return 0 if all(x["status"] == "OK" for x in res) else 1
if __name__ == "__main__":
    if "--db" in sys.argv: sys.exit(main_new(sys.argv[1:]))
    r = run(); p = W + "/state/views_check.json"; tmp = p + ".tmp"; json.dump(r, open(tmp, "w"), indent=1); os.replace(tmp, p)
    if "--json" in sys.argv: print(json.dumps(r, indent=1))
    else:
        for x in r["views"]: print("%-24s %-11s age %s %s" % (x["view"], x["status"], x["age_s"], x["detail"]))
        print("two-way checked %s mismatches %s" % (r["two_way"]["checked"], r["two_way"]["mismatches"]))
    sys.exit(0 if r["ok"] else 1)
