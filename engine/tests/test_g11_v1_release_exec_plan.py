"""Row NEW-N10a: tools/release_exec.py plans the release steps of each publish request, READ steps only. Temp files and fakes: no GitHub, no Dum-E, no network."""
import json
import os
import re
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import heartbeat, release_exec as rx  # noqa: E402
import release_exec  # noqa: E402

TAG = "v1.2.3"
CUT = {"tag": TAG, "ubuntu": "pass", "macos": "pass", "published": False, "actor": "x", "when": "t"}
PUB = {"kind": "publish", "tag": TAG}


def lines(*items):
    return "".join(json.dumps(i, sort_keys=True) + "\n" for i in items)


def rel(*rows, count=None, complete=True):
    return {"releases": list(rows), "count": len(rows) if count is None else count, "complete": complete}


class Reader:
    def __init__(self, answer=None, raises=None):
        self.answer, self.raises, self.calls = answer, raises, []
    def __call__(self, op, target, payload):
        self.calls.append((op, target, payload))
        if self.raises:
            raise self.raises
        return self.answer


class Assets:
    def __init__(self, code=0, text="", raises=None):
        self.code, self.text, self.raises, self.calls = code, text, raises, []
    def __call__(self, tag):
        self.calls.append(tag)
        if self.raises:
            raise self.raises
        return self.code, self.text


def run_plan(items, cut=CUT, reader=None, assets=None):
    got = []
    reader = reader or Reader(rel())
    assets = assets or Assets()
    res = rx.plan(items, cut, release=lambda t: rx.step_release(reader, t), assets=lambda t: rx.step_assets(assets, t), on_step=got.append)
    return res, got, reader, assets


class Parse(unittest.TestCase):
    def test_kinds_bad_lines_and_not_mine_are_counted(self):
        text = "\n".join([
            json.dumps({"kind": "publish", "tag": TAG, "blocked": True}),
            json.dumps({"kind": "filing", "tag": TAG, "macos": "fail", "board_release": "Tech Debt - Priority", "release": "none"}),
            json.dumps({"kind": "alert", "to": "r", "reason": "cut_failed", "text": "t"}),
            json.dumps({"kind": "request", "tag": TAG, "request": {}}),
            "not json", "[1]", json.dumps({"kind": "other", "tag": TAG}), json.dumps({"kind": "publish", "tag": "1.2"}),
            json.dumps({"kind": "publish"}), "", json.dumps({"kind": "publish", "tag": "v2.0.0"})]) + "\n"
        got = rx.parse_send(text)
        self.assertEqual([i["kind"] for i in got["items"]], ["publish", "filing", "alert", "request", "publish"])
        self.assertEqual([n for n, _ in got["bad"]], [5, 6, 7, 8, 9])
        self.assertEqual((got["not_mine"], got["kinds"]), (1, {"alert": 1, "filing": 1, "publish": 2, "request": 1}))
        self.assertEqual(list(got["kinds"]), sorted(got["kinds"]))
    def test_nan_and_deep_nesting_are_unreadable_not_a_traceback(self):
        with self.assertRaises(rx.Unreadable):
            rx.parse_send('{"kind": "publish", "tag": "v1.0.0", "x": NaN}\n')
        for deep in ("[" * 100000, "[" * 100000 + "]" * 100000, '{"a":' * 65 + "1" + "}" * 65):
            for f in (rx.parse_send, rx.load_json):
                self.assertRaises(rx.Unreadable, f, deep + "\n")
        self.assertEqual(rx.load_json('{"a": "[[[[", "b": ["\\"["]}')["a"], "[[[[")


class Plan(unittest.TestCase):
    def test_six_steps_in_order_and_a_failed_step_stops_the_tag(self):
        res, got, reader, assets = run_plan([PUB], reader=Reader(rel({"tag_name": TAG, "draft": True})))
        self.assertEqual([(r["step"], r["name"], r["result"]) for r in res],
                         [(1, "request", "ok"), (2, "cut", "ok"), (3, "release", "ok"), (4, "assets", "ok"), (5, "macos", "ok"), (6, "publish", "held")])
        self.assertTrue(res == got and "NEW-N10b" in res[5]["detail"])
        bad = dict(CUT, ubuntu="fail")
        res, _, reader, _ = run_plan([PUB, {"kind": "publish", "tag": "v1.2.4"}], cut=bad)
        mine = [r for r in res if r["tag"] == TAG]
        self.assertEqual([r["result"] for r in mine], ["ok", "fail", "skipped", "skipped", "skipped", "skipped"])
        self.assertTrue(all("step 2" in r["detail"] for r in mine[2:]) and reader.calls == [])
        self.assertEqual([r["result"] for r in res if r["tag"] == "v1.2.4"][:2], ["ok", "fail"])
    def test_cut_step_rules(self):
        for c, want in ((CUT, "ok"), (dict(CUT, tag="v9.9.9"), "fail"), (dict(CUT, published=True), "fail"), (dict(CUT, ubuntu="not run"), "fail"), (None, "not checked")):
            self.assertEqual(rx.cut_ok(c, TAG)[0], want)


