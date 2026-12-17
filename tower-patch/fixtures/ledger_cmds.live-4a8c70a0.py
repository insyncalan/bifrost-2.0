#!/usr/bin/env python3
"""ledger_cmds.py: the ledger fix subcommands (Wanda build 21-11; Alan approved ~18:10; plan gates/ledger-clean-plan-21-11.md section 4) and the CAS helper `sync` uses.
  correct <row> <stage 0..8> --reason TEXT --by NAME [--pin] [--apply]   set the stage; --pin records pin={stage,by,ts,reason} so `sync` skips the row
  unpin   <row> --reason TEXT --by NAME [--apply]
  dispose <row> superseded|not-planned|duplicate|shipped --ref <row/PR> --reason TEXT --by NAME [--apply]   sets disposition (I7)
  verdict <row> DONE|PARTIAL --ref <check file> --by NAME [--apply]                                           sets verdict (I12)
  mirrorpr <row> --by NAME [--apply]    set pr = gh_state.pr (I10; refused if the row is pinned or gh_state.pr is empty)
  sizereason <row> (--reason TEXT | --clear) --by NAME [--apply]   sets size_reason (--clear sets it to null) (rule 4: PR of 400 to 800 changed lines)
  setpr   <row> <pr> --repo insyncalan/clark|insyncalan/bifrost-2.0 --by NAME --why TEXT [--body-verified-by NAME --evidence TEXT] [--replace-merged | --replace-closed] [--apply]   set pr to a PR read live through Dum-E (ledger_pr_read.py: open or merged, title/body names the row; old PR closed unmerged); stage unchanged (Wanda 23-11); --replace-merged (24-11) lets a merged old PR be replaced by a different PR, default still refuses
  create  <row> --title T --src S [--ts N] --by NAME [--apply]   a NEW stage 0 row, only through ledger_guard.write(mode="create") (row 2261); an existing row is never touched
  entered <row> --entered N --if-rev R --by NAME --reason T [--apply]   sets entered (whole seconds) on a row that has no valid one, only when the row revision is still R (row 2309); nothing else changes
  report  <row> --branch B --head SHA40 --tests pass|fail|not_checked [--waiting-on T] --by NAME [--apply]   a builder's report (row 2275): sets entry_head and gate_results.builder_tests; moves stage 2 -> 3 and nothing else
  (remove <row> lives in ledger_remove.py, no delete in this module)
  own     <row> <lead> --by NAME [--apply]      (I15)          release <row> <rel|none> --by NAME [--apply]   (I13, I14)
Every command is a compare-and-set on ONE row (get -> change -> update(last=revision), retried up to 5 times on a fresh read, preconditions re-checked each time).
DRY RUN is the default: without --apply nothing is written (no row, no log). --apply writes the row (who/when/reason in the row's fix_log, last 10 entries, plus the field itself) and one line to the fixes log.
Exit: 0 done or dry run, 1 refused (nothing written), 2 ledger unreadable, 3 CAS conflict (nothing written). No GitHub call here; only setpr starts the Dum-E command line, in ledger_pr_read.py."""
import asyncio, json, os, re, sys, time
import ledger_guard
H = os.path.expanduser("~")
LOG = H + "/wo/state/ledger-fixes.log"
LEADS = {"cap", "banner", "stark", "lang", "wanda", "romanoff", "friday", "jarvis", "hill", "parker", "hawkeye"}
KINDS = ("superseded", "not-planned", "duplicate", "shipped")
STAGES = ["Not started", "Building", "PR open", "In reads", "Reads passed", "Merge ready", "Merged", "Released"]
DONECHECK_DIR = os.path.expanduser("~/wo/state/donechecks-23-11")   # row 2296: --replace-closed reads <ROW>.md here; tests point it at a temp dir
PR_READER = None   # row 2264: the consumer sets a reader of its own here (it must never start dume_cli: it would wait for itself); None = ledger_pr_read.pr_data, the CLI route
class Refused(Exception): pass
def match_tag(rel, tags):
    """Release tag for a row's release string, from a list of tag names (newest first as the API gives them). One matcher for Keeper and `correct`.
    '1.3.7' -> 'v1.3.7' (exact, the cut tag has no fourth part), else the first 'v1.3.7.N'; a candidate (-rcN, beta, alpha) never counts. A bare minor ('1.3') takes the first v1.3.N. None if nothing matches."""
    if not isinstance(rel, str) or not re.match(r"\d+(\.\d+)*$", rel): return None
    names = [t for t in (tags or []) if isinstance(t, str) and not re.search(r"rc|beta|alpha", t)]
    if "v" + rel in names: return "v" + rel
    return next((t for t in names if t.startswith("v" + rel + ".")), None)
