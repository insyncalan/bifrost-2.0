"""G11 row N17 (clark-plan 2012): tools/qa_scope.py, the producer of the `scope` check line of the QA chain. Fake facts files, injected git readers and temp git repos only:
no real tool process, KV, GitHub, wo.py, crontab or clock (HOME is a temp dir)."""
import contextlib
import io
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import heartbeat, qa, qa_feed, qa_order, qa_results  # noqa: E402
import qa_scope  # noqa: E402
import qa_tick  # noqa: E402

H, B = "a" * 40, "b" * 40
NOW = 1_800_000_000
AT = "2026-11-30T01:00:00+00:00"
BODY = ("## Scope in and out\n\nIn: tools/a.py (new), docs/b.md (new), engine/tests/test_g11_v1_a.py (new). No change to qa_glue.py or any engine module.\n"
        "Facts (read on main): x\nOut: tools/other.py\n\n## Numbered points\n\n| AP1 | y |\n\n## Definition of done\n\nDoD-1 | AP1 | engine/tests/test_g11_v1_a.py::C::t\n")


def ln(check, result="pass", head=H, run_id=1, **kw):
    return dict({"check": check, "ticket": "7", "head": head, "result": result, "run_id": run_id, "finished_at": AT}, **kw)


OTHERS = [ln("test_honesty"), ln("ci")]
NEED = {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False}


def entry(body=BODY, head=H, base=B, repo="/r", lines=None):
    ls = [dict(x) for x in (OTHERS if lines is None else lines)]
    return {"start": {"repo": repo, "head": head, "base": base, "verdict_heads": [], "facts_verdict": False},
            "named": {"body": body, "added": ["tests/test_g11_v1_a.py::t"]},
            "reads": {"head": head, "need": dict(NEED), "reads": [], "oks": [], "author": "x"},
            "order": {"head": head, "need": dict(NEED), "lines": [dict(x) for x in ls]},
            "apply": {"head": head, "need": dict(NEED), "lines": [dict(x) for x in ls]}}


def numstat(*paths):
    return "".join("1\t0\t%s\0" % p for p in paths)


def git(ns, base=B, fail=False):
    def mb(repo, head):
        if fail:
            raise RuntimeError("git failed")
        return base

    def st(repo, b, head):
        if fail:
            raise RuntimeError("git failed")
        return ns
    return {"merge_base": mb, "numstat": st}


def scope_of(lines):
    return [x for x in lines if x.get("check") == "scope"]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name
        p = mock.patch.dict(os.environ, {"HOME": self.dir, "GIT_CONFIG_NOSYSTEM": "1"})
        p.start()
        self.addCleanup(p.stop)

    def put(self, obj, name="facts.json"):
        path = os.path.join(self.dir, name)
        Path(path).write_text(obj if isinstance(obj, str) else json.dumps(obj))
        return path

    def run_(self, obj, ns="", write=False, name="facts.json", **kw):
        path = self.put(obj, name) if not isinstance(obj, Path) else str(obj)
        g = git(ns, **{k: kw.pop(k) for k in ("base", "fail") if k in kw})
        return path, qa_scope.run(path, write=write, now=NOW, **g, **kw)

    def one(self, e, ns, **kw):
        path, (code, lines) = self.run_({"7": e}, ns, **kw)
        return code, lines


