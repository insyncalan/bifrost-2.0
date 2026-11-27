"""P8 slice 2c: engine/release/dume_steps.py (the real cut steps over Dum-E operations).
`request` is a fake that records (op, payload); NO real Dum-E request is ever sent. Test 4: with the real dume_queue.OPS the cut publishes a full release.
Run: cd engine && python3 -m unittest tests.test_p8_dume_steps"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for sub in ("release", "tower", ""):
    sys.path.insert(0, str(ROOT / sub) if sub else str(ROOT))
import cut_run  # noqa: E402
import dume_steps  # noqa: E402
import dume_queue  # noqa: E402

S, OTHER = "a" * 40, "b" * 40
TAG = "v1.4.0"
PLAN = {"cut": True, "sha": S, "tag": TAG, "mac_ticket": None}
ZIP = "clark-1.4.0-mac.zip"
ALL_OPS = list(dume_queue.OPS) + ["release.publish"]
NOT_FOUND = {"status": "failed", "detail": {"error": "HTTP 404 Not Found", "kind": "not_found"}}   # the consumer's real shape: the words are in detail.error


class Fake:
    """Records every request; `tag_at` is the sha the tag already points at (None = no tag); `runs` is the run.list answer."""
    def __init__(self, tag_at=None, runs=None):
        self.calls, self.tag_at = [], tag_at
        self.runs = [{"id": 7, "name": "Release build", "head_branch": TAG, "head_sha": S, "status": "completed", "conclusion": "success"}] if runs is None else runs

    def __call__(self, op, payload):
        self.calls.append((op, dict(payload)))
        if op == "commit.get":
            return {"status": "done", "detail": {"sha": self.tag_at}} if self.tag_at else NOT_FOUND
        if op == "run.list":
            return {"status": "done", "detail": {"runs": self.runs}}
        if op == "release.create_draft":
            return {"status": "done", "detail": {"release_id": 99, "tag": TAG, "draft": True}}
        return {"status": "done", "detail": {}}

    def ops(self):
        return [c[0] for c in self.calls]


def steps(fake, ops=None, check=0):
    return dume_steps.DumeSteps(fake, ops=ALL_OPS if ops is None else ops, by="x", assets_dir="/t/assets", notes_file="/t/notes/{tag}.md",
                                check=lambda tag: (check, ""), is_file=lambda p: True)


class DumeSteps(unittest.TestCase):
    def test_1_the_full_cut_walks_every_step_through_the_right_ops(self):
        f = Fake()
        got = cut_run.run_cut(PLAN, steps(f))
        self.assertEqual(f.ops(), ["commit.get", "git.ref.create", "run.list", "release.create_draft", "release.asset_upload", "release.publish"])
        calls = dict((c[0], c[1]) for c in f.calls)
        self.assertEqual(calls["commit.get"], {"ref": TAG})
        self.assertEqual(calls["git.ref.create"], {"ref": "refs/tags/" + TAG, "sha": S})
        self.assertEqual(calls["release.create_draft"], {"tag": TAG, "title": "clark 1.4.0", "notes_file": "/t/notes/v1.4.0.md", "prerelease": False})
        self.assertEqual(calls["release.asset_upload"], {"release_id": 99, "file": "/t/assets/" + ZIP, "name": ZIP})
        self.assertEqual(calls["release.publish"], {"tag": TAG, "prerelease": False})
        self.assertTrue(got["published"])
        self.assertEqual([x["result"] for x in got["log"]], ["pass"] * 5)

    def test_2_a_tag_on_another_sha_is_refused_and_the_same_sha_is_accepted(self):
        f = Fake(tag_at=OTHER)
        got = cut_run.run_cut(PLAN, steps(f))
        self.assertEqual(f.ops(), ["commit.get"])                         # nothing after the refusal is requested
        self.assertEqual((got["published"], got["log"][0]["result"]), (False, "not checked"))
        f = Fake(tag_at=S)
        steps(f).tag(S, TAG)
        self.assertEqual(f.ops(), ["commit.get"])                         # accepted, no ref created

    def test_6_a_missing_tag_answered_422_is_created_and_any_other_failure_is_not_checked(self):
        """Found in the read of c3e4660: GitHub answers 422 (no commit found) for a ref that does not exist, not only 404.
        The consumer puts the words of a failure in detail.error (dume_consumer.execute); that is where they are read."""
        class Answer(Fake):
            def __init__(self, error):
                super().__init__()
                self.error = error

            def __call__(self, op, payload):
                r = super().__call__(op, payload)
                return {"status": "failed", "detail": {"error": self.error}} if op == "commit.get" else r
        missing = Answer("HTTP 422 No commit found for SHA: v1.4.0")
        steps(missing).tag(S, TAG)
        self.assertEqual(missing.ops(), ["commit.get", "git.ref.create"])
        broken = Answer("HTTP 500 server error")
        with self.assertRaises(RuntimeError):
            steps(broken).tag(S, TAG)
        self.assertEqual(broken.ops(), ["commit.get"])

    def test_3_no_mac_run_or_a_failed_one_gives_no_zip_and_the_draft_still_happens(self):
        for runs in ([], [{"id": 7, "name": "Release build", "head_branch": TAG, "head_sha": S, "status": "completed", "conclusion": "failure"}]):
            f = Fake(tag_at=S, runs=runs)
            st = steps(f)
            self.assertIsNone(st.mac_zip(TAG))
            st.draft(TAG, [])
            self.assertEqual(f.ops(), ["run.list", "release.create_draft"])

    def test_4_with_the_real_ops_the_cut_publishes_a_full_release_and_refuses_a_pre_release(self):
        """Changed on purpose 27-11: dume_queue.OPS now has release.publish (it had none), so the real op list publishes."""
        self.assertIn("release.publish", dume_queue.OPS)
        f = Fake(tag_at=S)
        st = dume_steps.DumeSteps(f, by="x", assets_dir="/t", notes_file="/n/{tag}.md", check=lambda t: (0, ""), is_file=lambda p: True)
        got = cut_run.run_cut(PLAN, st)
        self.assertTrue(got["published"])
        self.assertEqual((got["log"][-1]["step"], got["log"][-1]["result"]), ("publish", "pass"))
        self.assertEqual(f.calls[-1], ("release.publish", {"tag": TAG, "prerelease": False}))
        before = len(f.calls)
        with self.assertRaises(Exception):
            st.publish(TAG, prerelease=True)
        self.assertEqual(len(f.calls), before)
        with self.assertRaises(dume_steps.NotCovered):                       # an op list without the publish op still cannot publish
            dume_steps.DumeSteps(f, ops=[o for o in dume_queue.OPS if o != "release.publish"], by="x").publish(TAG)

    def test_5_a_failed_asset_check_never_requests_publish(self):
        f = Fake(tag_at=S)
        got = cut_run.run_cut(PLAN, steps(f, check=1))
        self.assertNotIn("release.publish", f.ops())
        self.assertEqual((got["published"], got["log"][-1]["result"]), (False, "fail"))


if __name__ == "__main__":
    unittest.main()
