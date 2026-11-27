"""P8 scheduled cut: ONE command for the 12:00 and 00:00 (Asia/Dubai) run: last release -> snapshot from the ledger -> plan -> live cut.

    python3 release/cut_scheduled.py --ledger LEDGER.db --repo OWNER/NAME --clone CLONE --assets-dir DIR --notes-file FILE [--requester NAME] [--cut-now] [--publish]
                                     [--now ISO] [--out RESULT.json] [--last-tag T --last-sha S --last-date D] [--main-ref REF]

Nothing new is decided here: the last release is cut_snapshot.last_release_from_request (unless the three --last-* flags are given: then no request for it),
the snapshot is cut_snapshot.snapshot_from_ledger, the "at least 5 user-visible merges" rule stays in cut_plan.make_plan (run inside cut_live.live_cut),
and the exit code is cut_live.exit_for. SAFE BY DEFAULT: stops before publish; --publish is the only way release.publish is sent.
The real Dum-E client is built on the first request only, so a run that sends none (no cut, --last-* given) never touches it.
Result JSON (--out, written only when the snapshot was built): {"sources", "counts": {merges, user_visible, green}, "last_release", "decision": {cut, reason, mode, tag, sha, user_visible},
"log", "events", "published", "mac_ticket", "notes_file", "exit"}. One summary line on stdout. Exit 2 with nothing else done when the snapshot cannot be built.
LIMIT: --main-ref (default origin/main) must be fetched in --clone by the caller; the snapshot's Mac state is always "not run" (cut_live reads the Mac run itself).
"""
import argparse
import datetime
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]            # release/ for its siblings, engine/ for the bifrost package (the ledger read)
import cut_live  # noqa: E402
import cut_plan  # noqa: E402
import cut_snapshot  # noqa: E402


def main(argv=None, request=None, check=None):
    ap = argparse.ArgumentParser(description="Scheduled release cut: ledger -> snapshot -> plan -> live cut; stops before publish unless --publish.")
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--repo", required=True, help="OWNER/NAME: the repo whose merges are read from the ledger")
    ap.add_argument("--clone", required=True, help="a clone of it (the git checks of cut_plan)")
    ap.add_argument("--assets-dir", required=True)
    ap.add_argument("--notes-file", required=True)
    ap.add_argument("--requester", default="jarvis")
    ap.add_argument("--cut-now", action="store_true")
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--now")
    ap.add_argument("--out")
    ap.add_argument("--epics", help="EPICS.json: [{epic, parts: [{row, merged: true|false}]}] (no file: the epics are not checked and nothing is cut)")
    ap.add_argument("--last-tag")
    ap.add_argument("--last-sha")
    ap.add_argument("--last-date")
    ap.add_argument("--next-tag", help="the release tag to cut (vX.Y.Z, above the last release); default: the last tag with the patch number plus one")
    ap.add_argument("--rehearsal-tag", help="a rehearsal cut: tag rehearsal-<n> (never a v* name, never with --publish or --next-tag); stops before publish")
    ap.add_argument("--main-ref", default=cut_plan.MAIN_REF)
    a = ap.parse_args(argv)
    now = a.now or datetime.datetime.now(datetime.timezone.utc).isoformat()
    flags = [a.last_tag, a.last_sha, a.last_date]
    if any(flags) and not all(flags):
        print("cut not run: --last-tag, --last-sha and --last-date go together", file=sys.stderr)
        return 2
    real = []

    def send(op, payload, target=""):                       # the real client, built on the first request only
        if request is not None:
            return request(op, payload, target)
        if not real:
            import dume_steps
            real.append(dume_steps.dume_request(a.requester))
        return real[0](op, payload, target)
    try:
        if all(flags):
            last, reads = {"tag": a.last_tag, "sha": a.last_sha, "date": a.last_date}, []
        else:
            last, reads = cut_snapshot.last_release_from_request(send)
        if a.rehearsal_tag is not None:
            if a.publish or a.next_tag is not None:
                raise cut_snapshot.SnapshotError("--rehearsal-tag never goes with --publish or --next-tag")
            cut_snapshot.check_rehearsal_tag(a.rehearsal_tag)
        elif a.next_tag is not None:
            cut_snapshot.check_next_tag(a.next_tag, last["tag"])
        snap = cut_snapshot.snapshot_from_ledger(a.ledger, last, a.repo, next_tag=a.rehearsal_tag or a.next_tag, now=now,
                                                epics=json.load(open(a.epics)) if a.epics else None)
        snap["sources"] += reads
    except (OSError, ValueError, cut_snapshot.SnapshotError) as e:
        print("cut not run, snapshot not built: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 2
    try:
        res = cut_live.live_cut(send, snap, a.clone, now, a.cut_now, a.publish, a.assets_dir, a.notes_file, a.requester, check, None, a.main_ref)
    except Exception as e:
        print("cut not checked: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 2
    code, plan = cut_live.exit_for(res), res["plan"]
    out = {"sources": snap["sources"], "limits": snap["limits"], "last_release": snap["last_release"],
           "counts": {"merges": len(snap["merges"]), "user_visible": plan["user_visible"], "green": sum(1 for c in snap["main"] if c.get("mergify") == "success")},
           "decision": {k: plan[k] for k in ("cut", "reason", "mode", "tag", "sha", "user_visible")},
           "log": res["log"], "events": res["events"], "published": res["published"], "mac_ticket": res["mac_ticket"], "notes_file": res["notes_file"], "exit": code}
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=2)
    failed = [e["step"] for e in res["log"] if e["result"] in ("fail", "not checked")]
    print("cut: %s %s (%d merges, %d user-visible)%s%s; published %s; exit %d" % ("yes" if plan["cut"] else "no", plan["tag"], out["counts"]["merges"], plan["user_visible"],
          "" if plan["cut"] else ": " + plan["reason"], "; problem at " + ", ".join(failed) if failed else "", "yes" if res["published"] else "no", code))
    return code


if __name__ == "__main__":
    sys.exit(main())