def stage8_fix(d, tags, now, by="keeper"):
    """pure: the row (a copy) made consistent at stage 8 with the release data, or None when nothing changes. Sets gh_state.tag when missing; at stage 8, with the issue closed and the tag found,
    src becomes 'release.json' (the one source verify I11 and publish's verify_row accept at 8; the correcting reason stays in fix_log). Never touches stage, pr, pin."""
    st = d.get("stage")
    if st != 8 or d.get("pin"): return None   # tag/src only for Released rows: a merged (7) row is not in a tag yet
    tag = match_tag(d.get("release"), tags)
    if not tag: return None
    d = json.loads(json.dumps(d)); g = d.setdefault("gh_state", {}); old, new = {}, {}
    if g.get("tag") != tag and (not g.get("tag") or re.match(r"\d+\.\d+\.\d+$", d.get("release") or "")):   # 22-11 row 1353: a wrong tag (bare minor matched v1.3.7) is replaced when the release is an exact patch
        old["tag"] = g.get("tag"); new["tag"] = g["tag"] = tag
    if st == 8 and g.get("issue_state") == "closed" and d.get("src") != "release.json":
        old["src"] = d.get("src"); new["src"] = d["src"] = "release.json"
    if not new: return None
    log = list(d.get("fix_log") or []); log.append(dict(cmd="stage8", by=by, ts=now, reason="stage 8: tag and src from the release data (one source)", old=old, new=new)); d["fix_log"] = log[-10:]
    return d
async def stage8_sync(b, row, tags, now):
    """CAS: apply stage8_fix to one row. Returns fixed | none | missing | conflict. Ledger only, no GitHub call."""
    for attempt in range(5):
        try: e = await b.get(str(row)); d = json.loads(e.value)
        except Exception: return "missing"
        nd = stage8_fix(d, tags, int(now))
        if nd is None: return "none"
        try: await ledger_guard.write(b, row, nd, by="keeper", cmd="stage8", last=e.revision, old=d, reason="stage 8: tag and src from the release data"); return "fixed"
        except Exception: await asyncio.sleep(0.05 * (attempt + 1))
    return "conflict"
def args(a, need_pos):
    """-> (positional list, options dict). Value flags --by --reason --ref --repo; boolean --apply --pin."""
    pos, o, i = [], dict(apply=False, pin=False, clear=False), 0
    while i < len(a):
        x = a[i]
        if x in ("--by", "--reason", "--ref", "--repo", "--why", "--body-verified-by", "--evidence", "--branch", "--head", "--tests", "--waiting-on", "--title", "--src", "--ts", "--entered", "--if-rev"):
            if i + 1 >= len(a) or a[i + 1].startswith("--"): raise Refused("%s needs a value" % x)
            o["reason" if x == "--why" else x[2:]] = a[i + 1]; i += 2; continue
        if x in ("--apply", "--pin", "--clear", "--replace-merged", "--first-only", "--merged-only", "--replace-closed"): o[x[2:]] = True
        elif x.startswith("--"): raise Refused("unknown flag %s" % x)
        else: pos.append(x)
        i += 1
    if len(pos) != need_pos: raise Refused("expected %d positional arguments, got %d" % (need_pos, len(pos)))
    return pos, o
def need(o, *names):
    for n in names:
        if not (o.get(n) or "").strip(): raise Refused("--%s is required" % n)
def pr_names_rows(x):
    """rows a PR record (title, body) names: ledger.prrows (Row(s): line in the body, else the title) plus every number of a title list like 'rows 1353, 1285, 1347' (prrows keeps only the first of a title list)."""
    import ledger
    x = dict(x, title=x.get("title") or "", body=x.get("body") or ""); out = set(ledger.prrows(x))
    for m in re.finditer(r"(?i)\brows?\s*#?(\d{2,4}(?!\d)(?:\s*(?:,|and|&)\s*#?\d{2,4}(?!\d))*)", x["title"]): out |= {int(n) for n in re.findall(r"(?<!\d)\d{2,4}(?!\d)", m.group(1))}      # row 2281: a longer number names no row
    return out