class Steps(unittest.TestCase):
    def test_each_read_step_is_one_call_and_an_unread_fact_is_not_checked(self):
        res, _, reader, assets = run_plan([PUB], reader=Reader(rel({"tag_name": TAG, "draft": True})))
        self.assertEqual(reader.calls, [("release.list", "", {"n": 200, "max_pages": 5})])
        self.assertEqual(assets.calls, [TAG])
        for rd in (Reader(None), Reader(raises=RuntimeError("x")), Reader(rel({"tag_name": "v0.0.1"}, count=0)), Reader({"releases": [], "count": None}), Reader({"releases": []})):
            res, _, _, assets = run_plan([PUB], reader=rd)
            r3 = [r for r in res if r["step"] == 3][0]
            self.assertEqual(r3["result"], "not checked", rd.answer)
            self.assertEqual(assets.calls, [])
            self.assertEqual([r["result"] for r in res if r["step"] > 3], ["skipped"] * 3)
        for a, want in ((Assets(0), "ok"), (Assets(1, "problem one\nproblem two"), "fail"), (Assets(2), "not checked"), (Assets(7), "not checked"), (Assets(raises=OSError("x")), "not checked")):
            res, _, _, _ = run_plan([PUB], reader=Reader(rel({"tag_name": TAG, "draft": True})), assets=a)
            self.assertEqual([r for r in res if r["step"] == 4][0]["result"], want)
        self.assertIn("problem one", [r for r in run_plan([PUB], reader=Reader(rel({"tag_name": TAG, "draft": True})), assets=Assets(1, "problem one\nproblem two"))[0] if r["step"] == 4][0]["detail"])
    def test_release_absent_draft_published_and_duplicate(self):
        def step3(*rows):
            res, _, _, assets = run_plan([PUB], reader=Reader(rel(*rows)))
            return [r for r in res if r["step"] == 3][0], res, assets
        r, res, assets = step3()
        self.assertEqual((r["result"], r["detail"], assets.calls), ("ok", "no release yet", []))
        self.assertEqual(step3({"tag_name": "v0.0.1"})[0]["detail"], "no release yet")
        r, res, assets = step3({"tag_name": TAG, "draft": True})
        self.assertEqual((r["result"], assets.calls), ("ok", [TAG]))
        r, res, assets = step3({"tag_name": TAG, "draft": False})
        self.assertEqual((r["result"], r["detail"], [x["result"] for x in res[3:]]), ("fail", "already published", ["skipped"] * 3))
        r, res, assets = step3({"tag_name": TAG, "draft": True}, {"tag_name": TAG, "draft": False})
        self.assertEqual(r["result"], "not checked")
    def test_macos_needs_a_filing_and_never_blocks_and_the_alert_is_only_printed(self):
        cut = dict(CUT, macos="fail")
        res, _, _, _ = run_plan([PUB], cut=cut)
        r5 = [r for r in res if r["step"] == 5][0]
        self.assertEqual((r5["result"], r5["detail"], res[5]["result"]), ("fail", "macos fail but no filing line", "skipped"))
        filing = {"kind": "filing", "tag": TAG, "macos": "fail", "board_release": "Tech Debt - Priority", "release": "none"}
        res, _, _, _ = run_plan([PUB, filing], cut=cut)
        r5 = [r for r in res if r["step"] == 5][0]
        self.assertEqual((r5["result"], res[5]["result"]), ("ok", "held"))
        self.assertIn("Tech Debt - Priority", r5["detail"])
        self.assertEqual(rx.alert_line({"kind": "alert", "reason": "cut_failed", "text": "a\nb\x07" + "z" * 400}), "release-exec alert cut_failed: a b " + "z" * (300 - 4))
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "release-send.jsonl"), "w").write(lines({"kind": "alert", "reason": "cut_missed", "text": "late", "to": "r"}))
            out = []
            self.assertEqual(release_exec.main(["--state-dir", d], reader=Reader(rel()), assets=Assets(), out=out.append, now=5), 0)
            self.assertIn("release-exec alert cut_missed: late", out)


