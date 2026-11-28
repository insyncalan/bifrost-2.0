"""Item 4.1 to 4.3: the ledger decision commands keep their names and arguments (correct, unpin, own, release, setpr, dispose, verdict, sizereason), now as events.
  python3 -m bifrost.cli [--db FILE] <command> <row> ... --by NAME [--apply]      (same syntax as the tower's ledger_cmds.py; DRY RUN is the default)
The dry run asks a copy of the file in memory: the file is read, never made, migrated or written; one that is not there, or cannot be read as it stands, is exit 2.
Exit: 0 done or dry run, 1 refused (nothing written), 2 database or machine unreadable (NOT CHECKED, nothing written), 3 conflict (nothing written).
What is different, on purpose, and said in the output where it matters:
  - `correct <row> <stage>` cannot TYPE a stage in (the stage is derived from evidence): it is accepted only as `--pin` of the stage the evidence gives now, otherwise refused with the derived stage and what blocks it.
  - the name after --by is audit text in the event; the role that signs is Head (the ledger decisions are the Head's), or --role ROLE.
IDEMPOTENCY (4.3): the order_ref of the event is the key CLI-<ticket>-<op>-<hash of the arguments>-@<last event seq of the ticket when it was read>. The same command on the same
state gives the same key: the ledger answers 'duplicate' and `--apply` says 'already applied' (exit 0). A refused command writes no event, so retrying it needs no new key.
A RETRY after the state has moved on (the key's @seq is old) is found by the last event of the same op on the ticket: same arguments AND the row still holds what it asked -> 'already applied', exit 0;
undone since, through any door (CLI, event, import), it is a new command and is applied again (D1, ruled by the Head 25-11 03:12, provisional until the Human).
TWO WRITERS (25-11): when the ticket got another event between the command's read and its write, nothing is written and the exit is 3; the same command in between is 'already applied'."""
import contextlib
import hashlib
import json
import sqlite3
import sys
import time
from pathlib import Path

from . import db, envelope, ledger, readapi
from .common import Rejected, kept_text, view
from .envelope import digits
from .roles import is_role
from .xengine import XEngine

FLAGS_VALUE = ("--by", "--quote", "--stage", "--reason", "--ref", "--why", "--body-verified-by", "--evidence", "--role", "--keeper", "--db", "--expires")
FLAGS_BOOL = ("--apply", "--pin", "--clear")
COMMANDS = {"correct": 2, "unpin": 1, "own": 2, "release": 2, "setpr": 2, "dispose": 2, "verdict": 2, "sizereason": 1}


class Refused(Exception):
    pass


def parse(argv, need_pos):
    pos, o, i = [], dict(apply=False, pin=False, clear=False), 0
    while i < len(argv):
        x = argv[i]
        if x in FLAGS_VALUE:
            if i + 1 >= len(argv) or argv[i + 1].startswith("--"):
                raise Refused("%s needs a value" % x)
            o["reason" if x == "--why" else x[2:]] = argv[i + 1]
            i += 2
            continue
        if x in FLAGS_BOOL:
            o[x[2:]] = True
        elif x.startswith("--"):
            raise Refused("unknown flag %s" % x)
        else:
            pos.append(x)
        i += 1
    if len(pos) != need_pos + 1:
        raise Refused("expected %d positional arguments after the row, got %d" % (need_pos, len(pos) - 1))
    return pos, o


def need(o, *names):
    for n in names:
        if not (o.get(n) or "").strip():
            raise Refused("--%s is required" % n)


def keeper_prs(path, *used):
    """The Keeper's open and closed PRs by number. Every key is a PR number; what an entry holds is asked only of the PRs the command uses."""
    def cast(m):
        for n in m or {}:
            if digits(n) is None:
                raise ValueError("%r is not a PR number" % n)
            if digits(n) in used and not (isinstance(m[n], dict) and all(isinstance(m[n].get(f), (str, type(None))) for f in ("title", "body"))):
                raise ValueError("PR %s is not an object with a title and a body of text" % n)
        return {digits(n): x for n, x in (m or {}).items()}
    try:
        k = json.load(open(path))
        return cast(k.get("open_prs")), cast(k.get("closed_prs"))
    except Exception as e:  # noqa: BLE001
        raise Refused("Keeper data not readable, NOT CHECKED (%s)" % str(e)[:80])