def plan(cmd, a, d, now, tags=None):
    """pure: -> (new record, old dict, new dict, reason text, by). Raises Refused. d = the row as read NOW; never mutated."""
    d = json.loads(json.dumps(d)); old, new = {}, {}
    if cmd == "correct":
        pos, o = args(a, 2); need(o, "reason", "by")
        try: st = int(pos[1])
        except ValueError: raise Refused("stage must be a number 0..8")
        if not 0 <= st <= 8: raise Refused("stage must be 0..8")
        if d.get("pin") and not o["pin"]: raise Refused("row %d is pinned (by %s): give --pin to re-pin, or unpin it first" % (d["row"], (d["pin"] or {}).get("by")))
        if st == d.get("stage") and not o["pin"]: raise Refused("row %d is already at stage %d, nothing to change" % (d["row"], st))
        old["stage"] = d.get("stage"); new["stage"] = st
        d.update(stage=st, src="corrected by %s: %s" % (o["by"], o["reason"]), by=o["by"], ts=now)
        if st == 8:  # Alan 22-11: Keeper/Dum-E and the ledger read ONE source. Stage 8 records the release tag from the release data and src 'release.json' (I6, I11); no tag = refused.
            if tags is None: raise Refused("release data (_keeper_rel) not read: NOT CHECKED, stage 8 needs the release tag")
            if not re.match(r"\d+\.\d+\.\d+$", d.get("release") or ""): raise Refused("row %d release is '%s', not an exact version like 1.3.6: set it first (ledger.py release %d 1.3.6 --by NAME --apply), else the tag is guessed (row 1353 got v1.3.7 for 1.3)" % (d["row"], d.get("release"), d["row"]))
            tg = match_tag(d.get("release"), tags)
            if not tg: raise Refused("no release tag for release %s in the Keeper release data: stage 8 needs the tag (cut not published yet?)" % d.get("release"))
            d.setdefault("gh_state", {})["tag"] = tg; d["src"] = "release.json"; new["tag"] = tg; new["src"] = "release.json"
        if o["pin"]: d["pin"] = dict(stage=st, by=o["by"], ts=now, reason=o["reason"]); new["pin"] = True
        return finish(cmd, d, old, new, o, now)
    if cmd == "unpin":
        pos, o = args(a, 1); need(o, "reason", "by")
        if not d.get("pin"): raise Refused("row %d is not pinned" % d["row"])
        old["pin"] = d["pin"]; new["pin"] = None; d["pin"] = None; return finish(cmd, d, old, new, o, now)
    if cmd == "dispose":
        pos, o = args(a, 2); need(o, "ref", "reason", "by")
        if pos[1] not in KINDS: raise Refused("kind must be one of " + "|".join(KINDS))
        old["disposition"] = d.get("disposition"); new["disposition"] = d["disposition"] = dict(kind=pos[1], ref=o["ref"], reason=o["reason"], by=o["by"], ts=now)
        return finish(cmd, d, old, new, o, now)
    if cmd == "verdict":
        pos, o = args(a, 2); need(o, "ref", "by")
        if pos[1] not in ("DONE", "PARTIAL"): raise Refused("verdict must be DONE or PARTIAL")
        old["verdict"] = d.get("verdict"); new["verdict"] = d["verdict"] = dict(value=pos[1], by=o["by"], ref=o["ref"], ts=now)
        return finish(cmd, d, old, new, dict(o, reason=o["ref"]), now)
    if cmd == "mirrorpr":
        pos, o = args(a, 1); need(o, "by"); g = d.get("gh_state") or {}; gp = g.get("pr")
        if d.get("pin"): raise Refused("row %d is pinned (by %s): unpin it first" % (d["row"], (d["pin"] or {}).get("by")))
        if not gp: raise Refused("row %d has no PR in gh_state, nothing to mirror (use correct)" % d["row"])
        if d.get("pr") == gp: raise Refused("row %d already has pr %s" % (d["row"], gp))
        old["pr"] = d.get("pr"); new["pr"] = d["pr"] = gp; return finish(cmd, d, old, new, dict(o, reason="mirror gh_state.pr (I10)"), now)
    if cmd == "setpr":  # 23-11: set pr to a verified PR; stage untouched. 1-12: the PR is read live through Dum-E (Keeper is off)
        import ledger, ledger_pr_read
        pos, o = args(a, 2); need(o, "reason", "by")
        if not pos[1].isdigit(): raise Refused("pr must be a number")
        n = int(pos[1]); row = d["row"]
        if d.get("pin"): raise Refused("row %d is pinned (by %s): unpin it first" % (row, (d["pin"] or {}).get("by")))
        if o.get("first-only") and d.get("pr"): raise Refused(("row %d already has pr %d" % (row, n)) if d["pr"] == n else ("row %d has pr %s: ledger.setpr sets the first PR only" % (row, d["pr"])))   # row 2264: before any read; the same PR again is the repeat (noop)
        try: op, cl = (PR_READER or ledger_pr_read.pr_data)(o.get("repo"), n, d, o["by"])
        except ledger_pr_read.NotRead as e: raise Refused(str(e))
        x = op.get(n) or cl.get(n)
        if not x: raise Refused("PR %d was not read: NOT CHECKED" % n)
        if n not in op and not x.get("merged_at"): raise Refused("PR %d is closed and not merged" % n)
        if o.get("merged-only") and not x.get("merged_at"): raise Refused("PR %d is not merged: ledger.setpr with replace_merged takes a merged PR only" % n)   # row 2286
        if o.get("replace-closed") and o.get("replace-merged"): raise Refused("--replace-closed and --replace-merged cannot be used together")   # row 2296
        if o.get("replace-closed") and not x.get("merged_at"): raise Refused("PR %d is not merged: --replace-closed takes a merged new PR only" % n)
        if o.get("replace-closed") and row not in pr_names_rows(x): raise Refused("PR %d does not name row %d (title: %r): --replace-closed has no body override" % (n, row, (x.get("title") or "")[:80]))
        bv = (o.get("body-verified-by") or "").strip(); ev = (o.get("evidence") or "").strip()
        if bool(bv) != bool(ev): raise Refused("--body-verified-by and --evidence must be given together")
        if bv and row not in pr_names_rows(x): o = dict(o, reason="%s | title does not name row; body verified by %s: %s" % (o["reason"].strip(), bv, ev), verified_by=bv, evidence=ev)  # 23-11 override: skips ONLY the names-the-row check
        elif row not in pr_names_rows(x): raise Refused("PR %d does not name row %d (title: %r)" % (n, row, (x.get("title") or "")[:80]))
        cur = d.get("pr")
        if cur == n: raise Refused("row %d already has pr %d" % (row, n))
        if cur:
            if cur in op: raise Refused("old PR %s is still open: not replaced" % cur)
            c = cl.get(cur)
            if c is None: raise Refused("old PR %s was not read: NOT CHECKED" % cur)
            if o.get("replace-closed"):   # row 2296 (Alan 09-12 ~20:11): the old PR is closed and NOT merged, the new PR is merged and names the row (checked above), and the done-check file approves
                if c.get("merged_at"): raise Refused("old PR %s is merged: --replace-closed does not apply, use --replace-merged" % cur)
                try:
                    with open(os.path.join(DONECHECK_DIR, "%d.md" % row), encoding="utf-8") as fh: lines = fh.read().splitlines()
                except (OSError, UnicodeError) as e: raise Refused("done-check file %s/%d.md not read, NOT CHECKED (%s)" % (DONECHECK_DIR, row, type(e).__name__))
                marks = [l for l in lines if l.startswith(("APPROVE-DONECHECK", "NOT-COMPLETE-DONECHECK"))]   # the file keeps its history, newest on top: the first marker line decides
                if marks and marks[0].startswith("NOT-COMPLETE-DONECHECK"): raise Refused("done-check file %d.md says NOT-COMPLETE-DONECHECK on top: old PR %s not replaced" % (row, cur))
                if not marks: raise Refused("done-check file %d.md has no APPROVE-DONECHECK line: old PR %s not replaced" % (row, cur))
                o = dict(o, reason="replace-closed: old PR %s (closed, not merged) -> new PR %d | %s" % (cur, n, (o.get("reason") or "").strip()))
                d["pr_history"] = list(d.get("pr_history") or []) + [cur]
            elif o.get("merged-only") and not c.get("merged_at"): raise Refused("old PR %s is not merged: ledger.setpr with replace_merged replaces a merged PR only" % cur)   # row 2286
            if c.get("merged_at"):
                if o.get("replace-merged"):
                    o = dict(o, reason="replace-merged: old PR %s (merged) -> new PR %d | %s" % (cur, n, (o.get("reason") or "").strip()))   # 24-11: explicit opt-in --replace-merged; logged in fix_log and the fixes log
                elif n not in op and x.get("merged_at") and row in pr_names_rows(x) and str(x["merged_at"]) > str(c["merged_at"]):   # 26-11 (Wanda, Jarvis 13:17): a NEWER MERGED PR that names the row (title/body, no body override) replaces the merged one without the flag
                    o = dict(o, reason="newer merged follow-up: old PR %s (merged %s) -> new PR %d (merged %s) | %s" % (cur, c["merged_at"], n, x["merged_at"], (o.get("reason") or "").strip()))
                else: raise Refused("old PR %s is merged: not replaced (only a newer merged PR that names row %d replaces it automatically)" % (cur, row))
                d["pr_history"] = list(d.get("pr_history") or []) + [cur]   # the old PR number is never lost
        old["pr"] = cur; new["pr"] = d["pr"] = n; return finish(cmd, d, old, new, o, now)
    if cmd == "entered":   # row 2309: entered only, and only on a row that has no valid one (a whole number from 0 up to 1e11 and not after now); stage, sub_state and every other field stay
        pos, o = args(a, 1); need(o, "by", "reason", "entered", "if-rev")
        if not o["entered"].isdigit() or not o["if-rev"].isdigit(): raise Refused("--entered and --if-rev must be whole numbers")
        ent = int(o["entered"])
        if ent > now + 60 or ent >= 10 ** 11: raise Refused("entered %d is after now, not written" % ent)
        cur = d.get("entered")
        if isinstance(cur, int) and not isinstance(cur, bool) and 0 <= cur < 10 ** 11 and cur <= now: raise Refused("row %d already has entered %d, left as it is" % (d["row"], cur))
        old["entered"] = cur; new["entered"] = d["entered"] = ent
        return finish(cmd, d, old, new, o, now)
    if cmd == "report":   # row 2275: entry_head + gate_results.builder_tests from a builder's report; a row at stage 2 moves to 3, a row at 3 or above keeps its stage; nothing else changes
        import ledger_guard
        pos, o = args(a, 1); need(o, "by", "branch", "head", "tests"); row = d["row"]; st = d.get("stage")
        if not re.fullmatch(r"[0-9a-f]{40}", o["head"]): raise Refused("head must be 40 lowercase hex characters")
        if o["tests"] not in ("pass", "fail", "not_checked"): raise Refused("tests must be pass, fail or not_checked")
        w = (o.get("waiting-on") or "").strip()
        if len(w) > 120: raise Refused("waiting-on is at most 120 characters")
        if d.get("pin"): raise Refused("row %d is pinned (by %s): unpin it first" % (row, (d["pin"] or {}).get("by")))
        if ledger_guard.stage_numbering_of(d) is None: raise Refused("row %d has stage_numbering %r, neither 1 nor 2: not reported" % (row, d.get("stage_numbering")))
        if not isinstance(st, int) or isinstance(st, bool) or st < 2: raise Refused("row %d is at stage %s: a report needs stage 2 (Build) or above" % (row, st))
        gr = dict(d.get("gate_results") or {}); bt = gr.get("builder_tests") if isinstance(gr.get("builder_tests"), dict) else {}
        if d.get("entry_head") == o["head"] and bt.get("result") == o["tests"] and st != 2: raise Refused("row %d already has entry_head %s" % (row, o["head"]))
        basis = "not checked: the builder did not report a test result" if o["tests"] == "not_checked" else ("builder run on branch %s head %s" % (o["branch"], o["head"][:8]) + ("; waiting on: %s" % w if w else ""))[:300]
        gr["builder_tests"] = dict(result=o["tests"], at=now, basis=basis); d["gate_results"] = gr
        old["entry_head"] = d.get("entry_head"); new["entry_head"] = d["entry_head"] = o["head"]; old["builder_tests"] = bt.get("result"); new["builder_tests"] = o["tests"]
        if st == 2: old["stage"] = 2; new["stage"] = d["stage"] = 3; d.update(src="reported by %s: branch %s head %s" % (o["by"], o["branch"], o["head"][:8]), by=o["by"], ts=now)
        return finish(cmd, d, old, new, o, now)
    if cmd == "sizereason":  # 22-11 rule 4: stated reason for a PR of 400 to 800 changed lines
        pos, o = args(a, 1)
        if o["clear"]:  # 22-11: explicit --clear sets size_reason to null (a plain empty --reason stays refused); --by is required, no --reason with it
            need(o, "by")
            if o.get("reason"): raise Refused("--clear and --reason cannot be used together")
            if d.get("size_reason") is None: raise Refused("row %d size_reason is already null" % d["row"])
            old["size_reason"] = d.get("size_reason"); new["size_reason"] = d["size_reason"] = None
            return finish(cmd, d, old, new, dict(o, reason="cleared"), now)
        need(o, "reason", "by")
        old["size_reason"] = d.get("size_reason"); new["size_reason"] = d["size_reason"] = o["reason"].strip()[:500]
        return finish(cmd, d, old, new, o, now)
    if cmd == "own":
        pos, o = args(a, 2); need(o, "by")
        if pos[1].lower() not in LEADS: raise Refused("owner must be one of " + "|".join(sorted(LEADS)))
        if d.get("owner") == pos[1].lower(): raise Refused("row %d is already owned by %s" % (d["row"], pos[1].lower()))
        old["owner"] = d.get("owner") or ""; new["owner"] = d["owner"] = pos[1].lower(); return finish(cmd, d, old, new, o, now)
    if cmd == "release":
        pos, o = args(a, 2); need(o, "by")
        if pos[1] != "none" and not re.match(r"^\d+(\.\d+)*$", pos[1]): raise Refused("release must be a version like 1.3.5, or none")
        if d.get("release") == pos[1] and not (d.get("stage") == 8 and pos[1] != "none" and tags is not None and match_tag(pos[1], tags) != (d.get("gh_state") or {}).get("tag")):
            raise Refused("row %d is already release %s" % (d["row"], pos[1]))   # 22-11: same release on a stage 8 row still runs when its tag is wrong (the row 1353 repair)
        old["release"] = d.get("release"); new["release"] = d["release"] = pos[1]
        # 23-11 (Alan ~09:30): a release is a TARGET; a tag is needed only for a row that claims released. A stage 8 row whose GitHub issue is still OPEN (reopened / partial delivery) may be re-targeted to a release with no tag yet (e.g. 1.5): stage, tag and src stay as they are. A closed stage 8 row still needs the tag.
        retarget = d.get("stage") == 8 and pos[1] != "none" and str(((d.get("gh_state") or {}).get("issue_state")) or "").lower() == "open" and tags is not None and not match_tag(pos[1], tags)
        if d.get("stage") == 8 and pos[1] != "none" and not retarget:   # 22-11 row 1353: a Released row's tag follows its release; re-derive it so tag and release never disagree
            if tags is None: raise Refused("release data (_keeper_rel) not read: NOT CHECKED, a stage 8 row's tag must follow the release")
            tg = match_tag(pos[1], tags)
            if not tg: raise Refused("no release tag for release %s in the Keeper release data (cut not published yet?)" % pos[1])
            g = d.setdefault("gh_state", {})
            if g.get("tag") != tg: old["tag"] = g.get("tag"); new["tag"] = g["tag"] = tg
            if d.get("src") != "release.json": old["src"] = d.get("src"); new["src"] = d["src"] = "release.json"
        return finish(cmd, d, old, new, o, now)
    if cmd == "epic_split":   # EPIC_SPLIT event (row 1726); logic and checks in ledger_epic_split.py
        import ledger_epic_split
        try: return ledger_epic_split.plan(a, d, now, finish)
        except ValueError as e: raise Refused(str(e))
    raise Refused("unknown command " + cmd)
