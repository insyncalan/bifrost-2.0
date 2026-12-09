#!/usr/bin/env python3
"""ledger.py: the live record of every work item's stage (Wanda 15-11, Alan chose option C: tower ledger is the live record,
GitHub is published from it and is the source for the facts it creates). One KV bucket ITEMS on the NATS hub, key = plan issue number.
Stages (project #3 Status): 0 Ticket review (22-11, set by lead/Jarvis with `set` or `correct`; `sync` never raises a stage-0 row to 1 or 2, only to 3+ when a PR exists) 1 Not started 2 Building 3 PR open 4 In reads 5 Reads passed 6 Merge ready 7 Merged 8 Released.
Who writes what:
  lead / Jarvis (`set`): stages 0, 1, 2, 4, 5, 6 and the hold. Refused: 3, 7, 8 (GitHub creates those facts), and building on a row that has a PR.
  GitHub facts (`sync`, ledger-only since 22-11 D4: release.json from the ledger, NO GitHub call; `seed` reads the board from Keeper's snapshot): raises a row to 3 (open non-draft PR to main), 7 (merged to main), 8 (issue closed and release-tagged); reads stages 4-6
     are taken from release.json gh_stage (reads on #1017). Never lowers a row. A stage above what GitHub shows is kept and reported as 'ahead'.
  publisher (`publish`): copies the ledger stage to project #3 Status where the ledger is ahead. Dry run unless --apply. One writer to the board.
Usage: ledger.py init | seed | sync | get <row> | list [stage|--json] | set <row> <stage> [--by NAME] | hold <row> <lead|clear> | drift | publish [--apply] | measure | verify [--scope v13|all] [--json] [--rows N,N] [--ignore-file F] [--no-strict] | fixes (dry run) | correct <row> <stage> --reason T --by N [--pin] [--apply] | unpin <row> --reason T --by N [--apply] | dispose <row> <kind> --ref R --reason T --by N [--apply] | verdict <row> DONE|PARTIAL --ref F --by N [--apply] | own <row> <lead> --by N [--apply] | release <row> <rel> --by N [--apply]
Fix commands (ledger_cmds.py): compare-and-set on one row, DRY RUN unless --apply, who/when/reason in the row's fix_log; `sync` skips a pinned row and `set` refuses one.
Optional row fields (21-11, absent = default, never required): parent None, children [], lint None (pass|fail|legacy), ap_count None, dod None, pin None ({stage,by,ts,reason}), disposition None ({kind,ref,reason,by,ts}), verdict None ({value,by,ref,ts}), hold_reason None, fix_log [].
Optional KV row fields for the engine tools (30-11, absent = default, never required; written only through ledger_guard.write): sub_state None ("qa"|"ready_to_merge"|"rework", refines stages 3..6: KV 3/4/5 with qa or none = engine 3 QA, KV 6 or ready_to_merge = engine 4 Ready to Merge, rework = engine 4R Rework at its KV stage), ready_hash None (hash of the body that passed READY_CHECK), entry_head None (head sha of BUILD_ENTRY_CHECKED), qa None ({head sha8: [result dicts]}), builder None. Stage numbers are never renumbered (Merged stays 7); engine_view(row) gives (engine stage, provisional).
Needs nats-py and ~/wo/nats.cred (user:password). Never raises into callers: set/get exit non-zero with one line."""
import asyncio, json, os, re, sys, time
import ledger_guard
URL = os.environ.get("NATS_URL", "nats://100.65.54.105:4222"); NAMES = ["Not started", "Building", "PR open", "In reads", "Reads passed", "Merge ready", "Merged", "Released"]
STAGE0 = "Ticket review"   # stage 0 (22-11): below Not started; NAMES stays 1-based (NAMES[stage-1]) for old readers, use nm(stage) for any stage 0..8
def nm(s): return STAGE0 if s == 0 else NAMES[s - 1]
STAGE_NAMES_KV = {0: "Ticket review", 1: "Not started", 2: "Building", 3: "PR open", 4: "In reads", 5: "Reads passed", 6: "Merge ready", 7: "Merged", 8: "Released"}
def engine_view(row):
    """(engine stage, provisional) of a row dict (read only, no write path): 0,1,2 -> 0,1,2; 7 -> 5; 8 -> 6; 3/4/5 with sub_state qa or none -> 3; 6 or sub_state ready_to_merge -> 4; sub_state rework -> 4. provisional = stage 3..6 with no sub_state. A pair outside these rules -> (None, False)."""
    s = row.get("stage") if isinstance(row, dict) else None; sub = row.get("sub_state") if isinstance(row, dict) else None
    if not isinstance(s, int) or isinstance(s, bool) or not 0 <= s <= 8 or sub not in (None, "qa", "ready_to_merge", "rework"): return None, False
    if s in (0, 1, 2, 7, 8): return ({0: 0, 1: 1, 2: 2, 7: 5, 8: 6}[s], False) if sub is None else (None, False)
    if sub == "qa": return (3, False) if s in (3, 4, 5) else (None, False)
    if sub in ("ready_to_merge", "rework"): return 4, False
    return (4 if s == 6 else 3), True