def names_rows(x, row):
    import re
    text = "%s\n%s" % (x.get("title") or "", x.get("body") or "")
    for m in re.finditer(r"(?i)\brows?\s*#?(\d{2,4}(?:\s*(?:,|and|&)\s*#?\d{2,4})*)", text):
        if row in {int(n) for n in re.findall(r"\d{2,4}", m.group(1))}:
            return True
    return False


def pin_who(p):
    """4.4 (Wanda 26-11 07:37): a pinned refusal names the owner (the role that signed the PIN), plus "by" if given; an imported pin has no owner."""
    by = p.get("by")
    by = None if by is None or not str(by).strip() else by
    return "owner %s%s" % (p.get("owner") or "not recorded", "" if by is None else ", by %s" % by)


def plan(cmd, row, pos, o, ctx):
    """-> (event dict, text of what changes). Raises Refused. `ctx` is the ticket's context (never changed here)."""
    if cmd == "correct":
        need(o, "reason", "by")
        st = digits(pos[2])
        if st is None:
            raise Refused("stage must be a number 0..7")
        if st > 7:
            raise Refused("stage must be 0..7")
        if ctx["pinned"] and not o["pin"]:
            raise Refused("row %s is pinned (%s): give --pin to re-pin, or unpin it first" % (row, pin_who(ctx["pinned"])))
        if st != ctx["stage"]:
            raise Refused("stage %d cannot be typed in: the stage is derived from the evidence and is %d now (%s). A correction is a fact event, or --pin of the stage shown" % (st, ctx["stage"], ctx["blocked_by"]))
        if not o["pin"]:
            raise Refused("row %s is already at stage %d, nothing to change" % (row, st))
        ev = {"kind": "PIN", "reason": o["reason"], "by": o["by"]}
        if o.get("expires") is None:
            raise Refused("--expires is required: a pin needs an expiry (whole seconds)")
        if o.get("expires") is not None:
            if digits(o["expires"]) is None:
                raise Refused("--expires must be whole seconds, not %r" % o["expires"])
            ev["expires"] = digits(o["expires"])
        return ev, "pin stage %d" % st
    if cmd == "unpin":
        need(o, "reason", "by")
        return {"kind": "UNPIN", "reason": o["reason"], "by": o["by"]}, "pin %s -> None" % (ctx["pinned"] or {}).get("stage")
    if cmd == "dispose":
        need(o, "ref", "reason", "by")
        return {"kind": "DISPOSED", "disposition": pos[2], "ref": o["ref"], "reason": o["reason"], "by": o["by"]}, "disposition %s -> %s" % (ctx["disposition"], pos[2])
    if cmd == "verdict":
        need(o, "ref", "by")
        return {"kind": "VERDICT", "value": pos[2], "ref": o["ref"], "by": o["by"]}, "verdict %s -> %s" % (ctx["verdict"], pos[2])
    if cmd == "sizereason":
        if o["clear"]:
            need(o, "by")
            if o.get("reason"):
                raise Refused("--clear and --reason cannot be used together")
            return {"kind": "SIZE_REASON", "clear": True, "by": o["by"]}, "size_reason %s -> None" % ctx["size_reason"]
        need(o, "reason", "by")
        return {"kind": "SIZE_REASON", "reason": o["reason"], "by": o["by"]}, "size_reason %s -> %s" % (ctx["size_reason"], kept_text(o["reason"]))
    if cmd == "own":
        need(o, "by")
        return {"kind": "OWNER_SET", "owner": pos[2], "by": o["by"]}, "owner %s -> %s" % (ctx["owner"] or "", pos[2].lower())
    if cmd == "release":
        need(o, "by")
        return {"kind": "RELEASE_SET", "release": pos[2], "by": o["by"]}, "release %s -> %s" % (ctx["release"], pos[2])
    if cmd == "setpr":
        need(o, "reason", "by")
        n, r = digits(pos[2]), digits(row)
        if n is None:
            raise Refused("pr must be a number")
        if ctx["pinned"]:
            raise Refused("row %s is pinned (%s): unpin it first" % (row, pin_who(ctx["pinned"])))
        if not o.get("keeper"):
            raise Refused("Keeper data not given (--keeper FILE), NOT CHECKED")
        op, cl = keeper_prs(o["keeper"], n, ctx["ledger_pr"])
        x = op.get(n) or cl.get(n)
        if not x:
            raise Refused("PR %d is not in the Keeper data (open_prs/closed_prs): NOT CHECKED" % n)
        if n not in op and not x.get("merged_at"):
            raise Refused("PR %d is closed and not merged" % n)
        bv, ev = (o.get("body-verified-by") or "").strip(), (o.get("evidence") or "").strip()
        if bool(bv) != bool(ev):
            raise Refused("--body-verified-by and --evidence must be given together")
        why = o["reason"]
        if not names_rows(x, r):
            if not bv:
                raise Refused("PR %d does not name row %d (Keeper title/body: %r)" % (n, r, (x.get("title") or "")[:80]))
            why = "%s | title does not name row; body verified by %s: %s" % (why.strip(), bv, ev)
        cur = ctx["ledger_pr"]
        if cur == n:
            raise Refused("row %d already has pr %d" % (r, n))
        if cur:
            if cur in op:
                raise Refused("old PR %s is still open: not replaced" % cur)
            c = cl.get(cur)
            if c is None:
                raise Refused("old PR %s is not in the Keeper data: NOT CHECKED" % cur)
            if c.get("merged_at"):
                raise Refused("old PR %s is merged: not replaced" % cur)
        return {"kind": "PR_SET", "pr": n, "reason": why, "by": o["by"]}, "pr %s -> %d" % (cur, n)
    raise Refused("unknown command %s" % cmd)


