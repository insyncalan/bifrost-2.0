"""P9a merged facts: the collector's MERGED line becomes the MERGED event of the ledger, and is read back by PR number for the release cut.

    envelope(line)   the collector's MERGED line (bifrost/collector.py) -> the envelope for Dum-E (dume.queue_out), or None when it cannot be written
    rows(ledger)     {"<PR number>": {row, pr, merge_sha, files, stage, work, release, merged_by, tree, head_sha, queue, merged_at}}, read only
    python3 -m bifrost.merged <ledger file> rows      the same as one JSON object; exit 0, 2 = cannot be read (nothing printed)

The row of a PR: row = the ticket id (string); pr (whole number); merge_sha, tree, head_sha (40 hex); files = every path the merge changed; merged_by = the
login; queue = the merge queue's draft ({pr, head_sha, head_ref, tree, conclusion, run_url, run_id}); merged_at (Dubai). These are what the MERGED event
holds: what was read at the merge. stage ("0" to "7"), work (active, hold, escalated) and release are the ticket's of NOW, from ticket_state.
A fact that was not read is null, never a guess: files null is "not read", files [] is "no path changed".
The event is the engine's move MERGED (rules/transitions.json: Ready to Merge -> Merged); the envelope also names stage 5 for the P1 stand-in.
LIMITS: a merge whose PR names no ticket has no envelope (the collector still has its line). A merge the ledger refused (the ticket is not there, or the
engine has no row for MERGED in the ticket's state) is in `rejected`, not here. release is in a ticket's state only when its writer keeps it there (the
seed does; the gateway's stand-in and the engine gate do not): null otherwise. Nothing here reads GitHub."""
import datetime
import json
import sys

from . import sweep

SOURCE = "github"
KEPT = ("pr", "merge_sha", "tree", "files", "merged_by", "queue")


def envelope(line):
    """-> the MERGED envelope of a collector line (no seq: it is queued), or None: not a MERGED line, no ticket, no PR number, no merge sha or no time."""
    if not isinstance(line, dict) or line.get("name") != "MERGED" or type(line.get("pr")) is not int or not line.get("merge_sha"):
        return None
    ticket = line.get("ticket")
    if type(ticket) not in (str, int) or not str(ticket).strip():
        return None
    try:
        ts = int(datetime.datetime.fromisoformat(line["time"]).timestamp())
    except (KeyError, TypeError, ValueError):
        return None
    head = line.get("head_sha") if isinstance(line.get("head_sha"), str) and len(line["head_sha"]) == 40 else None
    env = {"ticket": str(ticket).strip(), "source": SOURCE, "source_id": str(line.get("source_id") or "pr:%d:merged:%s" % (line["pr"], line["merge_sha"])),
           "event": dict({k: line.get(k) for k in KEPT}, kind="MERGED", head_sha=head, merged_at=line["time"]), "stage": 5,
           "actor": str(line.get("actor") or "github"), "role": "Engine", "ts": ts, "outside_pipeline": bool(line.get("outside_pipeline"))}
    if head:
        env["head"] = head
    return env


def rows(ledger):
    """-> the merges of the ledger by PR number (see the module's note). Read only: the ledger file is never made or written."""
    con = sweep.open_read_only(ledger)
    try:
        con.row_factory = __import__("sqlite3").Row
        state, out = {}, {}
        for r in con.execute("SELECT ticket, stage, work_state, state FROM ticket_state"):
            state[r["ticket"]] = (str(r["stage"]), r["work_state"], (json.loads(r["state"]) or {}).get("release"))
        for r in con.execute("SELECT ticket, body FROM event_log WHERE kind = 'MERGED' ORDER BY id"):
            body = json.loads(r["body"])
            if type(body.get("pr")) is not int:
                continue                                               # a MERGED event that was not written from a collector line names no PR
            stage, work, release = state.get(r["ticket"], (None, None, None))
            out[str(body["pr"])] = dict({k: body.get(k) for k in KEPT}, row=r["ticket"], head_sha=body.get("head_sha"), merged_at=body.get("merged_at"),
                                        stage=stage, work=work, release=release)
        return out
    finally:
        con.close()


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if len(argv) != 2 or argv[1] != "rows":
        print("usage: python3 -m bifrost.merged <ledger file> rows", file=sys.stderr)
        return 2
    try:
        got = rows(argv[0])
    except Exception as e:      # whatever the ledger file is, the answer is exit 2 and one line, never a traceback
        print(f"{type(e).__name__}: {e}"[:300], file=sys.stderr)
        return 2
    print(json.dumps(got, sort_keys=True, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