H = os.path.expanduser("~"); REL = H + "/wo/web/data/release.json"
def creds():
    u, _, w = open(H + "/wo/nats.cred").read().strip().partition(":"); return dict(user=u, password=w)
async def kv(create=False):
    import nats; from nats.js.api import KeyValueConfig
    nc = await nats.connect(URL, connect_timeout=5, max_reconnect_attempts=2, **creds()); js = nc.jetstream()
    try: b = await js.key_value("ITEMS")
    except Exception:
        if not create: raise SystemExit("ledger bucket ITEMS missing: run ledger.py init on the tower")
        b = await js.create_key_value(KeyValueConfig(bucket="ITEMS", history=10))
    return nc, ledger_guard.GuardedKV(b)   # 22-11: reads pass, writes only through ledger_guard.write (refused otherwise)
async def allrows(b):
    out = {}
    try: keys = await b.keys()
    except Exception: return out
    for k in keys:
        try: out[int(k)] = json.loads((await b.get(k)).value)
        except Exception: pass
    return out
def put(b, row, d, by="ledger", cmd="put", old=None): return ledger_guard.write(b, row, d, by=by, cmd=cmd, mode="put", old=old)   # 22-11: the only put, logged in state/ledger-fixes.log
# 22-11 D4 (Alan 22-11 ~17:20: one door, Dum-E): NO direct GitHub call in this file. the gh helper is gone. Reads come from Keeper's data (ledger rows/_keeper_prs, state/keeper-snap-board.json);
# writes go to the Dum-E queue as requester 'ledger_sync' (dume_client.send) and only when the Dum-E switch ledger_publish is on. Gaps are listed in the D4 report (Status option ids).
PRJ = "/users/insyncalan/projectsV2/3"; OPTFILE = H + "/wo/state/board-status-options.json"; REQ = "ledger_sync"
def board_items():
    """Board rows from Keeper's snapshot state/keeper-snap-board.json (project #3 Status per plan issue, refreshed by Keeper every run). Same shape the old REST read gave:
    id, content{number,repository}, status. Raises RuntimeError('NOT CHECKED ...') when the snapshot is missing or older than 900 s; never calls GitHub."""
    import keeper_snap
    try: z = keeper_snap.load("board", parts=("project",))
    except keeper_snap.NotChecked as e: raise RuntimeError(str(e))
    return [dict(id=v[0], status=v[1] or "", content=dict(number=int(n), repository="https://api.github.com/repos/insyncalan/clark-plan")) for n, v in sorted((z.get("project") or {}).items(), key=lambda kv: int(kv[0]))]
def status_options():
    """(field id, {option name: option id}) for project #3 Status, from state/board-status-options.json. No Dum-E op or Keeper key provides these ids yet (GAP): without the file this is NOT CHECKED."""
    try: d = json.load(open(OPTFILE)); return d["field_id"], d["options"]
    except Exception: raise RuntimeError("NOT CHECKED: %s missing; no Dum-E op or Keeper key gives the Status option ids yet (gap)" % OPTFILE)
def setst(iid, ls, fid, opts, key=None):
    """Set project #3 Status of board item iid to ledger stage ls through Dum-E (project.field.set, requester ledger_sync). fid/opts come from status_options(). Returns the Dum-E result dict;
    raises RuntimeError unless done/noop. The same key is never applied twice (hourly key)."""
    import dume_client
    oid = next(i for n, i in opts.items() if n.startswith(str(ls)))
    r = dume_client.send("project.field.set", "plan", "0", {"item_id": iid, "field_id": fid, "value": oid}, REQ, key or "ledger_sync:status:%s:%d:%s" % (iid, ls, time.strftime("%Y%m%d%H", time.gmtime(time.time() + 14400))), reason="ledger stage %d to board Status" % ls, wait=20)
    if not dume_client.ok(r): raise RuntimeError("Dum-E did not finish project.field.set for %s: %s" % (iid, (r or {}).get("status")))
    try:   # Jarvis 28-11 (Wanda ok 23:22): a fact for the v2 shadow: the option NAME written (the audit line holds no value). Never raises.
        oname = next(n for n, i in opts.items() if i == oid)
        open(H + "/state/ledger-sync-writes.jsonl", "a").write(json.dumps(dict(at=time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(time.time() + 14400)), item=str(iid), ticket=(key.split(":")[2] if key and key.startswith("ledger_sync:status:") else None), stage=ls, value=oname)) + "\n")
    except Exception: pass
    return r