def tool(d, items=None, raw=None, cut=CUT, reader=None, assets=None, argv=(), now=100):
    if raw is not None:
        with open(os.path.join(d, "release-send.jsonl"), "wb") as f:
            f.write(raw)
    elif items is not None:
        open(os.path.join(d, "release-send.jsonl"), "w").write(lines(*items))
    if cut is not None:
        open(os.path.join(d, "cut.json"), "w").write(json.dumps(cut))
    out = []
    rc = release_exec.main(["--state-dir", d, *argv], reader=reader or Reader(rel()), assets=assets or Assets(), out=out.append, now=now)
    return rc, out


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = t.name


class Run(Base):
    def test_dry_run_prints_a_line_per_step_and_has_no_apply_flag(self):
        rc, out = tool(self.d, [PUB], reader=Reader(rel({"tag_name": TAG, "draft": True})))
        self.assertEqual([ln.split(":")[0] for ln in out[:-1]], ["release-exec %s step %d %s %s" % (TAG, n, nm, r) for n, nm, r in
                         [(1, "request", "ok"), (2, "cut", "ok"), (3, "release", "ok"), (4, "assets", "ok"), (5, "macos", "ok"), (6, "publish", "held")]])
        self.assertEqual((rc, out[-1]), (0, "release-exec run requests=1 steps=6 ok=5 fail=0 not_checked=0 held=1 bad=0 mode=dry"))
        for flag in ("--write", "--bogus"):
            o = []
            before = os.listdir(self.d)
            with open(os.devnull, "w") as dn, __import__("contextlib").redirect_stderr(dn):
                self.assertEqual(release_exec.main(["--state-dir", self.d, flag], out=o.append), 1)
            self.assertEqual((o, os.listdir(self.d)), ([], before))
    def test_lock_and_exit_codes(self):
        import fcntl
        lk = open(os.path.join(self.d, "release-exec.lock"), "a")
        fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rd = Reader(rel())
        rc, out = tool(self.d, [PUB], reader=rd)
        self.assertEqual((rc, out), (0, ["release-exec busy: another run holds the lock, nothing done"]))
        self.assertEqual(rd.calls, [])
        lk.close()
        o = []
        self.assertEqual(release_exec.main(["--state-dir", os.path.join(self.d, "nope")], out=o.append), 1)
        self.assertTrue(o[0].startswith("REFUSED:"))
        self.assertEqual(tool(self.d, [PUB])[0], 0)
        self.assertEqual(tool(self.d, [PUB], cut=dict(CUT, ubuntu="fail"))[0], 2)
        self.assertEqual(tool(self.d, [PUB], reader=Reader(None))[0], 2)
        self.assertEqual(tool(self.d, [PUB, {"kind": "alert", "reason": "r", "text": "t"}, PUB])[0], 0)
        rc, out = tool(self.d, raw=b"garbage\n" + lines(PUB).encode())
        self.assertTrue(rc == 2 and "bad=1" in out[-1])


class Log(Base):
    def test_one_json_line_per_step_and_an_unwritable_log_stops_the_run(self):
        rc, out = tool(self.d, [PUB])
        self.assertEqual(rc, 0)
        recs = [json.loads(ln) for ln in open(os.path.join(self.d, "release-exec-log.jsonl"))]
        self.assertEqual([r["name"] for r in recs], ["request", "cut", "release", "macos", "publish"])
        for r in recs:
            self.assertEqual(sorted(r), ["detail", "name", "result", "step", "tag", "ts"])
            self.assertEqual((r["tag"], r["ts"]), (TAG, 100))
        self.assertEqual([r["step"] for r in recs], [1, 2, 3, 5, 6])      # step 4 did not run (no draft): no line
        p = os.path.join(self.d, "release-exec-log.jsonl")
        open(p, "ab").write(b'{"partial')
        tool(self.d, [PUB])
        for ln in open(p):
            json.loads(ln)
        os.remove(p)
        os.mkdir(p)
        rd = Reader(rel())
        rc, out = tool(self.d, [PUB], reader=rd)
        self.assertTrue(rc == 2 and len(out) == 1 and rd.calls == [] and out[0].startswith("NOT CHECKED: the step log cannot be written ("), out)
        os.rmdir(p)
        os.mkfifo(p)
        rc, out = tool(self.d, [PUB])
        self.assertEqual((rc, len(out)), (2, 1))
        os.remove(p)
    def test_append_log_failures_are_oserrors(self):
        with self.assertRaises(OSError):
            release_exec.append_log(os.path.join(self.d, "no", "such", "log"), {"a": 1})


