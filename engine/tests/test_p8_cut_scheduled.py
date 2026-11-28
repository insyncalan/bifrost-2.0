"""P8 scheduled cut: engine/release/cut_scheduled.py joins last release -> snapshot from the ledger -> cut_plan -> live_cut in ONE command.
Ledger and scratch clone as in tests.test_p8_snapshot_ledger and tests.test_p8_cut_live (fixtures reused); the request is the fake of test_p8_cut_live.
LIMIT: scratch git repo, fake request, stub asset check: no real Dum-E request, no GitHub call, no cron run.
Run: cd engine && python3 -W ignore -m unittest tests.test_p8_cut_scheduled"""
import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "release"))
from bifrost import dume  # noqa: E402
from tests import test_p8_cut_live as CL  # noqa: E402
from tests import test_p8_snapshot_ledger as SL  # noqa: E402
import cut_scheduled as CS  # noqa: E402

LAST_DATE = SL.LAST["date"]
SEEN = ["docs/x.md"]                      # not user-visible (cut_plan.user_visible: a non-test file under src/clark/, or clark.command)
VISIBLE = ["src/clark/app.py"]


class Reads(CL.Fake):
    """the fake of test_p8_cut_live plus the two reads that find the last release."""
    def __call__(self, op, payload, target=""):
        if op == "release.list":
            self.sent.append((op, dict(payload), target))
            return {"status": "done", "detail": {"releases": [{"tag_name": "v1.0.0", "draft": False, "prerelease": False}]}}
        if op == "commit.get" and payload.get("ref") == "v1.0.0":
            self.sent.append((op, dict(payload), target))
            return {"status": "done", "detail": {"sha": "0" * 40, "committer_date": LAST_DATE}}
        return super().__call__(op, payload, target)


class ReadsV14(Reads):
    """the same fake for a release named v1.4.0: its Mac run and its zip carry that tag (the base fake is built for v1.0.1)."""
    def __call__(self, op, payload, target=""):
        if op == "run.list" and payload.get("branch") == "v1.4.0":
            self.sent.append((op, dict(payload), target))
            return {"status": "done", "detail": {"runs": [{"id": 11, "name": "Release build", "head_branch": "v1.4.0", "status": "completed", "conclusion": "success"}]}}
        if op == "run.artifact.download" and payload.get("name") == "release-v1.4.0":
            self.sent.append((op, dict(payload), target))
            zipname = "clark-1.4.0-mac.zip"
            Path(payload["dest_dir"], zipname).write_bytes(CL.ZIP_BYTES)
            Path(payload["dest_dir"], zipname + ".sha256").write_text("%s  ../zips/%s\n" % (__import__("hashlib").sha256(CL.ZIP_BYTES).hexdigest(), zipname))
            return {"status": "done", "detail": {"files": [{"name": zipname}], "run_id": payload["run_id"]}}
        return super().__call__(op, payload, target)


