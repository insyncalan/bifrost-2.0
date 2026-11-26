#!/usr/bin/env python3
"""views_build.py (Bifrost 2.0, P10): the board/panel views built from the READ side of the new ledger database (event_log and ticket_state of the P1 store). Standard library only.
Same pages, new source: release.json carries the row fields of facts_build.derive() (id, title, stage, owner, pr, prs, closed, gh_stage, tagged, src, status, in_project, release), grouped
by release line under `rels`, with at, asOf, phases, tags, source and meta as facts_build.build() writes them. panel.json carries, per ticket, its stage and work-state, its PR and head,
ONE LINE PER CHECK (check, result pass / fail / not checked, head sha, time in Dubai) and the recorded moves (who, when, which event).
A check line is the newest result for that check on the ticket's current head (finished time, then run id, then order: a late result of an older run never replaces a newer one).
A check event with no result, or a required check that never ran, is "not checked", never pass.
RULE (board): board Status and Release are written ONLY by Dum-E's mirror. This module writes no board field and has no code path that does: it opens the ledger read-only, makes no network
or GitHub call, and its only writes are release.json and panel.json (temp file + rename) into the folder given on the command line. In release.json `status` is always None and
`in_project` False: the view does not know the board; it never sets it.
LIMIT: the old source on the tower is not reachable from tests, so "same as today" is shown against a fixture of the old view shape taken from facts_build.py, not against live data. The
panel sections of today's page that need the state engine (why this stage, next action, gates list) are not built here (P2). The ledger state holds no title, owner, release or PR, so they are
read from the event bodies (the newest event that names them). Stage numbers are the new ones (0 Backlog to 7 Reverted after release): in a side-by-side the stage fields are compared by kind, not by value.
Run: python3 views_build.py --db LEDGER.db --out DIR [--required "Tests passed,nocards"]"""
import json
import os
import re
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bifrost import dume, readapi  # noqa: E402

PHASES = ["Backlog", "Ready for Build", "Build", "QA", "Ready to Merge", "Merged", "Released", "Reverted after release"]
RESULTS = ("pass", "fail", "not checked")
FILES = ("release.json", "panel.json")
VALUE_FIELDS = ("id", "title", "owner", "pr", "prs", "release")                     # compared by value in a side-by-side
KIND_FIELDS = {"stage": int, "gh_stage": (int, type(None)), "closed": bool, "tagged": bool, "src": str, "status": (str, type(None)), "in_project": bool}   # compared by kind
HISTORY = 20


class NotChecked(Exception):
    """the ledger could not be read: the answer is 'not checked'."""


def line_of(rel):
    m = re.match(r"^v?(\d+\.\d+)", str(rel or ""))
    return m.group(1) if m else "none"


def _load(db):
    try:
        con = readapi.open_readonly(db)
        try:
            states = con.execute("SELECT ticket, stage, work_state, state, since FROM ticket_state ORDER BY CAST(ticket AS INTEGER), ticket").fetchall()
            events = con.execute("SELECT id, ticket, seq, kind, body, stage, head, actor, ts, time_dubai, result, evidence, run_id, finished_ts, source FROM event_log ORDER BY id").fetchall()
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


def _facts(evs):
    """title, owner, release, pr: the newest event body that names each."""
    f = {}
    for e in evs:
        b = json.loads(e["body"])
        for k in ("title", "owner", "release", "pr"):
            if b.get(k) not in (None, ""):
                f[k] = b[k]
    return f