class Hostile(Base):
    def one(self, rc_want=2, **kw):
        rc, out = tool(self.d, **kw)
        self.assertTrue(rc == rc_want and len(out) == 1 and "Traceback" not in out[0], out)
        return out[0]
    def test_bad_files_are_one_not_checked_line_never_a_traceback(self):
        send = os.path.join(self.d, "release-send.jsonl")
        self.assertEqual(self.one(0, cut=None), "release-exec: no send file, nothing to do")
        os.mkdir(send)
        self.assertTrue(self.one(cut=None).startswith("NOT CHECKED: release-send.jsonl "))
        os.rmdir(send)
        os.mkfifo(send)
        self.assertTrue(self.one(cut=None).startswith("NOT CHECKED: release-send.jsonl "))
        os.remove(send)
        real = os.path.join(self.d, "real")
        open(real, "w").write(lines(PUB))
        os.symlink(real, send)
        self.assertIn("symlink", self.one(cut=None))
        os.remove(send)
        with open(send, "wb") as f:
            f.truncate(64 * 1024 * 1024 + 1)
        self.assertIn("larger than", self.one(cut=None))
        self.assertIn("not UTF-8", self.one(raw=b"\xff\xfe\n", cut=None))
        for raw, word in ((b'{"kind": "publish", "tag": "v1.0.0", "x": NaN}\n', "NaN"), (b'{"x": -Infinity}\n', "Infinity"), (b"[" * 200000 + b"\n", "deeply nested"), (b"[" * 70 + b"]" * 70 + b"\n", "deeply nested")):
            self.assertIn(word, self.one(raw=raw, cut=None))
        open(send, "w").write(lines(PUB))
        cutp = os.path.join(self.d, "cut.json")
        self.assertIn("cut.json missing", self.one(cut=None))
        os.mkdir(cutp)
        self.assertTrue(self.one(cut=None).startswith("NOT CHECKED: cut.json "))
        os.rmdir(cutp)
        for raw, word in ((b"\xff", "not UTF-8"), (b'{"tag": NaN}', "NaN"), (b"[" * 200000, "deeply nested"), (b"[" * 70 + b"]" * 70, "deeply nested"), (b"[1]", "not a json object"), (b"{", "not json"), (b'{"tag": "v1.2.3"}\n' * 10000, "not json")):
            open(cutp, "wb").write(raw)
            self.assertIn(word, self.one(cut=None))
        with open(cutp, "wb") as f:
            f.truncate(1024 * 1024 + 1)
        self.assertIn("larger than", self.one(cut=None))
        os.remove(cutp)
        os.mkfifo(cutp)
        self.assertTrue(self.one(cut=None).startswith("NOT CHECKED: cut.json "))
        os.remove(cutp)
        rc, out = tool(self.d, raw=lines(*[PUB] * 10000).encode())
        self.assertEqual(rc, 0)
        self.assertIn("requests=1 ", out[-1])
    def test_keyboard_interrupt_and_system_exit_propagate(self):
        open(os.path.join(self.d, "cut.json"), "w").write(json.dumps(CUT))
        open(os.path.join(self.d, "release-send.jsonl"), "w").write(lines(PUB))
        for exc in (KeyboardInterrupt, SystemExit):
            with self.assertRaises(exc):
                release_exec.main(["--state-dir", self.d], reader=Reader(raises=exc()), assets=Assets(), out=lambda s: None)


class Cron(unittest.TestCase):
    def test_print_cron_prints_two_lines_and_installs_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            before = os.listdir(d)
            out = []
            self.assertEqual(release_exec.main(["--print-cron", "--state-dir", d, "--repo-dir", "/ck", "--python", "/py"], out=out.append), 0)
            self.assertEqual(os.listdir(d), before)
        self.assertEqual(len(out), 2)
        self.assertTrue(out[0].startswith("#") and "mkdir -p %s/logs" % d in out[0])
        self.assertEqual(out[1], "25 * * * * flock -n %s/release-exec.cron.lock timeout -k 10 900 /py /ck/tools/release_exec.py --state-dir %s --repo-dir /ck >> %s/logs/release-exec.out 2>&1 || echo \"NOT CHECKED: release-exec did not run or did not finish (lock held, timeout or error)\" >> %s/logs/release-exec.out" % (d, d, d, d))
        self.assertNotIn("apply", out[1])


