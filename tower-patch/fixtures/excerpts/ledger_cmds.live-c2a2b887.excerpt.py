# EXCERPT of the live tower ~/wo/ledger_cmds.py (read by Jarvis 22-12 02:40 Dubai, lines 60-117: args, need and the `correct` branch of plan). Not the whole file: it exists so the patch of row 2411 can be tested. Refused and finish are stubs of the test.
import json
import re


def args(a, need_pos):
    """-> (positional list, options dict). Value flags --by --reason --ref --repo; boolean --apply --pin."""
    pos, o, i = [], dict(apply=False, pin=False, clear=False), 0
    while i < len(a):
        x = a[i]
        if x in ("--by", "--reason", "--ref", "--repo", "--why", "--body-verified-by", "--evidence", "--branch", "--head", "--tests", "--waiting-on", "--title", "--src", "--ts", "--entered", "--if-rev", "--entry-head", "--qa-assignee", "--stopped", "--rework"):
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
        if o.get("entry-head") is not None:   # the move to Build records the sha the branch was cut on, in the same write as the stage; only the move to stage 2, only a full 40-hex sha
            if st != 2: raise Refused("--entry-head is for the move to stage 2 only")
            if not re.fullmatch(r"[0-9a-f]{40}", o["entry-head"]): raise Refused("--entry-head must be a full 40-hex lowercase sha")
            old["entry_head"] = d.get("entry_head"); new["entry_head"] = d["entry_head"] = o["entry-head"]
        if o.get("entered") is not None:   # the move carries entered (whole seconds, not after now) in the same write
            if not o["entered"].isdigit() or int(o["entered"]) >= 10 ** 11 or int(o["entered"]) > now + 60: raise Refused("--entered must be whole seconds, not after now")
            old["entered"] = d.get("entered"); new["entered"] = d["entered"] = int(o["entered"])
        if o.get("qa-assignee") is not None:   # the QA server owns the row at stage 3 (non-blank one-line text)
            v = o["qa-assignee"]
            if not v.strip() or not v.isprintable(): raise Refused("--qa-assignee must be non-blank one-line text")
            old["qa_assignee"] = d.get("qa_assignee"); new["qa_assignee"] = d["qa_assignee"] = v
        if o.get("stopped") is not None:   # only null: re-entry clears the stopped mark
            if o["stopped"] != "null": raise Refused("--stopped must be null (clears the mark)")
            old["stopped"] = d.get("stopped"); new["stopped"] = d["stopped"] = None
        if o.get("rework") is not None:
            if o["rework"] not in ("true", "false"): raise Refused("--rework must be true or false")
            old["rework"] = d.get("rework"); new["rework"] = d["rework"] = o["rework"] == "true"
        d.update(stage=st, src="corrected by %s: %s" % (o["by"], o["reason"]), by=o["by"], ts=now)
        if o["pin"]: d["pin"] = dict(stage=st, by=o["by"], ts=now, reason=o["reason"]); new["pin"] = True
        return finish(cmd, d, old, new, o, now)