def finish(cmd, d, old, new, o, now):
    log = list(d.get("fix_log") or []); log.append(dict(cmd=cmd, by=o["by"], ts=now, reason=o.get("reason") or "", old=old, new=new, **({"body_verified_by": o["verified_by"], "evidence": o["evidence"]} if o.get("verified_by") else {}))); d["fix_log"] = log[-10:]
    return d, old, new, o.get("reason") or "", o["by"]
def describe(old, new):
    return "; ".join("%s %s -> %s" % (k, old.get(k), new[k]) for k in new)
async def run_create(a, opener=None, out=print, log_path=None, now=None):
    """row 2261: create ONE stage 0 row. Exit: 0 done or dry run, 1 refused (nothing written), 2 ledger unreadable or the written row could not be read back (NOT CHECKED), 3 the create failed. Never changes an existing row."""
    now = now or int(time.time()); log_path = log_path or LOG
    try:
        pos, o = args(a, 1); need(o, "title", "src", "by")
        if not re.fullmatch(r"[1-9][0-9]{0,5}", pos[0]): raise Refused("row must be a whole number from 1 to 999999")
        title, src, by = o["title"].strip(), o["src"].strip(), o["by"].strip()
        if len(title) > 300 or len(src) > 200 or "\n" in title + src: raise Refused("title is one line of at most 300 characters and src one line of at most 200")
        ts = now
        if o.get("ts") is not None:
            if not o["ts"].isdigit() or not 1 <= int(o["ts"]) <= 4102444800: raise Refused("ts must be whole seconds")
            ts = int(o["ts"])
    except Refused as e: out("REFUSED: %s" % e); return 1
    row = int(pos[0]); nd = dict(row=row, stage=0, stage_numbering=2, title=title, release="", owner="", pr=None, hold="", src=src, by=by, ts=ts, entered=ts)
    try: nc, b = await (opener or live_opener)()
    except BaseException as e: out("ledger could not be opened, NOT CHECKED (%s)" % str(e)[:120]); return 2
    try:
        try: await b.get(str(row)); out("REFUSED: row %d already exists: not created, not changed" % row); return 1
        except Exception as ex:
            if not ("not found" in str(ex).lower() or isinstance(ex, KeyError)): out("ledger could not be read, NOT CHECKED (%s)" % str(ex)[:120]); return 2
        why = (o.get("reason") or "").strip() or "new ticket"
        if not o["apply"]: out("DRY RUN row %d create: stage 0, title %r (by %s, reason: %s). Nothing written; add --apply to write." % (row, title[:60], by, why)); return 0
        try: await ledger_guard.write(b, row, nd, by=by, cmd="create", mode="create", reason=why, desc="created at stage 0: " + title[:60], log_path=log_path, now=now)
        except ledger_guard.DirectWriteRefused as ex: out("REFUSED: %s" % ex); return 1
        except Exception as ex:
            try: await b.get(str(row)); out("REFUSED: row %d already exists: not created, not changed" % row); return 1
            except Exception: out("CONFLICT: row %d could not be created (%s); nothing known to be written, try again" % (row, str(ex)[:80])); return 3
        try: back = json.loads((await b.get(str(row))).value)
        except Exception as ex: out("NOT CHECKED: row %d was written but could not be read back (%s)" % (row, str(ex)[:80])); return 2
        if back != nd: out("NOT CHECKED: row %d was written but the read-back differs from the planned row" % row); return 2
        out("OK row %d create: stage 0, title %r" % (row, title[:60])); return 0
    finally:
        try: await nc.close()
        except Exception: pass
