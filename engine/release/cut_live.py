"""P8 live cut glue: run a release cut through ONE injected `request(op, payload, target="")` (the real one is dume_steps.dume_request).

    python3 engine/release/cut_live.py --snapshot FILE.json --repo CLONE --assets-dir DIR --notes-file PATH --requester NAME [--now ISO] [--cut-now] [--publish] [--main-ref REF]

live_cut(request, snapshot, repo_clone, now, cut_now=False, publish=False, assets_dir, notes_file, by, check=None, is_ancestor=None, main_ref=...)
-> {"plan", "log" (run_cut's log), "events" (cut_run.release_events), "published", "mac_ticket", "reason", "notes_file"}.

SAFE BY DEFAULT: publish=False stops after the asset check on the draft. The steps are DumeSteps with one override: publish() raises StopBeforePublish, and
that one log entry is rewritten from run_cut's "not checked" to "not run" / "stop before publish". Why this way: run_cut stays untouched (its asset-check gate
still decides before any publish call), the stop is named and visible in the log, and no ops list is faked (leaving the op out would read as "Dum-E cannot publish").
Only publish=True sends release.publish, and run_cut sends it only after the asset check exits 0.
No cut: nothing is sent (not even a read); "reason" is the plan's reason.

Release text digest: check_release_assets.py wants a 64-hex SHA-256 in the release TEXT (its DIGEST pattern: any standalone 64-hex; when GitHub gives the zip's
digest it must equal it) and the zip exists only after the tag. Dum-E's release.create_draft reads payload.notes_file from the tower (absolute path, file must
exist, at most 200000 bytes; dume_queue.path_ok / dume_consumer.NOTES_MAX). So before the draft a file next to the assets, release-notes-<tag>.md, is written =
the notes file's text + the line "To check the download is whole, run `shasum -a 256 <zip>` and compare the result with: <digest>", and that file is the draft's
notes_file. The original notes file is never changed.
No zip (Mac job off, red, still running, or the download failed): the draft WAITS (ruling 27-11): the tag is made (its push starts the Mac build), nothing is drafted,
the log says draft "not run" / "waiting for the Mac zip", exit 1. A later run finds the tag on the same sha, fetches the zip and goes on. No release without a download.

Exit: 0 published, stopped before publish with the asset check at 0, or no cut; 1 a step failed, the asset check is non-zero, or the draft waits for the zip; 2 not checked (a step raised,
git error, unreadable snapshot).

Mac zip fetch (live path only; DumeSteps.mac_zip is unchanged and still only looks in assets_dir): LiveSteps.mac_zip finds the completed, successful "Release build" run of
the tag (run.list) and sends run.artifact.download {run_id, name "release-<tag>", dest_dir = assets_dir}; the validator needs assets_dir to be dume_queue.ARTIFACT_ROOT
(~/wo/state/releases) or inside it on the tower. It lives here, not on DumeSteps, so the existing steps and their tests keep their meaning. If clark-<ver>-mac.zip.sha256
is present and its digest differs from the SHA-256 of the zip bytes, the draft step raises before sending anything: "not checked", nothing drafted, nothing published.

LIMITS: the caller decides how long to wait for the Mac job before running the cut: no run, a run still in progress or failed, or a failed download is Mac "not run", with no wait loop here. It writes NO ledger event: "events" is data only (RELEASE_CHECK_PASSED / RELEASE_CHECK_FAILED, and only after a publish); the ledger's one writer must
apply them. Held rows and rows not at stage 5 get no event even when inside the tag (the plan keeps them at 5). It is only as good as the steps it drives:
no real Dum-E request, no real asset check is exercised by the tests. A retry after a partial run relies on DumeSteps (existing tag on the same sha accepted,
existing draft = noop)."""
import argparse
import datetime
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cut_plan  # noqa: E402
import cut_run  # noqa: E402
import dume_steps  # noqa: E402

DIGEST_LINE = "To check the download is whole, run `shasum -a 256 %s` and compare the result with: %s"


class WaitForZip(Exception):
    """Raised by the draft step when there is no Mac zip: logged "not run", nothing drafted. The asset check asks every release for the zip, so a draft without it could never be published."""


class StopBeforePublish(Exception):
    """Raised by the publish step when publish was not asked for: logged "not run", never sent."""


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