class Dry(Base):
    def test_dry_prints_and_writes_nothing(self):
        obj = {"7": entry(), "8": entry(body="no sections here")}
        path = self.put(obj)
        before = Path(path).read_bytes()
        st0 = os.stat(path)
        boom = mock.Mock(side_effect=AssertionError("a process was started"))
        with mock.patch("subprocess.run", boom), mock.patch("subprocess.Popen", boom):
            code, lines = qa_scope.run(path, write=False, now=NOW, **git(numstat("tools/a.py", "docs/b.md", "engine/tests/test_g11_v1_a.py")))
        self.assertEqual(Path(path).read_bytes(), before)
        self.assertEqual(os.stat(path).st_mtime_ns, st0.st_mtime_ns)
        self.assertEqual(sorted(os.listdir(self.dir)), ["facts.json"])
        self.assertEqual(boom.call_count, 0)
        self.assertEqual(lines[0], "would add scope to 1 tickets")
        self.assertIn("ticket 7: scope pass, 3 changed, 0 extra", lines)
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 8: scope: the body has 0 Scope sections") for x in lines))
        self.assertEqual(lines[-1], "qa_scope tickets=2 scoped=1 not_checked=1 written=-")
        self.assertEqual(code, 2)


class Good(Base):
    def test_good_diff_gives_a_pass_line_in_order_and_apply(self):
        ns = numstat("tools/a.py", "docs/b.md", "engine/tests/test_g11_v1_a.py")
        path, (code, lines) = self.run_({"7": entry()}, ns, write=True)
        self.assertEqual(code, 0)
        got = json.loads(Path(path).read_text())["7"]
        want = qa_results.result("scope", 0, {"ok": True, "ticket": "7", "changed": ["docs/b.md", "engine/tests/test_g11_v1_a.py", "tools/a.py"], "extra": []},
                                 "7", H, NOW, "2027-01-15T08:00:00+00:00")
        for step in ("order", "apply"):
            s = scope_of(got[step]["lines"])
            self.assertEqual(len(s), 1)
            self.assertEqual((s[0]["result"], s[0]["exit_code"], s[0]["extra_files"], s[0]["head"], s[0]["run_id"]), ("pass", 0, [], H, NOW))
            self.assertEqual(s[0]["changed"], ["docs/b.md", "engine/tests/test_g11_v1_a.py", "tools/a.py"])
            self.assertEqual(datetime_of(s[0]["finished_at"]), NOW)
            self.assertEqual(s[0]["ticket"], "7")
            self.assertEqual({k: v for k, v in s[0].items() if k != "finished_at"}, {k: v for k, v in want.items() if k != "finished_at"})
        self.assertEqual(len(got["order"]["lines"]), 3)
        self.assertIn("added scope to 1 tickets in %s" % path, lines)
        # a DoD test id counts as in scope; a directory entry covers the files under it; a bare word is never a path; a backticked word with a dot is
        body = "## Scope in and out\n\nIn: `x.py`, docs/row-texts/ (new), word/ and plain. No change to qa_glue.py.\nFacts: a\n"
        code, lines = self.one(entry(body=body + "DoD-1 | AP1 | engine/tests/test_g11_v1_z.py::C::t\n"), numstat("x.py", "docs/row-texts/a.md", "docs/row-texts/deep/b.md", "engine/tests/test_g11_v1_z.py"))
        self.assertEqual(code, 0, lines)
        self.assertTrue(any(x.startswith("ticket 7: scope pass, 4 changed, 0 extra") for x in lines), lines)
        code, lines = self.one(entry(body=body), numstat("plain", "qa_glue.py"))
        self.assertTrue(any(x.startswith("ticket 7: scope pass with extra, 2 changed, 2 extra (the read is required)") for x in lines), lines)
        self.real_git_case()

    def test_extra_file_is_a_pass_that_requires_the_read(self):
        ns = numstat("tools/a.py", "engine/bifrost/x.py")
        path, (code, lines) = self.run_({"7": entry()}, ns, write=True)
        self.assertEqual(code, 0)
        got = json.loads(Path(path).read_text())["7"]
        s = scope_of(got["order"]["lines"])[0]
        self.assertEqual((s["result"], s["exit_code"], s["extra_files"], s["changed"]), ("pass", 1, ["engine/bifrost/x.py"], ["engine/bifrost/x.py", "tools/a.py"]))
        self.assertNotEqual(s["result"], "fail")
        self.assertIn("ticket 7: scope pass with extra, 2 changed, 1 extra (the read is required)", lines)
        need = qa_results.need_with_extras(dict(NEED), got["order"]["lines"])
        self.assertIs(need["read"], True)
        self.assertEqual(scope_of(got["apply"]["lines"]), scope_of(got["order"]["lines"]))

    def real_git_case(self):
        repo = os.path.join(self.dir, "repo")
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")

        def g(*a):
            return subprocess.run(["git", "-C", repo, *a], env=env, capture_output=True, text=True, check=True).stdout.strip()
        os.makedirs(repo)
        g("init", "-q", "-b", "main")
        Path(repo, "r.txt").write_text("r")
        g("add", "."), g("commit", "-q", "-m", "r")
        g("update-ref", "refs/remotes/origin/main", "HEAD")
        base = g("rev-parse", "HEAD")
        os.makedirs(os.path.join(repo, "tools"))
        Path(repo, "tools", "a.py").write_text("x\n")
        g("add", "."), g("commit", "-q", "-m", "a")
        head = g("rev-parse", "HEAD")
        e = entry(head=head, base=base, repo=repo)
        path = self.put({"7": e})
        code, lines = qa_scope.run(path, write=False, now=NOW)
        self.assertEqual(code, 0, lines)
        self.assertIn("ticket 7: scope pass, 1 changed, 0 extra", lines)
        e["start"]["base"] = B
        code, lines = qa_scope.run(self.put({"7": e}), write=False, now=NOW)
        self.assertEqual(code, 2)
        self.assertTrue(any("base differs" in x for x in lines))