async def keeper_prs(b):
    try: return json.loads((await b.get("_keeper_prs")).value)
    except Exception: return {}
def pr_lookup_from(kp):
    """pr_lookup(n) from the ledger key _keeper_prs (Keeper): open PRs (draft flag) and recently closed PRs (merged_at). Body is not kept there, so rows are named by title only. None = not in the key."""
    idx = {}
    for x in kp.get("closed") or []: idx[x["number"]] = dict(number=x["number"], title=x.get("title") or "", body="", draft=False, state="closed", merged_at=x.get("merged_at"))
    for x in kp.get("open") or []: idx[x["number"]] = dict(number=x["number"], title=x.get("title") or "", body="", draft=bool(x.get("draft")), state="open", merged_at=None)
    return idx.get
def prrows(x):
    m = re.search(r"(?im)^\s*rows?\s*:\s*([#\d ,;and&-]+)", x.get("body") or "")
    if m: return {int(n) for n in re.findall(r"(?<!\d)\d{2,4}(?!\d)", m.group(1))}
    return {int(g) for t in re.findall(r"(?i)(?:\brows?|\bitems?)\s*#?(\d{2,4})(?!\d)|#(\d{3,4})\b|^(\d{3,4})\b", x["title"]) for g in t if g}
def open_pr_rows(prs):
    """[(row, PR number)] for open non-draft PRs whose base is main, a team-* branch, or the head branch of another open PR in the list (stacked PRs).
    Row naming is unchanged (prrows: a Row line in the body, else the title). A PR to any other base is not counted. Merged PRs do not pass here (stage 7 stays main-only)."""
    heads = {(x.get("head") or {}).get("ref") for x in prs}; out = []
    for x in prs:
        base = (x.get("base") or {}).get("ref") or "main"
        if x.get("draft") or not (base == "main" or base.startswith("team-") or base in heads): continue
        out += [(n, x["number"]) for n in sorted(prrows(x))]
    return out
def facts():
    """{row: (stage, source)} from the facts file release.json, which facts_build.py rebuilds from the ledger (Keeper's gh_state, _keeper_prs, _keeper_rel) every 5 min.
    NO GitHub call (Alan 22-11: Dum-E / Keeper is the only GitHub caller; was: live gh for open issues and PRs). New rows are created by Keeper (keeper.py new_issue_rows), not here.
    A row with gh_stage None gives no fact. Row source = the row's own `src` (e.g. 'PR 12 merged') else 'release.json'."""
    rel = json.load(open(REL)); f = {}; meta = {}
    for key, rows in (rel.get("rels") or {}).items():
        for r in rows:
            if r.get("gh_stage") is None: continue
            f[r["id"]] = (int(r["gh_stage"]), r.get("src") or "release.json"); meta[r["id"]] = dict(release=r.get("release") or key, title=(r.get("title") or "")[:100], owner=r.get("owner") or "", pr=r.get("pr") or None, board=int((r.get("status") or "0")[:1] or 0))
    return f, meta, rel.get("at")

# --- Wanda 20-11 23:2x: publisher safety (fixes 1-6 after the 23:00 overwrite of 187 board rows) ---
def read_nums(path):
    return set(int(x) for x in open(path).read().split() if x.isdigit()) if os.path.exists(path) else set()
def rel_stages(rel):
    """{row: stage} from release.json exactly as facts() derives it (closed+tagged 8, closed 7, gh_stage reads 4-6)."""
    out = {}
    for key, rows in (rel.get("rels") or {}).items():
        for r in rows:
            if r.get("closed"): out[r["id"]] = 8 if r.get("tagged") else 7
            elif r.get("gh_stage") is not None: out[r["id"]] = int(r["gh_stage"])
    return out
def verify_row(row, ls, src, relmap, pr_lookup):
    """Re-derive the ledger stage from GitHub evidence at write time. Returns (ok, reason).
    src 'PR N merged' / 'PR N open': fetch PR N now (pr_lookup(N) -> dict(merged, draft, state, title, body) or None) and check it names the row.
    src 'release.json' (or anything else, incl. 'seed: facts+board', 'set by ..', 'open issue'): only the facts file counts, it must give a stage >= ls.
    A row that cannot be verified is skipped and listed, never written."""
    m = re.match(r"PR (\d+) (merged|open)$", src or "")
    if m:
        x = pr_lookup(int(m.group(1)))
        if not x: return False, "PR %s not found" % m.group(1)
        if row not in prrows(x): return False, "PR %s does not name row %d" % (m.group(1), row)
        if x.get("merged_at") or x.get("merged"): return (ls <= 7), "PR %s merged" % m.group(1) if ls <= 7 else "PR %s merged supports at most 7, ledger says %d" % (m.group(1), ls)
        if x.get("state") == "open" and not x.get("draft"): return (ls <= 3), "PR %s open" % m.group(1) if ls <= 3 else "PR %s open supports at most 3, ledger says %d" % (m.group(1), ls)
        return False, "PR %s is neither merged nor open and ready" % m.group(1)
    d = relmap.get(row)
    if d is not None and d >= ls: return True, "release.json gives %d" % d
    return False, "src '%s' not verifiable: release.json gives %s, ledger says %d" % ((src or "")[:30], d, ls)
