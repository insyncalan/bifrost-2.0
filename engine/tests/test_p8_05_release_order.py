"""P8-05: the release cut runs tag, Mac zip (never blocks), draft, asset check, publish (full release) in exactly this order.
Entry point: cut_run.run_cut(plan, steps) (engine/release/cut_run.py). Two layers, both fully stubbed (no network, no git, no gh, no Mac, no Dum-E):
  A. a recording steps object whose asset check works like the real one (every expected asset must be in the draft, else a non-zero exit);
  B. the real DumeSteps over a fake request, so the order of the GitHub operations is pinned as well.
Every order assert is an assertEqual on the WHOLE ordered call list.
NOTE: this is the bare cut_run/DumeSteps layer (ops order with a fake request), NOT the live gate: the live layer LiveSteps stops at WaitForZip before any draft (test_p8_cut_live.py:155, P8-15 / D9).
Tests 11-13 (DumeSteps) and 6/7/12 are this bare layer. Plan P8-15 says the draft WAITS (nothing drafted) without the zip: the LIVE layer stops BEFORE the draft; on the bare layer the draft is made and the asset check then refuses publish, which test 12 pins.
Run: cd engine && python3 -m unittest tests.test_p8_05_release_order"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for sub in ("release", "tower", ""):
    sys.path.insert(0, str(ROOT / sub) if sub else str(ROOT))
import cut_run  # noqa: E402
import dume_steps  # noqa: E402

S = "a" * 40
TAG = "v1.4.0"
ZIP = "clark-1.4.0-mac.zip"
PLAN = {"cut": True, "sha": S, "tag": TAG, "mac_ticket": None, "released": ["r1"], "stays_5": []}


class Recorder:
    """Records every call in one ordered list. `expected` = the assets the asset check asks for; `mac` = what the zip step returns;
    `boom` = the step that raises. The asset check exits 0 only when every expected asset is in the draft (non-zero otherwise)."""
    def __init__(self, expected=(ZIP,), mac=ZIP, boom=None):
        self.calls, self.expected, self.mac, self.boom, self.drafted = [], tuple(expected), mac, boom, None

    def _do(self, *call):
        self.calls.append(call)
        if self.boom == call[0]:
            raise RuntimeError(call[0] + " broke")

    def tag(self, sha, tag):
        self._do("tag", sha, tag)

    def mac_zip(self, tag):
        self._do("mac_zip", tag)
        return self.mac

    def draft(self, tag, assets):
        self.drafted = list(assets)
        self._do("draft", tag, tuple(assets))

    def check_assets(self, tag):
        missing = [a for a in self.expected if a not in (self.drafted or [])]
        self._do("check_assets", tag)
        return 1 if missing else 0

    def publish(self, tag, prerelease=False):
        self._do("publish", tag, prerelease)


class TestReleaseOrder(unittest.TestCase):
    def test_1_full_run_calls_the_steps_in_exactly_this_order(self):
        st = Recorder()
        got = cut_run.run_cut(PLAN, st)
        self.assertEqual(st.calls, [("tag", S, TAG), ("mac_zip", TAG), ("draft", TAG, (ZIP,)), ("check_assets", TAG), ("publish", TAG, False)])
        self.assertEqual([(e["step"], e["result"]) for e in got["log"]],
                         [("tag", "pass"), ("mac_zip", "pass"), ("draft", "pass"), ("check_assets", "pass"), ("publish", "pass")])
        self.assertTrue(got["published"])

    def test_2_publish_is_a_full_release_not_a_prerelease(self):
        st = Recorder()
        cut_run.run_cut(PLAN, st)
        self.assertEqual(st.calls[-1], ("publish", TAG, False))
        self.assertEqual([c for c in st.calls if c[0] == "publish"], [("publish", TAG, False)])     # once, never a pre-release

    def test_3_the_draft_exists_before_publish_and_the_asset_check_sits_between(self):
        st = Recorder()
        cut_run.run_cut(PLAN, st)
        self.assertEqual([c[0] for c in st.calls if c[0] in ("draft", "check_assets", "publish")], ["draft", "check_assets", "publish"])

    def test_4_a_mac_zip_that_returns_nothing_does_not_stop_the_release(self):
        st = Recorder(expected=(), mac=None)                       # the asset check asks for no zip here: only the Mac step's own answer is under test
        got = cut_run.run_cut(PLAN, st)
        self.assertEqual(st.calls, [("tag", S, TAG), ("mac_zip", TAG), ("draft", TAG, ()), ("check_assets", TAG), ("publish", TAG, False)])
        self.assertEqual([(e["step"], e["result"]) for e in got["log"]],
                         [("tag", "pass"), ("mac_zip", "not run"), ("draft", "pass"), ("check_assets", "pass"), ("publish", "pass")])
        self.assertTrue(got["published"])

    def test_5_a_mac_zip_that_raises_is_recorded_not_run_and_the_release_continues(self):
        st = Recorder(expected=(), boom="mac_zip")
        got = cut_run.run_cut(PLAN, st)
        self.assertEqual(st.calls, [("tag", S, TAG), ("mac_zip", TAG), ("draft", TAG, ()), ("check_assets", TAG), ("publish", TAG, False)])
        self.assertEqual([(e["step"], e["result"], e["why"]) for e in got["log"]][:2],
                         [("tag", "pass", ""), ("mac_zip", "not run", "RuntimeError: mac_zip broke")])
        self.assertTrue(got["published"])

    def test_6_bare_layer_a_missing_asset_refuses_to_publish(self):
        """Bare layer: the Recorder always drafts, so a draft without the zip exists here. this is the bare cut_run/DumeSteps layer (ops order with a fake request), NOT the live gate: the live layer LiveSteps stops at WaitForZip before any draft (test_p8_cut_live.py:155, P8-15 / D9). This pins only: the asset check fails, no publish."""
        st = Recorder(expected=(ZIP,), mac=None)                    # the zip is expected, the Mac step built none: the draft lacks it
        got = cut_run.run_cut(PLAN, st)
        self.assertEqual(st.calls, [("tag", S, TAG), ("mac_zip", TAG), ("draft", TAG, ()), ("check_assets", TAG)])
        self.assertEqual((got["published"], got["log"][-1]["step"], got["log"][-1]["result"]), (False, "check_assets", "fail"))

    def test_7_the_asset_check_must_pass_before_publish_for_every_expected_asset(self):
        """Bare layer (see the module note): pins the check-before-publish order for a second expected asset, not the live draft rule."""
        st = Recorder(expected=(ZIP, ZIP + ".sha256"), mac=ZIP)       # the digest file is expected too but never drafted
        got = cut_run.run_cut(PLAN, st)
        self.assertEqual(st.calls, [("tag", S, TAG), ("mac_zip", TAG), ("draft", TAG, (ZIP,)), ("check_assets", TAG)])
        self.assertFalse(got["published"])

    def test_8_a_failing_tag_stops_everything_and_nothing_is_published(self):
        st = Recorder(boom="tag")
        got = cut_run.run_cut(PLAN, st)
        self.assertEqual(st.calls, [("tag", S, TAG)])
        self.assertEqual([(e["step"], e["result"]) for e in got["log"]], [("tag", "not checked")])
        self.assertFalse(got["published"])

    def test_9_a_draft_that_fails_stops_before_the_asset_check_and_publish(self):
        st = Recorder(boom="draft")
        got = cut_run.run_cut(PLAN, st)
        self.assertEqual(st.calls, [("tag", S, TAG), ("mac_zip", TAG), ("draft", TAG, (ZIP,))])
        self.assertFalse(got["published"])

    def test_10_a_plan_that_does_not_cut_calls_nothing(self):
        st = Recorder()
        got = cut_run.run_cut(dict(PLAN, cut=False), st)
        self.assertEqual((st.calls, got["log"], got["published"]), ([], [], False))


class Fake:
    """A fake Dum-E request: records every (op, payload); no tag exists yet; the Release build run succeeded; the draft gets release id 99."""
    def __init__(self, runs=True):
        self.calls, self.runs, self.uploaded = [], runs, []

    def __call__(self, op, payload):
        self.calls.append((op, dict(payload)))
        if op == "commit.get":
            return {"status": "failed", "detail": {"error": "HTTP 404 Not Found"}}
        if op == "run.list":
            runs = [{"id": 7, "name": "Release build", "head_branch": TAG, "status": "completed", "conclusion": "success"}] if self.runs else []
            return {"status": "done", "detail": {"runs": runs}}
        if op == "release.create_draft":
            return {"status": "done", "detail": {"release_id": 99}}
        if op == "release.asset_upload":
            self.uploaded.append(payload["name"])
        return {"status": "done", "detail": {}}

    def ops(self):
        return [c[0] for c in self.calls]


def dume(fake, expected=(ZIP,)):
    """The real DumeSteps; the asset check is a stub that looks at what the fake received (every expected asset uploaded = exit 0)."""
    return dume_steps.DumeSteps(fake, ops=["git.ref.create", "commit.get", "run.list", "release.create_draft", "release.asset_upload", "release.publish"], by="x",
                                assets_dir="/t/assets", notes_file="/t/notes/{tag}.md", is_file=lambda p: True,
                                check=lambda tag: (0 if all(a in fake.uploaded for a in expected) else 1, ""))


class TestReleaseOrderOverDumeOps(unittest.TestCase):
    def test_11_the_github_operations_run_in_order_and_publish_is_the_last(self):
        f = Fake()
        got = cut_run.run_cut(PLAN, dume(f))
        self.assertEqual(f.ops(), ["commit.get", "git.ref.create", "run.list", "release.create_draft", "release.asset_upload", "release.publish"])
        self.assertEqual(f.calls[1], ("git.ref.create", {"ref": "refs/tags/" + TAG, "sha": S}))
        self.assertEqual(f.calls[-1], ("release.publish", {"tag": TAG, "prerelease": False}))
        self.assertEqual(f.calls[3][1]["prerelease"], False)        # the draft itself is not a pre-release
        self.assertTrue(got["published"])

    def test_12_bare_layer_no_mac_run_sends_a_draft_and_the_failed_asset_check_refuses_publish(self):
        """this is the bare cut_run/DumeSteps layer (ops order with a fake request), NOT the live gate: the live layer LiveSteps stops at WaitForZip before any draft (test_p8_cut_live.py:155, P8-15 / D9). Here DumeSteps.draft sends release.create_draft even with no zip; LiveSteps.draft raises WaitForZip first (cut_live.py:94), so the real cut sends no draft."""
        f = Fake(runs=False)
        got = cut_run.run_cut(PLAN, dume(f))
        self.assertEqual(f.ops(), ["commit.get", "git.ref.create", "run.list", "release.create_draft"])
        self.assertEqual((got["published"], got["log"][1]["result"], got["log"][-1]["step"], got["log"][-1]["result"]), (False, "not run", "check_assets", "fail"))

    def test_13_a_failing_tag_sends_no_draft_and_no_publish(self):
        f = Fake()
        real = f.__call__

        def refuse(op, payload):
            if op == "git.ref.create":
                f.calls.append((op, dict(payload)))
                return {"status": "failed", "detail": {"error": "HTTP 403 Forbidden"}}
            return real(op, payload)
        steps = dume_steps.DumeSteps(refuse, ops=["git.ref.create", "commit.get", "run.list", "release.create_draft", "release.asset_upload", "release.publish"], by="x",
                                     assets_dir="/t/assets", notes_file="/t/notes/{tag}.md", is_file=lambda p: True, check=lambda tag: (0, ""))
        got = cut_run.run_cut(PLAN, steps)
        self.assertEqual(f.ops(), ["commit.get", "git.ref.create"])
        self.assertEqual((got["published"], got["log"][-1]["step"], got["log"][-1]["result"]), (False, "tag", "not checked"))


if __name__ == "__main__":
    unittest.main()
