"""P12: engine/release/nightly_handover.py (the nightly hand-over: shard_times.txt to a one-file pull request, one Tech Debt - Priority ticket per quarantined test file).
`request` is a fake that records (op, payload) and answers in the real result shape; NO real Dum-E request is ever sent.
Every recorded payload is also run through the REAL validator, dume_queue.validate, with the per-requester allow file switched off (the file lives on the tower, not in the repo).
Run: cd engine && python3 -m unittest tests.test_p12_nightly_handover"""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
for sub in ("release", "tower", ""):
    sys.path.insert(0, str(ROOT / sub) if sub else str(ROOT))
import dume_queue  # noqa: E402
import nightly_handover as nh  # noqa: E402

RUN = 45936741199
BRANCH = "shard-times-%d" % RUN
DEST = os.path.expanduser("~/wo/state/releases") + "/%d" % RUN
BASE = "c" * 40
TIMES = "tests/test_a.py 12.5\ntests/test_b.py 3.0\n"
OLD = {"id": 45000000000, "name": "Tests", "event": "schedule", "status": "completed", "conclusion": "success", "created_at": "2026-11-25T20:00:00Z", "head_branch": "main"}
NEW = {"id": RUN, "name": "Tests", "event": "schedule", "status": "completed", "conclusion": "failure", "created_at": "2026-11-26T20:00:00Z", "head_branch": "main"}
RUNNING = {"id": 46000000000, "name": "Tests", "event": "schedule", "status": "in_progress", "conclusion": None, "created_at": "2026-11-27T20:00:00Z", "head_branch": "main"}
TICKET = {"file": "tests/test_flaky.py", "runs": ["1", "2"], "release": "Tech Debt - Priority", "ledger_release": "none",
          "title": "Flaky test quarantined: tests/test_flaky.py", "body": "tests/test_flaky.py failed and then passed alone in 2 runs (1, 2)."}


class Fake:
    """Records every request. `fail` = {op: (status, error words)}; `artifact` False = the run has no shard-times artifact."""
    def __init__(self, runs=None, artifact=True, prs=(), issues=(), fail=None, complete=True):
        self.calls, self.runs, self.artifact, self.prs, self.issues, self.fail, self.complete = [], [OLD, NEW, RUNNING] if runs is None else runs, artifact, list(prs), list(issues), fail or {}, complete

    def __call__(self, op, payload, target=""):
        self.calls.append((op, dict(payload), target))
        if op in self.fail:
            status, words = self.fail[op]
            return {"status": status, "detail": {"error": words}}
        if op == "run.list":
            return {"status": "done", "detail": {"runs": self.runs}}
        if op == "run.artifact.download":
            if not self.artifact:
                return {"status": "failed", "detail": {"error": "artifact shard-times not found (or expired) on run %d" % payload["run_id"]}}
            return {"status": "done", "detail": {"run_id": payload["run_id"], "dest_dir": payload["dest_dir"], "files": [{"name": "shard_times.txt", "size": len(TIMES)}]}}
        if op == "commit.get":
            return {"status": "done", "detail": {"sha": BASE}}
        if op == "pr.search":
            return {"status": "done", "detail": {"count": len(self.prs), "prs": self.prs}}
        if op == "git.commit.files":
            return {"status": "done", "detail": {"branch": payload["branch"]}}
        if op == "pr.create":
            return {"status": "done", "detail": {"number": 42, "url": "https://example.invalid/pull/42"}}
        if op == "issue.list":
            return {"status": "done", "detail": {"count": len(self.issues), "rows_shown": len(self.issues), "complete": self.complete, "issues": self.issues}}
        if op == "issue.create":
            return {"status": "done", "detail": {"number": 901, "url": "https://example.invalid/issues/901"}}
        if op == "project.item.add":
            return {"status": "done", "detail": {"item_id": "PVTI_item901"}}
        return {"status": "done", "detail": {}}

    def ops(self):
        return [c[0] for c in self.calls]

    def plain(self):
        return [(c[0], c[1]) for c in self.calls]


def files_read(log):
    def read_file(path):
        log.append(path)
        return TIMES
    return read_file


def validated(calls, repo):
    """Each recorded (op, payload, target) through the real dume_queue.validate, the target as the real queue gets it. Returns {op: Invalid text or None}."""
    out = {}
    with mock.patch.object(dume_queue, "allow_reason", return_value=None):
        for op, payload, target in calls:
            try:
                dume_queue.validate(dume_queue.request(op, repo, target, payload, "jarvis"))
                out[op] = None
            except dume_queue.Invalid as e:
                out[op] = str(e)
    return out


def run_a(fake, **kw):
    read = []
    got = nh.shard_times_pr(fake, read_file=files_read(read), write_file=lambda p, t: None, by="x", **kw)
    return got, read


