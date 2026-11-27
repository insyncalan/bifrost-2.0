"""P7-07: the entry point for FEATURE_CHANGE_NEEDED (design, "Ready to Merge - Rework lane"): the specialist reports that the fix needs a real feature change.
  python3 -m bifrost.feature_change_cmd ROW --by ROLE --reason TEXT --db LEDGER [--head SHA] [--apply]
Calls rework.feature_change_needed. Dry run is the default and writes nothing; with --apply the FEATURE_CHANGE_NEEDED envelope is put in the outbox of the ledger file
(dume.queue_out, as the sweep does); the replay takes it in and the engine holds the row (T23). The alert line (to the lead and the owner) is printed.
Exit: 0 done, dry run or already queued; 1 refused (nothing written); 2 ledger not readable (NOT CHECKED, nothing written)."""
import hashlib
import sys
import time

from . import dume, rework, sweep

REPORTERS = ("Merge specialist", "delegate")      # design: the merge specialist reports; "delegate" (its backup) is a string chosen here, not a ledger role: OPEN QUESTION which role signs
DECIDER_ROLES = ("lead", "owner")                 # who is told, and who decides; they do not report to themselves
VALUED = ("--by", "--reason", "--db", "--head")


def run(argv, now=None):
    """-> (exit code, [lines])."""
    try:
        plain, o = sweep.options(argv, VALUED, flags=("--apply",))
    except ValueError as e:
        return 1, ["REFUSED: %s" % e]
    if len(plain) != 1 or not plain[0].isdigit():
        return 1, ["REFUSED: feature-change takes the row number (digits) first"]
    row, by, why, head = plain[0], o.get("--by", ""), (o.get("--reason") or "").strip(), o.get("--head")
    if by not in REPORTERS:
        return 1, ["REFUSED: --by must be a role word, one of: %s" % ", ".join(REPORTERS)]
    if not why:
        return 1, ["REFUSED: --reason must say why the fix needs a feature change"]
    if head is not None and not dume._SHA.fullmatch(head):
        return 1, ["REFUSED: --head must be a full sha (40 hex)"]
    if not o.get("--db"):
        return 1, ["REFUSED: --db FILE is required"]
    try:
        con = sweep.open_read_only(o["--db"])
        try:
            st = con.execute("SELECT stage, sub_state FROM ticket_state WHERE ticket = ?", (row,)).fetchone()
        finally:
            con.close()
    except Exception as e:  # noqa: BLE001  (no file, not a ledger: said, nothing written, the file is not made)
        return 2, ["ledger could not be read, NOT CHECKED (%s)" % str(e)[:120]]
    if st is None:
        return 1, ["REFUSED: row %s is not in the ledger" % row]
    if (st[0], st[1]) != (4, "rework"):
        return 1, ["REFUSED: row %s is not in Ready to Merge - Rework (stage %s, %s)" % (row, st[0], st[1])]
    ev, alert = rework.feature_change_needed(row, head, why)
    line = "row %s FEATURE_CHANGE_NEEDED by %s: hold; alert to the %s: %s" % (row, by, " and the ".join(DECIDER_ROLES), why)
    if "--apply" not in o:
        return 0, ["DRY RUN " + line + ". Nothing written; add --apply to queue."]
    ts = int(now or time.time())
    body = {"kind": ev["type"], "why": ev["why"], "reported_by": by}
    if head:
        body["head_sha"] = head
    env = {"ticket": row, "source": "feature-change", "source_id": "%s-%s-%s" % (row, (head or "nohead")[:8], hashlib.sha256(why.encode()).hexdigest()[:10]),
           "event": body, "actor": "dume-bot", "role": "Merge specialist", "ts": ts}
    if head:
        env["head"] = head
    try:
        answer = dume.queue_out(o["--db"], env, ts)
    except ValueError as e:
        return 1, ["REFUSED: %s" % e]
    if answer == "rejected":
        return 1, ["REFUSED: the outbox already holds this report with other content"]
    return 0, [("OK " if answer == "queued" else "OK already queued: ") + line + " (queued for the replay)"]


def main(argv=None, now=None):
    code, lines = run(list(sys.argv[1:] if argv is None else argv), now)
    for x in lines:
        print(x)
    return code


if __name__ == "__main__":
    sys.exit(main())
