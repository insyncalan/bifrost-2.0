"""Item 4.1 to 4.3: the ledger decision commands keep their names and arguments (release, dispose), now as events; correct, unpin, own, setpr, verdict and sizereason are RETIRED (P2-18a-9: one `RETIRED:` line, exit 1, nothing written).
  python3 -m bifrost.cli [--db FILE] <command> <row> ... --by NAME [--apply]      (same syntax as the tower's ledger_cmds.py; DRY RUN is the default)
The dry run asks a copy of the file in memory: the file is read, never made, migrated or written; one that is not there, or cannot be read as it stands, is exit 2.
Exit: 0 done or dry run, 1 refused (nothing written), 2 database or machine unreadable (NOT CHECKED, nothing written), 3 conflict (nothing written).
What is different, on purpose, and said in the output where it matters:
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
from .common import Rejected, view
from .envelope import digits
from .roles import is_role

FLAGS_VALUE = ("--by", "--quote", "--stage", "--reason", "--ref", "--why", "--body-verified-by", "--evidence", "--role", "--keeper", "--db", "--expires")
FLAGS_BOOL = ("--apply", "--pin", "--clear")
COMMANDS = {"release": 2, "dispose": 2}                                                       # release and dispose wait for P2-18a-6
RETIRED = {                                                                                  # P2-18a-9: no row in rules/transitions.json takes these any more; they print one line, exit 1, write nothing
    "correct": "a stage is derived from evidence and is not typed or pinned by hand",
    "unpin": "there is no pin to remove",
    "own": "the owner comes from the pickup and the entry check",
    "setpr": "the PR link comes from the collector facts",
    "verdict": "the done check is a computed fact, not a typed verdict",
    "sizereason": "size and risk are computed",
}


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


def first_word(argv):
    """The first word that is no flag and no flag's value (the flags are those of parse()); None if there is none. Used only to find a retired command."""
    i = 0
    while i < len(argv):
        if argv[i] in FLAGS_VALUE:
            i += 2
        elif argv[i].startswith("--"):
            i += 1
        else:
            return argv[i]
    return None


def need(o, *names):
    for n in names:
        if not (o.get(n) or "").strip():
            raise Refused("--%s is required" % n)


def plan(cmd, row, pos, o, ctx):
    """-> (event dict, text of what changes). Raises Refused. `ctx` is the ticket's context (never changed here)."""
    if cmd == "dispose":
        need(o, "ref", "reason", "by")
        return {"kind": "DISPOSED", "disposition": pos[2], "ref": o["ref"], "reason": o["reason"], "by": o["by"]}, "disposition %s -> %s" % (ctx["disposition"], pos[2])
    if cmd == "release":
        need(o, "by")
        return {"kind": "RELEASE_SET", "release": pos[2], "by": o["by"]}, "release %s -> %s" % (ctx["release"], pos[2])
    raise Refused("unknown command %s" % cmd)


def in_force(cmd, pos, o, ctx):
    """D1 (25-11): is what this command asks for what the row holds NOW? Only then is the same command again a retry: if anything, through any door, undid it since, it is a new command."""
    is_ = lambda cur, **want: bool(cur) and all(cur.get(k) == v for k, v in want.items())
    if cmd == "release":
        return ctx["release"] == pos[2]
    if cmd == "dispose":
        return is_(ctx["disposition"], kind=pos[2], ref=o.get("ref"), reason=o.get("reason"), by=o.get("by"))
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
            ev = decider.pickup_event(o["by"], o["by"] if o["by"] != decider.OWNER_ROLE else None, o.get("quote"))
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
        word = first_word(argv)
        if word in RETIRED:                                                # before parsing and before the database: nothing is read, nothing is written; also `--db F correct ...`
            out("RETIRED: %s has no row in rules/transitions.json: %s. Nothing written." % (word, RETIRED[word]))
            return 1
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
        engine = engine or ledger.default_engine()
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