async def run(cmd, a, opener=None, out=print, log_path=None, now=None):
    if cmd == "create": return await run_create(a, opener, out, log_path, now)
    now = now or int(time.time()); log_path = log_path or LOG
    try:
        pos = [x for x in a if not x.startswith("--")]
        if not pos or not pos[0].isdigit(): raise Refused("first argument must be the row number")
        row = int(pos[0]); apply = "--apply" in a
    except Refused as e: out("REFUSED: %s" % e); return 1
    try: nc, b = await (opener or live_opener)()
    except BaseException as e: out("ledger could not be opened, NOT CHECKED (%s)" % str(e)[:120]); return 2
    try:
        for attempt in range(5):
            try: e = await b.get(str(row)); d = json.loads(e.value)
            except Exception as ex:
                if "not found" in str(ex).lower() or isinstance(ex, KeyError): out("REFUSED: row %d is not in the ledger" % row); return 1
                out("ledger could not be read, NOT CHECKED (%s)" % str(ex)[:120]); return 2
            if cmd == "entered" and "--if-rev" in a and str(e.revision) != a[a.index("--if-rev") + 1]: out("REFUSED: row %d: row %d changed since the read (revision %s, the request holds %s), nothing written" % (row, row, e.revision, a[a.index("--if-rev") + 1])); return 1   # row 2309: compare-and-set on the revision the requester read; a retry after a lost race lands here again
            tags = None
            if cmd in ("correct", "release"):
                try: tags = json.loads((await b.get("_keeper_rel")).value).get("tags")
                except Exception: tags = None
            try: nd, old, new, why, by = plan(cmd, a, d, now, tags)
            except Refused as r: out("REFUSED: row %d: %s" % (row, r)); return 1
            if not apply:
                out("DRY RUN row %d %s: %s (by %s, reason: %s). Nothing written; add --apply to write." % (row, cmd, describe(old, new), by, why or "-")); return 0
            try: await ledger_guard.write(b, row, nd, by=by, cmd=cmd, last=e.revision, old=d, reason=why, desc=describe(old, new), log_path=log_path, now=now)   # 22-11: the guard writes the fixes-log line (with the revision)
            except ledger_guard.DirectWriteRefused as ex: out("REFUSED: %s" % ex); return 1
            except Exception: await asyncio.sleep(0.05 * (attempt + 1)); continue
            out("OK row %d %s: %s" % (row, cmd, describe(old, new))); return 0
        out("CONFLICT: row %d changed 5 times while writing; nothing written, try again" % row); return 3
    finally:
        try: await nc.close()
        except Exception: pass
