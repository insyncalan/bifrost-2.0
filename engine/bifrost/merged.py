"""P9a merged facts: the collector's merge lines become events of the ledger, and are read back by PR number for the release cut.

    envelope(line)        a MERGED or MERGE_FACTS line of the collector (bifrost/collector.py) -> the envelope for Dum-E (dume.queue_out), or None
    rows(ledger, repo)    {"<PR number>": {row, repo, pr, merge_sha, files, stage, work, release, merged_by, tree, head_sha, queue, merged_at}}, read only
    python3 -m bifrost.merged <ledger file> rows [--repo OWNER/NAME]     the same as one JSON object; exit 0, 2 = cannot be read (nothing printed)

Two events. MERGED is the engine's move (rules/transitions.json: Ready to Merge -> Merged) and holds what every read of a merge gives: pr, repo,
merge_sha, head_sha, merged_at. So the same merge read again is the same event. MERGE_FACTS is a record and holds what a read may or may not have:
tree (of the merge commit), files (every path the merge changed), merged_by (the login) and queue (the merge queue's draft: {pr, head_sha, head_ref, tree,
conclusion, run_url, run_id}). A later read that knows more is a new record. In a row each of these is the FIRST value that was read: a fact once read
is never replaced by a later read (queue: key by key).
A fact that was not read is null, never a guess: files null is "not read", files [] is "no path changed".
stage ("0" to "7"), work (active, hold, escalated) and release are the ticket's of NOW, from ticket_state.
rows(ledger, repo): only the merges of that repo. With no repo, a PR number that two repos merged is an error (ValueError), never one row over the other.
LIMITS: a merge whose PR names no ticket has no envelope (the collector still has its line). A merge the ledger refused (the ticket is not there, or the
engine has no row for MERGED in the ticket's state) is in `rejected` and has no row, whatever MERGE_FACTS records there are. A merge with no merged_at
is dated by the PR's updated_at, which moves: a second read of it is then refused as the same event with other content, and the first stays.
The same holds for who merged: a read that names no merger gives the move the sender as its actor; a later read that names the merger is refused as the
same event with another actor and listed in `rejected` (the first move stays, with its actor and its outside_pipeline); merged_by in the row is right.
release is in a ticket's state only when its writer keeps it there (the seed does; the gateway's stand-in and the engine gate do not): null otherwise.
The collector gives MERGE_FACTS lines only as Collector(merge_facts=True); bifrost/hourly.py does not ask for them yet.
Nothing here reads GitHub: tree, files and queue are in a line only when the transport read them (pull_request.merge_facts)."""
import datetime
import json
import sqlite3
import sys

from . import collector, dume, sweep

SOURCE = "github"
KINDS = ("MERGED", "MERGE_FACTS")
LATER = collector.READ_LATER


def envelope(line):
    """-> the envelope of a collector line (no seq: it is queued), or None when it cannot be written: not a merge line, no ticket, no PR number, a merge
    sha that is not 40 hex, a time without its offset, or anything else Dum-E would refuse."""
    if not isinstance(line, dict) or line.get("name") not in KINDS or type(line.get("pr")) is not int or line["pr"] < 1:
        return None
    ticket, sha = line.get("ticket"), collector._fact(line.get("merge_sha"), "sha")
    if type(ticket) not in (str, int) or not str(ticket).strip() or not sha or not isinstance(line.get("source_id"), str):
        return None
    try:
        when = datetime.datetime.fromisoformat(line["time"])
        if when.tzinfo is None or "T" not in line["time"]:
            return None
        ts = int(when.timestamp())
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    body = {"kind": line["name"], "pr": line["pr"], "merge_sha": sha, "repo": collector._fact(line.get("repo"), str)}
    if line["name"] == "MERGED":
        body.update(head_sha=collector._fact(line.get("head_sha"), "sha"), merged_at=line["time"])
    else:
        body.update(collector.shaped(line.get("tree"), line.get("files"), line.get("queue"), line.get("merged_by")))
        if all(body[k] is None for k in LATER):
            return None
    env = {"ticket": str(ticket).strip(), "source": SOURCE, "source_id": line["source_id"], "event": body, "actor": str(line.get("actor") or "github"), "role": "Engine", "ts": ts}
    if line["name"] == "MERGED":
        env.update(stage=5, outside_pipeline=bool(line.get("outside_pipeline")))      # the stage is for the P1 stand-in; the engine gate reads the kind
        if body["head_sha"]:
            env["head"] = body["head_sha"]
    try:
        dume.canon(env).encode("utf-8")
    except (ValueError, TypeError):
        return None
    return None if dume.problems(env, numbered=False) else env


def rows(ledger, repo=None):
    """-> the merges of the ledger by PR number (see the module's note). Read only: the ledger file is never made or written."""
    con = sweep.open_read_only(ledger)
    try:
        con.row_factory = sqlite3.Row
        state, out, later = {}, {}, {}
        for r in con.execute("SELECT ticket, stage, work_state, state FROM ticket_state"):
            state[r["ticket"]] = (str(r["stage"]), r["work_state"], (json.loads(r["state"]) or {}).get("release"))
        for r in con.execute("SELECT ticket, kind, body FROM event_log WHERE kind IN ('MERGED', 'MERGE_FACTS') ORDER BY id"):
            body = json.loads(r["body"])
            if type(body.get("pr")) is not int or (repo is not None and body.get("repo") != repo):
                continue                                               # a MERGED event that was not written from a collector line names no PR
            key = (body.get("repo"), body["pr"], body.get("merge_sha"))
            if r["kind"] == "MERGE_FACTS":
                later.setdefault(key, []).append(body)
                continue
            stage, work, release = state.get(r["ticket"], (None, None, None))
            name = str(body["pr"])
            if name in out and (out[name]["repo"], out[name]["merge_sha"]) != key[::2]:
                raise ValueError(f"PR number {name} was merged in more than one repo ({out[name]['repo']}, {body.get('repo')}): name the repo")
            out[name] = dict({k: None for k in LATER}, row=r["ticket"], repo=body.get("repo"), pr=body["pr"], merge_sha=body.get("merge_sha"),
                             head_sha=body.get("head_sha"), merged_at=body.get("merged_at"), stage=stage, work=work, release=release)
        for row in out.values():
            for body in later.get((row["repo"], row["pr"], row["merge_sha"]), []):
                for k in LATER:
                    if k == "queue" and isinstance(row[k], dict) and isinstance(body.get(k), dict):
                        row[k] = {q: v if v is not None else body[k].get(q) for q, v in row[k].items()}
                    elif row[k] is None and body.get(k) is not None:
                        row[k] = body[k]
        return out
    finally:
        con.close()


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if not (len(argv) == 2 or (len(argv) == 4 and argv[2] == "--repo" and argv[3].strip())) or argv[1] != "rows":
        print("usage: python3 -m bifrost.merged <ledger file> rows [--repo OWNER/NAME]", file=sys.stderr)
        return 2
    try:
        text = json.dumps(rows(argv[0], argv[3] if len(argv) == 4 else None), sort_keys=True)
    except Exception as e:      # whatever the ledger file is, the answer is exit 2 and one line, never a traceback
        print(f"{type(e).__name__}: {e}"[:300], file=sys.stderr)
        return 2
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
