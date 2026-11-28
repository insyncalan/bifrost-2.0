#!/usr/bin/env python3
"""views_build.py (Bifrost 2.0, P10): the board/panel views built from the READ side of the new ledger database (event_log and ticket_state of the P1 store, through the accessors of readapi.py). Standard library only.
release.json carries the row fields of facts_build.derive() (id, title, stage, owner, pr, prs, closed, gh_stage, tagged, src, status, in_project, release), grouped by release line under `rels`, with at, asOf,
phases, tags, source and meta as facts_build.build() writes them. The ledger is rebuilt: there is NO old-to-new stage mapping. Stage numbers are the ledger's (0 to 6, and 7 = Reverted after release); stage
names (phases, stage_name, the from/to of a move) are read from the rules file (rules/transitions.json, or the file named by BIFROST_TRANSITIONS, or the `rules=` parameter), never from a table in this module.
The only link from the ledger to a rules state is state_key(): stage and sub_state -> the state key of the rules file ("4R" for stage 4 in Rework, the non-numeric final key after the last number for stage 7).
panel.json carries, per ticket, its stage, work-state and head, and exactly ten `sections`: why_this_stage (the row id(s) and event of the last recorded move into the state, in the words of the rules row's
`design` when it has them), time_in_stage (seconds, and the Dubai time since), next_action (the events the rules file allows from the state, and who may send them where the row says), pr, ci (ONE LINE PER CHECK:
check, result pass / fail / not checked, head sha, time in Dubai), merge_state (the newest merge event), read_on_head (the newest READ result on the current head), board_status (what the mirror last wrote, if the
ledger records it), gates (the checks the rules require, each on the current head) and history (the recorded moves: who, when, from what to what). A section the ledger or the rules file does not hold is the string
"not checked" and `reasons[section]` says why in one line: never a guess, never an empty pass.
A check line is the newest result for that check on the ticket's current head (finished time, then run id, then order: a late result of an older run never replaces a newer one). A check event with no result, or a
required check that never ran, is "not checked", never pass. The gates are the names given as `required` (the rules file names no checks), plus READ and BY_EYE when the ticket has a RISK_RAISED event (the rules
row's effect read_required / by_eye_required); a check is found by body.check; the read is the check named READ.
RULE (board): board Status and Release are written ONLY by Dum-E's mirror. This module writes no board field and has no code path that does: it opens the ledger read-only, makes no network or GitHub call, and its
only writes are release.json and panel.json (temp file + rename) into the folder given on the command line. In release.json `status` is always None and `in_project` False: the view does not know the board.
LIMIT: section names follow the design sentence "The panel keeps the same sections: why this stage, time in stage, next action, PR, CI, merge state, READ on head, board Status, the GATES list, and the stage
history of recorded moves" (docs/Bifrost 2.0 Framework Design.md, line 162); the exact old wording/layout was not compared (archive not reachable from this box). The old release.json is not reachable from tests, so
"same fields" is shown against a fixture of the old view shape taken from facts_build.py, not against live data. In a side-by-side every field is compared by value, except the stage-valued fields (stage, gh_stage),
which are listed apart as "values differ by design (stages renumbered, ledger rebuilt)" and never count as a failure. The ledger state holds no title, owner, release or PR, so they are read from the event bodies
(the newest event that names them).
Run: python3 views_build.py --db LEDGER.db --out DIR [--required "Tests passed,nocards"] [--side-by-side OLD_release.json [--rows N]]"""
from datetime import datetime
import json
import os
import re
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bifrost import dume, readapi  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RESULTS = ("pass", "fail", "not checked")
NC = "not checked"
FILES = ("release.json", "panel.json")
SECTIONS = ("why_this_stage", "time_in_stage", "next_action", "pr", "ci", "merge_state", "read_on_head", "board_status", "gates", "history")
DESIGN_FIELDS = ("stage", "gh_stage", "src")                                                  # by design: listed apart in a side-by-side (src names its source)
BY_DESIGN = "values differ by design (stages renumbered, ledger rebuilt)"
MERGE_EVENTS = ("MERGE_QUEUED", "MERGE_FAILED", "MERGED", "PR_REVERTED")
HISTORY = 20
HISTORY_EVENTS = ("MERGE_DEQUEUED", "MERGE_INTERRUPTED", "BUILD_ENTRY_CHECKED", "BUILD_REASSIGNED")      # events the panel history lists though they move no stage and no work state


class NotChecked(Exception):
    """the ledger or the rules file could not be read: the answer is 'not checked'."""