def build_release(db, now=None):
    now = int(now if now is not None else time.time())
    states, by = _load(db)
    rels = {}
    for s in states:
        evs = by.get(s["ticket"], [])
        f = _facts(evs)
        gh = [e["stage"] for e in evs if e["source"] == "github" and e["stage"] is not None]
        pr = f.get("pr") or ""
        rel = f.get("release") or ""
        rels.setdefault(line_of(rel), []).append(dict(
            id=int(s["ticket"]) if s["ticket"].isdigit() else s["ticket"], title=str(f.get("title") or "")[:140], stage=s["stage"], owner=f.get("owner") or "", pr=pr, prs=[pr] if pr else [],
            closed=s["stage"] >= 5, gh_stage=gh[-1] if gh else None, tagged=s["stage"] == 6, src="event_log", status=None, in_project=False, release=rel))
    return dict(at=now, asOf=_asof(now), rels=rels, phases=PHASES, tags=[], source="ledger event_log and ticket_state (P1); read-only, no GitHub call", meta={k: {"base": ""} for k in rels})


def _lines(evs, head, required):
    """one line per check on `head`: the newest result wins."""
    best = {}
    for e in evs:
        b = json.loads(e["body"])
        if e["head"] != head or not b.get("check"):
            continue
        key = (e["finished_ts"] or e["ts"], str(e["run_id"] or ""), e["id"])
        if b["check"] not in best or key > best[b["check"]][0]:
            best[b["check"]] = (key, e)
    out = {}
    for name, (_, e) in best.items():
        out[name] = dict(check=name, result=e["result"] if e["result"] in RESULTS else "not checked", head=head, time=dume.dubai(e["finished_ts"] or e["ts"]))
    for name in required:
        out.setdefault(name, dict(check=name, result="not checked", head=head, time=None))
    return [out[k] for k in sorted(out)]


def build_panel(db, now=None, required=()):
    now = int(now if now is not None else time.time())
    states, by = _load(db)
    tickets = {}
    for s in states:
        evs = by.get(s["ticket"], [])
        head = json.loads(s["state"]).get("head")
        tickets[s["ticket"]] = dict(
            ticket=s["ticket"], stage=s["stage"], stage_name=PHASES[s["stage"]], work_state=s["work_state"], since=dume.dubai(s["since"]), pr=_facts(evs).get("pr") or "", head=head,
            checks=_lines(evs, head, required) if head else [],
            history=[dict(seq=e["seq"], event=e["kind"], actor=e["actor"], time=e["time_dubai"], stage=e["stage"]) for e in evs[-HISTORY:]])
    return dict(at=now, asOf=_asof(now), required=list(required), tickets=tickets, source="ledger event_log and ticket_state (P1); read-only")


def save(path, obj):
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


def build_all(db, out_dir, now=None, required=()):
    """builds both views, then writes them into out_dir (nothing is written when the ledger cannot be read)."""
    rel, pan = build_release(db, now), build_panel(db, now, required)
    save(os.path.join(out_dir, "release.json"), rel)
    save(os.path.join(out_dir, "panel.json"), pan)
    return rel, pan


def _by_id(view):
    return {r["id"]: r for v in (view.get("rels") or {}).values() for r in v}


def side_by_side(old, new, n=20):
    """for the first n row ids of the old view: [{id, old, new, same, differences}]; `differences` lists field names (a field missing on one side, a value that differs,
    or for the stage fields a kind that differs). A row missing from the new view is listed as different in 'id'."""
    o, nw = _by_id(old), _by_id(new)
    res = []
    for i in sorted(o)[:n]:
        a, b = o[i], nw.get(i)
        if b is None:
            res.append(dict(id=i, old=a, new=None, same=False, differences=["id"]))
            continue
        diff = [k for k in sorted(set(a) | set(b)) if k not in a or k not in b
                or (a[k] != b[k] if k in VALUE_FIELDS or k not in KIND_FIELDS else not (isinstance(a[k], KIND_FIELDS[k]) and isinstance(b[k], KIND_FIELDS[k])))]
        res.append(dict(id=i, old=a, new=b, same=not diff, differences=diff))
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
        for r in side_by_side(json.load(open(arg("--side-by-side"))), rel, int(arg("--rows", 20))):
            print("%-8s %-5s %s" % (r["id"], "same" if r["same"] else "DIFF", ", ".join(r["differences"])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
