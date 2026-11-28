"""P8 live cut glue, 27-11: engine/release/cut_live.py runs a cut through ONE injected `request(op, payload, target="")` and stops before publish unless told to.
The fake request answers in the consumer's real shapes (commit.get 404 = no tag yet, create_draft detail.release_id, asset_upload sha256) and records every (op, payload, target).
LIMIT: scratch git repo, fake request and stub asset check only: no real Dum-E request, no GitHub call, no real check_release_assets run.
Run: cd engine && python3 -W ignore -m unittest tests.test_p8_cut_live"""
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "release"))
sys.path.insert(0, str(ROOT / "tower"))
import cut_live as L  # noqa: E402
import dume_queue as Q  # noqa: E402

NOON = "2026-11-27T12:00:00+04:00"
ZIP = "clark-1.0.1-mac.zip"
ZIP_BYTES = b"PK-fake-zip-bytes"
NOTES = "Release notes: clark is Beta.\n"


def scratch(d, names):
    def git(*a):
        return subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-q")
    out = []
    for n in names:
        Path(d, n).write_text(n)
        git("add", n)
        git("commit", "-q", "-m", n)
        out.append(git("rev-parse", "HEAD"))
    return out


def snapshot(shas, late=None, mac=True):
    merges = [{"row": "r%d" % i, "pr": i, "merge_sha": shas[0], "files": ["src/clark/app.py"]} for i in range(5)]
    if late:
        merges.append({"row": "late", "pr": 9, "merge_sha": late, "files": ["src/clark/app.py"]})
    return {"last_release": {"tag": "v1.0.0", "sha": "old"}, "next_tag": "v1.0.1", "merges": merges,
            "main": [{"sha": shas[1], "mergify": "success"}], "mac": {"runner": "on" if mac else "off", "build": "ok" if mac else "not_run"},
            "ready": [{"lead": l, "sha": shas[1], "evidence": "ran the suite on the sha", "ready": True} for l in ("lead-a", "lead-b")], "epics": []}


class Fake:
    """a request(op, payload, target="") that records every call and answers like the consumer; reads the notes file and the zip when asked, as the consumer would."""
    def __init__(self, mac=True, sha_bad=False):
        self.sent, self.mac, self.notes_seen, self.uploaded, self.sha_bad = [], mac, None, None, sha_bad

    def __call__(self, op, payload, target=""):
        self.sent.append((op, dict(payload), target))
        if op == "commit.get":
            return {"status": "failed", "detail": {"error": "HTTP 404 Not Found", "kind": "not_found"}}
        if op == "run.list":
            runs = [{"id": 11, "name": "Release build", "head_branch": "v1.0.1", "status": "completed", "conclusion": "success"}] if self.mac else []
            return {"status": "done", "detail": {"runs": runs}}
        if op == "run.artifact.download":       # the consumer unpacks the artifact members into dest_dir
            Path(payload["dest_dir"], ZIP).write_bytes(ZIP_BYTES)
            Path(payload["dest_dir"], ZIP + ".sha256").write_text("%s  ../zips/%s\n" % ("0" * 64 if self.sha_bad else hashlib.sha256(ZIP_BYTES).hexdigest(), ZIP))
            return {"status": "done", "detail": {"files": [{"name": ZIP}], "run_id": payload["run_id"]}}
        if op == "release.create_draft":
            self.notes_seen = Path(payload["notes_file"]).read_text(encoding="utf-8")
            return {"status": "done", "detail": {"release_id": 7, "tag": payload["tag"], "draft": True, "prerelease": False, "url": "u"}}
        if op == "release.asset_upload":
            self.uploaded = Path(payload["file"]).read_bytes()
            return {"status": "done", "detail": {"asset_id": 1, "name": payload["name"], "size": len(self.uploaded), "sha256": hashlib.sha256(self.uploaded).hexdigest()}}
        return {"status": "done", "detail": {}}

    def ops(self):
        return [o for o, _, _ in self.sent]


class Env:
    def __init__(self, test, late=False, mac=True, sha_bad=False):
        self.tmp = tempfile.TemporaryDirectory()
        test.addCleanup(self.tmp.cleanup)
        self.d = os.path.realpath(self.tmp.name)
        self.repo = os.path.join(self.d, "repo")
        os.mkdir(self.repo)
        self.shas = scratch(self.repo, ["a", "b", "c"])
        self.assets = os.path.join(self.d, "assets")
        os.mkdir(self.assets)
        self.notes = os.path.join(self.d, "notes.md")
        Path(self.notes).write_text(NOTES)
        self.snap = snapshot(self.shas[:2], late=self.shas[2] if late else None, mac=mac)
        self.fake = Fake(mac=mac, sha_bad=sha_bad)

    def run(self, check=lambda tag: (0, "ok"), **kw):
        kw.setdefault("publish", False)
        return L.live_cut(self.fake, self.snap, self.repo, NOON, cut_now=False, assets_dir=self.assets, notes_file=self.notes, by="jarvis",
                          check=check, main_ref="HEAD", **kw)