def datetime_of(s):
    from datetime import datetime
    return int(datetime.fromisoformat(s).timestamp())


class Guarded(Base):
    def test_guarded_path_is_always_extra_even_when_named(self):
        body = ("## Scope in and out\n\nIn: tools/a.py (new), .github/workflows/x.yml, CODEOWNERS, docs/CODEOWNERS, tools/qa_server/qa_run.sh, engine/bifrost/qa_feed.py, engine/bifrost/qa.py.\nFacts: x\n")
        guarded = [".github/workflows/x.yml", "CODEOWNERS", "docs/CODEOWNERS", "tools/qa_server/qa_run.sh", "engine/bifrost/qa_feed.py", "engine/bifrost/qa.py"]
        path, (code, lines) = self.run_({"7": entry(body=body)}, numstat("tools/a.py", *guarded, ".github/other.md"), write=True)
        s = scope_of(json.loads(Path(path).read_text())["7"]["order"]["lines"])[0]
        self.assertEqual(s["extra_files"], sorted(guarded + [".github/other.md"]))
        self.assertEqual(s["result"], "pass")
        self.assertIn("tools/a.py", s["changed"])
        self.assertNotIn("tools/a.py", s["extra_files"])
        self.assertIn("ticket 7: scope pass with extra, 8 changed, 7 extra (the read is required)", lines)
        self.assertIs(qa_results.need_with_extras(dict(NEED), [s])["read"], True)
        # a look-alike is not guarded
        code, lines = self.one(entry(body="## Scope in and out\n\nIn: tools/qa_servers.py, docs/github/CODEOWNERS_x.md, engine/bifrost/q.py.\nFacts: x\n"),
                               numstat("tools/qa_servers.py", "docs/github/CODEOWNERS_x.md", "engine/bifrost/q.py"))
        self.assertIn("ticket 7: scope pass, 3 changed, 0 extra", lines)