async def live_opener():
    sys.path.insert(0, H + "/wo"); import ledger
    return await ledger.kv()
SYNC_REFUSALS = H + "/wo/state/sync-refusals.json"
def log_sync_refusal(row, miss, now, path=None, log_path=None):
    """23-11 (Alan): a sync move into 7/8 that fails the stage 7 gate is recorded ONCE per (row, missing-set) in state/ledger-fixes.log (by 'ledger sync'); repeats are silent. Returns True when a line was written."""
    log_path = log_path or ledger_guard.LOG   # follows the guard's log (tests patch it); the dedupe file sits beside it
    path = path or (SYNC_REFUSALS if log_path == LOG else os.path.join(os.path.dirname(log_path), "sync-refusals.json"))
    key = "%s|%s" % (row, "||".join(sorted(miss)))
    try: seen = json.load(open(path))
    except Exception: seen = {}
    if key in seen: return False
    seen[key] = int(now)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True); t = path + ".tmp"; json.dump(seen, open(t, "w")); os.replace(t, path)
        msg = "%s\tsync\trow %s\tby ledger sync\tstage 7 gate not met, row NOT moved; missing: %s\treason: sync refused\tREFUSED" % (ledger_guard.dubai(now), row, "; ".join(miss).replace("\n", " ").replace("\t", " ")[:1000])
        fd = os.open(log_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try: os.write(fd, (msg + "\n").encode())
        finally: os.close(fd)
    except Exception: return False
    return True
async def sync_raise(b, row, s, src, pr, now, dry=False, refusal_path=None, log_path=None):
    """what `ledger.py sync` does to one existing row, as a compare-and-set. Returns raised | pinned | none | missing | refused | conflict. A pinned row is never touched.
    23-11: a move INTO 7 or 8 first passes ledger_guard.stage7_check (same as `correct`); on failure the row is not moved and the refusal is logged once per (row, missing-set). dry=True writes nothing and returns would-raise | 'would-refuse: ...' instead of raised/refused."""
    for attempt in range(5):
        try: e = await b.get(str(row)); d = json.loads(e.value)
        except Exception: return "missing"
        if d.get("pin"): return "pinned"
        if not (s > d["stage"] and d["stage"] < 8): return "none"
        if d["stage"] == 0 and s < 3: return "none"   # stage 0 Ticket review (22-11): facts "open issue"/reads never lift it to 1 or 2; a PR (3+) does
        before = dict(d); d.update(stage=s, src=src, by="ledger", ts=now, pr=pr or d.get("pr"))
        if s in (7, 8):
            _, miss = ledger_guard.stage7_check(before, d, by="ledger sync", now=now)
            if miss:
                if dry: return "would-refuse: " + "; ".join(miss)
                log_sync_refusal(row, miss, now, refusal_path, log_path); return "refused"
        if dry: return "would-raise"
        try: await ledger_guard.write(b, row, d, by="ledger sync", cmd="sync", last=e.revision, old=before, reason=src); return "raised"
        except ledger_guard.Stage7GateRefused as ex:
            log_sync_refusal(row, [str(ex).split("missing: ", 1)[-1]], now, refusal_path, log_path); return "refused"
        except ledger_guard.StageGateRefused: return "refused"   # 23-11: stage 0 -> 3+ without the Stage 0 gate stays at 0, no retry (each try runs the lint)
        except Exception: await asyncio.sleep(0.05 * (attempt + 1))
    return "conflict"
async def mirror_merged_pr(b, row, now):
    """I10 (Wanda 22-11): a stage 7/8 row whose gh_state says its PR is merged gets pr = gh_state.pr, as a compare-and-set on the row's own gh_state (no GitHub call).
    Only the pr field and one fix_log line change; stage, src, by, ts stay (history untouched). Pinned rows are skipped. Returns mirrored | pinned | none | missing | conflict."""
    for attempt in range(5):
        try: e = await b.get(str(row)); d = json.loads(e.value)
        except Exception: return "missing"
        g = d.get("gh_state") or {}; gp = g.get("pr"); st = d.get("stage")
        if d.get("pin"): return "pinned"
        if not isinstance(st, int) or isinstance(st, bool) or st < 7 or not gp or (g.get("pr_state") or "").split(" ")[0] != "merged" or not g.get("merged_at") or d.get("pr") == gp: return "none"
        before = dict(d); old = d.get("pr"); d["pr"] = gp
        log = list(d.get("fix_log") or []); log.append(dict(cmd="mirrorpr", by="keeper", ts=now, reason="PR merged: mirror gh_state.pr (I10)", old=dict(pr=old), new=dict(pr=gp))); d["fix_log"] = log[-10:]
        try: await ledger_guard.write(b, row, d, by="keeper", cmd="mirrorpr", last=e.revision, old=before, reason="PR merged: mirror gh_state.pr (I10)"); return "mirrored"
        except Exception: await asyncio.sleep(0.05 * (attempt + 1))
    return "conflict"
