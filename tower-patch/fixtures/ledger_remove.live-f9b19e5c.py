#!/usr/bin/env python3
"""ledger_remove.py: `ledger.py remove <row> --reason TEXT --by NAME [--apply]` and `dume ledger.remove ...` (Wanda 23-11, Alan ~18:35 via Wanda: remove and archive row 1516).
Kept apart from ledger_cmds.py (a test forbids any delete there). Dry run by default. No GitHub call."""
import json, os, sys, time
import ledger_guard
from ledger_cmds import args, need, Refused, live_opener, LOG, H
OFFBOARD = H + "/wo/state/ledger-offboard.txt"; ARCHIVE_DIR = H + "/wo/state/archive"
def dubai_stamp(now): return time.strftime("%d-%m-%H%M%S", time.gmtime(now + 14400))
async def run(cmd, a, opener=None, out=print, log_path=None, now=None):
    """23-11 (Wanda; Alan ~18:35): remove one CLOSED row. Order: preconditions, archive file (exclusive create) -> CAS delete on the revision read -> offboard file (no duplicate) -> fixes log line.
    Refused (exit 1, nothing written) unless: row exists, issue_state is closed or the row has a disposition, --reason and --by given. Dry run unless --apply. Exit 3 = CAS conflict (row NOT deleted, archive kept)."""
    now = now or int(time.time()); log_path = log_path or LOG
    try:
        pos, o = args(a, 1); need(o, "reason", "by"); row = int(pos[0])
    except (Refused, ValueError) as e: out("REFUSED: %s" % e); return 1
    try: nc, b = await (opener or live_opener)()
    except BaseException as e: out("ledger could not be opened, NOT CHECKED (%s)" % str(e)[:120]); return 2
    try:
        try: e = await b.get(str(row)); d = json.loads(e.value)
        except Exception as ex:
            if "not found" in str(ex).lower() or isinstance(ex, KeyError): out("REFUSED: row %d is not in the ledger" % row); return 1
            out("ledger could not be read, NOT CHECKED (%s)" % str(ex)[:120]); return 2
        closed = str((d.get("gh_state") or {}).get("issue_state") or "").lower() == "closed"
        if not (closed or d.get("disposition")): out("REFUSED: row %d: issue is not closed and the row has no disposition (issue_state=%s)" % (row, (d.get("gh_state") or {}).get("issue_state"))); return 1
        arch = os.path.join(ARCHIVE_DIR, "ledger-row-%d-removed-%s.json" % (row, dubai_stamp(now)))
        if not o["apply"]:
            out("DRY RUN row %d remove: would archive to %s, delete the ledger key (CAS on revision %s), add %d to %s, log it (by %s, reason: %s). Nothing written; add --apply." % (row, arch, getattr(e, "revision", "?"), row, OFFBOARD, o["by"], o["reason"])); return 0
        os.makedirs(ARCHIVE_DIR, exist_ok=True)
        with open(arch, "x") as f: json.dump(dict(row=d, removed_by=o["by"], reason=o["reason"], ts=now, revision=getattr(e, "revision", None)), f, indent=1); f.flush(); os.fsync(f.fileno())
        try: await ledger_guard.raw(b).delete(str(row), last=e.revision)
        except Exception as ex: out("CONFLICT: row %d changed or could not be deleted (%s); row NOT removed (archive kept: %s)" % (row, str(ex)[:80], arch)); return 3
        try: have = set(open(OFFBOARD).read().split())
        except FileNotFoundError: have = set()
        if str(row) not in have:
            with open(OFFBOARD, "a") as f: f.write("%d\n" % row)
        fd = os.open(log_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try: os.write(fd, (ledger_guard.line(str(row), "remove", o["by"], "row removed from ledger; archive %s; offboard file updated" % arch, o["reason"], e.revision, now) + "\n").encode())
        finally: os.close(fd)
        out("OK row %d removed; archive %s; offboard has it" % (row, arch)); return 0
    finally:
        try: await nc.close()
        except Exception: pass

if __name__ == "__main__":
    import asyncio; sys.exit(asyncio.run(run("remove", sys.argv[1:])))