class ShardTimesPr(unittest.TestCase):
    def test_1_the_newest_finished_schedule_run_is_downloaded_and_its_file_goes_to_one_pr(self):
        f = Fake()
        got, read = run_a(f)
        self.assertEqual(f.ops(), ["run.list", "run.artifact.download", "pr.search", "commit.get", "git.commit.files", "pr.create"])
        calls = dict(f.plain())
        self.assertEqual(calls["run.list"], {"workflow": "tests.yml", "branch": "main", "event": "schedule", "status": "completed", "per_page": 10})
        self.assertEqual(calls["run.artifact.download"], {"run_id": RUN, "name": "shard-times", "dest_dir": DEST})
        self.assertEqual(read, [DEST + "/shard_times.txt"])
        self.assertEqual(calls["pr.search"], {"query": BRANCH, "state": "all"})
        self.assertEqual(calls["commit.get"], {"ref": "main"})
        self.assertEqual(calls["git.commit.files"], {"base_sha": BASE, "branch": BRANCH, "message_file": DEST + "/commit-message.txt", "files": {"dev/tools/shard_times.txt": DEST + "/shard_times.txt"}})
        pr = calls["pr.create"]
        self.assertEqual((pr["head"], pr["base"]), (BRANCH, "main"))
        self.assertIn(str(RUN), pr["title"] + pr["body"])
        self.assertNotIn("@", pr["title"] + pr["body"])
        # the red nightly still counts (measured times), and its conclusion is recorded
        self.assertEqual((got["result"], got["run_id"], got["branch"], got["conclusion"], got["pr"]), ("done", RUN, BRANCH, "failure", 42))
        self.assertEqual(got["sent"], f.ops())

    def test_2_every_payload_passes_the_real_validator(self):
        f = Fake()
        run_a(f)
        got = validated(f.calls, "code")
        self.assertEqual(got, {op: None for op in f.ops()}, got)
        commit = dict(f.plain())["git.commit.files"]
        self.assertEqual(commit["base_sha"], BASE)                              # the head of main from commit.get
        self.assertTrue(commit["message_file"].startswith(DEST + "/") and commit["files"] == {"dev/tools/shard_times.txt": DEST + "/shard_times.txt"})

    def test_3_no_shard_times_artifact_or_no_finished_run_is_not_run_and_writes_nothing(self):
        f = Fake(artifact=False)
        got, read = run_a(f)
        self.assertEqual(f.ops(), ["run.list", "run.artifact.download"])
        self.assertEqual((got["result"], read), ("not run", []))
        self.assertIn("shard-times", got["why"])
        f = Fake(runs=[RUNNING])
        got, _ = run_a(f)
        self.assertEqual((got["result"], f.ops()), ("not run", ["run.list"]))

    def test_4_a_pr_for_that_run_already_open_or_merged_is_a_noop(self):
        f = Fake(prs=[{"number": 40, "title": "%s: refresh dev/tools/shard_times.txt" % BRANCH, "state": "closed"}])
        got, _ = run_a(f)
        self.assertEqual(f.ops(), ["run.list", "run.artifact.download", "pr.search"])
        self.assertEqual((got["result"], got["pr"]), ("noop", 40))

    def test_5_a_failed_download_or_commit_is_reported_with_its_words_and_nothing_after_it_is_sent(self):
        f = Fake(fail={"run.artifact.download": ("failed", "HTTP 500 server error")})
        got, _ = run_a(f)
        self.assertEqual((got["result"], got["why"], f.ops()), ("failed", "HTTP 500 server error", ["run.list", "run.artifact.download"]))
        f = Fake(fail={"git.commit.files": ("conflict", "refs/heads/%s already exists" % BRANCH)})
        got, _ = run_a(f)
        self.assertEqual(f.ops()[-1], "git.commit.files")
        self.assertNotIn("pr.create", f.ops())
        self.assertEqual(got["result"], "failed")
        self.assertIn("already exists", got["why"])


class FlakyTickets(unittest.TestCase):
    def test_6_one_new_ticket_is_created_and_put_on_the_board_and_one_already_open_is_skipped(self):
        f = Fake()
        got = nh.file_flaky_tickets(f, [TICKET], by="x")
        self.assertEqual(f.ops(), ["issue.list", "issue.create", "project.item.add", "project.field.set"])
        calls = dict(f.plain())
        self.assertEqual(calls["issue.list"], {"state": "open"})
        self.assertEqual(calls["issue.create"], {"title": TICKET["title"], "body": TICKET["body"]})
        self.assertEqual(calls["project.item.add"], {"project": 3})
        self.assertEqual(calls["project.field.set"], {"project": 3, "item_id": "PVTI_item901", "field": "Release", "value": "Tech Debt - Priority"})
        self.assertEqual([(c[0], c[2]) for c in f.calls if c[0].startswith("project.")], [("project.item.add", 901), ("project.field.set", 901)])
        self.assertEqual(got, {"filed": [{"title": TICKET["title"], "number": 901, "item_id": "PVTI_item901"}], "already": [], "failed": []})
        self.assertTrue(all(why is None for why in validated(f.calls, "plan").values()), validated(f.calls, "plan"))
        g = Fake(issues=[{"number": 7, "title": TICKET["title"], "state": "open"}])
        got = nh.file_flaky_tickets(g, [TICKET], by="x")
        self.assertEqual(g.ops(), ["issue.list"])                              # nothing created
        self.assertEqual((got["filed"], got["failed"], [a["number"] for a in got["already"]]), ([], [], [7]))


class RealWrapper(unittest.TestCase):
    def test_7_the_real_request_wrapper_sends_the_third_argument_as_the_target(self):
        import dume_steps
        sent = []
        fake = mock.Mock(send=lambda op, repo, target, payload, requester, key, reason="", wait=90: sent.append((op, repo, target, payload, key)) or {"status": "done"})
        with mock.patch.dict(sys.modules, {"dume_client": fake}):
            req = dume_steps.dume_request("jarvis", repo="plan")
            req("project.item.add", {"project": 3}, 901)
            req("project.item.add", {"project": 3}, 902)
            req("commit.get", {"ref": "main"})
        self.assertEqual([(s[0], s[1], s[2], s[3]) for s in sent], [("project.item.add", "plan", 901, {"project": 3}), ("project.item.add", "plan", 902, {"project": 3}), ("commit.get", "plan", "", {"ref": "main"})])
        self.assertNotEqual(sent[0][4], sent[1][4])                              # another issue is another request key


if __name__ == "__main__":
    unittest.main()
