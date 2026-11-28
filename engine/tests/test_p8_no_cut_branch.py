"""P8-04 (plan: "the newest main sha green in a Mergify combined run (no cut branch, no second run, no candidate tags)"): the negative half, pinned.
The cut tags the newest main sha whose mergify value is exactly "success", once, and nothing else is made: no branch, no candidate/rc tag, no re-run of a run.
LIMIT: unit tests on plain-data snapshots and a recording stub of `request` (the same shapes as tests.test_p8_cut_live); this is not a live cut and no real Mergify run,
Dum-E request or GitHub call is exercised. "No second run" is pinned as: the plan has no run/re-run field or step, cut_live sends no op that starts or re-runs a run
(its only run ops are the reads run.list and run.artifact.download), and a non-"success" sha is skipped, never re-run. It does NOT prove what the Mergify queue itself does.
Run: cd engine && python3 -W ignore -m unittest tests.test_p8_no_cut_branch"""
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "release"))
sys.path.insert(0, str(ROOT / "tower"))
import cut_live  # noqa: E402
import cut_plan  # noqa: E402

NOON = "2026-11-27T12:00:00+04:00"
GREEN = "g" * 8
PLAN_KEYS = ["already_released", "cut", "dubai_time", "held", "mac_ticket", "mode", "ready_gate", "reason", "released", "sha", "stays_5", "steps", "tag", "user_visible"]
NO_CUT_KEYS = sorted(set(PLAN_KEYS) - {"ready_gate"})
LOG_STEPS = ["tag", "mac_zip", "draft", "check_assets", "publish"]
CUT_OPS = ["commit.get", "git.ref.create", "run.list", "run.artifact.download", "release.create_draft", "release.asset_upload", "release.publish"]
FORBIDDEN = re.compile(r"branch|candidate|rc|rerun|re_run|dispatch|refs/heads|pr\.create|git\.commit", re.I)


def snap(main):
    merges = [{"row": "r%d" % i, "pr": i, "merge_sha": "m%d" % i, "files": ["src/clark/app.py"]} for i in range(5)]
    ready = [{"lead": l, "sha": c["sha"], "evidence": "ran the suite on the sha", "ready": True} for c in main for l in ("lead-a", "lead-b")]
    return {"last_release": {"tag": "v1.0.0", "sha": "old"}, "next_tag": "v1.0.1", "merges": merges, "main": main,
            "mac": {"runner": "on", "build": "ok"}, "ready": ready, "epics": []}


def plan_of(main, cut_now=False):
    return cut_plan.make_plan(snap(main), NOON, cut_now, lambda a, b: True)


class Stub:
    """records every (op, payload, target); answers like the consumer (commit.get 404 = no tag yet)."""
    def __init__(self):
        self.sent = []

    def __call__(self, op, payload, target=""):
        self.sent.append((op, dict(payload), target))
        if op == "commit.get":
            return {"status": "failed", "detail": {"error": "HTTP 404 Not Found"}}
        if op == "run.list":
            runs = [{"id": 11, "name": "Release build", "head_branch": "v1.0.1", "status": "completed", "conclusion": "success"}]
            return {"status": "done", "detail": {"runs": runs}}
        if op == "run.artifact.download":
            Path(payload["dest_dir"], "clark-1.0.1-mac.zip").write_bytes(b"PK-fake")
            return {"status": "done", "detail": {"run_id": payload["run_id"]}}
        if op == "release.create_draft":
            return {"status": "done", "detail": {"release_id": 7}}
        return {"status": "done", "detail": {}}

    def ops(self):
        return [o for o, _, _ in self.sent]


def live(main, publish=True, cut_now=False):
    stub = Stub()
    with tempfile.TemporaryDirectory() as d:
        notes = Path(d, "notes.md")
        notes.write_text("notes\n")
        Path(d, "assets").mkdir()
        res = cut_live.live_cut(stub, snap(main), "/nonexistent", NOON, cut_now=cut_now, publish=publish, assets_dir=str(Path(d, "assets")), notes_file=str(notes),
                                check=lambda tag: (0, "ok"), is_ancestor=lambda a, b: True)
    return stub, res