class Absent(Base):
    def test_absent_source_is_not_checked_and_drops_an_old_scope_line(self):
        old = [ln("scope", run_id=9)] + OTHERS
        good = numstat("tools/a.py")
        e_nobody = entry(lines=old)
        e_nobody["named"] = {"added": []}
        e_nohead = entry(lines=old, head="zz")
        e_norepo = entry(lines=old, repo="")
        e_empty = entry(lines=old)
        e_noin = entry(lines=old, body="## Scope in and out\n\nIn: nothing named here.\nFacts: x\n")
        cases = {"1": (e_nobody, good, {}, "no body"), "2": (e_nohead, good, {}, "no head"), "3": (e_norepo, good, {}, "no repo"),
                 "4": (entry(lines=old), good, {"base": "c" * 40}, "base differs"), "5": (entry(lines=old), good, {"fail": True}, "diff not read"),
                 "6": (e_empty, "", {}, "empty diff"), "7": (e_noin, good, {}, "no In paths")}
        for t, (e, ns, kw, why) in cases.items():
            path, (code, lines) = self.run_({t: e}, ns, write=True, **kw)
            self.assertEqual(code, 2, why)
            self.assertTrue(any(x.startswith("NOT CHECKED: ticket %s: scope: %s" % (t, why)) for x in lines), (why, lines))
            self.assertIn("ticket %s: scope line of the facts file dropped: made from the diff and the ticket body only" % t, lines)
            got = json.loads(Path(path).read_text())[t]
            for step in ("order", "apply"):
                self.assertEqual(scope_of(got[step]["lines"]), [], why)
                self.assertEqual([x["check"] for x in got[step]["lines"]], ["test_honesty", "ci"])
        # the other tickets are still done
        path, (code, lines) = self.run_({"1": entry(lines=old), "2": e_nobody}, good, write=True)
        got = json.loads(Path(path).read_text())
        self.assertEqual(len(scope_of(got["1"]["order"]["lines"])), 1)
        self.assertEqual(scope_of(got["1"]["order"]["lines"])[0]["run_id"], NOW)
        self.assertEqual(scope_of(got["2"]["order"]["lines"]), [])
        self.assertEqual(code, 2)


class Sections(Base):
    def test_two_scope_sections_or_two_in_lines_are_not_checked(self):
        ns = numstat("tools/a.py")
        two = "## Scope in and out\n\nIn: tools/a.py.\n\n## Other\n\n## scope IN and OUT\n\nIn: tools/a.py.\n"
        none = "## Numbered points\n\nIn: tools/a.py.\n"
        twoin = "## Scope in and out\n\nIn: tools/a.py.\nIn: tools/b.py.\n"
        for body, why in ((two, "the body has 2 Scope sections"), (none, "the body has 0 Scope sections"), (twoin, "the body has 2 In: lines")):
            code, lines = self.one(entry(body=body), ns)
            self.assertEqual(code, 2, why)
            self.assertTrue(any(x.startswith("NOT CHECKED: ticket 7: scope: %s" % why) for x in lines), (why, lines))
        # a heading and an In: line inside a ``` fence do not count; the section ends at the next ## heading; the sentence cut works
        fenced = "```\n## Scope in and out\nIn: engine/x.py\n```\n## Scope in and out\n\nIn: tools/a.py (new). No change to qa_glue.py after the list.\nFacts: tools/f.py\n\n## Next\n\nIn: tools/z.py\n"
        code, lines = self.one(entry(body=fenced), numstat("tools/a.py", "qa_glue.py", "tools/f.py", "tools/z.py"))
        self.assertEqual(code, 0, lines)
        self.assertIn("ticket 7: scope pass with extra, 4 changed, 3 extra (the read is required)", lines)
        # the In text goes over lines until Facts, Out: or Rule used
        multi = "## Scope in and out\n\nIn: tools/a.py (new),\ndocs/b.md (new).\nOut: tools/c.py\n"
        code, lines = self.one(entry(body=multi), numstat("tools/a.py", "docs/b.md", "tools/c.py"))
        self.assertIn("ticket 7: scope pass with extra, 3 changed, 1 extra (the read is required)", lines)


