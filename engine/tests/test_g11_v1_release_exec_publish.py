"""Row NEW-N10b: tools/release_exec.py --apply: the tag and draft writes behind switches and a go file; publish is refused. Temp files and fakes: no GitHub, no Dum-E."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import release_exec as rx  # noqa: E402
import release_exec  # noqa: E402
TAG, TAG2 = "v1.2.3", "v1.2.4"
SHA = "a" * 40
CUT = {"tag": TAG, "ubuntu": "pass", "macos": "pass", "published": False, "actor": "x", "when": "t"}
REFUSE = "REFUSED: no publish op exists; the release owner publishes by hand"
NOT_FOUND = (1, "No published release named v1.2.3 was found. Check the tag.")
DONE = {"status": "done", "detail": {"id": 77}}

class Reader:
    def __init__(self, rows=()):
        self.rows, self.calls = list(rows), []
    def __call__(self, op, target, payload):
        self.calls.append(op)
        return {"releases": self.rows, "count": len(self.rows), "complete": True}

class Assets:
    def __init__(self, *seq, raises=None):
        self.seq, self.calls, self.raises = list(seq), [], raises
    def __call__(self, tag):
        self.calls.append(tag)
        if self.raises:
            raise self.raises
        return self.seq.pop(0) if len(self.seq) > 1 else self.seq[0]

class Writer:
    def __init__(self, *replies, raises=None, spy=None):
        self.replies, self.calls, self.raises, self.spy = list(replies), [], raises, spy
    def __call__(self, op, payload, key):
        self.calls.append((op, payload, key))
        if self.spy:
            self.spy(op, key)
        if self.raises:
            raise self.raises
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]

class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = t.name
    def p(self, name):
        return os.path.join(self.d, name)
    def put(self, name, text):
        with open(self.p(name), "w") as f:
            f.write(text if isinstance(text, str) else json.dumps(text))
    def seed_dry(self):
        os.makedirs(self.p("release-exec-dry"), exist_ok=True)
        for ts in (1, 2, 3):                                                  # row 2064: 3 clean dry records, each within 72 h of the test clock (5)
            self.put("release-exec-dry/%010d.json" % ts, {"when": ts, "exit": 0, "clean": True})

    def setup_live(self, tags=(TAG,), go=True, cut=True, apply=True):
        self.put("release-send.jsonl", "".join(json.dumps({"kind": "publish", "tag": t}) + "\n" for t in tags))
        self.put("cut.json", dict(CUT, tag=tags[0]) if len(tags) == 1 else CUT)
        if apply:
            self.put("release-exec.apply", "")
            self.seed_dry()
        if cut:
            self.put("last_cut.json", {"sha": SHA, "version": tags[0][1:]})
        if go:
            self.put("release-exec.%s.go" % tags[0], "%s %s\n" % (tags[0], SHA))
    def run_tool(self, extra=("--apply", "--requester", "r1"), reader=None, assets=None, writer=None):
        out = []
        reader = reader or Reader()
        assets = assets or Assets(NOT_FOUND)
        writer = writer or Writer(DONE)
        rc = release_exec.main(["--state-dir", self.d, *extra], reader=reader, assets=assets, writer=writer, out=out.append, now=5)
        return rc, out, reader, assets, writer
    def state(self):
        return json.load(open(self.p("release-exec.json")))
    def log(self):
        return [json.loads(ln) for ln in open(self.p("release-exec-log.jsonl")) if ln.strip()]

class Switch(Base):
    def test_every_switch_off_means_dry_and_the_kill_switch_wins(self):
        self.setup_live(apply=False)
        before = sorted(os.listdir(self.d))
        rc, out, _, _, w = self.run_tool(("--apply",))
        self.assertEqual((rc, out), (2, ["NOT CHECKED: --apply needs --requester"]))
        self.assertEqual(sorted(os.listdir(self.d)), before)
        rc, out, rd, _, w = self.run_tool()
        self.assertIn("release-exec: apply file absent, dry", out)
        self.assertTrue(out[-1].endswith("mode=dry"))
        self.assertEqual(w.calls, [])
        self.assertFalse(os.path.exists(self.p("release-exec.json")))
        self.put("release-exec.apply", "")
        self.seed_dry()
        self.put("release-exec.json", "garbage")      # a kill switch never reads the state file
        self.put("release-exec.off", "")
        rc, out, rd, _, w = self.run_tool()
        self.assertIn("release-exec: kill switch set, dry", out)
        self.assertEqual((w.calls, out[-1].endswith("mode=dry")), ([], True))
        os.unlink(self.p("release-exec.off"))
        with mock.patch.dict(os.environ, {"BIFROST_RELEASE_EXEC_OFF": "1"}):
            rc, out, rd, _, w = self.run_tool()
        self.assertIn("release-exec: kill switch set, dry", out)
        self.assertEqual(w.calls, [])
        os.unlink(self.p("release-exec.json"))
        rc, out, _, _, w = self.run_tool()
        self.assertTrue(out[-1].endswith("mode=apply"))
        self.assertEqual(len(w.calls), 2)

class Ops(Base):
    def test_an_unnamed_op_sends_nothing_and_is_refused(self):
        self.assertEqual(rx.OPS, {"tag": "git.ref.create", "draft": "create_draft", "draft_delete": "delete_draft", "assets": "assets", "publish": None})
        self.assertTrue({v for v in rx.OPS.values() if v} <= {"git.ref.create", "create_draft", "delete_draft", "assets"})
        for bad in ("edit", "git.ref.read", "release.edit"):
            self.assertNotIn(bad, rx.OPS)
            self.assertNotIn(bad, rx.OPS.values())
        self.setup_live()
        with mock.patch.dict(rx.OPS, {"tag": None}):
            rc, out, _, _, w = self.run_tool()
        self.assertEqual(w.calls, [])
        self.assertIn("release-exec %s step 7 tag held: REFUSED: the op for tag has no name" % TAG, out)
        with mock.patch.dict(rx.OPS, {"tag": "git.push"}):
            rc, out, _, _, w = self.run_tool()
        self.assertEqual(w.calls, [])

class Tag(Base):
    def test_tag_sha_is_the_cut_record_and_no_record_means_no_write(self):
        self.setup_live()
        path = self.p("last_cut.json")
        self.assertEqual(rx.cut_record(path, TAG), SHA)
        for bad in ({"sha": SHA, "version": "9.9.9"}, {"sha": "abc", "version": "1.2.3"}, {"sha": SHA.upper(), "version": "1.2.3"}, [1], {"version": "1.2.3"}):
            self.put("last_cut.json", bad)
            self.assertIsNone(rx.cut_record(path, TAG))
            rc, out, _, _, w = self.run_tool()
            self.assertEqual(w.calls, [])
            self.assertIn("release-exec %s step 7 tag not checked: no cut record for %s" % (TAG, TAG), out)
        for kind in ("dir", "fifo", "link"):
            if os.path.isdir(path):
                os.rmdir(path)
            elif os.path.lexists(path):
                os.unlink(path)
            if kind == "dir":
                os.mkdir(path)
            elif kind == "fifo":
                os.mkfifo(path)
            else:
                self.put("real.json", {"sha": SHA, "version": "1.2.3"})
                os.symlink(self.p("real.json"), path)
            self.assertIsNone(rx.cut_record(path, TAG))
            self.assertEqual(self.run_tool()[4].calls, [])
        if os.path.isdir(path):
            os.rmdir(path)
        else:
            os.unlink(path)
        self.assertIsNone(rx.cut_record(path, TAG))
        self.put("last_cut.json", {"sha": SHA, "version": "1.2.3"})
        rc, out, rd, _, w = self.run_tool(writer=Writer(DONE))
        op, payload, key = w.calls[0]
        self.assertEqual((op, payload, key), ("git.ref.create", {"ref": "refs/tags/" + TAG, "sha": SHA}, "release_exec:tag:%s:%s" % (TAG, SHA[:12])))
        self.assertEqual(rd.calls, ["release.list"])
        self.assertIn("tag", self.state() and {k.split(":")[1] for k in self.state()})
        self.put("release-exec.%s.go" % TAG, "%s %s\n" % (TAG, "b" * 40))      # go sha differs from the cut record
        os.unlink(self.p("release-exec.json"))
        rc, out, _, _, w = self.run_tool()
        self.assertEqual(w.calls, [])
        self.assertIn("release-exec %s step 7 tag held: go file does not match the cut record" % TAG, out)
        os.unlink(self.p("release-exec.%s.go" % TAG))
        self.put("release-exec.%s.go" % TAG, "%s %s\n" % (TAG, SHA))
        os.unlink(self.p("release-exec.json")) if os.path.exists(self.p("release-exec.json")) else None
        rc, out, _, _, w = self.run_tool(writer=Writer({"status": "conflict"}))
        self.assertEqual(len(w.calls), 1)
        self.assertIn("release-exec %s step 7 tag not checked: tag %s exists: the release owner reads its sha by hand" % (TAG, TAG), out)
        self.assertFalse(os.path.exists(self.p("release-exec.json")))
        os.unlink(self.p("release-exec-log.jsonl"))      # the conflict was logged: a person reads the tag, then the log is cleared
        rc, out, _, _, w = self.run_tool(writer=Writer({"status": "noop"}))
        self.assertIn("release-exec %s step 7 tag ok: tag written" % TAG, out)

class Draft(Base):
    def test_draft_created_once_as_a_full_release_and_only_our_own_draft_is_deleted(self):
        self.setup_live()
        rc, out, rd, asr, w = self.run_tool(writer=Writer(DONE))
        self.assertEqual([c[0] for c in w.calls], ["git.ref.create", "create_draft"])
        op, payload, key = w.calls[1]
        self.assertEqual(payload, {"tag": TAG, "name": TAG, "body": "Release %s. Full release. Built from the merged main sha %s. Assets are checked by check_release_assets.py before publish." % (TAG, SHA[:12]), "draft": True, "prerelease": False})
        self.assertEqual(self.state()["%s:draft" % TAG]["ref"], "77")
        self.assertEqual(rc, 0)
        rc, out, _, _, w2 = self.run_tool(writer=Writer(DONE), assets=Assets((0, "")))
        self.assertEqual(w2.calls, [])
        self.assertIn("release-exec %s step 8 draft ok: done earlier" % TAG, out)
        os.unlink(self.p("release-exec.json"))
        rc, out, _, _, w3 = self.run_tool(writer=Writer(DONE), assets=Assets((0, "")))
        self.assertEqual([c[0] for c in w3.calls], ["git.ref.create"])
        self.assertNotIn("draft", [k.split(":")[1] for k in self.state() if True and k.endswith("draft")])
        os.unlink(self.p("release-exec.json"))
        rc, out, _, _, w4 = self.run_tool(writer=Writer(DONE), assets=Assets((2, "")))
        self.assertEqual(len(w4.calls), 1)
        self.assertEqual(rc, 2)
        os.unlink(self.p("release-exec.json"))
        rc, out, _, _, w5 = self.run_tool(writer=Writer(DONE, {"status": "done", "detail": {}}))
        self.assertIn("release-exec %s step 8 draft not checked: the reply has no draft id" % TAG, out)
        self.assertNotIn("%s:draft" % TAG, self.state())

    def test_delete_only_our_own_draft(self):
        self.setup_live()
        args = ("--apply", "--requester", "r1", "--delete-draft", TAG)
        rc, out, _, _, w = self.run_tool(args)
        self.assertEqual(w.calls, [])
        self.put("release-exec.json", {"%s:draft" % TAG: {"at": 1, "ref": "77"}})
        rc, out, _, _, w = self.run_tool(args, reader=Reader([{"tag_name": TAG, "draft": False}]))
        self.assertEqual((w.calls, rc), ([], 2))
        os.unlink(self.p("release-exec.%s.go" % TAG))
        rc, out, _, _, w = self.run_tool(args)
        self.assertEqual(w.calls, [])
        self.assertIn("release-exec %s step 8 draft_delete held: go file does not match the cut record" % TAG, out)
        self.put("release-exec.%s.go" % TAG, "%s %s\n" % (TAG, SHA))
        rc, out, _, _, w = self.run_tool(args, writer=Writer({"status": "done"}))
        self.assertEqual(w.calls, [("delete_draft", {"tag": TAG, "id": "77"}, "release_exec:draft_delete:%s:77" % TAG)])
        self.assertEqual(self.state(), {})

class AssetsCheck(Base):
    def test_exit_codes_map_to_ok_fail_not_checked_and_nothing_waits(self):
        self.setup_live()
        self.put("release-exec.json", {"%s:tag" % TAG: {"at": 1, "ref": "x"}, "%s:draft" % TAG: {"at": 1, "ref": "77"}})
        with mock.patch("time.sleep", side_effect=AssertionError("slept")):
            for code, text, res in ((0, "", "ok"), (1, "v1.2.3: no zip\nsecond", "fail"), (2, "", "not checked"), (None, "", "not checked")):
                a = Assets((code, text)) if code is not None else Assets((0, ""), raises=RuntimeError("x"))
                rc, out, _, asr, w = self.run_tool(assets=a)
                self.assertEqual(w.calls, [])
                self.assertEqual(len(asr.calls), 1)
                line = [ln for ln in out if " step 9 assets " in ln][0]
                self.assertTrue(line.startswith("release-exec %s step 9 assets %s" % (TAG, res)), line)
                self.assertEqual(rc, 0 if res == "ok" else 2)
        rc, out, _, _, _ = self.run_tool(assets=Assets((1, "v1.2.3: no zip\nsecond")))
        self.assertIn("no zip | second", [r["detail"] for r in self.log() if r["name"] == "assets"][-1])
        os.unlink(self.p("release-exec.json"))
        rc, out, _, asr, w = self.run_tool(writer=Writer(DONE))
        self.assertEqual(asr.calls, [TAG])
        self.assertIn("release-exec %s step 9 assets skipped: draft written in this run, read next run" % TAG, out)

class State(Base):
    def test_a_done_step_is_not_written_again_and_a_bad_state_file_is_refused(self):
        self.setup_live()
        self.run_tool(writer=Writer(DONE))
        rc, out, _, _, w = self.run_tool(assets=Assets((0, "")))
        self.assertEqual(w.calls, [])
        self.assertIn("release-exec %s step 7 tag ok: done earlier" % TAG, out)
        os.unlink(self.p("release-exec.json"))
        for kind in ("garbage", "list", "big", "dir", "fifo"):
            path = self.p("release-exec.json")
            if kind == "garbage":
                self.put("release-exec.json", "{nope")
            elif kind == "list":
                self.put("release-exec.json", "[1]")
            elif kind == "big":
                self.put("release-exec.json", '{"a": "%s"}' % ("x" * 1100000))
            elif kind == "dir":
                os.unlink(path)
                os.mkdir(path)
            else:
                os.rmdir(path)
                os.mkfifo(path)
            logs = os.path.exists(self.p("release-exec-log.jsonl"))
            size = os.path.getsize(self.p("release-exec-log.jsonl")) if logs else 0
            rc, out, _, _, w = self.run_tool()
            self.assertEqual((rc, w.calls), (1, []), kind)
            self.assertIn("REFUSED: --state %s is not a json object file" % path, out)
            self.assertEqual(os.path.getsize(self.p("release-exec-log.jsonl")) if logs else 0, size)
        os.unlink(path)
        with mock.patch.object(release_exec, "save_state", return_value=False):
            rc, out, _, _, w = self.run_tool()
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: the state file was not written: a rerun reads before it writes", out)
        self.assertEqual(len(w.calls), 1)

class Publish(Base):
    def test_publish_is_refused_with_or_without_a_go_file_and_sends_nothing(self):
        for go in (True, False):
            for name in os.listdir(self.d):
                shutil.rmtree(self.p(name)) if os.path.isdir(self.p(name)) else os.unlink(self.p(name))
            self.setup_live(go=go)
            rc, out, _, _, w = self.run_tool(writer=Writer(DONE))
            self.assertEqual(out.count("release-exec %s step 10 publish held: %s" % (TAG, REFUSE)), 1)
            self.assertIn("by hand: the release owner reads the draft check, then publishes draft %s of %s" % ("77" if go else "(id not stored)", TAG), out)
            self.assertNotIn(None, [c[0] for c in w.calls])
            self.assertTrue({c[0] for c in w.calls} <= ({"git.ref.create", "create_draft"} if go else set()))
            self.assertEqual(len(w.calls), 2 if go else 0)
        self.assertEqual(rx.OPS["publish"], None)

class Order(Base):
    def test_a_failed_step_stops_the_tag_and_publish_is_always_refused_last(self):
        self.setup_live()
        rc, out, _, asr, w = self.run_tool(writer=Writer({"status": "error"}))
        i = [n for n, ln in enumerate(out) if " step 7 tag not checked" in ln][0]
        self.assertTrue(out[i + 1].startswith("release-exec %s step 8 draft skipped" % TAG))
        self.assertTrue(out[i + 2].startswith("release-exec %s step 9 assets skipped" % TAG))
        self.assertIn(REFUSE, out[i + 3])
        self.assertEqual((len(w.calls), asr.calls, rc), (1, [], 2))
        self.assertEqual([ln for ln in out if REFUSE in ln].__len__(), 1)
        self.put("release-send.jsonl", "".join(json.dumps({"kind": "publish", "tag": t}) + "\n" for t in (TAG, TAG2)))
        self.put("cut.json", CUT)
        rc, out, _, _, w = self.run_tool(writer=Writer({"status": "error"}))
        self.assertEqual(len([ln for ln in out if REFUSE in ln]), 1)      # tag 2 stops at step 2 (its cut.json names another tag): no write steps
        self.assertTrue(any(ln.startswith("release-exec %s step 2 cut fail" % TAG2) for ln in out))

class Log(Base):
    def test_intent_line_before_the_call_and_a_dangling_intent_is_read_first(self):
        self.setup_live()
        seen = []
        w = Writer(DONE, spy=lambda op, key: seen.append([(r["name"], r["result"]) for r in self.log() if r["result"] in ("intent", "result")]))
        self.run_tool(writer=w)
        self.assertEqual(seen[0], [("tag", "intent")])
        self.assertEqual(seen[1], [("tag", "intent"), ("tag", "result"), ("draft", "intent")])
        ev = [r for r in self.log() if r["result"] in ("intent", "result")]
        self.assertEqual([(r["name"], r["result"]) for r in ev], [("tag", "intent"), ("tag", "result"), ("draft", "intent"), ("draft", "result")])
        self.assertEqual(ev[0]["key"], ev[1]["key"])
        os.unlink(self.p("release-exec.json"))
        with open(self.p("release-exec-log.jsonl"), "w") as f:
            f.write(json.dumps({"tag": TAG, "name": "tag", "result": "intent", "step": 0, "ts": 1}) + "\n")
        rc, out, _, _, w2 = self.run_tool()
        self.assertEqual(w2.calls, [])
        self.assertIn("NOT CHECKED: tag of %s may have landed, read first" % TAG, out)
        self.put("release-exec.json", {"%s:tag" % TAG: {"at": 1, "ref": "x"}})
        with open(self.p("release-exec-log.jsonl"), "w") as f:
            f.write(json.dumps({"tag": TAG, "name": "draft", "result": "intent", "step": 0, "ts": 1}) + "\n")
        rc, out, _, asr, w3 = self.run_tool(assets=Assets((0, "")))
        self.assertIn("NOT CHECKED: draft of %s may have landed, read first" % TAG, out)
        self.assertEqual((asr.calls[0], w3.calls), (TAG, []))
    def test_an_unreadable_log_is_one_not_checked_and_sends_nothing(self):
        for raw in (b"\xff\xfe not utf-8\n", b"[" * 100000 + b"\n", b'{"a":' * 70 + b"\n"):
            self.setup_live()
            open(self.p("release-exec-log.jsonl"), "wb").write(raw)
            rc, out, _, _, w = self.run_tool()
            self.assertTrue(rc == 2 and w.calls == [] and any(ln.startswith("NOT CHECKED: release-exec-log.jsonl ") and ln.endswith("no write was sent") for ln in out), (raw[:8], out))
            self.assertFalse(any("Traceback" in ln for ln in out))
            rc, out, _, _, w = self.run_tool(("--apply", "--requester", "r1", "--delete-draft", TAG))
            self.assertTrue(rc == 2 and w.calls == [] and out[0].startswith("NOT CHECKED: release-exec-log.jsonl "), out)

class Writer_(Base):
    def test_only_done_or_noop_is_ok_and_a_raising_writer_is_listed(self):
        self.setup_live()
        for status, good in (("done", True), ("noop", True), ("queued", False), ("error", False), ("conflict", False)):
            for n in ("release-exec.json", "release-exec-log.jsonl"):
                if os.path.exists(self.p(n)):
                    os.unlink(self.p(n))
            rc, out, _, _, w = self.run_tool(writer=Writer({"status": status, "detail": {"id": 5}}))
            self.assertEqual("release-exec %s step 7 tag ok: tag written" % TAG in out, good, status)
            self.assertEqual(os.path.exists(self.p("release-exec.json")), good, status)
        os.unlink(self.p("release-exec-log.jsonl"))
        rc, out, _, _, w = self.run_tool(writer=Writer(DONE, raises=RuntimeError("boom")))
        self.assertEqual(rc, 2)
        self.assertIn("release-exec %s step 7 tag not checked: the writer raised RuntimeError" % TAG, out)
        for exc in (KeyboardInterrupt, SystemExit):
            os.unlink(self.p("release-exec-log.jsonl"))
            with self.assertRaises(exc):
                self.run_tool(writer=Writer(DONE, raises=exc()))

class Keys(Base):
    def test_sources_hold_no_key_and_the_cron_line_has_no_apply(self):
        for rel_path in ("engine/bifrost/release_exec.py", "tools/release_exec.py"):
            src = open(os.path.join(ROOT, rel_path)).read()
            for bad in ("clark.updates", "RELEASE_PUBLIC_KEY", ".sig", ".pem", "key.", "shell=True", "os.system", "os.popen", "getenv", "pty", "git push", "gh api"):
                self.assertNotIn(bad, src, (rel_path, bad))
        self.assertEqual(open(os.path.join(ROOT, "tools/release_exec.py")).read().count("subprocess.run("), 1)
        out = []
        release_exec.main(["--print-cron", "--state-dir", self.d, "--repo-dir", "/ck", "--python", "/py"], out=out.append)
        for bad in ("apply", "requester", ".go", "delete"):
            self.assertNotIn(bad, " ".join(out))

class Doc(Base):
    def test_live_part_names_each_switch_and_each_step_by_hand(self):
        doc = open(os.path.join(ROOT, "docs", "release-exec-install.md")).read()
        self.assertIn("## Live part", doc)
        for part in ("release-exec.apply", "release-exec.off", "BIFROST_RELEASE_EXEC_OFF", "--requester", "allow rule", "release-exec.<tag>.go", "<tag> <sha40>", "--delete-draft",
                     "release-exec.json", REFUSE, "signing", "macOS", "remove the apply file", "3 clean dry runs", "last_cut.json"):
            self.assertIn(part, doc)


if __name__ == "__main__":
    unittest.main()
