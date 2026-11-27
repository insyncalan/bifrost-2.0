"""P8 slice 2c: the real steps object for cut_run.run_cut (tag, mac_zip, draft, check_assets, publish) over Dum-E operations.
Every GitHub fact goes through the injected `request(op, payload) -> result dict` (keys: status done|noop|failed|conflict, detail, error), so this file sends nothing itself;
dume_request() is the thin real wrapper over dume_client.send. Tag: commit.get then git.ref.create (an existing tag on the same sha is accepted, on another sha refused).
Mac zip: run.list for the "Release build" run of the tag, success and the zip present in assets_dir, else None. Draft: release.create_draft then release.asset_upload per asset.
Asset check: cut_plan.check_assets exit code. Publish: only if a publish op is in dume_queue.OPS, as a full release.
LIMIT: dume_queue.OPS on main has release.publish (payload tag + prerelease=false; publishes an existing DRAFT as a full release) and run.artifact.download (one run artifact unpacked on the tower),
but this file uses neither the artifact op nor any download: the Mac zip must already be on the tower in assets_dir (run.list only says the build succeeded). Publish raises NotCovered only when a caller passes an ops list without release.publish.
git.ref.create exists (tags, never main). The tests use a fake request only: no real Dum-E request is exercised."""
import hashlib
import json
import re
import os

PUBLISH_OP = "release.publish"


class NotCovered(Exception):
    """A Dum-E operation this step needs does not exist."""


def _why(res):
    """The words of a failed result: the consumer puts them in detail.error."""
    return str(((res or {}).get("detail") or {}).get("error") or (res or {}).get("error") or "")


def _ok(res):
    return (res or {}).get("status") in ("done", "noop")


def _ops(ops):
    if ops is not None:
        return ops
    import dume_queue
    return dume_queue.OPS


class DumeSteps:
    def __init__(self, request, repo="code", by="jarvis", ops=None, assets_dir="", notes_file="", check=None, is_file=os.path.isfile, workflow_name="Release build"):
        self.request, self.repo, self.by, self.ops = request, repo, by, ops
        self.assets_dir, self.notes_file, self.is_file, self.workflow_name = assets_dir, notes_file, is_file, workflow_name
        self.check = check

    def _need(self, op):
        if op not in _ops(self.ops):
            raise NotCovered("Dum-E has no %s operation (dume_queue.OPS)" % op)

    def _send(self, op, payload):
        self._need(op)
        return self.request(op, payload) or {}

    def tag(self, sha, tag):
        self._need("git.ref.create")
        res = self.request("commit.get", {"ref": tag}) or {}
        if _ok(res):
            have = (res.get("detail") or {}).get("sha")
            if have == sha:
                return
            raise RuntimeError("tag %s exists on %s, not on %s: refused" % (tag, have, sha))
        if not re.search(r"HTTP (404|422)|not returned", _why(res)):       # GitHub: 404, or 422 "No commit found" = no such tag; anything else is unknown
            raise RuntimeError("commit.get %s gave %s: not checked" % (tag, res.get("status")))
        made = self.request("git.ref.create", {"ref": "refs/tags/" + tag, "sha": sha}) or {}
        if not _ok(made):
            raise RuntimeError("git.ref.create %s: %s %s" % (tag, made.get("status"), _why(made)))

    def mac_zip(self, tag):
        name = "clark-%s-mac.zip" % tag.lstrip("v")
        try:
            res = self._send("run.list", {"branch": tag, "event": "push", "status": "completed"})
            runs = (res.get("detail") or {}).get("runs") or []
            ok = _ok(res) and any(r.get("name") == self.workflow_name and r.get("head_branch") == tag and r.get("conclusion") == "success" for r in runs)
            return name if ok and self.is_file(os.path.join(self.assets_dir, name)) else None
        except Exception:
            return None                                         # the Mac never blocks

    def draft(self, tag, assets):
        made = self._send("release.create_draft", {"tag": tag, "title": "clark " + tag.lstrip("v"), "notes_file": self.notes_file.format(tag=tag), "prerelease": False})
        rid = (made.get("detail") or {}).get("release_id")
        if not _ok(made) or not isinstance(rid, int):
            raise RuntimeError("release.create_draft %s: %s %s" % (tag, made.get("status"), _why(made)))
        for a in assets:
            up = self._send("release.asset_upload", {"release_id": rid, "file": os.path.join(self.assets_dir, a), "name": a})
            if not _ok(up):
                raise RuntimeError("release.asset_upload %s: %s %s" % (a, up.get("status"), _why(up)))

    def check_assets(self, tag):
        if self.check is not None:
            return self.check(tag)[0]
        import cut_plan
        return cut_plan.check_assets(tag, {"code": "insyncalan/clark"}.get(self.repo, self.repo))[0]

    def publish(self, tag, prerelease=False):
        if PUBLISH_OP not in _ops(self.ops):
            raise NotCovered("Dum-E has no release publish operation (%s is not in dume_queue.OPS): nothing is published" % PUBLISH_OP)
        if prerelease:
            raise ValueError("a pre-release is never published")
        res = self.request(PUBLISH_OP, {"tag": tag, "prerelease": False}) or {}
        if not _ok(res):
            raise RuntimeError("%s %s: %s %s" % (PUBLISH_OP, tag, res.get("status"), _why(res)))


READ_WORDS = ("get", "list", "search", "checks", "log", "diff", "timeline", "fetch", "download")      # the last word of an op that only reads or fetches


def request_key(op, payload, target="", run_id=""):
    """The idempotency key of one gateway request: op + a hash of the payload (+ the target). The same key gets the same stored answer from the gateway, which is what makes a retry one request.
    A read (and any request that names a rehearsal- tag) also carries the id of this run, so another run asks again: a rehearsal that deletes its tag must not get the first run's answer
    to commit.get back (27-11, rehearsal-3). A write for a real tag keeps its old key: a retry after a partial run must not make a second draft."""
    body = [payload, str(target)] if target else payload   # no target: the key stays what it was
    fresh = bool(run_id) and (op.rsplit(".", 1)[-1] in READ_WORDS or "rehearsal-" in json.dumps(body, sort_keys=True))
    if fresh:
        body = [body, "run:" + str(run_id)]
    return "cut:%s:%s" % (op.replace(".", "-"), hashlib.sha1(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16])


def dume_request(requester, repo="code", wait=90, run_id=None):
    """The real `request` for DumeSteps: one gateway request through dume_client.send (same payload = same key, so a retry is de-duplicated; reads and rehearsal-tag requests are
    keyed per run, see request_key). `run_id` defaults to a new id per call, so each process is one run. NOT called in tests except with a fake dume_client."""
    import dume_client
    import uuid
    run_id = run_id or uuid.uuid4().hex[:12]

    def request(op, payload, target=""):
        # 27-11: the optional third argument is the request TARGET (the issue number of project.item.add / project.field.set); it is part of the key, so the same payload on another issue is another request
        return dume_client.send(op, repo, target, payload, requester, request_key(op, payload, target, run_id), reason="release cut", wait=wait)
    return request
