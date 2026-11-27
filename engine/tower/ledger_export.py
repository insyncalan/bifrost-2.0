#!/usr/bin/env python3
"""ledger_export.py (Bifrost 2.0, P8 B6): a READ-ONLY exporter of the NEW ledger into the shape of the OLD `ledger.py list --json` output, with the OLD stage numbers, so the tower's /live/ page
and the feed, which read that file, stay unchanged. Standard library only; no network. The ledger is opened read-only (views_build._load -> readapi.open_readonly) and is never written.
Output: {"at", "names", "stage0_name", "rows": [...]}, the top-level keys of the live `ledger.py list --json` (ledger.py:175): at (int, epoch seconds of the export; --now N sets it), names (the 8 old stage names, names[stage-1]),
stage0_name ("Ticket review"); rows sorted by row number, sorted keys, one row per ticket whose id is all digits, each row with exactly the old keys: row (int), stage (int, old number), release (text; the old
ledger's word "none" when the ticket names no release), owner (text; "" when none or "not known"), hold (the hold reason while work_state is hold, else ""), pr (as the events name it, else null),
title (text), src ("bifrost-ledger"), ts (ticket_state.since). title, owner, release and pr are taken as views_build.build_release takes them (views_build._facts).
A ticket id that is not all digits is skipped and counted on stderr. Written as a temp file in the target folder, then renamed.
LIMIT: every row carries gate0 and gh {issue_state, pr_state, tag} as the live `list --json` has them (ledger.py:169: from the stored old row's gate0 and gh_state), but the new ledger holds neither, so they are written as null (not read, never a guessed open/merged); a reader that needs the GitHub state must not take null as closed or open. On the tower, ~/wo/web/bifrost_feed.py:179 drops stage-0 rows whose gh.issue_state is closed and :247 groups stage 7 by gh, and views_check.py:37/72 read gh_state.issue_state (Jarvis 27-11 18:18): with null they show as open and ungrouped, so the B6 switch stays blocked until gh is derivable or the feed handles null. The seed does not take an old row outside work with release "none",
so the export has fewer rows than the old file (535 against 719 on 27-11): those rows are not in the new ledger at all.
LIMIT: old 5 (Reads passed) and old 6 (Merge ready) are ONE new stage (4 Ready to Merge); it comes back as 6. An old 4 (In reads) is also seeded as new 4 with no Rework sub-state, so it too comes back as 6 (a KNOWN LOSS: the seed keeps no trace of it; the 717-row old file of 27-11 has 0 rows at old 4 and 0 at old 5, 4 at old 6). The old ledger has no "Reverted after release": it is old 8 with that text as the hold
(unless the ticket has a hold of its own). Old 0 to 3 come back as they are; new stage 4 in sub-state Rework is old 4 In reads (only a ticket the engine put into Rework, never a seeded one).
Run: python3 tower/ledger_export.py --db LEDGER.db --out FILE.json [--now EPOCH]    Exit 0 written, 2 NOT CHECKED (ledger unreadable or bad arguments; nothing written)."""
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import views_build  # noqa: E402

SRC = "bifrost-ledger"
REVERTED = "Reverted after release"
# NEW stage (rules/transitions.json numbering) -> OLD stage (common.OLD_STAGE_NAMES), the inverse of the seed:
STAGE_OLD = {
    0: 0,    # Backlog            -> 0 Ticket review
    1: 1,    # Ready for Build    -> 1 Not started
    2: 2,    # Build              -> 2 Building
    3: 3,    # QA                 -> 3 PR open
    4: 6,    # Ready to Merge     -> 6 Merge ready (in sub-state Rework: 4 In reads, see old_stage)
    5: 7,    # Merged             -> 7 Merged
    6: 8,    # Released           -> 8 Released
    7: 8,    # Reverted after release -> 8 Released, with the hold text REVERTED (the old ledger has no such stage)
}
REWORK_OLD = 4   # 4 In reads


def old_stage(stage, sub_state):
    if stage == 4 and str(sub_state or "").lower() == "rework":
        return REWORK_OLD
    return STAGE_OLD[stage]


def _pr(v):
    return int(v) if isinstance(v, (int, str)) and not isinstance(v, bool) and str(v).isascii() and str(v).isdigit() and int(v) else None


def export(db):
    """-> (rows sorted by row number, skipped count). Raises views_build.NotChecked when the ledger cannot be read."""
    states, by = views_build._load(db)
    rows, skipped = [], 0
    for s in states:
        t = str(s["ticket"])
        if not (t.isascii() and t.isdigit()) or s["stage"] not in STAGE_OLD:
            skipped += 1
            continue
        f = views_build._facts(by.get(s["ticket"], []))
        hold = ""
        if s["work_state"] == "hold":
            hold = str((s["state"].get("hold") or {}).get("reason") or "hold")
        if not hold and s["stage"] == 7:
            hold = REVERTED
        owner = f.get("owner") or ""
        rows.append(dict(row=int(t), stage=old_stage(s["stage"], s["sub_state"]), release=str(f.get("release") or "none"), owner="" if owner == views_build.NOT_KNOWN else str(owner),
                         hold=hold, pr=_pr(f.get("pr")), title=str(f.get("title") or "")[:100], src=SRC, ts=int(s["since"]),
                         gate0=None, gh={"issue_state": None, "pr_state": None, "tag": None}))
    rows.sort(key=lambda r: r["row"])
    return rows, skipped


STAGE0_NAME = "Ticket review"
NAMES = ["Not started", "Building", "PR open", "In reads", "Reads passed", "Merge ready", "Merged", "Released"]   # the live list's names: names[stage - 1] for old stages 1 to 8


def write(path, rows, at):
    d = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".ledger_export-", suffix=".tmp", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf8") as f:
            json.dump({"at": at, "names": NAMES, "stage0_name": STAGE0_NAME, "rows": rows}, f, sort_keys=True, ensure_ascii=False, indent=1)
            f.write("\n")
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    db = a[a.index("--db") + 1] if "--db" in a and a.index("--db") + 1 < len(a) else None
    out = a[a.index("--out") + 1] if "--out" in a and a.index("--out") + 1 < len(a) else None
    if not db or not out:
        print("NOT CHECKED: usage: ledger_export.py --db LEDGER.db --out FILE.json [--now EPOCH]")
        return 2
    at = int(time.time())
    if "--now" in a:
        v = a[a.index("--now") + 1] if a.index("--now") + 1 < len(a) else ""
        if not (v.isascii() and v.isdigit() and len(v) <= 12 and 1e9 < int(v) <= time.time() + 86400):
            print("NOT CHECKED: --now needs an epoch in seconds: nothing written")
            return 2
        at = int(v)
    try:
        rows, skipped = export(db)
        write(out, rows, at)
    except (views_build.NotChecked, OSError) as e:
        print("NOT CHECKED: %s: nothing written" % str(e)[:160])
        return 2
    if skipped:
        print("ledger_export: %d ticket(s) skipped (id not all digits or stage unknown)" % skipped, file=sys.stderr)
    print("ledger_export: %d rows written to %s" % (len(rows), out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