def in_force(cmd, pos, o, ctx):
    """D1 (25-11): is what this command asks for what the row holds NOW? Only then is the same command again a retry: if anything, through any door, undid it since, it is a new command."""
    is_ = lambda cur, **want: bool(cur) and all(cur.get(k) == v for k, v in want.items())
    if cmd == "correct":
        return is_(ctx["pinned"], reason=o.get("reason"), by=o.get("by"), expires=digits(o.get("expires") or ""))
    if cmd == "unpin":
        return not ctx["pinned"]
    if cmd == "own":
        return (ctx["owner"] or "") == pos[2].lower()
    if cmd == "release":
        return ctx["release"] == pos[2]
    if cmd == "setpr":
        return digits(pos[2]) is not None and ctx["ledger_pr"] == digits(pos[2])
    if cmd == "dispose":
        return is_(ctx["disposition"], kind=pos[2], ref=o.get("ref"), reason=o.get("reason"), by=o.get("by"))
    if cmd == "verdict":
        return is_(ctx["verdict"], value=pos[2], ref=o.get("ref"), by=o.get("by"))
    if cmd == "sizereason":
        return ctx["size_reason"] is None if o["clear"] else ctx["size_reason"] == kept_text(o.get("reason") or "")
    return False


def key(row, cmd, pos, o, seq):
    """4.3: one key per (ticket, op, arguments, the ticket's last event seq at the read)."""
    args = json.dumps([pos[1:], {k: v for k, v in sorted(o.items()) if k not in ("apply", "db")}], sort_keys=True)
    return "CLI-%s-%s-%s-@%s" % (row, cmd, hashlib.sha256(args.encode()).hexdigest()[:12], seq)