def select_writes(adv, byn, L, skip, verify):
    """adv = [(row, board_stage, ledger_stage, item_id)]. Returns (writes, held), held = [(row, reason)].
    Never writes: a row whose board Status starts with '0' (Stage 0); a row in the skip list; a row whose evidence verify(row, ls, src) cannot confirm now."""
    writes, held = [], []
    for row, bs, ls, iid in adv:
        st = (byn.get(row) or {}).get("status") or ""
        if st.strip().startswith("0"): held.append((row, "board is Stage 0")); continue
        if row in skip: held.append((row, "in ledger-skip.txt")); continue
        ok, why = verify(row, ls, (L.get(row) or {}).get("src") or "")
        if ok: writes.append((row, bs, ls, iid))
        else: held.append((row, why))
    return writes, held
def too_many(n_writes, n_add, force, limit=20):
    return (n_writes + n_add) > limit and not force
async def rework_row(b, row, reason, by, apply=False, now=None, dc_dir=None, log_path=None, out=print):
    """1956 `rework <row> --reason TEXT [--by NAME] [--apply]`: a row at stage 7 (Merged) or 8 (Released) whose newest done-check (line 1 of state/donechecks-23-11/<row>.md) is NOT-COMPLETE-DONECHECK goes back to stage 2 (Build).
    Removes gate7 (the old value goes into rework_log with by, ts, reason, old_stage, old_pr), keeps every other field (release too). ONE write through ledger_guard.write (mode update, compare-and-set on the revision read); dry unless apply."""
    now = int(now if now is not None else time.time()); by = (by or "").strip() or os.uname().nodename; row = int(row)
    if not (reason or "").strip(): raise SystemExit("REFUSED: rework needs --reason TEXT")
    rb = ledger_guard.raw(b)
    try: e = await rb.get(str(row))
    except Exception: raise SystemExit("REFUSED: row %d is not in the ledger" % row)
    d = json.loads(e.value); rev = e.revision
    if d.get("stage") not in (7, 8): raise SystemExit("REFUSED: row %d is at stage %s; rework needs 7 or 8" % (row, d.get("stage")))
    if d.get("pin") or d.get("hold"): raise SystemExit("REFUSED: row %d is pinned or held" % row)
    try:
        with open("%s/%d.md" % (dc_dir or ledger_guard.DONECHECK_DIR, row), errors="replace") as fh: first = fh.readline()
    except OSError: first = ""
    if not first.startswith("NOT-COMPLETE-DONECHECK"): raise SystemExit("REFUSED: row %d done-check is not NOT-COMPLETE" % row)
    old = json.loads(json.dumps(d)); g7 = d.pop("gate7", None)
    d.update(stage=2, src="rework by " + by, by=by, ts=now, dirty=dict(fields=["stage"], rev=None, at=now), rework_log=dict(by=by, ts=now, reason=reason.strip(), old_stage=old["stage"], old_pr=old.get("pr"), old_gate7=g7))
    if not apply: return out("PLAN row %d would go %d -> 2 (dry; add --apply)" % (row, old["stage"]))
    try: await ledger_guard.write(b, str(row), d, by=by, cmd="rework", mode="update", last=rev, old=old, reason=reason.strip(), log_path=log_path)
    except Exception as ex: raise SystemExit("REFUSED: row %d changed since it was read, nothing written (%s)" % (row, str(ex)[:80]))
    out("OK row %d reworked %d -> 2 (reason: %s)" % (row, old["stage"], reason.strip()))
async def rework_run(b, a, now=None, dc_dir=None, log_path=None, out=print):
    """a = ['<row>', '--reason', TEXT, '--by', NAME, '--apply'] (after the word rework)"""
    if not a or not a[0].isdigit(): raise SystemExit("usage: ledger.py rework <row> --reason TEXT [--by NAME] [--apply]")
    arg = lambda k: a[a.index(k) + 1] if k in a and a.index(k) + 1 < len(a) else None
    return await rework_row(b, a[0], arg("--reason"), arg("--by"), "--apply" in a, now, dc_dir, log_path, out)