def line_of(rel):
    m = re.match(r"^v?(\d+\.\d+)", str(rel or ""))
    return m.group(1) if m else "none"


def load_rules(rules=None):
    """The rules file as transitions.mjs finds it: the argument, else BIFROST_TRANSITIONS, else rules/transitions.json."""
    path = rules or os.environ.get("BIFROST_TRANSITIONS") or os.path.join(ROOT, "rules", "transitions.json")
    try:
        with open(path, encoding="utf8") as f:
            r = json.load(f)
        r["states"], r["rows"]
    except Exception as e:
        raise NotChecked("rules file unreadable (%s)" % str(e)[:100])
    return r


def phases(rules):
    """The stage names in ledger order: the numbered states, then the non-numeric final ones (Reverted after release)."""
    st = rules["states"]
    nums = sorted((k for k in st if k.isdigit()), key=int)
    return [st[k] for k in nums] + [st[k] for k in rules.get("final", []) if not k.isdigit()]


def state_key(stage, sub_state, rules):
    """The ledger's (stage, sub_state) as a state key of the rules file; None when the rules file has no such state."""
    st = rules["states"]
    nums = sorted((k for k in st if k.isdigit()), key=int)
    if stage == 4 and sub_state == "Rework" and "4R" in st:
        return "4R"
    if stage < len(nums):
        return nums[stage]
    tail = [k for k in rules.get("final", []) if not k.isdigit()]
    return tail[stage - len(nums)] if stage - len(nums) < len(tail) else None


def name_of(key, rules):
    return rules["states"].get(key, "%s (not in the rules file)" % key)


def _load(db):
    try:
        con = readapi.open_readonly(db)
        try:
            states, events = readapi.ledger_states(con), readapi.ledger_events(con)
        finally:
            con.close()
    except Exception as e:
        raise NotChecked("ledger unreadable (%s)" % str(e)[:100])
    by = {}
    for e in events:
        by.setdefault(e["ticket"], []).append(e)
    return states, by


def _asof(now):
    return time.strftime("%H:%M", time.gmtime(now + 14400)) + " Dubai"


NOT_KNOWN = "not known"


def _claims(e):
    """True when the event is a claim: a BUILD_ENTRY_CHECKED whose result is pass (the result column, else body.result: the engine writes both) or a BUILD_REASSIGNED."""
    k = e["body"].get("kind")
    return k == "BUILD_REASSIGNED" or (k == "BUILD_ENTRY_CHECKED" and (e["result"] or e["body"].get("result")) == "pass")


def _facts(evs):
    """title, release, pr: the newest event body that names each (`_src`: the kind of that event per field, for the release doc's `sources`; a field no event names has none: "not checked"). owner: the newest body.owner of a claim (_claims), for the whole life of the row; "" before a claim; "not known" when the newest claim is a BUILD_REASSIGNED that names no owner. Only
    while the ticket has no claim event at all, the owner of a TICKET_CREATED or SEEDED_FROM_OLD_LEDGER body (the old ledger's owner, shadow seed) counts (the hand-made fixture of tests.test_p10_views writes it there); an owner key in any other kind never does."""
    f, src = {}, {}
    for e in evs:
        for k in ("title", "release", "pr"):
            if e["body"].get(k) not in (None, ""):
                f[k] = e["body"][k]
                src[k] = e["body"].get("kind") or e["kind"]
        if e["body"].get("owner") not in (None, "") and (_claims(e) or e["body"].get("kind") in ("TICKET_CREATED", "SEEDED_FROM_OLD_LEDGER")):
            f.setdefault("_o", []).append((_claims(e), e["body"]["owner"]))
        elif e["body"].get("kind") == "BUILD_REASSIGNED":
            f.setdefault("_o", []).append((True, NOT_KNOWN))          # the lead changed and the event does not say to whom: the old owner is no longer the owner
    o = f.pop("_o", [])
    if any(c for c, _ in o):
        o = [x for x in o if x[0]]
    if o:
        f["owner"] = o[-1][1]
    f["_src"] = src
    return f


