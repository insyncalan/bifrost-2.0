"""Release cut plan (P8): decides, from a plain-data snapshot, whether to cut a release, at which sha, which rows are Released,
and what to file when the Mac build did not happen. Dry run only: it never tags, builds, files or publishes.

    python3 engine/release/cut_plan.py --snapshot FILE.json [--now ISO] [--cut-now] [--repo PATH]

Snapshot (JSON): {"last_release": {"tag", "sha"}, "next_tag": "v1.2.3",
  "merges": [{"row", "pr", "merge_sha", "files": [paths]}],            merged since the last release
  "main": [{"sha", "mergify": "success" | "failure" | "pending" | null}],   newest first; null = no Mergify combined run
  "mac": {"runner": "on" | "off", "build": "ok" | "failed" | "not_run"}}

Where it runs: the real cut runs where a clark checkout exists (git history for the checks below, and the clark package that
check_release_assets.py imports); this repo alone has neither.

Rules, in this order: (1) the sha is the newest main sha whose "mergify" is exactly "success" (null, pending, failure, a missing key or
any other string is never picked) AND that is on main (`git merge-base --is-ancestor <sha> <main ref>`); a green sha not on main is
skipped and named in the reason; with no such sha the plan says "not checked is not a pass" and there is no cut, "cut now" included.
(2) Then count the user-visible merges at or before that sha (merge sha is an ancestor of it); a scheduled run (12:00 and 00:00
Asia/Dubai, UTC+4) cuts only with at least 5 ("cut now" cuts with fewer). User-visible = a file under src/clark/ that is not a test,
or clark.command. A row is Released only when its merge sha is an ancestor of the tagged sha, it is at stage 5 (a snapshot row with no stage counts as 5) and not on hold; else it stays at stage 5 (listed in `held` when on hold). A row already at stage 6 or 7 is listed in `already_released`, not counted and not set again. A git error is NOT CHECKED: no cut.
The Mac never blocks: a Mac that is off or failed gives a ticket as data. Publish is allowed only after check_release_assets.py --draft
exits 0 on the drafted release.

LIMIT: it trusts the snapshot's "mergify" values (nothing here proves a Mergify run happened); no real Mergify run, GitHub
release or publish is exercised; the on-main and ancestor checks are only as good as the clone given with --repo (its main ref,
default origin/main, must be fetched).
"""
import argparse
import datetime
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cut_ready  # noqa: E402


class GitError(RuntimeError):
    """git could not answer (exit other than 0 or 1: a bad repository, an unknown sha). That is NOT CHECKED, never "not an ancestor"."""

MIN_VISIBLE = 5
MAIN_REF = "origin/main"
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


def releasable(m):
    """A merge can be set Released only when its row is Merged (stage 5, or no stage given) and not on hold; a row already Released (stage 6, old 7) is not set again."""
    return m.get("work", "active") != "hold" and m.get("stage", "5") == "5"


def newest_green(main, on_main):
    """(sha, skipped): the newest sha with mergify exactly "success" for which on_main(sha) is true (list is newest first),
    and the green shas passed over because they are not on main. sha is None when there is none."""
    skipped = []
    for c in main:
        if c.get("mergify") == "success":
            if on_main(c["sha"]):
                return c["sha"], skipped
            skipped.append(c["sha"])
    return None, skipped


def mac_ticket(mac, tag):
    """The ticket to file when the Mac zip was not built (data only), else None."""
    if mac.get("runner") == "on" and mac.get("build") == "ok":
        return None
    why = "the Mac runner was off" if mac.get("runner") != "on" else "the Mac build %s" % str(mac.get("build")).replace("_", " ")
    return {"release": "Tech Debt - Priority", "ledger_release": "none",
            "title": "Mac zip not built for %s: not run" % tag,
            "body": "Release %s was published without clark-%s-mac.zip: %s. The Mac zip was not built and the Mac checks were not run. "
                    "Mac never blocks a release; build and check it by hand." % (tag, tag.lstrip("v"), why)}