class NoCutBranch(unittest.TestCase):
    def test_1_the_plan_has_exactly_these_keys_and_steps_no_branch_tag_or_run_field(self):
        p = plan_of([{"sha": GREEN, "mergify": "success"}])
        self.assertTrue(p["cut"], p["reason"])
        self.assertEqual(sorted(p), PLAN_KEYS)
        self.assertEqual(list(p["steps"]), ["publish"])
        self.assertEqual(p["steps"], {"publish": "after the asset check exits 0"})
        self.assertEqual((p["tag"], p["sha"]), ("v1.0.1", GREEN))                  # one tag, on the one newest green main sha
        self.assertIsInstance(p["tag"], str)
        no = plan_of([{"sha": "x", "mergify": "pending"}])
        self.assertEqual((no["cut"], sorted(no), no["steps"]), (False, NO_CUT_KEYS, {"publish": "no cut"}))
        self.assertIsNone(no["sha"])
        self.assertEqual(sorted(cut_plan.with_asset_check(p, 0)), PLAN_KEYS)

    def test_2_cut_live_sends_exactly_one_final_tag_and_no_branch_or_candidate_tag(self):
        stub, res = live([{"sha": GREEN, "mergify": "success"}])
        self.assertTrue(res["published"], res["log"])
        self.assertEqual([e["step"] for e in res["log"]], LOG_STEPS)
        self.assertEqual(stub.ops(), CUT_OPS)                                       # the exact allowed op list, in order
        refs = [(o, p, t) for o, p, t in stub.sent if o == "git.ref.create"]
        self.assertEqual(refs, [("git.ref.create", {"ref": "refs/tags/v1.0.1", "sha": GREEN}, "")])      # ONE creation: the final tag on the green sha
        self.assertEqual([p["ref"] for _, p, _ in refs if not p["ref"].startswith("refs/tags/")], [])    # no branch ref
        for op, payload, _ in stub.sent:
            self.assertNotRegex(op, r"branch|rerun|re_run|dispatch|pr\.create|git\.commit")
            self.assertNotIn("refs/heads", str(payload))
        tags = [p.get("tag") or p.get("ref", "").split("/")[-1] for _, p, _ in stub.sent if p.get("tag") or p.get("ref")]
        self.assertEqual(set(tags), {"v1.0.1"})                                     # every tag named is the final one: no -rc, no candidate
        self.assertEqual(stub.ops().count("release.publish"), 1)

    def test_3_the_stop_before_publish_run_sends_the_same_ops_minus_publish(self):
        stub, res = live([{"sha": GREEN, "mergify": "success"}], publish=False)
        self.assertEqual(stub.ops(), CUT_OPS[:-1])
        self.assertEqual(stub.ops().count("git.ref.create"), 1)

    def test_4_a_main_sha_whose_mergify_is_not_exactly_success_is_skipped_and_never_re_run(self):
        for bad in ("pending", "failure", None, "Success", "success ", " success", "SUCCESS", "passed", "", True):
            main = [{"sha": "newer", "mergify": bad}, {"sha": GREEN, "mergify": "success"}]
            p = plan_of(main)
            self.assertEqual((p["sha"], p["cut"]), (GREEN, True), repr(bad))        # skipped: the next exact "success" is cut
            stub, res = live(main)
            self.assertEqual(stub.ops(), CUT_OPS, repr(bad))
            self.assertEqual(stub.sent[1][1]["sha"], GREEN, repr(bad))
            self.assertNotIn("newer", str(stub.sent), repr(bad))                    # never tagged, never asked about, never re-run
            only = [{"sha": "newer", "mergify": bad}]
            stub, res = live(only, cut_now=True)
            self.assertEqual((res["plan"]["cut"], res["plan"]["sha"], stub.sent, res["log"]), (False, None, [], []), repr(bad))   # nothing sent: no re-run either
            self.assertIn("no Mergify-green sha", res["reason"], repr(bad))
        missing = plan_of([{"sha": "nokey"}], cut_now=True)
        self.assertEqual((missing["cut"], missing["sha"]), (False, None))

    def test_5_the_newest_success_is_chosen_even_when_an_older_one_is_also_success(self):
        main = [{"sha": "bad", "mergify": "pending"}, {"sha": "newest", "mergify": "success"}, {"sha": "older", "mergify": "success"}]
        self.assertEqual(plan_of(main)["sha"], "newest")
        stub, _ = live(main)
        self.assertEqual(stub.sent[1], ("git.ref.create", {"ref": "refs/tags/v1.0.1", "sha": "newest"}, ""))
        self.assertEqual(sum(1 for o in stub.ops() if o == "git.ref.create"), 1)    # not also a tag on the older green sha

    def test_6_the_plan_has_no_run_step_and_no_second_run_op_exists_in_the_cut(self):
        p = plan_of([{"sha": GREEN, "mergify": "success"}])
        for k in list(p) + list(p["steps"]):
            self.assertNotRegex(k, r"branch|candidate|rc|rerun|re_run|run_again|second")
        stub, _ = live([{"sha": GREEN, "mergify": "success"}])
        runs = [(o, p) for o, p, _ in stub.sent if o.startswith("run.")]
        self.assertEqual([o for o, _ in runs], ["run.list", "run.artifact.download"])
        self.assertEqual(runs[0][1], {"branch": "v1.0.1", "event": "push", "status": "completed"})
        self.assertEqual((runs[1][1]["run_id"], runs[1][1]["name"]), (11, "release-v1.0.1"))
        self.assertEqual([o for o, _ in runs if o not in ("run.list", "run.artifact.download")], [])     # only reads of the tag's own Mac build, nothing starts or re-runs a run

    def test_7_no_release_source_has_the_words_candidate_or_cut_branch(self):
        files = sorted((ROOT / "release").glob("*.py"))
        self.assertIn("cut_live.py", [f.name for f in files])
        checked = [f for f in files if not f.name.startswith("test_")]
        hits = [(f.name, i + 1) for f in checked for i, line in enumerate(f.read_text(encoding="utf-8").splitlines())
                if re.search(r"candidate|cut[ _-]?branch", line, re.I)]
        self.assertEqual(hits, [])
        # the cut path (not nightly_handover.py, which opens its own shard-times branch and is not a cut) never names a branch write, a pr, or a rc tag
        cut_path = [f for f in checked if f.name.startswith("cut_") or f.name == "dume_steps.py"]
        self.assertEqual(sorted(f.name for f in cut_path), ["cut_dry_run.py", "cut_live.py", "cut_plan.py", "cut_ready.py", "cut_run.py", "cut_scheduled.py", "cut_snapshot.py", "dume_steps.py"])
        for f in cut_path:
            text = f.read_text(encoding="utf-8")
            for word in ("refs/heads", "git.commit.files", "pr.create", "branch.create", "-rc", "rc1"):
                self.assertFalse(word in text, "%s has %s" % (f.name, word))


if __name__ == "__main__":
    unittest.main()
