#!/usr/bin/env python3
"""ledger_cmds.py: the ledger fix subcommands (Wanda build 21-11; Alan approved ~18:10; plan gates/ledger-clean-plan-21-11.md section 4) and the CAS helper `sync` uses.
  correct <row> <stage 0..8> --reason TEXT --by NAME [--pin] [--apply]   set the stage; --pin records pin={stage,by,ts,reason} so `sync` skips the row
  unpin   <row> --reason TEXT --by NAME [--apply]
  dispose <row> superseded|not-planned|duplicate|shipped --ref <row/PR> --reason TEXT --by NAME [--apply]   sets disposition (I7)
  verdict <row> DONE|PARTIAL --ref <check file> --by NAME [--apply]                                           sets verdict (I12)
  mirrorpr <row> --by NAME [--apply]    set pr = gh_state.pr (I10; refused if the row is pinned or gh_state.pr is empty)
  own     <row> <lead> --by NAME [--apply]      (I15)          release <row> <rel|none> --by NAME [--apply]   (I13, I14)
Every command is a compare-and-set on ONE row (get -> change -> update(last=revision), retried up to 5 times on a fresh read, preconditions re-checked each time).
DRY RUN is the default: without --apply nothing is written (no row, no log). --apply writes the row (who/when/reason in the row's fix_log, last 10 entries, plus the field itself) and one line to the fixes log.
Exit: 0 done or dry run, 1 refused (nothing written), 2 ledger unreadable, 3 CAS conflict (nothing written). No GitHub call, no process spawn."""
import asyncio, json, os, re, sys, time
H = os.path.expanduser("~")
LOG = H + "/wo/state/ledger-fixes.log"
LEADS = {"cap", "banner", "stark", "wanda", "romanoff", "friday", "jarvis", "hill"}
KINDS = ("superseded", "not-planned", "duplicate", "shipped")
STAGES = ["Not started", "Building", "PR open", "In reads", "Reads passed", "Merge ready", "Merged", "Released"]
class Refused(Exception): pass
def args(a, need_pos):
    """-> (positional list, options dict). Value flags --by --reason --ref; boolean --apply --pin."""
    pos, o, i = [], dict(apply=False, pin=False), 0
    while i < len(a):
        x = a[i]
        if x in ("--by", "--reason", "--ref"):
            if i + 1 >= len(a) or a[i + 1].startswith("--"): raise Refused("%s needs a value" % x)
            o[x[2:]] = a[i + 1]; i += 2; continue
        if x in ("--apply", "--pin"): o[x[2:]] = True
        elif x.startswith("--"): raise Refused("unknown flag %s" % x)
        else: pos.append(x)
        i += 1
    if len(pos) != need_pos: raise Refused("expected %d positional arguments, got %d" % (need_pos, len(pos)))
    return pos, o
def need(o, *names):
    for n in names:
        if not (o.get(n) or "").strip(): raise Refused("--%s is required" % n)
def plan(cmd, a, d, now):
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
    if cmd == "own":
        pos, o = args(a, 2); need(o, "by")
        if pos[1].lower() not in LEADS: raise Refused("owner must be one of " + "|".join(sorted(LEADS)))
        if d.get("owner") == pos[1].lower(): raise Refused("row %d is already owned by %s" % (d["row"], pos[1].lower()))
        old["owner"] = d.get("owner") or ""; new["owner"] = d["owner"] = pos[1].lower(); return finish(cmd, d, old, new, o, now)
    if cmd == "release":
        pos, o = args(a, 2); need(o, "by")
        if pos[1] != "none" and not re.match(r"^\d+(\.\d+)*$", pos[1]): raise Refused("release must be a version like 1.3.5, or none")
        if d.get("release") == pos[1]: raise Refused("row %d is already release %s" % (d["row"], pos[1]))
        old["release"] = d.get("release"); new["release"] = d["release"] = pos[1]; return finish(cmd, d, old, new, o, now)
    if cmd == "epic_split":   # EPIC_SPLIT event (row 1726); logic and checks in ledger_epic_split.py
        import ledger_epic_split
        try: return ledger_epic_split.plan(a, d, now, finish)
        except ValueError as e: raise Refused(str(e))
    raise Refused("unknown command " + cmd)
def finish(cmd, d, old, new, o, now):
    log = list(d.get("fix_log") or []); log.append(dict(cmd=cmd, by=o["by"], ts=now, reason=o.get("reason") or "", old=old, new=new)); d["fix_log"] = log[-10:]
    return d, old, new, o.get("reason") or "", o["by"]
def describe(old, new):
    return "; ".join("%s %s -> %s" % (k, old.get(k), new[k]) for k in new)
async def run(cmd, a, opener=None, out=print, log_path=None, now=None):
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
            try: nd, old, new, why, by = plan(cmd, a, d, now)
            except Refused as r: out("REFUSED: row %d: %s" % (row, r)); return 1
            if not apply:
                out("DRY RUN row %d %s: %s (by %s, reason: %s). Nothing written; add --apply to write." % (row, cmd, describe(old, new), by, why or "-")); return 0
            try: await b.update(str(row), json.dumps(nd).encode(), last=e.revision)
            except Exception: await asyncio.sleep(0.05 * (attempt + 1)); continue
            line = "%s\t%s\trow %d\tby %s\t%s\treason: %s\tAPPLIED" % (time.strftime("%d-%m-%Y %H:%M:%S", time.gmtime(now + 14400)) + " Dubai", cmd, row, by, describe(old, new), why or "-")
            try:
                os.makedirs(os.path.dirname(log_path) or ".", exist_ok=True)
                with open(log_path, "a") as f: f.write(line + "\n")
            except Exception as ex: out("note: fixes log not written (%s)" % str(ex)[:80])
            out("OK row %d %s: %s" % (row, cmd, describe(old, new))); return 0
        out("CONFLICT: row %d changed 5 times while writing; nothing written, try again" % row); return 3
    finally:
        try: await nc.close()
        except Exception: pass
async def live_opener():
    sys.path.insert(0, H + "/wo"); import ledger
    return await ledger.kv()
async def sync_raise(b, row, s, src, pr, now):
    """what `ledger.py sync` does to one existing row, as a compare-and-set. Returns raised | pinned | none | missing | conflict. A pinned row is never touched."""
    for attempt in range(5):
        try: e = await b.get(str(row)); d = json.loads(e.value)
        except Exception: return "missing"
        if d.get("pin"): return "pinned"
        if not (s > d["stage"] and d["stage"] < 8): return "none"
        if d["stage"] == 0 and s < 3: return "none"   # stage 0 Ticket review (22-11): facts "open issue"/reads never lift it to 1 or 2; a PR (3+) does
        d.update(stage=s, src=src, by="ledger", ts=now, pr=pr or d.get("pr"))
        try: await b.update(str(row), json.dumps(d).encode(), last=e.revision); return "raised"
        except Exception: await asyncio.sleep(0.05 * (attempt + 1))
    return "conflict"