class Huge(Base):
    def test_huge_diff_body_and_in_list_are_not_checked(self):
        def nc(e, ns, why, **kw):
            code, lines = self.one(e, ns, **kw)
            self.assertEqual(code, 2, why)
            self.assertTrue(any(x.startswith("NOT CHECKED: ticket 7: scope: too large") for x in lines), (why, lines))
        nc(entry(), numstat(*["tools/f%d.py" % i for i in range(2001)]), "2001 paths")
        nc(entry(), numstat("tools/" + "a" * 300 + ".py"), "path of 301 chars")
        nc(entry(), numstat("tools/a\nb.py"), "newline in path")
        nc(entry(body=BODY + "x" * (1 << 20)), numstat("tools/a.py"), "body over 1 MiB")
        many = "## Scope in and out\n\nIn: " + ", ".join("tools/f%d.py" % i for i in range(201)) + ".\nFacts: x\n"
        nc(entry(body=many), numstat("tools/f1.py"), "201 In paths")
        # exactly at the limits: still checked
        ok = "## Scope in and out\n\nIn: " + ", ".join("tools/f%d.py" % i for i in range(200)) + ".\nFacts: x\n"
        code, lines = self.one(entry(body=ok), numstat(*["tools/f%d.py" % i for i in range(2000)]))
        self.assertEqual(code, 0, lines[:3])
        # an entry that is no path is not taken and is listed in the line
        odd = "## Scope in and out\n\nIn: tools/a.py, tools/, ./, /, a/../b.py, src/*.py, `.`.\nFacts: x\n"
        code, lines = self.one(entry(body=odd), numstat("tools/a.py", "tools/z.py"))
        self.assertEqual(code, 0, lines)
        line = [x for x in lines if x.startswith("ticket 7:")][0]
        self.assertTrue(line.startswith("ticket 7: scope pass with extra, 2 changed, 1 extra (the read is required)"), line)
        for bad in ("tools/", "a/../b.py", "src/*.py"):
            self.assertIn(bad, line)
        self.assertIn("not taken as a path", line)
        # git output over the limit or past the timeout is NOT CHECKED, not read to the end
        with mock.patch.object(qa_scope, "MAX_GIT", 5):
            repo = os.path.join(self.dir, "repo")
            os.makedirs(repo)
            env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
            subprocess.run(["git", "-C", repo, "init", "-q"], env=env, check=True)
            with self.assertRaises(Exception):
                qa_scope.git_merge_base(repo, H)
            with self.assertRaises(qa_scope.TooLarge):
                qa_scope._git(["--version"], repo)
        self.assertEqual((qa_scope.MAX_GIT, qa_scope.GIT_TIMEOUT), (8 << 20, 120))


class Write(Base):
    def test_write_is_atomic_0600_and_touches_only_scope_lines(self):
        obj = {"7": entry(lines=[ln("scope", run_id=3)] + OTHERS), "8": entry(body="none", lines=[ln("scope", run_id=3)] + OTHERS), "9": entry()}
        obj["7"]["extra_key"] = {"keep": [1, 2]}
        path = self.put(obj)
        os.chmod(path, 0o644)
        calls = []
        real = os.replace

        def rep(src, dst, *a, **k):
            calls.append((src, dst))
            return real(src, dst, *a, **k)
        with mock.patch("os.replace", rep):
            code, lines = qa_scope.run(path, write=True, now=NOW, **git(numstat("tools/a.py")))
        self.assertEqual(len(calls), 1)
        self.assertEqual((os.path.dirname(calls[0][0]), calls[0][1]), (os.path.dirname(path), path))
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(os.listdir(self.dir), ["facts.json"])
        got = json.loads(Path(path).read_text())

        def strip(o):
            o = json.loads(json.dumps(o))
            for e in o.values():
                for s in ("order", "apply"):
                    e[s]["lines"] = [x for x in e[s]["lines"] if x.get("check") != "scope"]
            return o
        self.assertEqual(strip(got), strip(obj))
        self.assertEqual(len(scope_of(got["7"]["order"]["lines"])), 1)
        self.assertEqual(scope_of(got["8"]["apply"]["lines"]), [])
        self.assertEqual(len(scope_of(got["9"]["apply"]["lines"])), 1)
        self.assertEqual(code, 2)
        # N7b rewrote the file meanwhile: nothing is written
        path2 = self.put({"7": entry()}, "f2.json")

        def between():
            Path(path2).write_text(json.dumps({"7": entry(), "late": 1}))
        code, lines = qa_scope.run(path2, write=True, now=NOW, _between=between, **git(numstat("tools/a.py")))
        self.assertEqual(code, 2)
        self.assertIn("NOT CHECKED: --facts changed while it was read, nothing written", lines)
        self.assertEqual(json.loads(Path(path2).read_text())["late"], 1)
        self.assertEqual(sorted(os.listdir(self.dir)), ["f2.json", "facts.json"])


