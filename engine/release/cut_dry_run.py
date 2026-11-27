"""P8 real-cut dry run: ONE command that walks the P8 done list without touching GitHub.

    python3 engine/release/cut_dry_run.py --snapshot FILE.json --repo CLONE [--now ISO] [--cut-now] [--main-ref REF] [--mac-zip]

It makes the plan (cut_plan.make_plan, real git ancestor checks in CLONE), runs cut_run.run_cut with DumeSteps over a DRY recorder
(each op and payload it WOULD send is recorded, nothing is sent; the recorder answers as a healthy Dum-E would), then asks
cut_run.release_events about every merge in the snapshot against the planned sha.
Output, one JSON document: {plan, would_send, log, published_in_dry_run, released, stays, mac_ticket, notes}.
Exit 0 when it ran (cut or no cut), 2 when it could not run (bad snapshot, bad clone, git could not answer).
--mac-zip: the recorder answers run.list with one successful "Release build" run and the zip as present; without it the Mac is off (no run, no zip).
The asset check is NOT run: no draft exists in a dry run. It is logged "not run (dry run)" and counted as exit 0 ONLY here.

LIMIT: this file imports neither the Dum-E client nor the queue and never calls the real request function, so it cannot send anything;
it does not prove Dum-E has the ops (release.publish and run.artifact.download are in dume_queue.OPS on main, but nothing here calls them), that GitHub accepts them, or that a real draft passes
check_release_assets.py; "mergify" values are trusted from the snapshot."""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cut_plan  # noqa: E402
import cut_run  # noqa: E402
import dume_steps  # noqa: E402

PUBLISH_OP = dume_steps.PUBLISH_OP
OPS = ["commit.get", "git.ref.create", "run.list", "release.create_draft", "release.asset_upload", PUBLISH_OP]
NOT_RUN = "not run (dry run)"


def recorder(sent, tag, mac_zip):
    """A `request(op, payload)` that sends nothing: it records (op, payload) in `sent` and answers as a healthy Dum-E would."""
    def request(op, payload):
        sent.append({"op": op, "payload": dict(payload)})
        if op == "commit.get":
            return {"status": "failed", "detail": {"error": "HTTP 404 Not Found", "kind": "not_found"}}     # no such tag yet: it is created
        if op == "run.list":
            runs = [{"id": 1, "name": "Release build", "head_branch": tag, "status": "completed", "conclusion": "success"}] if mac_zip else []
            return {"status": "done", "detail": {"runs": runs}}
        if op == "release.create_draft":
            return {"status": "done", "detail": {"release_id": 1, "tag": tag, "draft": True}}
        return {"status": "done", "detail": {}}
    return request


def dry_run(snapshot, repo, now, cut_now=False, main_ref=cut_plan.MAIN_REF, mac_zip=False):
    ancestor = cut_plan.git_is_ancestor(repo)
    plan = cut_plan.make_plan(snapshot, now, cut_now, ancestor, main_ref)
    sent = []
    steps = dume_steps.DumeSteps(recorder(sent, plan["tag"], mac_zip), ops=OPS, by="dry-run", assets_dir="dry-run-assets",
                                 notes_file="dry-run-notes/{tag}.md", check=lambda tag: (0, NOT_RUN), is_file=lambda p: mac_zip)
    run = cut_run.run_cut(plan, steps)
    log = [{**e, "result": NOT_RUN, "why": "no draft exists in a dry run; counted as exit 0 only here"} if e["step"] == "check_assets" and e["result"] == "pass" else e
           for e in run["log"]]
    released, stays = [], []
    if run["published"]:
        rows = [{"ticket": m["row"], "merge_sha": m["merge_sha"]} for m in snapshot["merges"] if m["row"] not in plan["already_released"]]
        for e in cut_run.release_events(rows, plan["sha"], ancestor):
            (released if e["type"] == "RELEASE_CHECK_PASSED" and e["ticket"] in plan["released"] else stays).append(e["ticket"])
    notes = ["DRY RUN: nothing was sent; the would_send list is what a real cut would ask Dum-E to do."]
    if plan["cut"]:
        notes.append("The asset check was NOT run (no draft exists in a dry run); it is counted as exit 0 only inside this dry run.")
    else:
        notes.append("No cut: %s" % plan["reason"])
    if run["published"] and not mac_zip:
        notes.append("Mac off: no zip in the draft; the Tech Debt - Priority ticket is data in mac_ticket, not filed.")
    return {"plan": plan, "would_send": sent, "log": log, "published_in_dry_run": run["published"], "released": released, "stays": stays,
            "mac_ticket": run["mac_ticket"], "notes": notes}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Dry-run release cut: plan, steps and Released check; sends nothing.")
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--now")
    ap.add_argument("--cut-now", action="store_true")
    ap.add_argument("--main-ref", default=cut_plan.MAIN_REF)
    ap.add_argument("--mac-zip", action="store_true")
    a = ap.parse_args(argv)
    import datetime
    now = a.now or datetime.datetime.now(datetime.timezone.utc).isoformat()
    try:
        with open(a.snapshot, encoding="utf-8") as f:
            snapshot = json.load(f)
        out = dry_run(snapshot, a.repo, now, a.cut_now, a.main_ref, a.mac_zip)
    except (OSError, ValueError, KeyError, TypeError, cut_plan.GitError) as e:
        print("dry run could not run: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 2
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
