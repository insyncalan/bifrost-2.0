"""Release cut plan (P8): decides, from a plain-data snapshot, whether to cut a release, at which sha, which rows are Released,
and what to file when the Mac build did not happen. Dry run only: it never tags, builds, files or publishes.

    python3 engine/release/cut_plan.py --snapshot FILE.json [--now ISO] [--cut-now] [--repo PATH]

Snapshot (JSON): {"last_release": {"tag", "sha"}, "next_tag": "v1.2.3",
  "merges": [{"row", "pr", "merge_sha", "files": [paths]}],            merged since the last release
  "main": [{"sha", "mergify": "success" | "failure" | "pending" | null}],   newest first; null = no Mergify combined run
  "mac": {"runner": "on" | "off", "build": "ok" | "failed" | "not_run"}}

Rules: a scheduled run (12:00 and 00:00 Asia/Dubai, UTC+4) cuts only with at least 5 user-visible merges ("cut now" cuts with fewer).
User-visible = a file under src/clark/ that is not a test, or clark.command. The sha is the newest main sha with a green Mergify run;
no run counts as not green. A row is Released only when its merge sha is an ancestor of the tagged sha, else it stays at stage 5.
The Mac never blocks: a Mac that is off or failed gives a ticket as data. Publish is allowed only after check_release_assets.py exits 0.

LIMIT: it trusts the snapshot (nothing here proves a Mergify run happened or a sha is on main); no real Mergify run, GitHub
release or publish is exercised; the ancestor check is only as good as the clone given with --repo.
"""
import argparse
import datetime
import json
import os
import subprocess
import sys

MIN_VISIBLE = 5
HERE = os.path.dirname(os.path.abspath(__file__))
CHECK_ASSETS = os.path.join(HERE, "check_release_assets.py")
DUBAI = datetime.timezone(datetime.timedelta(hours=4))


def user_visible(files):
    """True when a merge changes a non-test file under src/clark/, or clark.command."""
    for f in files:
        parts = f.split("/")
        if f == "clark.command" or (f.startswith("src/clark/") and "tests" not in parts and not parts[-1].startswith("test_")):
            return True
    return False


def newest_green(main):
    """The newest main sha whose Mergify combined run succeeded (list is newest first); None when there is none."""
    for c in main:
        if c.get("mergify") == "success":
            return c["sha"]
    return None


def mac_ticket(mac, tag):
    """The ticket to file when the Mac zip was not built (data only), else None."""
    if mac.get("runner") == "on" and mac.get("build") == "ok":
        return None
    why = "the Mac runner was off" if mac.get("runner") != "on" else "the Mac build %s" % str(mac.get("build")).replace("_", " ")
    return {"release": "Tech Debt - Priority", "ledger_release": "none",
            "title": "Mac zip not built for %s: not run" % tag,
            "body": "Release %s was published without clark-%s-mac.zip: %s. The Mac zip was not built and the Mac checks were not run. "
                    "Mac never blocks a release; build and check it by hand." % (tag, tag.lstrip("v"), why)}


def make_plan(snapshot, now, cut_now, is_ancestor):
    """The plan dict. `now` is an ISO time; `is_ancestor(merge_sha, tag_sha)` answers the git question."""
    moment = datetime.datetime.fromisoformat(now)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    local = moment.astimezone(DUBAI)
    merges = snapshot["merges"]
    n = sum(1 for m in merges if user_visible(m.get("files", [])))
    plan = {"cut": False, "reason": "", "mode": "cut_now" if cut_now else "scheduled", "dubai_time": local.strftime("%Y-%m-%d %H:%M"),
            "user_visible": n, "tag": snapshot["next_tag"], "sha": None, "released": [], "stays_5": [], "mac_ticket": None,
            "steps": {"publish": "no cut"}}
    if n < MIN_VISIBLE and not cut_now:
        plan["reason"] = "%d user-visible merges since %s, need %d: no cut" % (n, snapshot["last_release"]["tag"], MIN_VISIBLE)
        return plan
    sha = newest_green(snapshot["main"])
    if sha is None:
        plan["reason"] = "no Mergify-green sha on main (a sha with no Mergify run is not green; not checked is not a pass): no cut"
        return plan
    plan.update(cut=True, sha=sha, reason="%d user-visible merges, cut at %s" % (n, sha))
    for m in merges:
        (plan["released"] if is_ancestor(m["merge_sha"], sha) else plan["stays_5"]).append(m["row"])
    plan["mac_ticket"] = mac_ticket(snapshot.get("mac", {}), snapshot["next_tag"])
    plan["steps"]["publish"] = "after the asset check exits 0"
    return plan


def git_is_ancestor(repo):
    """A real is_ancestor(merge_sha, tag_sha): `git merge-base --is-ancestor` in the clone at `repo`."""
    def check(merge_sha, tag_sha):
        return subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", merge_sha, tag_sha], capture_output=True).returncode == 0
    return check


def check_assets(tag, repo, env=None):
    """Run check_release_assets.py for one tag; returns (exit code, its output). `env` is added to the environment (tests give a stub gh)."""
    run = subprocess.run([sys.executable, CHECK_ASSETS, "--repo", repo, tag], capture_output=True, text=True,
                         env={**os.environ, **(env or {})})
    return run.returncode, run.stdout + run.stderr


def with_asset_check(plan, exit_code):
    """The plan with the publish step set from the asset check: allowed only on exit 0."""
    out = {**plan, "steps": {**plan["steps"]}}
    out["steps"]["publish"] = "allowed" if exit_code == 0 else "blocked: check_release_assets.py exit %d" % exit_code
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Dry-run release cut plan (never tags or publishes).")
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--now", default=datetime.datetime.now(datetime.timezone.utc).isoformat())
    ap.add_argument("--cut-now", action="store_true")
    ap.add_argument("--repo", help="git clone used for the ancestor check")
    a = ap.parse_args(argv)
    with open(a.snapshot, encoding="utf-8") as f:
        snapshot = json.load(f)
    if a.repo:
        ancestor = git_is_ancestor(a.repo)
    else:
        def ancestor(*_):
            raise SystemExit("--repo PATH is needed to check which rows are in the tag")
    print(json.dumps(make_plan(snapshot, a.now, a.cut_now, ancestor), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