def report(argv, out):
    """8.2: `report --db DB` prints readapi.pipeline_report. Read only: the file is opened mode=ro, never made or written.
    Not one of COMMANDS (the ledger decisions of 4.1, which write events): it takes no row. Exit 0 printed, 1 refused, 2 database unreadable (NOT CHECKED)."""
    if len(argv) != 2 or argv[0] != "--db" or not argv[1] or argv[1].startswith("--"):
        out("REFUSED: report takes --db FILE and nothing else")
        return 1
    try:
        if not Path(argv[1]).is_file():
            raise sqlite3.OperationalError("%s is no file" % argv[1])
        with contextlib.closing(readapi.open_readonly(argv[1])) as con:
            lines = readapi.pipeline_report(con)
    except Exception as e:  # noqa: BLE001  (not there, no database, another version, an old stage id: said, nothing printed as a fact)
        out("database could not be read, NOT CHECKED (%s)" % str(e)[:120])
        return 2
    for x in lines:
        out(x)
    return 0


def pickup(argv, out):
    """P2-10: `pickup ROW --by NAME [--quote TEXT] --stage N`. NAME is owner, or delegate with a --quote that contains the word owner (a logged relay). Anything else is refused before the decider is asked.
    The decider (decide.mjs) is then asked about PICKUP_REQUESTED at stage N and its answer is printed. Writes nothing. Exit 0 the decider took it, 1 refused, 2 the machine did not answer (NOT CHECKED)."""
    from . import decider
    try:
        pos, o = parse(["pickup"] + argv, 1)
        if digits(pos[1]) is None:
            raise Refused("first argument must be the row number")
        need(o, "by", "stage")
        if digits(o["stage"]) is None or digits(o["stage"]) > 6:
            raise Refused("--stage must be a number 0..6")
        try:
            ev = decider.ledger_pickup_event(o["by"], o["by"] if o["by"] != decider.OWNER_ROLE else None, o.get("quote"))
        except ValueError as e:
            raise Refused("%s (--by %s, or --by %s with a non-empty --quote that contains the word %s)" % (e, decider.OWNER_ROLE, decider.DELEGATE_ROLE, decider.OWNER_ROLE))
    except Refused as e:
        out("REFUSED: row %s: %s" % (argv[0] if argv else "?", e))
        return 1
    try:
        got = decider.decide({"state": str(digits(o["stage"])), "work": "active", "done_check_failed": False}, ev)
    except (RuntimeError, OSError) as e:
        out("the machine did not answer, NOT CHECKED (%s): row %s, nothing written" % (str(e)[:120], pos[1]))
        return 2
    if not got["ok"]:
        out("REFUSED: row %s: decider: %s" % (pos[1], got["refused"]))
        return 1
    out("OK row %s pickup (by %s%s): row %s, stage %s. Nothing written." % (pos[1], o["by"], ", relay quoting the owner" if "relay_by" in ev else "", got["row"], got["state"]["state"]))
    return 0


READS = {"report": report, "pickup": pickup}                                                  # commands that read only, with their own arguments