async def cleardirty_row(b, row, reason, by, apply=False, now=None, log_path=None, out=print, max_age=3600):
    """2056 E (I3) `cleardirty <row> --reason TEXT [--by NAME] [--apply]`: a row whose `dirty` mark (a stage or hold write not yet published to the board) is older than max_age (1 h) has it cleared, because the Keeper is off and nothing else will.
    The old mark goes into the row's fix_log (cmd, by, ts, reason, old; last 10 kept). Nothing else on the row changes. ONE write through ledger_guard.write (mode update, compare-and-set on the revision read); dry unless apply."""
    now = int(now if now is not None else time.time()); by = (by or "").strip() or os.uname().nodename; row = int(row)
    if not (reason or "").strip(): raise SystemExit("REFUSED: cleardirty needs --reason TEXT")
    if reason.strip().startswith("--"): raise SystemExit("REFUSED: cleardirty --reason value looks like a flag, not a reason (is the TEXT missing?)")
    rb = ledger_guard.raw(b)
    try: e = await rb.get(str(row))
    except Exception: raise SystemExit("REFUSED: row %d is not in the ledger" % row)
    d = json.loads(e.value); rev = e.revision; dy = d.get("dirty")
    if not isinstance(dy, dict) or not isinstance(dy.get("at"), int) or isinstance(dy.get("at"), bool): raise SystemExit("REFUSED: row %d has no readable dirty mark (nothing to clear)" % row)
    if now - dy["at"] <= max_age: raise SystemExit("REFUSED: row %d dirty mark is %d s old, not older than %d s" % (row, now - dy["at"], max_age))
    old = json.loads(json.dumps(d)); d["dirty"] = None
    log = list(d.get("fix_log") or []); log.append(dict(cmd="cleardirty", by=by, ts=now, reason=reason.strip(), old=dy)); d["fix_log"] = log[-10:]
    if not apply: return out("PLAN row %d would clear dirty %s (%d s old; dry; add --apply)" % (row, json.dumps(dy.get("fields")), now - dy["at"]))
    try: await ledger_guard.write(b, str(row), d, by=by, cmd="cleardirty", mode="update", last=rev, old=old, reason=reason.strip(), log_path=log_path)
    except Exception as ex: raise SystemExit("REFUSED: row %d changed since it was read, nothing written (%s)" % (row, str(ex)[:80]))
    out("OK row %d dirty cleared (reason: %s)" % (row, reason.strip()))
async def cleardirty_run(b, L, a, now=None, log_path=None, out=print, max_age=3600):
    """a = ['<row>' | '--all', '--reason', TEXT, '--by', NAME, '--apply', '--force'] (after the word cleardirty); --all = every row in L whose dirty mark is older than max_age (more than 20 rows needs --force, like publish)."""
    now = int(now if now is not None else time.time())
    arg = lambda k: a[a.index(k) + 1] if k in a and a.index(k) + 1 < len(a) else None
    if "--all" in a: rows = sorted(r for r, d in L.items() if isinstance(d.get("dirty"), dict) and isinstance(d["dirty"].get("at"), int) and not isinstance(d["dirty"].get("at"), bool) and now - d["dirty"]["at"] > max_age)
    elif a and a[0].isdigit(): rows = [int(a[0])]
    else: raise SystemExit("usage: ledger.py cleardirty <row>|--all --reason TEXT [--by NAME] [--apply] [--force]")
    if "--apply" in a and too_many(len(rows), 0, "--force" in a): return out("REFUSED: %d rows to clear is above 20; check with the dry run, then rerun with --force" % len(rows))
    if "--apply" in a and rows: out("LIST cleardirty will clear the dirty mark of %d row(s): %s" % (len(rows), ", ".join(str(r) for r in rows)))      # the rows are named BEFORE the first write
    for r in rows: await cleardirty_row(b, r, arg("--reason"), arg("--by"), "--apply" in a, now, log_path, out, max_age)
    out("cleardirty: %d row(s) %s" % (len(rows), "cleared" if "--apply" in a else "planned (dry)"))