class Wiring(unittest.TestCase):
    def test_jobs_key_wrapper_and_store_line(self):
        self.assertEqual(heartbeat.JOBS["release_exec"], dict(interval=3600, at="25 *", tz="UTC", schedule="hourly at minute 25"))
        tail = open(os.path.join(ROOT, "tools", "release_exec.py")).read().split('if __name__ == "__main__":')[-1]
        self.assertTrue('sys.exit(heartbeat.run("release_exec", main, os.environ.get("BIFROST_HEARTBEATS")))' in tail and "from bifrost import heartbeat" in tail)
        doc = open(os.path.join(ROOT, "docs", "row-state-stores.md")).read()
        store = [ln for ln in doc.splitlines() if "release-exec-log.jsonl" in ln]
        self.assertTrue(len(store) == 1 and "not row state" in store[0])
    def test_sources_hold_no_key_env_or_shell(self):
        for rel_path in ("engine/bifrost/release_exec.py", "tools/release_exec.py"):
            src = open(os.path.join(ROOT, rel_path)).read()
            for bad in ("clark.updates", "RELEASE_PUBLIC_KEY", ".sig", ".pem", "key.", "shell=True", "os.system", "os.popen", "getenv", "os.environ.get(\"HOME", "pty"):
                self.assertNotIn(bad, src, (rel_path, bad))
            self.assertEqual(sorted(set(re.findall(r"environ(?:\.get)?\(?\[?\"?(\w*)", src)) - {""}), ["BIFROST_HEARTBEATS", "BIFROST_RELEASE_EXEC_OFF"] if "environ" in src else [], rel_path)
            self.assertNotIn("import subprocess", open(os.path.join(ROOT, "engine/bifrost/release_exec.py")).read())
        self.assertEqual(open(os.path.join(ROOT, "tools/release_exec.py")).read().count("subprocess.run("), 1)
    def test_install_doc_has_its_parts(self):
        doc = open(os.path.join(ROOT, "docs", "release-exec-install.md")).read()
        for part in ("## What one run does", "## The six steps", "## Which step stays by hand", "## State folder", "## Install", "## Exit codes", "## NOT CHECKED"):
            self.assertIn(part, doc)
        self.assertTrue(all("`%s`" % n in doc for n in ("request", "cut", "release", "assets", "macos", "publish")))


class Review820(unittest.TestCase):
    def test_incomplete_list_not_checked_and_tag_length_capped(self):
        for answer in (rel({"tag_name": TAG, "draft": True}, complete=False), {"releases": [], "count": 0}):
            res, _, _, assets = run_plan([PUB], reader=Reader(answer))
            self.assertEqual([r for r in res if r["step"] == 3][0]["result"], "not checked")
            self.assertEqual(assets.calls, [])
        self.assertEqual([rx.valid_tag("v1.2." + "9" * n) for n in (59, 60)], [True, False])
    def test_a_lone_surrogate_prints_and_never_raises(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "release-send.jsonl"), "w").write(json.dumps({"kind": "alert", "reason": "r\ud800", "text": "t\udc00x"}) + "\n")
            got = []
            release_exec.main(["--state-dir", d], reader=Reader(rel()), assets=Assets(), out=got.append)
        self.assertTrue(any("alert" in ln for ln in got), got)
        [ln.encode("utf-8") for ln in got]
    def test_a_long_escaped_quote_line_is_one_linear_pass(self):
        evil, t0, got = '"' + '\\"' * 50000, time.monotonic(), []
        self.assertEqual(rx.parse_send(evil + "\n")["bad"], [(1, "not json")])
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "release-send.jsonl"), "w").write(lines(PUB))
            open(os.path.join(d, "cut.json"), "w").write(evil)
            self.assertEqual(release_exec.main(["--state-dir", d], reader=Reader(rel()), assets=Assets(), out=got.append), 2)
        self.assertTrue(any("cut.json" in ln for ln in got) and time.monotonic() - t0 < 5, got)


if __name__ == "__main__":
    unittest.main()