def build_release(db, now=None, rules=None):
    now = int(now if now is not None else time.time())
    rl = load_rules(rules)
    states, by = _load(db)
    rels, srcs = {}, {}
    for s in states:
        evs = by.get(s["ticket"], [])
        f = _facts(evs)
        srcs[str(s["ticket"])] = {k: f["_src"].get(k, "not checked") for k in ("release", "pr")}          # beside the rows, not in them: a row keeps the old view's fields
        gh = [e["stage"] for e in evs if e["source"] == "github" and e["stage"] is not None]
        pr = f.get("pr") or ""
        rel = f.get("release") or ""
        rels.setdefault(line_of(rel), []).append(dict(
            id=int(s["ticket"]) if s["ticket"].isdigit() else s["ticket"], title=str(f.get("title") or "")[:140], stage=s["stage"], owner=f.get("owner") or "", pr=pr, prs=[pr] if pr else [],
            closed=s["stage"] >= 5, gh_stage=gh[-1] if gh else None, tagged=s["stage"] == 6, src="event_log", status=None, in_project=False, release=rel))
    return dict(at=now, asOf=_asof(now), rels=rels, sources=srcs, phases=phases(rl), tags=[], source="ledger event_log and ticket_state (P1); read-only, no GitHub call", meta={k: {"base": ""} for k in rels})


def _name(c):
    """the panel's one spelling of a check: READ and BY_EYE in upper case (the rules say read, by_eye), every other name as it is."""
    return c.upper() if isinstance(c, str) and c.lower() in ("read", "by_eye") else c


def _res(e):
    """-> (result, finished time, run id) of a check event: the columns when set, else the body of the real QA_CHECK_RESULT (result, finished_at as a time or an ISO string, run_id), else the event's own time."""
    b = e["body"]
    at = b.get("finished_at")
    try:
        at = datetime.fromisoformat(at).timestamp() if isinstance(at, str) else float(at)
    except (TypeError, ValueError):
        at = None
    if e["finished_ts"] is not None:
        at = e["finished_ts"]
    return e["result"] or b.get("result"), at or e["ts"], e["run_id"] if e["run_id"] is not None else b.get("run_id")


def _lines(evs, head, required):
    """one line per check on `head`: the newest result wins. -> {check: line}"""
    best = {}
    for e in evs:
        c = _name(e["body"].get("check"))
        if e["head"] != head or not c:
            continue
        r, at, run = _res(e)
        key = (at, str(run or ""), e["id"])
        if c not in best or key > best[c][0]:
            best[c] = (key, r, at)
    out = {n: dict(check=n, result=r if r in RESULTS else NC, head=head, time=dume.dubai(at)) for n, (_, r, at) in best.items()}
    for n in map(_name, required):
        out.setdefault(n, dict(check=n, result=NC, head=head, time=None))
    return out


def _moves(evs, rules, key_now, stage_now):
    """The recorded moves: the events that name a stage other than the one before. [{seq, event, actor, time, from, to, from_name, to_name}]"""
    out, prev_stage, prev_key = [], None, "none"
    for e in evs:
        if e["stage"] is None or e["stage"] == prev_stage:
            continue
        to = state_key(e["stage"], None, rules)
        out.append(dict(seq=e["seq"], event=e["kind"], actor=e["actor"], time=e["time_dubai"], **{"from": prev_key, "to": to}))
        prev_stage, prev_key = e["stage"], to
    if out and out[-1]["to"] != key_now and prev_stage == stage_now:      # the state key carries what the stage number cannot (Rework)
        out[-1]["to"] = key_now
    for m in out:
        m["from"], m["to"] = name_of(m["from"], rules), name_of(m["to"], rules)
    return out


def _work_changes(evs):
    """Changes of the work state (active / hold / escalated) the ledger records, found by replaying the events through dume.fold. [{seq, event, actor, time, change, from, to, reason?}]
    The ledger holds no "previous work state" field: `from` is the replayed state, the actor is the envelope's actor column."""
    out, st = [], None
    for e in evs:
        before = st["work_state"] if st else "active"
        st = dume.fold(st, {"stage": e["stage"], "head": e["head"], "source": e["source"], "event": dict(e["body"], kind=e["kind"]), "ts": e["ts"]})
        if st["work_state"] != before:
            out.append(dict(seq=e["seq"], event=e["kind"], actor=e["actor"] or NC, time=e["time_dubai"], change="work_state", **{"from": before, "to": st["work_state"]}))
            if e["body"].get("reason"):
                out[-1]["reason"] = e["body"]["reason"]
    return out


def _event_lines(evs):
    """The merge-queue and claim events (HISTORY_EVENTS) as history lines: who, when, which event, no from/to. [{seq, event, actor, time, change: "event"}]"""
    return [dict(seq=e["seq"], event=e["kind"], actor=e["actor"] or NC, time=e["time_dubai"], change="event") for e in evs if e["kind"] in HISTORY_EVENTS]