class Scheduled(SL.Ledger):
    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.dir.name, "repo")
        os.mkdir(self.repo)
        self.shas = CL.scratch(self.repo, ["a", "b", "c", "d", "e"])
        self.assets = os.path.join(self.dir.name, "assets")
        os.mkdir(self.assets)
        self.notes = os.path.join(self.dir.name, "notes.md")
        Path(self.notes).write_text(CL.NOTES)
        self.out = os.path.join(self.dir.name, "result.json")
        self.fake = Reads()

    def ledger(self, files):
        """one merge per entry of `files`, oldest first, each on its own scratch commit (so cut_plan's ancestor checks answer)."""
        path = self.build(*[SL.real(2501 + i, str(1701 + i), self.shas[i], "2026-11-27T0%d:00:00Z" % (i + 1), SL.BOT, facts={"tree": SL.TREE, "files": f, "queue": SL.QUEUE})
                            for i, f in enumerate(files)])
        gw = dume.Gateway(path, now=lambda: SL.CLOCK)                  # two leads READY with evidence on every sha (the gate itself: tests.test_p8_two_lead_ready)
        try:
            for sha in self.shas:
                for n, lead in enumerate(("lead-a", "lead-b")):
                    res = gw.append({"ticket": "cut-" + sha, "seq": n + 1, "source": "cut-ready", "source_id": lead + "-" + sha, "actor": lead, "role": "Engine", "ts": SL.CLOCK + n,
                                     "outside_pipeline": True, "event": {"kind": "CUT_READY", "lead": lead, "sha": sha, "evidence": "ran the suite on the sha", "ready": True}})
                    self.assertEqual(res["status"], "accepted", res)
        finally:
            gw.close()
        return path

    def argv(self, path, *extra, last=False):
        a = ["--ledger", path, "--repo", SL.REPO, "--clone", self.repo, "--assets-dir", self.assets, "--notes-file", self.notes, "--requester", "jarvis",
             "--now", CL.NOON, "--main-ref", "HEAD", "--out", self.out]
        return a + (["--last-tag", "v1.0.0", "--last-sha", "0" * 40, "--last-date", LAST_DATE] if last else []) + list(extra)

    def run_cmd(self, argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = CS.main(argv, request=self.fake, check=lambda t: (0, "ok"))
        return code, buf.getvalue()

    def test_1_four_user_visible_merges_do_not_cut_and_only_reads_are_sent(self):
        code, line = self.run_cmd(self.argv(self.ledger([VISIBLE] * 4 + [SEEN])))          # 5 merges, 4 user-visible
        self.assertEqual(code, 0)
        self.assertEqual(self.fake.ops(), ["release.list", "commit.get"])                  # the last release, by request: reads only
        res = json.load(open(self.out))
        self.assertEqual((res["decision"]["cut"], res["counts"]["merges"], res["decision"]["user_visible"], res["log"]), (False, 5, 4, []))
        self.assertIn("need 5", res["decision"]["reason"])
        self.assertEqual((len(line.strip().splitlines()), line.startswith("cut: no")), (1, True))

    def test_2_five_cut_and_the_steps_run_in_order_to_the_draft_without_publish(self):
        code, line = self.run_cmd(self.argv(self.ledger([VISIBLE] * 5)))
        self.assertEqual(code, 0)
        self.assertEqual(self.fake.ops(), ["release.list", "commit.get", "commit.get", "git.ref.create", "run.list", "run.artifact.download", "release.create_draft", "release.asset_upload"])
        res = json.load(open(self.out))
        self.assertEqual((res["decision"]["cut"], res["decision"]["tag"], res["published"], res["sources"]), (True, "v1.0.1", False, ["ledger: bifrost.merged.rows", "ledger: CUT_READY and EPIC_SPLIT events", "release.list", "commit.get"]))
        self.assertEqual([e["step"] for e in res["log"]][-2:], ["check_assets", "publish"])
        self.assertEqual(res["log"][-1]["why"], "stop before publish")
        self.assertTrue(line.startswith("cut: yes v1.0.1"))

    def test_3_publish_is_never_sent_by_default_and_only_with_the_flag(self):
        self.run_cmd(self.argv(self.ledger([VISIBLE] * 5), last=True))
        self.assertNotIn("release.publish", self.fake.ops())
        self.assertEqual(self.fake.ops()[:1], ["commit.get"])                              # --last-* given: no request for the last release
        self.fake = Reads()
        code, _ = self.run_cmd(self.argv(self.ledger([VISIBLE] * 5), "--publish", last=True))
        self.assertEqual((code, self.fake.ops()[-1], json.load(open(self.out))["published"]), (0, "release.publish", True))

    def test_4_files_not_read_is_exit_2_with_nothing_written_and_nothing_sent(self):
        path = self.build(SL.real(2501, "1701", self.shas[0], "2026-11-27T01:00:00Z", SL.BOT, facts={"tree": SL.TREE, "queue": SL.QUEUE}))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, line = self.run_cmd(self.argv(path, last=True))
        self.assertEqual((code, line, self.fake.sent, os.path.exists(self.out)), (2, "", [], False))
        self.assertIn("files not read", err.getvalue())

    def test_4b_live_epics_the_shadow_lacks_are_exit_2_not_checked_with_nothing_written_and_nothing_sent(self):
        path = self.ledger([VISIBLE] * 5)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, line = self.run_cmd(self.argv(path, "--live-epics", "2", last=True))
        self.assertEqual((code, line, self.fake.sent, os.path.exists(self.out)), (2, "", [], False))
        self.assertIn("epics NOT CHECKED: live ledger has 2 epics, the shadow has 0", err.getvalue())

    def test_5_cut_now_cuts_one_merge(self):
        code, _ = self.run_cmd(self.argv(self.ledger([VISIBLE]), "--cut-now", last=True))
        self.assertEqual(code, 0)
        res = json.load(open(self.out))
        self.assertEqual((res["decision"]["cut"], res["decision"]["mode"], res["decision"]["user_visible"]), (True, "cut_now", 1))
        self.assertIn("release.create_draft", self.fake.ops())

    def test_6_the_real_command_runs_from_engine_as_its_own_process_no_cut_path(self):
        argv = self.argv(self.ledger([VISIBLE] * 4), last=True)
        r = subprocess.run([sys.executable, "release/cut_scheduled.py", *argv], cwd=str(ROOT), capture_output=True, text=True, env={"PATH": os.environ["PATH"]})
        self.assertEqual((r.returncode, r.stdout.startswith("cut: no")), (0, True), r.stderr)      # nothing is sent: the real Dum-E client is only built when a step needs it
        self.assertEqual(json.load(open(self.out))["decision"]["user_visible"], 4)


    def test_7_next_tag_names_the_release_the_draft_and_the_tag_use(self):
        """--next-tag is passed to the snapshot: the plan, the tag push and the draft all carry it (not last + 1)."""
        self.fake = ReadsV14()
        code, line = self.run_cmd(self.argv(self.ledger([VISIBLE] * 5), "--next-tag", "v1.4.0", last=True))
        self.assertEqual(code, 0)
        res = json.load(open(self.out))
        self.assertEqual((res["decision"]["cut"], res["decision"]["tag"]), (True, "v1.4.0"))
        self.assertTrue(line.startswith("cut: yes v1.4.0"), line)
        sent = [(op, p) for op, p, _ in self.fake.sent]
        self.assertTrue(any(op == "git.ref.create" and "v1.4.0" in json.dumps(p) for op, p in sent), sent)
        self.assertFalse(any("v1.0.1" in json.dumps(p) for _, p in sent), sent)

    def test_8_a_next_tag_that_is_not_a_version_above_the_last_release_is_refused_with_nothing_sent(self):
        for bad in ("1.4.0", "v1.4", "v1.0.0", "v0.9.9", "v1.4.0-x", ""):
            self.fake = Reads()
            if os.path.exists(self.out):
                os.remove(self.out)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code, line = self.run_cmd(self.argv(self.ledger([VISIBLE] * 5), "--next-tag", bad, last=True))
            self.assertEqual((code, line, self.fake.sent, os.path.exists(self.out)), (2, "", [], False), bad)
            self.assertIn("--next-tag", err.getvalue(), bad)

    def test_9_without_next_tag_the_tag_is_still_the_last_plus_one(self):
        self.run_cmd(self.argv(self.ledger([VISIBLE] * 5), last=True))
        self.assertEqual(json.load(open(self.out))["decision"]["tag"], "v1.0.1")


    def test_10_a_tag_written_with_non_ascii_digits_is_refused_with_nothing_sent(self):
        """int() reads Arabic-Indic, fullwidth and other Unicode digits, so a regex of \\d would let 'v1.\u0664.\u0660' through as 1.4.0: only 0-9 count."""
        for bad in ("v1.\u0664.\u0660", "v\u0661.\u0664.\u0660", "v1.4.\uff10", "v1.4.\u0660"):
            self.fake = Reads()
            if os.path.exists(self.out):
                os.remove(self.out)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code, line = self.run_cmd(self.argv(self.ledger([VISIBLE] * 5), "--next-tag", bad, last=True))
            self.assertEqual((code, line, self.fake.sent, os.path.exists(self.out)), (2, "", [], False), ascii(bad))
            self.assertIn("--next-tag", err.getvalue(), ascii(bad))


    def test_11_leading_zeros_are_refused_in_every_part_of_the_tag(self):
        for bad in ("v01.0.2", "v1.0.01", "v1.00.2", "v1.4.00", "v00.4.0"):
            self.fake = Reads()
            if os.path.exists(self.out):
                os.remove(self.out)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code, line = self.run_cmd(self.argv(self.ledger([VISIBLE] * 5), "--next-tag", bad, last=True))
            self.assertEqual((code, line, self.fake.sent, os.path.exists(self.out)), (2, "", [], False), bad)
            self.assertIn("--next-tag", err.getvalue(), bad)
        code, _ = self.run_cmd(self.argv(self.ledger([VISIBLE] * 4), "--next-tag", "v1.10.0", "--last-tag", "v1.9.9", last=True))
        self.assertEqual(code, 0)                       # a part that is 0 or has no leading zero (10, 0) is fine

    def test_12_the_order_is_numeric_not_text(self):
        """v1.3.10 is above v1.3.9 and v1.10.0 above v1.9.9 (a text compare says the opposite); the reverse is refused. Four merges: the tag is checked, nothing is cut."""
        for nxt, last, want in (("v1.3.10", "v1.3.9", 0), ("v1.10.0", "v1.9.9", 0), ("v1.3.9", "v1.3.10", 2), ("v1.9.9", "v1.10.0", 2), ("v1.3.9", "v1.3.9", 2)):
            self.fake = Reads()
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code, line = self.run_cmd(self.argv(self.ledger([VISIBLE] * 4), "--next-tag", nxt, "--last-tag", last, last=True))
            self.assertEqual(code, want, (nxt, last, err.getvalue()))
            if want == 0:
                self.assertTrue(line.startswith("cut: no"), line)
            else:
                self.assertEqual((line, self.fake.sent), ("", []))


    def test_13_a_rehearsal_tag_cuts_to_the_draft_with_that_tag_and_never_a_version_tag(self):
        """--rehearsal-tag rehearsal-<n> skips the version check (a vX.Y.Z tag would match v* and could start the release workflows) and never publishes."""
        zipname = "clark-rehearsal-7-mac.zip"          # a rehearsal tag starts no Mac build (that is the point): the zip is put in the assets folder by hand
        Path(self.assets, zipname).write_bytes(CL.ZIP_BYTES)
        Path(self.assets, zipname + ".sha256").write_text("%s  ../zips/%s\n" % (__import__("hashlib").sha256(CL.ZIP_BYTES).hexdigest(), zipname))
        code, line = self.run_cmd(self.argv(self.ledger([VISIBLE] * 5), "--rehearsal-tag", "rehearsal-7", last=True))
        self.assertEqual(code, 0, line)
        res = json.load(open(self.out))
        self.assertEqual((res["decision"]["cut"], res["decision"]["tag"], res["published"]), (True, "rehearsal-7", False))
        self.assertTrue(line.startswith("cut: yes rehearsal-7"), line)
        sent = [(op, p) for op, p, _ in self.fake.sent]
        self.assertTrue(any(op == "git.ref.create" and "rehearsal-7" in json.dumps(p) for op, p in sent), sent)
        self.assertFalse(any(op == "git.ref.create" and '"refs/tags/v' in json.dumps(p) for op, p in sent), sent)
        self.assertFalse(any("publish" in op for op, _ in sent), sent)

    def test_14_only_a_rehearsal_name_is_taken_and_never_with_publish_or_next_tag(self):
        bad = ("v1.4.0", "v1.0.1", "v9.9.9", "1.4.0", "rehearsal-", "rehearsal", "Rehearsal-1", "xrehearsal-1", "rehearsal-1/x", "rehearsal-1..2", "rehearsal- 1", "rehearsal-1\n",
               "refs/tags/rehearsal-1", "release-1", "rehearsal-\u0661", "rehearsal--1", "rehearsal-1-")
        for name in bad:
            self.fake = Reads()
            if os.path.exists(self.out):
                os.remove(self.out)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code, line = self.run_cmd(self.argv(self.ledger([VISIBLE] * 5), "--rehearsal-tag", name, last=True))
            self.assertEqual((code, line, self.fake.sent, os.path.exists(self.out)), (2, "", [], False), ascii(name))
            self.assertIn("--rehearsal-tag", err.getvalue(), ascii(name))
        for extra in (("--publish",), ("--next-tag", "v1.4.0")):
            self.fake = Reads()
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code, line = self.run_cmd(self.argv(self.ledger([VISIBLE] * 5), "--rehearsal-tag", "rehearsal-1", *extra, last=True))
            self.assertEqual((code, line, self.fake.sent), (2, "", []), extra)
            self.assertIn("--rehearsal-tag", err.getvalue(), extra)

    def test_15_a_rehearsal_tag_without_the_hand_placed_zip_is_exit_1_not_run_and_no_draft(self):
        """The rehearsal starts no Mac build, so with no zip in the assets folder the Mac step is 'not run': exit 1, the draft is not made."""
        code, line = self.run_cmd(self.argv(self.ledger([VISIBLE] * 5), "--rehearsal-tag", "rehearsal-8", last=True))
        self.assertEqual(code, 1, line)
        sent = [(op, p) for op, p, _ in self.fake.sent]
        self.assertFalse(any("draft" in op for op, _ in sent), sent)
        self.assertFalse(any("publish" in op for op, _ in sent), sent)
        Path(self.assets, "clark-rehearsal-8-mac.zip.sha256").write_text("x\n")                  # a checksum alone is not a zip
        self.fake = Reads()
        code, line = self.run_cmd(self.argv(self.ledger([VISIBLE] * 5), "--rehearsal-tag", "rehearsal-8", last=True))
        self.assertEqual(code, 1, line)
        self.assertFalse(any("draft" in op for op, _, _ in self.fake.sent), self.fake.sent)


if __name__ == "__main__":
    unittest.main()