def main(argv=None, con=None, engine=None, out=print, now=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in READS:
        return READS[argv[0]](argv[1:], out)
    if argv and argv[0] == "feature-change":                                   # P7-07: its own module
        from . import feature_change_cmd
        return feature_change_cmd.main(argv[1:], now)
    now = int(now or time.time())
    try:
        if not argv or argv[0] not in COMMANDS:
            raise Refused("command must be one of " + " ".join(COMMANDS))
        cmd = argv[0]
        pos, o = parse(argv, COMMANDS[cmd])
        if digits(pos[1]) is None:
            raise Refused("first argument must be the row number")
    except Refused as e:
        out("REFUSED: %s" % e)
        return 1
    row = pos[1]
    try:
        con = con or db.migrate((db.connect if o["apply"] else readapi.in_memory)(o.get("db") or "bifrost.db"))
        engine = engine or XEngine()
        seq = ledger.last_seq(con, row)                                  # before the row: an event between the two reads is then one we have not seen (D3)
        stored = ledger.current(con, row, engine)
        last = con.execute("SELECT seq, order_ref FROM events WHERE ticket=? AND order_ref LIKE ? ORDER BY seq DESC LIMIT 1", (row, "CLI-%s-%s-%%" % (row, cmd))).fetchone()
    except Rejected as r:
        out("REFUSED: row %s: %s" % (row, r))
        return 1
    except Exception as e:  # noqa: BLE001
        out("database could not be opened, NOT CHECKED (%s)" % str(e)[:120])
        return 2
    if stored is None:
        out("REFUSED: row %s is not in the ledger" % row)
        return 1
    ctx = view(stored)
    mine = key(row, cmd, pos, o, 0).rsplit("-@", 1)[0]                   # CLI-<row>-<op>-<hash of the arguments>
    if last is not None and last["order_ref"].rsplit("-@", 1)[0] == mine and in_force(cmd, pos, o, ctx):   # the last such command WAS this one and the row still holds it: a retry
        out("OK row %s %s: already applied (event %d, key %s). Nothing new written." % (row, cmd, last["seq"], last["order_ref"]))
        return 0
    try:
        ev, text = plan(cmd, row, pos, o, ctx)
        role = o.get("role") or "Head"
        if not is_role(role):
            raise Refused("--role %r is not a role" % role)
        try:
            engine.decide(stored, role, ev, now)                         # the engine has the last word: a dry run asks it too
        except Rejected as r:
            raise Refused(str(r))
        if not o["apply"] and envelope.unstorable(ev):                   # with --apply the ledger says it, and keeps it in `rejected`
            raise Refused("the event cannot be stored (%s)" % envelope.unstorable(ev))
    except Refused as r:
        out("REFUSED: row %s: %s" % (row, r))
        return 1
    except (RuntimeError, OSError) as e:
        out("the machine did not answer, NOT CHECKED (%s): row %s, nothing written" % (str(e)[:120], row))
        return 2
    why, by = o.get("reason") or "-", o["by"]
    if not o["apply"]:
        out("DRY RUN row %s %s: %s (by %s, reason: %s). Nothing written; add --apply to write." % (row, cmd, text, by, why))
        return 0
    env = {"ticket": row, "event": ev, "signed_by": role, "ts": now, "order_ref": key(row, cmd, pos, o, seq)}
    try:
        res = ledger.submit(con, env, engine, now, seen=seq)
        for _ in range(3):                                               # D1: the same command got in from another door between our read and our write, and was undone since: ours is a new command, planned on the row as it is now
            if res["status"] != "duplicate":
                break
            seq, ctx = ledger.last_seq(con, row), view(ledger.current(con, row, engine))
            if in_force(cmd, pos, o, ctx):
                break
            env["event"], text = plan(cmd, row, pos, o, ctx)
            env["order_ref"] = key(row, cmd, pos, o, seq)
            res = ledger.submit(con, env, engine, now, seen=seq)
    except (Refused, Rejected) as r:
        out("REFUSED: row %s: %s" % (row, r))
        return 1
    except (sqlite3.Error, ledger.Conflict) as e:
        out("CONFLICT: row %s changed while writing; nothing written, try again (%s)" % (row, str(e)[:80]))
        return 3
    except (RuntimeError, OSError) as e:
        out("the machine did not answer, NOT CHECKED (%s): row %s, nothing written" % (str(e)[:120], row))
        return 2
    if res["status"] == "duplicate":
        out("OK row %s %s: already applied (same key %s). Nothing new written." % (row, cmd, env["order_ref"]))
        return 0
    if res["status"] != "accepted":
        out("REFUSED: row %s: %s" % (row, res.get("reason", res["status"])))
        return 1
    out("OK row %s %s: %s" % (row, cmd, text))
    return 0


if __name__ == "__main__":
    sys.exit(main())