def _sections(s, evs, rules, now, required):
    """-> (sections, reasons, key, name). Each section is its value, or NC with a one-line reason."""
    sec, why = {}, {}

    def nc(name, reason):
        sec[name], why[name] = NC, reason
    key = state_key(s["stage"], s["sub_state"], rules)
    head = s["state"].get("head")
    name = name_of(key, rules) if key else NC
    rows = rules["rows"]
    # history and why this stage
    prev = "none"
    moves = _moves(evs, rules, key, s["stage"])
    raw = []
    ps = None
    for e in evs:                                                    # the same walk, with the keys kept for the rules-row match
        if e["stage"] is None or e["stage"] == ps:
            continue
        to = state_key(e["stage"], None, rules)
        raw.append((e, prev, to))
        ps, prev = e["stage"], to
    if raw and key and raw[-1][0]["stage"] == s["stage"]:
        raw[-1] = (raw[-1][0], raw[-1][1], key)
    changes = _work_changes(evs)
    both = sorted(moves + changes + _event_lines(evs), key=lambda m: m["seq"])           # one ticket, one seq order: the time order of the ledger
    sec["history"] = both[-HISTORY:]
    if not both:
        nc("history", "no event in the ledger names a stage for this ticket")
    if raw:
        e, fr, to = raw[-1]
        hit = [r for r in rows if r["event"] == e["kind"] and fr in r["from"] and r["to"] == to]
        words = next((r["design"] for r in hit if r.get("design")), None) or "%s: %s -> %s" % (e["kind"], name_of(fr, rules), name_of(to, rules))
        sec["why_this_stage"] = dict(event=e["kind"], seq=e["seq"], rows=[r["id"] for r in hit], words=words, actor=e["actor"], time=e["time_dubai"])
        if not hit:
            sec["why_this_stage"]["note"] = "no row of the rules file matches this event between these states"
    else:
        nc("why_this_stage", "no recorded move into this stage")
    sec["time_in_stage"] = dict(seconds=max(0, now - s["since"]), since=dume.dubai(s["since"]))
    # next action
    if key is None:
        nc("next_action", "the rules file has no state for stage %s" % s["stage"])
    else:
        ev = {}
        for r in rows:
            if key in r["from"]:
                ev.setdefault(r["event"], []).append(r)
        sec["next_action"] = []
        for k, rs in ev.items():
            who = [r["when"].get("actor") for r in rs]
            who = None if any(w is None for w in who) else sorted({a for w in who for a in (w if isinstance(w, list) else [w])})
            sec["next_action"].append(dict(event=k, rows=[r["id"] for r in rs], who=who, to=sorted({name_of(key if r["to"] == "=" else r["to"], rules) for r in rs})))
    # pr, ci, read, gates
    pr = _facts(evs).get("pr")
    if pr:
        sec["pr"] = dict(number=pr, head=head)
    else:
        nc("pr", "no PR number in any event of this ticket")
    if not head:
        for n in ("ci", "read_on_head", "gates"):
            nc(n, "no head recorded for this ticket")
    else:
        lines = _lines(evs, head, required)
        ci = [lines[k] for k in sorted(lines) if k != "READ"]
        if ci:
            sec["ci"] = ci
        else:
            nc("ci", "no check result recorded on head %s" % head[:8])
        if "READ" in lines and lines["READ"]["time"]:
            sec["read_on_head"] = lines["READ"]
        else:
            nc("read_on_head", "no READ result recorded on head %s" % head[:8])
        gates = list(map(_name, required))
        risk = [r for r in rows if r["event"] == "RISK_RAISED"]
        if any(e["kind"] == "RISK_RAISED" for e in evs):
            gates += [n for n, k in (("READ", "read_required"), ("BY_EYE", "by_eye_required")) if any(r["effect"].get(k) for r in risk) and n not in gates]
        if gates:
            sec["gates"] = [lines.get(n) or dict(check=n, result=NC, head=head, time=None) for n in gates]
        else:
            nc("gates", "the rules file names no checks and none were given as required")
    # merge state and board status
    mv = [e for e in evs if e["kind"] in MERGE_EVENTS]
    if mv:
        sec["merge_state"] = dict(event=mv[-1]["kind"], seq=mv[-1]["seq"], actor=mv[-1]["actor"], time=mv[-1]["time_dubai"])
    else:
        nc("merge_state", "no merge event recorded for this ticket")
    board = s["state"].get("board") or {}          # only what the mirror's BOARD_MIRRORED results left in the state (a BOARD_SET order is not a record)
    if board:
        sec["board_status"] = {k: v["value"] for k, v in board.items()}
        sec["board_status"].update(time=dume.dubai(max(v["written_ts"] for v in board.values())), source=sorted({v["source"] for v in board.values()})[0])
    else:
        nc("board_status", "the ledger records no mirror write of the board Status for this ticket (never written here)")
    return {k: sec[k] for k in SECTIONS}, why, key, name