class Hostile(Base):
    def test_hostile_facts_are_refused_or_not_checked_never_a_traceback(self):
        d = self.dir
        refused = {}
        fifo = os.path.join(d, "fifo")
        os.mkfifo(fifo)
        refused["fifo"] = fifo
        real = self.put({"7": entry()}, "real.json")
        link = os.path.join(d, "link")
        os.symlink(real, link)
        refused["link"] = link
        refused["dir"] = d
        refused["device"] = "/dev/null"
        big = os.path.join(d, "big.json")
        with open(big, "wb") as f:
            f.truncate((16 << 20) + 1)
        refused["big"] = big
        refused["missing"] = os.path.join(d, "nope.json")
        for name, p in refused.items():
            code, lines = qa_scope.run(p, write=False, now=NOW, **git(""))
            self.assertEqual(code, 1, name)
            self.assertEqual(len(lines), 1, name)
            self.assertTrue(lines[0].startswith("REFUSED: --facts %s is not a regular file" % p), (name, lines))
        bad = {"utf8": b"\xff\xfe{", "nan": b'{"7": NaN}', "inf": b'{"7": Infinity}', "deep": b"[" * 100000, "list": b"[]", "str": b'"x"', "empty": b""}
        for name, raw in bad.items():
            p = os.path.join(d, name + ".json")
            Path(p).write_bytes(raw)
            code, lines = qa_scope.run(p, write=True, now=NOW, **git(""))
            self.assertEqual(code, 2, name)
            self.assertEqual(len(lines), 1, name)
            self.assertTrue(lines[0].startswith("NOT CHECKED: "), (name, lines))
            self.assertEqual(Path(p).read_bytes(), raw)
        e_lines = entry()
        e_lines["order"]["lines"] = "no"
        obj = {"7": entry(), "x": entry(), "8": "not an object", "9": e_lines, "10": {"start": 1}}
        path, (code, lines) = self.run_(obj, numstat("tools/a.py"), write=True)
        self.assertEqual(code, 2)
        for t in ("x", "8", "9", "10"):
            self.assertTrue(any(x.startswith("NOT CHECKED: ticket %s: scope: " % t) for x in lines), (t, lines))
        self.assertIn("ticket 7: scope pass, 1 changed, 0 extra", lines)
        got = json.loads(Path(path).read_text())
        self.assertEqual(got["8"], "not an object")
        self.assertEqual(got["9"]["order"]["lines"], "no")
        # every printed word is escaped; a ticket id with a newline cannot forge a summary line
        code, lines = qa_scope.run(self.put({"1\nqa_scope tickets=0": entry()}), now=NOW, **git(""))
        self.assertTrue(all("\n" not in x for x in lines))
        # the CLI never raises on a hostile file and Ctrl-C and exit propagate
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(qa_scope.main(["--facts", os.path.join(d, "deep.json")]), 2)
            self.assertEqual(qa_scope.main(["--facts", fifo]), 1)
        self.assertNotIn("Traceback", out.getvalue())
        with mock.patch.object(qa_scope, "_ticket", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                qa_scope.run(real, now=NOW, **git(""))
        with mock.patch.object(qa_scope, "_ticket", side_effect=SystemExit(5)):
            with self.assertRaises(SystemExit):
                qa_scope.run(real, now=NOW, **git(""))


class Consumer(Base):
    def test_scope_line_ends_the_owed_scope_and_qa_still_needs_the_other_checks(self):
        need = qa.required({"size": "S", "risk": "none"}, qa.computed(5, ["tools/a.py"]))
        self.assertFalse(need["read"])
        path, (code, lines) = self.run_({"7": entry()}, numstat("tools/a.py"), write=True)
        got = json.loads(Path(path).read_text())["7"]["order"]["lines"]
        o = qa_order.build_order("7", H, need, got)
        self.assertEqual((o["result"], o["owed"]), ("ready", []))
        self.assertEqual(qa.verdict(need, qa.latest(got), H), "QA_PASSED")
        none = [x for x in got if x["check"] != "scope"]
        o = qa_order.build_order("7", H, need, none)
        self.assertEqual((o["result"], o["owed"]), ("waiting", ["scope"]))
        self.assertIsNone(qa.verdict(need, qa.latest(none), H))
        short = [x for x in got if x["check"] != "ci"]
        self.assertEqual(qa_order.build_order("7", H, need, short)["owed"], ["ci"])
        self.assertIsNone(qa.verdict(need, qa.latest(short), H))
        # an extra file: the read becomes required and QA waits for it
        path, (code, lines) = self.run_({"7": entry()}, numstat("tools/a.py", "engine/bifrost/x.py"), write=True, name="f2.json")
        gx = json.loads(Path(path).read_text())["7"]["order"]["lines"]
        nx = qa_results.need_with_extras(need, gx)
        self.assertIs(nx["read"], True)
        o = qa_order.build_order("7", H, nx, gx)
        self.assertEqual((o["result"], o["owed"]), ("waiting", ["read"]))
        self.assertIsNone(qa.verdict(nx, qa.latest(gx), H))
        # the QA tick over fake rows reads the file without "facts not read"
        rows = {"7": {"row": 7, "stage": 3, "stage_numbering": 2, "sub_state": "qa"}}
        facts = json.loads(Path(self.run_({"7": entry()}, numstat("tools/a.py"), write=True, name="f3.json")[0]).read_text())
        rc, rep, nc = qa_tick.kv_run(rows, facts)
        self.assertIsNotNone(rep)
        self.assertNotIn("facts not read", json.dumps(rep) + "\n".join(nc))


class GitTimeout(Base):
    def fake_git(self, body):
        d = os.path.join(self.dir, "bin")
        os.makedirs(d, exist_ok=True)
        f = os.path.join(d, "git")
        Path(f).write_text("#!/bin/sh\n" + body)
        os.chmod(f, 0o755)
        return mock.patch.dict(os.environ, {"PATH": d + os.pathsep + os.environ.get("PATH", "")})

    def test_sleeping_git_times_out_fast_is_killed_and_not_checked(self):
        import time
        pidf = os.path.join(self.dir, "pid")
        with self.fake_git('echo $$ > "%s"\nexec sleep 6\n' % pidf), mock.patch.object(qa_scope, "GIT_TIMEOUT", 1):
            t0 = time.monotonic()
            with self.assertRaises(qa_scope.NotChecked) as cm:
                qa_scope._git(["merge-base", "x", "y"], self.dir)
            took = time.monotonic() - t0
        self.assertLess(took, 3.5)
        self.assertNotIsInstance(cm.exception, qa_scope.TooLarge)
        self.assertIn("timed out", str(cm.exception))
        pid = int(Path(pidf).read_text())
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        # through run(): the ticket is NOT CHECKED, not a traceback
        with self.fake_git("exec sleep 6\n"), mock.patch.object(qa_scope, "GIT_TIMEOUT", 1):
            t0 = time.monotonic()
            path = self.put({"7": entry()})
            code, lines = qa_scope.run(path, now=NOW)
            self.assertLess(time.monotonic() - t0, 3.5)
        self.assertEqual(code, 2)
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 7: scope: diff not read") for x in lines), lines)

    def test_flooding_git_is_capped_and_killed(self):
        with self.fake_git("exec yes\n"), mock.patch.object(qa_scope, "GIT_TIMEOUT", 20), mock.patch.object(qa_scope, "MAX_GIT", 1 << 16):
            with self.assertRaises(qa_scope.TooLarge):
                qa_scope._git(["diff"], self.dir)


class OldLineNoApply(Base):
    def test_old_scope_line_is_dropped_when_apply_lines_are_missing(self):
        for missing in ("apply", "order"):
            e = entry(lines=[ln("scope", run_id=9)] + OTHERS)
            del e[missing]["lines"]
            e["apply" if missing == "order" else "order"]["lines"] = [ln("scope", run_id=9)] + OTHERS
            path, (code, lines) = self.run_({"7": e}, numstat("tools/a.py"), write=True)
            self.assertEqual(code, 2, missing)
            self.assertTrue(any(x.startswith("NOT CHECKED: ticket 7: scope: no %s lines" % missing) for x in lines), lines)
            got = json.loads(Path(path).read_text())["7"]
            other = "order" if missing == "apply" else "apply"
            self.assertEqual(scope_of(got[other]["lines"]), [], missing)
            self.assertEqual([x["check"] for x in got[other]["lines"]], ["test_honesty", "ci"])


class GuardedTools(Base):
    def test_qa_and_exit_tick_tools_named_in_in_are_still_extra(self):
        for name in ("qa_scope.py", "qa_tick.py", "qa_facts_make.py", "qa_submit.py", "qa_tick_run.py", "exit_tick.py"):
            f = "tools/" + name
            body = "## Scope in and out\n\nIn: tools/a.py (new), %s.\nFacts: x\n" % f
            path, (code, lines) = self.run_({"7": entry(body=body)}, numstat("tools/a.py", f), write=True)
            s = scope_of(json.loads(Path(path).read_text())["7"]["order"]["lines"])[0]
            self.assertEqual(s["result"], "pass", f)
            self.assertEqual(s["extra_files"], [f], f)
            self.assertIs(qa_results.need_with_extras(dict(NEED), [s])["read"], True, f)
            self.assertIn("ticket 7: scope pass with extra, 2 changed, 1 extra (the read is required)", lines)


class Doc(unittest.TestCase):
    def test_doc_names_order_after_n7b_guarded_list_and_no_new_tick(self):
        doc = Path(ROOT, "docs", "qa-scope-install.md").read_text()
        src = Path(ROOT, "tools", "qa_scope.py").read_text()
        self.assertNotIn("qa_scope", heartbeat.JOBS)
        self.assertNotIn("heartbeat.run", src)
        self.assertNotIn("import heartbeat", src)
        self.assertIn("same wrapper pass as qa_facts_make", doc)
        self.assertRegex(doc, r"N7b.{0,200}then.{0,60}N17")
        self.assertIn("python3 tools/qa_scope.py --facts FILE --write", doc)
        self.assertIn("--facts FILE", doc)
        self.assertNotIn("--now", doc)
        self.assertRegex(doc, r"(?i)after qa_facts_make and before qa_tick")
        for g in qa_scope.GUARDED:
            self.assertIn(g, doc)
        self.assertRegex(doc, r"(?i)--write.{0,80}only switch")
        self.assertRegex(doc, r"qa_tick --apply.{0,80}off")
        self.assertRegex(doc, r"(?i)no new tick")


if __name__ == "__main__":
    unittest.main()