class LiveSteps(dume_steps.DumeSteps):
    def __init__(self, *a, publish=False, **kw):
        super().__init__(*a, **kw)
        self.do_publish, self.notes_used = publish, None

    def mac_zip(self, tag):
        """The Mac zip, fetched: the successful "Release build" run of the tag (run.list), then run.artifact.download {run_id, name release-<tag>, dest_dir assets_dir}.
        No run, a run not completed or not successful, a failed answer or a missing file = None ("not run"); nothing waits."""
        name = "clark-%s-mac.zip" % tag.lstrip("v")
        if tag.startswith("rehearsal-"):                        # a rehearsal tag starts no Mac build: the zip is the one put in the assets folder by hand, or none
            return name if self.is_file(os.path.join(self.assets_dir, name)) else None
        try:
            res = self._send("run.list", {"branch": tag, "event": "push", "status": "completed"})
            runs = (res.get("detail") or {}).get("runs") or []
            ok = [r for r in runs if r.get("name") == self.workflow_name and r.get("head_branch") == tag and r.get("status") == "completed" and r.get("conclusion") == "success"
                  and isinstance(r.get("id"), int) and not isinstance(r.get("id"), bool)]
            if not (dume_steps._ok(res) and ok):
                return None
            got = self._send("run.artifact.download", {"run_id": ok[0]["id"], "name": "release-" + tag, "dest_dir": self.assets_dir})
            return name if dume_steps._ok(got) and self.is_file(os.path.join(self.assets_dir, name)) else None
        except Exception:
            return None                                         # the Mac never blocks

    def draft(self, tag, assets):
        src = self.notes_file.format(tag=tag)
        with open(src, encoding="utf-8") as f:
            text = f.read()
        zips = [a for a in assets if a.endswith("-mac.zip")]
        if not zips:
            raise WaitForZip("waiting for the Mac zip")
        if zips:
            digest = _sha256(os.path.join(self.assets_dir, zips[0]))
            side = os.path.join(self.assets_dir, zips[0] + ".sha256")
            if os.path.isfile(side):                              # the build's own digest: a mismatch stops here, before anything is drafted
                with open(side, encoding="utf-8") as f:
                    theirs = f.read().split()[:1]
                if theirs != [digest]:
                    raise ValueError("%s.sha256 says %s but the zip's bytes hash to %s: nothing drafted" % (zips[0], theirs[0] if theirs else "nothing", digest))
            text = text.rstrip("\n") + "\n\n" + DIGEST_LINE % (zips[0], digest) + "\n"
        out = os.path.join(self.assets_dir, "release-notes-%s.md" % tag)
        with open(out, "w", encoding="utf-8") as f:
            f.write(text)
        self.notes_used, keep = out, self.notes_file
        self.notes_file = out.replace("{", "{{").replace("}", "}}")      # draft() formats {tag}: keep braces in a path literal
        try:
            super().draft(tag, assets)
        finally:
            self.notes_file = keep

    def publish(self, tag, prerelease=False):
        if not self.do_publish:
            raise StopBeforePublish("publish was not asked for")
        super().publish(tag, prerelease)


def live_cut(request, snapshot, repo_clone, now, cut_now=False, publish=False, assets_dir="", notes_file="", by="requester", check=None, is_ancestor=None, main_ref=cut_plan.MAIN_REF):
    ancestor = is_ancestor or cut_plan.git_is_ancestor(repo_clone)
    plan = cut_plan.make_plan(snapshot, now, cut_now, ancestor, main_ref)
    out = {"plan": plan, "log": [], "events": [], "published": False, "mac_ticket": plan.get("mac_ticket"), "reason": plan["reason"], "notes_file": None}
    if not plan["cut"]:
        return out
    steps = LiveSteps(request, by=by, assets_dir=assets_dir, notes_file=notes_file, check=check, publish=publish)
    run = cut_run.run_cut(plan, steps)
    named = {("publish", "StopBeforePublish"): "stop before publish", ("draft", "WaitForZip"): "waiting for the Mac zip"}      # the two named stops are "not run", not "not checked"
    out["log"] = [{"step": e["step"], "result": "not run", "why": named[(e["step"], e["why"].split(":")[0])]} if (e["step"], e["why"].split(":")[0]) in named else e for e in run["log"]]
    out["published"], out["notes_file"] = run["published"], steps.notes_used
    out["mac_ticket"] = run["mac_ticket"]                      # from what the run did, not the snapshot before it (#173)
    if run["published"]:
        rows = [{"ticket": m["row"], "merge_sha": m["merge_sha"]} for m in snapshot["merges"] if m["row"] in plan["released"] or m["row"] in plan["stays_5"]]
        held = set(plan["held"])
        for ev in cut_run.release_events([r for r in rows if r["ticket"] not in held], plan["sha"], ancestor):
            if ev["ticket"] in plan["released"] or ev["type"] == "RELEASE_CHECK_FAILED":     # a stays-5 row inside the tag (not stage 5) gets no event
                out["events"].append(ev)
    return out


def exit_for(res):
    """2 when anything was not checked, 1 when a step failed or the draft waits for the Mac zip, else 0."""
    results = [e["result"] for e in res["log"]]
    if "not checked" in results or res["reason"].startswith("NOT CHECKED"):
        return 2
    waits = any(e["step"] == "draft" and e["result"] == "not run" for e in res["log"])
    return 1 if "fail" in results or waits else 0


def main(argv=None, request=None, check=None):
    ap = argparse.ArgumentParser(description="Run a release cut through Dum-E; stops before publish unless --publish.")
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--assets-dir", required=True)
    ap.add_argument("--notes-file", required=True)
    ap.add_argument("--requester", required=True)
    ap.add_argument("--now")
    ap.add_argument("--cut-now", action="store_true")
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--main-ref", default=cut_plan.MAIN_REF)
    a = ap.parse_args(argv)
    now = a.now or datetime.datetime.now(datetime.timezone.utc).isoformat()
    try:
        with open(a.snapshot, encoding="utf-8") as f:
            snapshot = json.load(f)
        if request is None:
            request = dume_steps.dume_request(a.requester)       # the real client: imported here only
        res = live_cut(request, snapshot, a.repo, now, a.cut_now, a.publish, a.assets_dir, a.notes_file, a.requester, check, None, a.main_ref)
    except Exception as e:
        print("cut not checked: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 2
    print(json.dumps(res, indent=2))
    return exit_for(res)


if __name__ == "__main__":
    sys.exit(main())