def build_events(evs):
    """W8-1: the event list of one ticket, in ledger order: [{event, head, result, time (Dubai)}], or "no events". A malformed row (not a dict, no event name) is a row with event and result "not checked"; it never raises."""
    out = []
    for e in evs:
        try:
            kind, body = e["kind"], e["body"]
            if not isinstance(kind, str) or not kind:
                raise ValueError
            res = e["result"] or (body.get("result") if isinstance(body, dict) else None)
            out.append(dict(event=kind, head=e["head"], result=res or None, time=e["time_dubai"]))
        except (TypeError, KeyError, ValueError):
            out.append(dict(event=NC, head=None, result=NC, time=None))
    return out or "no events"


def build_panel(db, now=None, required=(), rules=None):
    now = int(now if now is not None else time.time())
    rl = load_rules(rules)
    states, by = _load(db)
    tickets = {}
    for s in states:
        sec, why, key, name = _sections(s, by.get(s["ticket"], []), rl, now, tuple(required))
        tickets[s["ticket"]] = dict(ticket=s["ticket"], stage=s["stage"], state_key=key, stage_name=name, work_state=s["work_state"], head=s["state"].get("head"), events=build_events(by.get(s["ticket"], [])), sections=sec, reasons=why)
    return dict(at=now, asOf=_asof(now), required=list(required), tickets=tickets, source="ledger event_log and ticket_state (P1); read-only")


def save(path, obj):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".")
    try:
        os.write(fd, json.dumps(obj).encode())
        os.close(fd)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def build_all(db, out_dir, now=None, required=(), rules=None):
    """builds both views, then writes them into out_dir (nothing is written when the ledger cannot be read)."""
    rel, pan = build_release(db, now, rules), build_panel(db, now, required, rules)
    save(os.path.join(out_dir, "release.json"), rel)
    save(os.path.join(out_dir, "panel.json"), pan)
    return rel, pan


def _by_id(view):
    return {r["id"]: r for v in (view.get("rels") or {}).values() for r in v}


def side_by_side(old, new, n=20):
    """for the first n row ids of the old view: [{id, old, new, same, differences, by_design}]. `differences`: field names whose value differs or that one side lacks (every field but the stage-valued ones is compared
    by value). `by_design`: {field: {old, new}} for the by-design fields (stage, gh_stage, src) whose values differ: stages are renumbered and the ledger rebuilt, so this never counts as a failure.
    A row missing from the new view is listed as different in 'id'."""
    o, nw = _by_id(old), _by_id(new)
    res = []
    for i in sorted(o)[:n]:
        a, b = o[i], nw.get(i)
        if b is None:
            res.append(dict(id=i, old=a, new=None, same=False, differences=["id"], by_design={}))
            continue
        diff = [k for k in sorted(set(a) | set(b)) if k not in a or k not in b or (k not in DESIGN_FIELDS and a[k] != b[k])]
        design = {k: {"old": a[k], "new": b[k]} for k in DESIGN_FIELDS if k in a and k in b and a[k] != b[k]}
        res.append(dict(id=i, old=a, new=b, same=not diff, differences=diff, by_design=design))
    return res


def main(argv):
    a = list(argv)
    arg = lambda k, d=None: a[a.index(k) + 1] if k in a else d      # noqa: E731
    db, out = arg("--db"), arg("--out")
    if not db or not out:
        print("usage: views_build.py --db LEDGER.db --out DIR [--required a,b] [--side-by-side OLD_release.json [--rows N]]")
        return 2
    try:
        rel, _ = build_all(db, out, required=[x for x in (arg("--required") or "").split(",") if x])
    except NotChecked as e:
        print("NOT CHECKED: %s" % e)
        return 2
    print("views_build: %d rows written to %s" % (sum(len(v) for v in rel["rels"].values()), out))
    if arg("--side-by-side"):
        res = side_by_side(json.load(open(arg("--side-by-side"))), rel, int(arg("--rows", 20)))
        for r in res:
            print("%-8s %-5s %s" % (r["id"], "same" if r["same"] else "DIFF", ", ".join(r["differences"])))
        print("%s:" % BY_DESIGN)
        for r in res:
            for k, v in r["by_design"].items():
                print("%-8s %s old %s new %s" % (r["id"], k, v["old"], v["new"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