def make_plan(snapshot, now, cut_now, is_ancestor, main_ref=MAIN_REF):
    """The plan dict. `now` is an ISO time; `is_ancestor(sha, other_sha)` answers the git question (also asked as
    is_ancestor(sha, main_ref) for "is the sha on main")."""
    moment = datetime.datetime.fromisoformat(now)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    local = moment.astimezone(DUBAI)
    merges = snapshot["merges"]
    plan = {"already_released": [], "held": [], "cut": False, "reason": "", "mode": "cut_now" if cut_now else "scheduled", "dubai_time": local.strftime("%Y-%m-%d %H:%M"),
            "user_visible": 0, "tag": snapshot["next_tag"], "sha": None, "released": [], "stays_5": [], "mac_ticket": None,
            "steps": {"publish": "no cut"}}
    try:
        sha, skipped = newest_green(snapshot["main"], lambda c: is_ancestor(c, main_ref))
    except GitError as e:
        plan["reason"] = "NOT CHECKED: git could not say which shas are on main (%s): no cut" % e
        return plan
    off = "".join("; green %s is not on main, not picked" % c for c in skipped)
    if sha is None:
        plan["reason"] = "no Mergify-green sha on main (a sha with no Mergify run is not green; not checked is not a pass)%s: no cut" % off
        return plan
    try:
        before = [m for m in merges if is_ancestor(m["merge_sha"], sha) and releasable(m)]
        already = [m["row"] for m in merges if m.get("stage") in ("6", "7")]
    except GitError as e:
        plan["reason"] = "NOT CHECKED: git could not answer an ancestor question (%s): no cut" % e
        return plan
    plan["already_released"], plan["held"] = already, [m["row"] for m in merges if m.get("work") == "hold"]
    n = plan["user_visible"] = sum(1 for m in before if user_visible(m.get("files", [])))
    if n < MIN_VISIBLE and not cut_now:
        plan["reason"] = "%d user-visible merges at or before %s since %s, need %d%s: no cut" % (n, sha, snapshot["last_release"]["tag"], MIN_VISIBLE, off)
        return plan
    ready = plan["ready_gate"] = cut_ready.gate(snapshot, sha)      # two distinct leads READY on this sha, no open epic (P8-17, P8-18); "cut now" does not skip it
    if not ready["ok"]:
        plan["reason"] = "%s%s" % (ready["reason"], off)
        return plan
    plan.update(cut=True, sha=sha, reason="%d user-visible merges at or before %s, cut at %s%s" % (n, sha, sha, off))
    for m in merges:
        if m["row"] in already:
            continue
        (plan["released"] if m in before else plan["stays_5"]).append(m["row"])
    plan["mac_ticket"] = mac_ticket(snapshot.get("mac", {}), snapshot["next_tag"])
    plan["steps"]["publish"] = "after the asset check exits 0"
    return plan


def git_is_ancestor(repo):
    """A real is_ancestor(merge_sha, tag_sha): `git merge-base --is-ancestor` in the clone at `repo`."""
    def check(merge_sha, tag_sha):
        run = subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", merge_sha, tag_sha], capture_output=True, text=True)
        if run.returncode not in (0, 1):
            raise GitError("git exit %d: %s" % (run.returncode, (run.stderr or "").strip()[:200]))
        return run.returncode == 0
    return check


def check_assets(tag, repo, env=None):
    """Run check_release_assets.py --draft for one tag (the release is still a draft at this point); returns (exit code, its output). `env` is added to the environment (tests give a stub gh)."""
    run = subprocess.run([sys.executable, CHECK_ASSETS, "--draft", "--repo", repo, tag], capture_output=True, text=True,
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
    ap.add_argument("--main-ref", default=MAIN_REF, help="ref that means main in the clone (default %s)" % MAIN_REF)
    ap.add_argument("--cut-now", action="store_true")
    ap.add_argument("--repo", help="git clone used for the on-main and ancestor checks")
    a = ap.parse_args(argv)
    with open(a.snapshot, encoding="utf-8") as f:
        snapshot = json.load(f)
    if a.repo:
        ancestor = git_is_ancestor(a.repo)
    else:
        def ancestor(*_):
            raise SystemExit("--repo PATH is needed to check which rows are in the tag")
    print(json.dumps(make_plan(snapshot, a.now, a.cut_now, ancestor, a.main_ref), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