async def techdebt_row(b, row, flag, reason, by, apply=False, now=None, log_path=None, out=print):
    """2056 E (I13) `techdebt <row> on|off --reason TEXT [--by NAME] [--apply]`: sets (on) or removes (off) the row's tech_debt mark. A Tech Debt row holds release none by owner ruling, and verify (I13) then does not ask for a release on it.
    The old value goes into the row's fix_log (cmd, by, ts, reason, old, new; last 10 kept). Nothing else on the row changes. ONE write through ledger_guard.write (mode update, compare-and-set on the revision read); dry unless apply."""
    now = int(now if now is not None else time.time()); by = (by or "").strip() or os.uname().nodename; row = int(row)
    if not (reason or "").strip(): raise SystemExit("REFUSED: techdebt needs --reason TEXT")
    if reason.strip().startswith("--"): raise SystemExit("REFUSED: techdebt --reason value looks like a flag, not a reason (is the TEXT missing?)")
    if flag not in ("on", "off"): raise SystemExit("usage: ledger.py techdebt <row> on|off --reason TEXT [--by NAME] [--apply]")
    rb = ledger_guard.raw(b)
    try: e = await rb.get(str(row))
    except Exception: raise SystemExit("REFUSED: row %d is not in the ledger" % row)
    d = json.loads(e.value); rev = e.revision; was = d.get("tech_debt")
    if (flag == "on") == (was is True): raise SystemExit("REFUSED: row %d tech_debt is already %s" % (row, "on" if was is True else "off"))
    old = json.loads(json.dumps(d))
    if flag == "on": d["tech_debt"] = True
    else: d.pop("tech_debt", None)
    log = list(d.get("fix_log") or []); log.append(dict(cmd="techdebt", by=by, ts=now, reason=reason.strip(), old=was, new=True if flag == "on" else None)); d["fix_log"] = log[-10:]
    if not apply: return out("PLAN row %d would set tech_debt %s (dry; add --apply)" % (row, flag))
    try: await ledger_guard.write(b, str(row), d, by=by, cmd="techdebt", mode="update", last=rev, old=old, reason=reason.strip(), log_path=log_path)
    except Exception as ex: raise SystemExit("REFUSED: row %d changed since it was read, nothing written (%s)" % (row, str(ex)[:80]))
    out("OK row %d tech_debt %s (reason: %s)" % (row, flag, reason.strip()))
async def techdebt_run(b, a, now=None, log_path=None, out=print):
    """a = ['<row>', 'on'|'off', '--reason', TEXT, '--by', NAME, '--apply'] (after the word techdebt)"""
    if len(a) < 2 or not a[0].isdigit(): raise SystemExit("usage: ledger.py techdebt <row> on|off --reason TEXT [--by NAME] [--apply]")
    arg = lambda k: a[a.index(k) + 1] if k in a and a.index(k) + 1 < len(a) else None
    return await techdebt_row(b, a[0], a[1], arg("--reason"), arg("--by"), "--apply" in a, now, log_path, out)