def steps_of(res):
    return {e["step"]: e for e in res["log"]}


class Live(unittest.TestCase):
    def test_1_default_stops_before_publish_and_never_sends_publish(self):
        e = Env(self)
        res = e.run()
        self.assertEqual(e.fake.ops(), ["commit.get", "git.ref.create", "run.list", "run.artifact.download", "release.create_draft", "release.asset_upload"])
        self.assertNotIn("release.publish", e.fake.ops())
        pub = steps_of(res)["publish"]
        self.assertEqual((pub["result"], pub["why"]), ("not run", "stop before publish"))
        self.assertEqual((steps_of(res)["check_assets"]["result"], res["published"], L.exit_for(res)), ("pass", False, 0))

    def test_2_publish_true_with_check_0_publishes_a_full_release(self):
        e = Env(self)
        res = e.run(publish=True)
        self.assertEqual(e.fake.sent[-1], ("release.publish", {"tag": "v1.0.1", "prerelease": False}, ""))
        self.assertEqual((res["published"], steps_of(res)["publish"]["result"], L.exit_for(res)), (True, "pass", 0))

    def test_3_publish_true_with_a_failing_check_publishes_nothing(self):
        e = Env(self)
        res = e.run(publish=True, check=lambda tag: (1, "no digest"))
        self.assertNotIn("release.publish", e.fake.ops())
        self.assertEqual(e.fake.ops()[-1], "release.asset_upload")             # the draft stays: nothing was deleted or undone
        self.assertEqual((res["published"], steps_of(res)["check_assets"]["result"], "publish" in steps_of(res), L.exit_for(res)), (False, "fail", False, 1))

    def test_4_no_cut_sends_nothing(self):
        e = Env(self)
        e.snap["merges"] = e.snap["merges"][:2]                              # 2 user-visible merges, scheduled run: no cut
        res = e.run(publish=True)
        self.assertEqual(e.fake.sent, [])
        self.assertFalse(res["plan"]["cut"])
        self.assertEqual((res["log"], res["events"], res["published"], res["reason"], L.exit_for(res)), ([], [], False, res["plan"]["reason"], 0))
        self.assertIn("need 5", res["reason"])

    def test_5_the_draft_text_holds_the_digest_of_the_uploaded_zip_and_the_original_notes_are_unchanged(self):
        e = Env(self)
        e.run()
        want = hashlib.sha256(ZIP_BYTES).hexdigest()
        self.assertEqual(e.fake.uploaded, ZIP_BYTES)
        self.assertTrue(e.fake.notes_seen.startswith(NOTES))
        self.assertIn("To check the download is whole, run `shasum -a 256 %s` and compare the result with: %s" % (ZIP, want), e.fake.notes_seen)
        draft = [p for o, p, _ in e.fake.sent if o == "release.create_draft"][0]
        self.assertNotEqual(draft["notes_file"], e.notes)
        self.assertTrue(draft["notes_file"].startswith(e.assets + "/"))
        self.assertEqual(Path(e.notes).read_text(), NOTES)
        digest = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{64}(?![0-9a-fA-F])")      # the pattern of check_release_assets.DIGEST (that module needs the clark package)
        self.assertEqual([m.group(0) for m in digest.finditer(e.fake.notes_seen)], [want])

    def test_6_no_zip_means_the_draft_waits_nothing_is_drafted_and_a_later_run_with_the_zip_goes_on(self):
        """Ruling 27-11: with the Mac job off the draft WAITS for the zip (the asset check asks every release for it); no release without a download."""
        e = Env(self, mac=False)
        res = e.run(check=lambda tag: (0, "never asked"))
        self.assertNotIn("release.create_draft", e.fake.ops())
        self.assertNotIn("release.asset_upload", e.fake.ops())
        self.assertNotIn("release.publish", e.fake.ops())
        self.assertIn("git.ref.create", e.fake.ops())                       # the tag is made: its push is what starts the Mac build
        self.assertEqual((steps_of(res)["mac_zip"]["result"], steps_of(res)["draft"]["result"], steps_of(res)["draft"]["why"], res["published"], L.exit_for(res)),
                         ("not run", "not run", "waiting for the Mac zip", False, 1))
        self.assertNotIn("check_assets", steps_of(res))

    def test_7_every_request_sent_passes_the_real_validator(self):
        e = Env(self)
        e.run(publish=True)
        self.assertEqual(set(e.fake.ops()), {"commit.get", "git.ref.create", "run.list", "run.artifact.download", "release.create_draft", "release.asset_upload", "release.publish"})
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(d + "/st")
            Path(d, "st", "dume-allow.json").write_text(json.dumps({op: ["jarvis"] for op in set(e.fake.ops())}))     # git.ref.create and run.list have no default entry
            with mock.patch.object(Q, "ST", d + "/st"), mock.patch.object(Q, "ARTIFACT_ROOT", e.d):
                for op, payload, target in e.fake.sent:
                    Q.validate(Q.request(op, "code", target, payload, "jarvis", "p8 live cut"))

    def test_8_release_events_a_row_after_the_tagged_sha_fails_one_inside_passes(self):
        e = Env(self, late=True)
        res = e.run(publish=True)
        got = {ev["ticket"]: ev["type"] for ev in res["events"]}
        self.assertEqual(got["r0"], "RELEASE_CHECK_PASSED")
        self.assertEqual(got["late"], "RELEASE_CHECK_FAILED")
        self.assertTrue(all(ev["tag_sha"] == e.shas[1] for ev in res["events"]))
        stopped = Env(self, late=True).run()                                  # nothing published: no event says Released
        self.assertEqual(stopped["events"], [])

    def test_10_the_artifact_of_the_successful_run_is_downloaded_then_uploaded(self):
        e = Env(self)
        e.run()
        dl = [(i, p) for i, (o, p, _) in enumerate(e.fake.sent) if o == "run.artifact.download"]
        self.assertEqual(len(dl), 1)
        self.assertEqual(dl[0][1], {"run_id": 11, "name": "release-v1.0.1", "dest_dir": e.assets})
        ops = e.fake.ops()
        self.assertLess(ops.index("run.artifact.download"), ops.index("release.create_draft"))
        self.assertLess(ops.index("run.artifact.download"), ops.index("release.asset_upload"))
        up = [p for o, p, _ in e.fake.sent if o == "release.asset_upload"][0]
        self.assertEqual((up["file"], up["name"], e.fake.uploaded), (os.path.join(e.assets, ZIP), ZIP, ZIP_BYTES))
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(d + "/st")
            Path(d, "st", "dume-allow.json").write_text(json.dumps({"run.artifact.download": ["jarvis"]}))
            with mock.patch.object(Q, "ST", d + "/st"), mock.patch.object(Q, "ARTIFACT_ROOT", e.d):
                Q.validate(Q.request("run.artifact.download", "code", "", dl[0][1], "jarvis", "p8 live cut"))
            with mock.patch.object(Q, "ARTIFACT_ROOT", d):                    # an assets_dir outside the root is refused by the real validator
                with self.assertRaises(Q.Invalid):
                    Q.validate_artifact_download(dl[0][1])

    def test_11_a_sha256_file_that_differs_stops_before_the_draft(self):
        e = Env(self, sha_bad=True)
        res = e.run(publish=True)
        self.assertEqual(e.fake.ops(), ["commit.get", "git.ref.create", "run.list", "run.artifact.download"])
        self.assertEqual((steps_of(res)["draft"]["result"], res["published"], L.exit_for(res)), ("not checked", False, 2))
        self.assertIn("nothing drafted", steps_of(res)["draft"]["why"])

    def test_9_cli_exit_codes_with_an_injected_request(self):
        e = Env(self)
        f = os.path.join(e.d, "snap.json")
        Path(f).write_text(json.dumps(e.snap))
        base = ["--snapshot", f, "--repo", e.repo, "--assets-dir", e.assets, "--notes-file", e.notes, "--requester", "jarvis", "--now", NOON, "--main-ref", "HEAD"]

        def cli(argv, request, check):
            out = io.StringIO()
            with redirect_stdout(out):
                code = L.main(argv, request=request, check=check)
            return code, (json.loads(out.getvalue()) if out.getvalue().strip() else None)
        code, out = cli(base, Fake(), lambda t: (0, "ok"))
        self.assertEqual((code, out["published"]), (0, False))
        self.assertEqual(cli(base + ["--publish"], Fake(), lambda t: (0, "ok"))[0], 0)
        self.assertEqual(cli(base + ["--publish"], Fake(), lambda t: (1, "bad"))[0], 1)

        def boom(op, payload, target=""):
            raise OSError("socket")
        self.assertEqual(cli(base, boom, lambda t: (0, "ok"))[0], 2)
        Path(f).write_text("not json")
        self.assertEqual(cli(base, Fake(), None)[0], 2)


if __name__ == "__main__":
    unittest.main()