async def main():
    a = sys.argv[1:]; cmd = a[0] if a else "list"
    if cmd in ("verify", "fixes"):  # read-only ledger self-check and dry-run fix list (ledger_verify.py, Wanda 21-11)
        import ledger_verify; sys.exit(await ledger_verify.run(cmd, a[1:]))
    if cmd in ("correct", "unpin", "dispose", "verdict", "own", "release", "mirrorpr", "sizereason", "setpr", "epic_split"):  # CAS fix commands, dry run unless --apply (ledger_cmds.py, Wanda 21-11)
        import ledger_cmds; sys.exit(await ledger_cmds.run(cmd, a[1:]))
    if cmd == "remove":  # 23-11 Wanda: take a closed row out of the ledger (archive, CAS delete, offboard, log); dry run unless --apply
        import ledger_remove; sys.exit(await ledger_remove.run(cmd, a[1:]))
    if cmd == "init":
        nc, b = await kv(True); print("ITEMS ready"); return await nc.close()
    nc, b = await kv(cmd == "seed")
    L = await allrows(b); now = int(time.time())
    if cmd in ("seed", "sync"):
        f, meta, relat = facts(); n_new = n_up = n_ahead = n_pin = 0
        if cmd == "seed":
            for it in board_items():
                c = it.get("content") or {}
                if c.get("number") in meta and str(c.get("repository", "")).endswith("clark-plan"): meta[c["number"]]["board"] = max(meta[c["number"]]["board"], int((it.get("status") or "0")[:1] or 0))
        for row, (s, src) in f.items():
            m = meta[row]; cur = L.get(row)
            if cur is None:
                st = max(s, m["board"]) if cmd == "seed" else s
                await put(b, row, dict(row=row, stage=st, release=m["release"], title=m["title"], owner=m["owner"], pr=m["pr"], hold="", src="seed: facts+board" if cmd == "seed" else src, by="ledger", ts=now), by="ledger " + cmd, cmd=cmd + ":new"); n_new += 1
            else:
                if s > cur["stage"] and cur["stage"] < 8:
                    import ledger_cmds; r = await ledger_cmds.sync_raise(b, row, s, src, m["pr"], now)  # CAS; a pinned row is skipped (Wanda 21-11)
                    if r == "raised": n_up += 1
                    elif r == "pinned": n_pin += 1
                elif s < cur["stage"] and cur["stage"] in (3, 7, 8): n_ahead += 1
        print("sync: facts for %d rows, new %d, raised %d, ledger ahead of facts %d, pinned rows skipped %d (facts file age %d min)" % (len(f), n_new, n_up, n_ahead, n_pin, (now - (relat or now)) // 60))
    elif cmd == "get":
        print(json.dumps(L.get(int(a[1])) or {"error": "no such row"}))
    elif cmd == "list":
        if "--json" in a:  # for the tower page: ~/www/live/ledger.json (B4)
            print(json.dumps(dict(at=now, names=NAMES, stage0_name=STAGE0, rows=[dict(row=r, stage=d["stage"], release=d.get("release"), owner=d.get("owner") or "", hold=d.get("hold") or "", pr=d.get("pr"), title=(d.get("title") or "")[:100], src=d.get("src") or "", ts=d.get("ts"), gh={k: (d.get("gh_state") or {}).get(k) for k in ("issue_state", "pr_state", "tag")}, gate0=d.get("gate0")) for r, d in sorted(L.items())]))); await nc.close(); return
        a = [x for x in a if x != "--json"]; want = int(a[1]) if len(a) > 1 else None
        for r, d in sorted(L.items()):
            if want is None or d["stage"] == want: print(r, d["stage"], nm(d["stage"]), d.get("owner") or "-", d.get("hold") or "-", (d.get("title") or "")[:60], *(["[" + _cs + "]"] if (_cs := ledger_guard.closed_still(d)) else []))
    elif cmd == "set":
        row, stage = int(a[1]), int(a[2]); by = a[a.index("--by") + 1] if "--by" in a else os.uname().nodename; d = L.get(row)
        if d is None: raise SystemExit("REFUSED: row %d is not in the ledger" % row)
        if stage in (3, 7, 8): raise SystemExit("REFUSED: stage %d (%s) is created by GitHub (PR, merge, release); you cannot set it" % (stage, nm(stage)))
        if stage not in (0, 1, 2, 4, 5, 6): raise SystemExit("REFUSED: stage must be 0, 1, 2, 4, 5 or 6")
        if d.get("pin"): raise SystemExit("REFUSED: row %d is pinned by %s (ledger.py unpin); set will not move it" % (row, (d["pin"] or {}).get("by")))
        if d["stage"] >= 7: raise SystemExit("REFUSED: row %d is already %s" % (row, nm(d["stage"])))
        if stage <= 2 and d["stage"] >= 3: raise SystemExit("REFUSED: row %d already has a PR (%s); do not set it back to %s" % (row, nm(d["stage"]), nm(stage)))
        if stage in (4, 5, 6) and d["stage"] < 3: raise SystemExit("REFUSED: row %d has no open PR yet (%s); reads need a PR" % (row, nm(d["stage"])))
        old = json.loads(json.dumps(d)); d.update(stage=stage, src="set by " + by, by=by, ts=now, dirty=dict(fields=["stage"], rev=None, at=now)); await put(b, row, d, by=by, cmd="set", old=old); print("OK row %d -> %d %s" % (row, stage, nm(stage)))
    elif cmd == "techdebt": await techdebt_run(b, a[1:], now)   # 2056 E: mark a Tech Debt row (release none is valid for it), one guarded write, dry unless --apply
    elif cmd == "cleardirty": await cleardirty_run(b, L, a[1:], now)   # 2056 E: clear a dirty mark older than 1 h (Keeper off), one guarded write per row, dry unless --apply
    elif cmd == "rework": await rework_run(b, a[1:], now)   # 1956: stage 7/8 with a NOT-COMPLETE done-check back to 2, one guarded write, dry unless --apply
    elif cmd == "hold":
        row = int(a[1]); d = L.get(row)
        if d is None: raise SystemExit("REFUSED: row %d is not in the ledger" % row)
        old = json.loads(json.dumps(d)); d["hold"] = "" if a[2] == "clear" else a[2]; d.update(ts=now, by=os.uname().nodename, dirty=dict(fields=["hold"], rev=None, at=now)); await put(b, row, d, by=os.uname().nodename, cmd="hold", old=old); print("OK hold", row, d["hold"] or "cleared")
    elif cmd in ("drift", "publish", "measure"):
        proj = board_items()
        if len(proj) < 150: raise SystemExit("REFUSED: board fetch returned %d items (guard: under 150), not touching it" % len(proj))
        byn = {(i.get("content") or {}).get("number"): i for i in proj if str((i.get("content") or {}).get("repository", "")).endswith("clark-plan")}
        adv, ahead, notin, ok = [], [], [], 0
        OFF = set(int(x) for x in open(H + "/wo/state/ledger-offboard.txt").read().split() if x.isdigit()) if os.path.exists(H + "/wo/state/ledger-offboard.txt") else set()
        for row, d in sorted(L.items()):
            it = byn.get(row)
            if it is None:
                if d["stage"] < 8 and row not in OFF: notin.append(row)   # OFF = rows Alan took off the board 15-11 (archived); never re-added
                continue
            bs = int((it.get("status") or "0")[:1] or 0)
            if bs == d["stage"]: ok += 1
            elif bs < d["stage"]: adv.append((row, bs, d["stage"], it["id"]))
            else: ahead.append((row, bs, d["stage"]))
        if cmd == "measure": print(json.dumps(dict(ledger=len(L), on_board=sum(1 for r in L if r in byn), agree=ok, board_behind=len(adv), board_ahead=len(ahead), open_not_on_board=len(notin), at=time.strftime("%H:%M", time.gmtime(now + 14400)) + " Dubai")))
        elif cmd == "drift":
            print("board behind ledger:", [(r, b_, l) for r, b_, l, _ in adv][:40]); print("board ahead of ledger (hand edit or lead-judged):", ahead[:40]); print("open rows in ledger not on board:", notin[:40])
        else:
            # open plan issues missing from the board are added here, only by the publisher (standing approval in dev.env/CLAUDE.md)
            miss = []
            for row in notin:
                if ((L[row].get("gh_state") or {}).get("issue_state") or "").lower() == "open": miss.append(row)   # D4: from the ledger (Keeper), no GitHub call
            skip = read_nums(H + "/wo/state/ledger-skip.txt")
            ARCH = H + "/wo/state/ledger-board-archived.txt"   # 24-11 Wanda: rows already on project 3 but archived (hidden from the listing); never re-add
            miss = [r for r in miss if r not in read_nums(ARCH)]
            relmap = rel_stages(json.load(open(REL)))
            pr_lookup = pr_lookup_from(await keeper_prs(b))   # D4: _keeper_prs, no GitHub call
            writes, held = select_writes(adv, byn, L, skip, lambda r, ls, sr: verify_row(r, ls, sr, relmap, pr_lookup))
            print("to write: %d (board behind ledger, verified at write time), held back: %d, to add: %d (open plan issues not on board: %s)%s" % (len(writes), len(held), len(miss), miss, "" if "--apply" in a else "  [dry run: add --apply]"))
            for row, bs, ls, _ in writes: print("  WRITE row %d: board %d %s -> %d %s (src %s, verified)" % (row, bs, nm(bs), ls, nm(ls), (L[row].get("src") or "")[:30]))
            for row, why in held: print("  HELD  row %d: %s" % (row, why))
            adv = writes
            if "--apply" in a and os.path.exists(H + "/wo/state/PAUSE-BOARD-WRITES"):
                print("PAUSED: %s/wo/state/PAUSE-BOARD-WRITES exists, writing nothing" % H); adv, miss = [], []
            elif "--apply" in a and too_many(len(adv), len(miss), "--force" in a):
                print("REFUSED: %d rows to write/add is above 20; check the list above, then rerun with --force" % (len(adv) + len(miss))); adv, miss = [], []
            if "--apply" in a and (adv or miss):
                import dume_client
                if not dume_client.switch_on("ledger_publish"): print("NOT DONE: Dum-E switch ledger_publish is off (state/dume-switch.json); nothing written, there is no direct GitHub path")
                else:
                    fid, opts = status_options()
                    os.makedirs(H + "/wo/state/board-backups", exist_ok=True); json.dump({"items": proj}, open(H + "/wo/state/board-backups/board-%s-pre-ledger.json" % time.strftime("%m%d-%H%M"), "w"))
                    hr = time.strftime("%Y%m%d%H%M", time.gmtime(now + 14400)); bad = 0   # 23-11 Jarvis: minute, not hour: a retry after a fixed failure must not replay the cached failed result of the same hour key
                    for row, bs, ls, iid in adv:
                        try: setst(iid, ls, fid, opts, "ledger_sync:status:%d:%d:%s" % (row, ls, hr))
                        except RuntimeError as e: bad += 1; print("  NOT DONE row %d: %s" % (row, str(e)[:120]))
                    for row in miss:
                        oid = next(i for n, i in opts.items() if n.startswith(str(L[row]["stage"])))
                        r = dume_client.send("batch", "plan", row, {"steps": [{"op": "project.item.add", "target": str(row), "payload": {"project": 3}}, {"op": "project.field.set", "target": "0", "payload": {"item_id": "$prev.item_id", "field_id": fid, "value": oid}}]}, REQ, "ledger_sync:add:%d:%s" % (row, hr), reason="open plan issue added to board", wait=20)
                        if not dume_client.ok(r) and "already exists" in json.dumps(r, default=str): print("  row %d: already on the board (archived item), add skipped" % row); (row in read_nums(ARCH)) or open(ARCH, "a").write("%d\n" % row); continue   # 23-11 Jarvis: HTTP 422 Content already exists = no-op, not a failure
                        bad += 0 if dume_client.ok(r) else 1
                    print("written (via Dum-E):", len(adv), "added:", len(miss), "not done:", bad)
    await nc.close()
if __name__ == "__main__":
    try: asyncio.run(main())
    except SystemExit: raise
    except Exception as e: print("ledger error:", str(e)[:160]); sys.exit(2)
