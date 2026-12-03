"""Row 1991 (G11, N7b): tools/qa_facts_make.py builds the facts file that tools/qa_tick.py --facts reads, from the QA Server run folders (tools/qa_server/qa_run.sh writes RUNS/<pr>-<head8>/).
Everything runs on fake run folders in temp dirs, fake KV rows, an injected runner, injected git readers and a temp HOME: no real qa_run.sh, KV, GitHub, wo.py, crontab or clock."""
import contextlib
import fcntl
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import qa_facts_make as qfm  # noqa: E402
import qa_tick  # noqa: E402
from bifrost import qa_glue  # noqa: E402
from tests import kvfake_merge as fk  # noqa: E402

H, H2, BASE = "a" * 40, "b" * 40, "c" * 40
STAMP = 1764720000
BODY = "Row 1991\nDoD-1 | the entry | engine/tests/test_g11_v1_qa_facts_make.py::Entry::test_a\nSize: M\nRisk: data\n"
CHANGED = ["tests/test_g11_v1_qa_facts_make.py::test_a"]
GOOD = {"ok": True, "files": ["tests/test_x.py"], "deleted": [], "skips": [], "asserts": [], "errors": []}
BAD = {"ok": False, "files": ["tests/test_x.py"], "deleted": [], "skips": ["tests/test_x.py:3"], "asserts": [], "errors": []}
CI_OK = [{"name": "engine", "status": "completed", "conclusion": "success"}]


def row(n, pr, head=H, stage=3):
    return {"row": int(n), "stage": stage, "stage_numbering": 2, "sub_state": "qa", "pr": pr, "gh_state": {"head_sha": head}}


class Handle:
    """What the CLI is given instead of the KV: rows() and close() only; every write method is absent, and every call is recorded."""
    def __init__(self, rows):
        self._rows, self.calls = rows, []

    def rows(self):
        self.calls.append("rows")
        return dict(self._rows)

    def close(self):
        self.calls.append("close")


def make_run(runs, pr, head, verdict, honesty=None, ci=None, stamp=STAMP):
    d = os.path.join(runs, "%s-%s" % (pr, head[:8]))
    os.makedirs(d, exist_ok=True)
    vp = os.path.join(d, "verdict.txt")
    with open(vp, "w") as f:
        f.write("some earlier line\n" + verdict + "\n")
    os.utime(vp, (stamp, stamp))
    if honesty is not None:
        with open(os.path.join(d, "test_honesty.json"), "w") as f:
            json.dump(honesty, f)
    if ci is not None:
        with open(os.path.join(d, "ci_runs.json"), "w") as f:
            json.dump(ci, f)
    return d


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = self.tmp.name
        self.runs = os.path.join(self.t, "runs")
        os.makedirs(self.runs)
        self.out = os.path.join(self.t, "facts.json")
        self.bodies = os.path.join(self.t, "bodies.json")
        self.write_json(self.bodies, {"1991": BODY, "1992": BODY})
        self.runner_calls = []
        self.runner_rc = 0
        self.home = os.path.join(self.t, "home")
        os.makedirs(self.home)
        old = os.environ.get("HOME")
        os.environ["HOME"] = self.home
        self.addCleanup(lambda: os.environ.__setitem__("HOME", old) if old is not None else os.environ.pop("HOME", None))

    def write_json(self, path, obj):
        with open(path, "w") as f:
            json.dump(obj, f)

    def runner(self, pr, checkout, runs, timeout):
        self.runner_calls.append((pr, checkout, runs, timeout))
        if isinstance(self.runner_rc, BaseException):
            raise self.runner_rc
        return self.runner_rc

    def main(self, rows, *args, runner=None, bodies=True, base=True):
        h = Handle(rows)
        self.h = h
        argv = ["--repo", "/some/checkout", "--runs", self.runs]
        if bodies:
            argv += ["--bodies", self.bodies]
        argv += list(args)
        buf = io.StringIO()
        kw = {"kv_open": lambda: h, "runner": runner or self.runner, "merge_base": lambda repo, head: BASE, "changed": lambda repo, base_, head: list(CHANGED)}
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            code = qfm.main(argv, out=print, **kw)
        return code, buf.getvalue()

    def tree(self):
        out = []
        for r, ds, fs in os.walk(self.t):
            out += [os.path.join(r, x) for x in ds + fs]
        return sorted(out)


class Dry(Base):
    def test_dry_prints_and_writes_nothing(self):
        make_run(self.runs, 77, H, "QA 77 %s PASS" % H[:8], GOOD, CI_OK)
        before = self.tree()
        code, text = self.main({"1991": row(1991, 77)}, "--out", self.out)
        self.assertEqual(code, 0, text)
        self.assertIn("would write 1 tickets", text)
        self.assertIn('"test_honesty"', text)                       # the facts it would write are printed
        self.assertEqual(self.tree(), before)                       # 0 files
        self.assertFalse(os.path.exists(self.out))
        self.assertEqual(self.runner_calls, [])                     # 0 runner calls
        self.assertEqual(self.h.calls, ["rows", "close"])           # the KV handle was only read
        code2, text2 = self.main({"1991": row(1991, 77)})           # dry needs no --out at all
        self.assertEqual((code2, "would write 1 tickets" in text2), (0, True))


class Lines(Base):
    def test_test_honesty_line_uses_the_pr_ref_and_the_row_ticket(self):
        d = make_run(self.runs, 77, H, "QA 77 %s PASS" % H[:8], GOOD, CI_OK)
        lines, valid = qfm.lines_of(d, "1991", 77, H)
        th = [x for x in lines if x["check"] == "test_honesty"][0]
        self.assertTrue(valid)
        self.assertEqual(th, {"check": "test_honesty", "ticket": "1991", "head": H, "result": "pass", "run_id": STAMP, "finished_at": th["finished_at"], "exit_code": 0,
                              "files": ["tests/test_x.py"], "deleted": [], "skips": [], "asserts": [], "errors": []})
        self.assertTrue(th["finished_at"].startswith("2025-12-03T"))
        d2 = make_run(self.runs, 78, H2, "QA 78 %s QA_FAILED test_honesty" % H2[:8], BAD)
        lines2, _ = qfm.lines_of(d2, "1992", 78, H2)
        self.assertEqual([x for x in lines2 if x["check"] == "test_honesty"][0]["result"], "fail")
        d3 = make_run(self.runs, 79, H, "QA 79 %s PASS" % H[:8], GOOD)          # the ref in verdict.txt is the PR, not the row
        for ticket_ref, head in ((1991, H), (77, H)):                          # the row number as the ref, a wrong PR
            with self.assertRaises(qfm.NotChecked):
                qfm.lines_of(d3, "1991", ticket_ref, head)
        make_run(self.runs, 80, H, "QA 80 %s PASS" % H2[:8], GOOD)             # a verdict for another head8
        with self.assertRaises(qfm.NotChecked):
            qfm.lines_of(os.path.join(self.runs, "80-%s" % H[:8]), "1991", 80, H)
        with self.assertRaises(qfm.NotChecked):                                # no folder
            qfm.lines_of(os.path.join(self.runs, "81-%s" % H[:8]), "1991", 81, H)

    def test_ci_line_gets_the_head_sha_the_file_does_not_carry(self):
        def ci(pr, runs):
            d = make_run(self.runs, pr, H, "QA %d %s PASS" % (pr, H[:8]), GOOD, runs)
            return [x for x in qfm.lines_of(d, "1991", pr, H)[0] if x["check"] == "ci"]
        self.assertTrue(all("head_sha" not in r for r in CI_OK))
        self.assertEqual([x["result"] for x in ci(1, CI_OK)], ["pass"])
        self.assertEqual([x["result"] for x in ci(2, [{"name": "engine", "status": "completed", "conclusion": "failure"}])], ["fail"])
        self.assertEqual([x["result"] for x in ci(3, [{"name": "engine", "status": "in_progress", "conclusion": None}])], ["not checked"])
        self.assertEqual(ci(4, None), [])                                      # a local run has no ci_runs.json: no line
        d = make_run(self.runs, 5, H, "QA 5 %s PASS" % H[:8], GOOD)
        with open(os.path.join(d, "ci_runs.json"), "w") as f:
            f.write("not json")
        self.assertEqual([x["result"] for x in qfm.lines_of(d, "1991", 5, H)[0] if x["check"] == "ci"], ["not checked"])

    def test_server_line_and_run_stamp(self):
        def server(pr, verdict):
            d = make_run(self.runs, pr, H, verdict, GOOD)
            ls = qfm.lines_of(d, "1991", pr, H)[0]
            return [x for x in ls if x["check"] == "server"]
        s = server(1, "QA 1 %s QA_FAILED tests:test_a" % H[:8])
        self.assertEqual([x["result"] for x in s], ["fail"])
        self.assertEqual((s[0]["run_id"], s[0]["ticket"], s[0]["head"]), (STAMP, "1991", H))
        self.assertEqual([x["result"] for x in server(2, "QA 2 %s QA_FAILED npm_ci" % H[:8])], ["fail"])
        self.assertEqual([x["result"] for x in server(3, "QA 3 %s PASS" % H[:8])], ["pass"])
        self.assertEqual([x["result"] for x in server(4, "QA 4 %s NOT_CHECKED ci" % H[:8])], ["not checked"])      # was []: any NOT_CHECKED verdict is now a not-checked server line
        self.assertEqual([x["result"] for x in server(5, "QA 5 %s QA_FAILED test_honesty" % H[:8])], ["fail"])    # was []: any QA_FAILED verdict is now a failing server line
        d = make_run(self.runs, 6, H, "QA 6 %s PASS" % H[:8], GOOD, CI_OK, stamp=STAMP + 5)
        for x in qfm.lines_of(d, "1991", 6, H)[0]:                             # every line carries the stamp of verdict.txt, whole seconds
            self.assertEqual(x["run_id"], STAMP + 5)
            self.assertEqual(x["finished_at"], qfm.qa_glue.run_stamp(d)[1])


class Entry(Base):
    def test_entry_has_start_named_order_apply_and_no_invented_scope(self):
        make_run(self.runs, 77, H, "QA 77 %s PASS" % H[:8], GOOD, CI_OK)
        lines = qfm.lines_of(os.path.join(self.runs, "77-%s" % H[:8]), "1991", 77, H)[0]
        e = qfm.build_entry("1991", row(1991, 77), BODY, self.runs, "/some/checkout", lambda r, h: BASE, lambda r, b, h: list(CHANGED))
        need = {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False}
        self.assertEqual(e, {"start": {"repo": "/some/checkout", "head": H, "base": BASE, "verdict_heads": [H], "facts_verdict": True},
                             "named": {"body": BODY, "added": CHANGED},
                             "order": {"head": H, "need": need, "lines": lines},
                             "apply": {"head": H, "need": need, "lines": lines}})
        self.assertEqual(sorted(x["check"] for x in lines), ["ci", "server", "test_honesty"])
        self.assertNotIn("scope", [x["check"] for x in e["apply"]["lines"]])
        bad = [(None, row(1991, 77)), (BODY, row(1991, None)), (BODY, row(1991, 77, head="abc")), (BODY, row(1991, 77, head=H2))]
        for body, r in bad:                                                    # no body, no pr, no full head, no run folder for the head
            with self.assertRaises(qfm.NotChecked):
                qfm.build_entry("1991", r, body, self.runs, "/some/checkout", lambda x, h: BASE, lambda x, b, h: [])

        def no_base(r, h):
            raise RuntimeError("git merge-base failed")
        with self.assertRaises(qfm.NotChecked):
            qfm.build_entry("1991", row(1991, 77), BODY, self.runs, "/some/checkout", no_base, lambda x, b, h: [])
        with self.assertRaises(qfm.NotChecked):
            qfm.build_entry("1991", row(1991, 77), BODY, self.runs, "/some/checkout", lambda x, h: "nope", lambda x, b, h: [])


class Write(Base):
    def setUp(self):
        super().setUp()
        make_run(self.runs, 77, H, "QA 77 %s PASS" % H[:8], GOOD, CI_OK)

    def test_write_is_atomic_0600_and_refuses_hostile_out(self):
        self.write_json(self.out, {"9999": {"old": True}})
        os.chmod(self.out, 0o644)
        code, text = self.main({"1991": row(1991, 77), "1992": row(1992, 78)}, "--out", self.out, "--write")
        self.assertEqual(code, 2, text)                                         # 1992 has no run folder: NOT CHECKED, left out
        self.assertIn("NOT CHECKED: ticket 1992: no QA run folder for head %s (RUNS/78-%s)" % (H[:8], H[:8]), text)
        self.assertIn("wrote 1 tickets to %s" % self.out, text)
        with open(self.out) as f:
            got = json.load(f)
        self.assertEqual(sorted(got), ["1991"])                                 # the old entry of an earlier run did not stay, no half entry
        self.assertEqual(sorted(got["1991"]), ["apply", "named", "order", "start"])
        self.assertEqual(oct(os.stat(self.out).st_mode & 0o777), "0o600")
        self.assertEqual([x for x in os.listdir(self.t) if x.startswith(".")], [])    # no temp file left
        # atomic: a failure before the replace leaves the old file whole and no temp file
        before = open(self.out).read()
        orig = os.replace
        os.replace = lambda a, b: (_ for _ in ()).throw(OSError("boom"))
        try:
            code, text = self.main({"1991": row(1991, 77)}, "--out", self.out, "--write")
        finally:
            os.replace = orig
        self.assertEqual((code, open(self.out).read()), (2, before))
        self.assertEqual([x for x in os.listdir(self.t) if x.startswith(".")], [])
        # hostile out: FIFO, symlink, folder, a missing folder
        fifo = os.path.join(self.t, "fifo")
        os.mkfifo(fifo)
        link = os.path.join(self.t, "link")
        os.symlink(self.out, link)
        folder = os.path.join(self.t, "dir")
        os.mkdir(folder)
        for bad in (fifo, link, folder, os.path.join(self.t, "nodir", "x.json")):
            code, text = self.main({"1991": row(1991, 77)}, "--out", bad, "--write")
            self.assertEqual(code, 2, bad)
            self.assertIn("REFUSED: --out %s is not a regular file or a new file in an existing folder" % bad, text)
            code, text = self.main({"1991": row(1991, 77)}, "--out", bad)        # refused in dry too
            self.assertEqual(code, 2, bad)
        self.assertEqual(open(self.out).read(), before)
        code, text = self.main({"1991": row(1991, 77)}, "--write")               # --write needs --out
        self.assertEqual(code, 2)


class Live(Base):
    def rows(self):
        return {"1991": row(1991, 77), "1992": row(1992, 78), "1993": row(1993, 79)}

    def test_run_needs_the_switch_file_and_obeys_max_runs(self):
        word = "REFUSED: --run needs --live-file FILE and that file must exist"
        code, text = self.main(self.rows(), "--out", self.out, "--run")
        self.assertEqual((code, self.runner_calls), (2, []))
        self.assertIn(word, text)
        switch = os.path.join(self.t, "switch")
        code, text = self.main(self.rows(), "--out", self.out, "--run", "--live-file", switch)          # the file does not exist
        self.assertEqual((code, self.runner_calls), (2, []))
        self.assertIn(word, text)
        os.mkdir(os.path.join(self.t, "swdir"))
        os.symlink(self.out, os.path.join(self.t, "swlink"))
        for bad in ("swdir", "swlink"):                                         # a folder or a link is not a switch a person made
            code, text = self.main(self.rows(), "--out", self.out, "--run", "--live-file", os.path.join(self.t, bad))
            self.assertEqual((code, self.runner_calls), (2, []), bad)
        self.assertFalse(os.path.exists(switch))                                 # this tool never creates the switch
        open(switch, "w").close()
        code, text = self.main(self.rows(), "--out", self.out, "--run", "--live-file", switch)           # default --max-runs 1
        self.assertEqual([c[0] for c in self.runner_calls], ["77"])
        self.assertEqual(self.runner_calls[0][1:], ("/some/checkout", self.runs, 1800))
        self.assertIn("started: qa_run.sh 77 (ticket 1991)", text)
        self.runner_calls.clear()
        self.main(self.rows(), "--out", self.out, "--run", "--live-file", switch, "--max-runs", "2")
        self.assertEqual([c[0] for c in self.runner_calls], ["77", "78"])
        self.runner_calls.clear()
        make_run(self.runs, 77, H, "QA 77 %s PASS" % H[:8], GOOD)                # a valid folder for its head is not run again
        self.main(self.rows(), "--out", self.out, "--run", "--live-file", switch, "--max-runs", "5")
        self.assertEqual([c[0] for c in self.runner_calls], ["78", "79"])
        self.runner_calls.clear()
        self.main(self.rows(), "--out", self.out, "--run", "--live-file", switch, "--max-runs", "0")
        self.assertEqual(self.runner_calls, [])
        # a runner exit other than 0, 1, 2 and a timeout are NOT CHECKED for that ticket
        self.runner_rc = 137
        code, text = self.main({"1992": row(1992, 78)}, "--out", self.out, "--run", "--live-file", switch)
        self.assertEqual(code, 2)
        self.assertIn("NOT CHECKED: ticket 1992: qa_run.sh did not finish (exit 137)", text)
        self.runner_rc = subprocess.TimeoutExpired("bash", 1)
        code, text = self.main({"1992": row(1992, 78)}, "--out", self.out, "--run", "--live-file", switch)
        self.assertIn("NOT CHECKED: ticket 1992: qa_run.sh did not finish (timeout)", text)
        # the lock next to --out: another holder means no run at all
        self.runner_rc = 0
        self.runner_calls.clear()
        fd = os.open(self.out + ".lock", os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        code, text = self.main({"1992": row(1992, 78)}, "--out", self.out, "--run", "--live-file", switch)
        self.assertEqual((code, self.runner_calls), (2, []))
        self.assertIn("NOT CHECKED:", text)


class Hostile(Base):
    def test_hostile_files_are_not_checked_never_a_traceback(self):
        rows = {"1991": row(1991, 77)}
        make_run(self.runs, 77, H, "QA 77 %s PASS" % H[:8], GOOD, CI_OK)
        fifo = os.path.join(self.t, "fifo")
        os.mkfifo(fifo)
        link = os.path.join(self.t, "link")
        os.symlink(self.bodies, link)
        folder = os.path.join(self.t, "dir")
        os.mkdir(folder)
        big = os.path.join(self.t, "big")
        with open(big, "wb") as f:
            f.write(b"{" + b" " * (9 * 1024 * 1024) + b"}")
        files = {"badutf8": b'{"1991": "\xff\xfe"}', "deep": b"[" * 100000 + b"]" * 100000, "nan": b'{"1991": NaN}', "list": b"[1, 2]", "text": b"nope"}
        paths = [fifo, link, folder, big]
        for name, data in files.items():
            p = os.path.join(self.t, name)
            with open(p, "wb") as f:
                f.write(data)
            paths.append(p)
        for p in paths:
            self.bodies = p
            code, text = self.main(rows, "--out", self.out)
            self.assertEqual(code, 2, p)
            self.assertTrue(any(x.startswith("NOT CHECKED:") for x in text.splitlines()), p)
            self.assertNotIn("Traceback", text)
            code, text = self.main(rows, "--out", self.out, "--base-file", p, bodies=False)   # the base file is read the same way
            self.assertEqual(code, 2, p)
        # run files: 70 MB and a FIFO are not read
        d = os.path.join(self.runs, "77-%s" % H[:8])
        self.write_json(self.bodies, {"1991": BODY})
        with open(os.path.join(d, "ci_runs.json"), "wb") as f:
            f.truncate(70 * 1024 * 1024)
        code, text = self.main(rows, "--out", self.out)
        self.assertEqual(code, 0, text)                                          # the ci file is not read: a ci line "not checked", the ticket still has its entry
        self.assertIn('"not checked"', text)
        self.assertNotIn("Traceback", text)
        for name in ("verdict.txt", "ci_runs.json"):
            p = os.path.join(d, name)
            os.unlink(p)
            os.mkfifo(p)
        code, text = self.main(rows, "--out", self.out)
        self.assertEqual(code, 2)
        self.assertIn("NOT CHECKED: ticket 1991:", text)
        os.unlink(os.path.join(d, "verdict.txt"))
        with open(os.path.join(d, "verdict.txt"), "wb") as f:
            f.truncate(70 * 1024 * 1024)
        code, text = self.main(rows, "--out", self.out)
        self.assertEqual(code, 2)
        self.assertIn("NOT CHECKED: ticket 1991:", text)
        # a ticket id that is not digits is skipped with a line
        code, text = self.main({"abc": row(1, 77), "1991": row(1991, 77)}, "--out", self.out)
        self.assertEqual(code, 2)
        self.assertIn("NOT CHECKED: ticket abc:", text)
        # KeyboardInterrupt and SystemExit propagate
        make_run(self.runs, 88, H, "QA 88 %s PASS" % H[:8], GOOD)
        for exc in (KeyboardInterrupt, SystemExit):
            def boom(repo, head, exc=exc):
                raise exc()
            with self.assertRaises(exc):
                qfm.main(["--repo", "/r", "--runs", self.runs, "--bodies", self.bodies], out=lambda x: None, kv_open=lambda: Handle({"1991": row(1991, 88)}), merge_base=boom,
                         changed=lambda *a: [])


class Consumer(Base):
    def test_qa_tick_reads_every_step_the_producer_wrote(self):
        make_run(self.runs, 77, H, "QA 77 %s PASS" % H[:8], GOOD, CI_OK)
        rows = {"1991": row(1991, 77)}
        code, text = self.main(rows, "--out", self.out, "--write")
        self.assertEqual(code, 0, text)
        with open(self.out) as f:
            facts = json.load(f)
        c, rep, _ = qa_tick.kv_run(rows, facts)
        self.assertEqual([n["step"] for n in rep["not_checked"]], ["reads"])      # reads is made by qa_feed: the one NOT CHECKED left without --gh-facts
        self.assertEqual([w for w in (str(n["why"]) for n in rep["not_checked"]) if "facts not read" in w or w.startswith("the start") or w.startswith("the named")
                          or w.startswith("the order") or w.startswith("the apply")], [])
        self.assertEqual(c, 2)
        res = {r["step"]: r["result"] for r in rep["items"][0]["results"]}
        self.assertEqual((res["start"], res["named"]), ("ok", "ok"))
        self.assertNotIn("were not read", res["order"] + res["apply"])            # order and apply wait for reads, they are not unread
        # with the reads of qa_feed added, all four of the producer's steps are read and run
        facts["1991"]["reads"] = {"head": H, "need": dict(qfm.NEED), "reads": [], "oks": [], "author": "x"}
        c, rep, _ = qa_tick.kv_run(rows, facts)
        self.assertEqual([(r["step"], r["result"]) for r in rep["items"][0]["results"] if r["step"] in ("start", "named", "order", "apply")],
                         [("start", "ok"), ("named", "ok"), ("order", "ok"), ("apply", "ok")])
        self.assertEqual(sorted(facts["1991"]), ["apply", "named", "order", "reads", "start"])


class Chain(Base):
    """End to end: run folder -> collect/produce (this tool) -> qa_tick apply (fake KV) -> the row stage. No scope producer exists (N17), so a hand scope=pass line is added, exactly as a reader did, to prove that
    a failed or not-checked server run cannot reach QA_PASSED even when every other line is green."""
    def stage_after(self, verdict):
        make_run(self.runs, 77, H, "QA 77 %s %s" % (H[:8], verdict), GOOD, CI_OK)
        r = row(1991, 77)
        code, text = self.main({"1991": r}, "--out", self.out, "--write")
        with open(self.out) as f:
            facts = json.load(f)
        scope = {"check": "scope", "ticket": "1991", "head": H, "result": "pass", "run_id": STAMP, "finished_at": facts["1991"]["order"]["lines"][0]["finished_at"]}
        for step in ("order", "apply"):
            facts["1991"][step]["lines"].append(dict(scope))
        facts["1991"]["reads"] = {"head": H, "need": dict(qfm.NEED), "reads": [], "oks": [], "author": "x"}
        kv = fk.kvl({"1991": dict(r, stage=3, sub_state="qa")})
        qa_tick.apply_run(kv, kv.rows(), facts, {"apply_done": []}, 1_800_000_000)
        return kv.bucket.row("1991")["stage"], facts["1991"]["order"]["lines"]

    def test_pass_reaches_qa_passed_the_control(self):
        self.assertEqual(self.stage_after("PASS")[0], 4)

    def test_qa_failed_with_any_cause_word_never_reaches_qa_passed(self):
        for cause in ("merge_conflict", "ci_scan", "pre_ci:x", "test_deleted:x.py core_select", "tests:test_a.py", "npm_ci", "test_honesty"):
            with self.subTest(cause=cause):
                stage, lines = self.stage_after("QA_FAILED " + cause)
                self.assertEqual(stage, 2, cause)                               # QA_FAILED moves 3 -> 2, never 4
                srv = [x for x in lines if x["check"] == "server"]
                self.assertEqual([x["result"] for x in srv], ["fail"])
                self.assertIn(cause.split()[0], srv[0]["evidence"])             # the cause words travel with the line

    def test_not_checked_with_any_cause_word_never_reaches_qa_passed(self):
        for cause in ("ci", "timeout", "npm_ci", "tests:test_a.py", ""):
            with self.subTest(cause=cause):
                stage, lines = self.stage_after(("NOT_CHECKED " + cause).strip())
                self.assertEqual(stage, 3, cause)                               # stays in QA: no move at all
                self.assertEqual([x["result"] for x in lines if x["check"] == "server"], ["not checked"])
                self.assertEqual([x["result"] for x in lines if x["check"] == "test_honesty"], ["not checked"])

    def test_an_unknown_word_is_not_checked_no_entry(self):
        make_run(self.runs, 78, H, "QA 78 %s MAYBE x" % H[:8], GOOD, CI_OK)
        with self.assertRaises(qfm.NotChecked):
            qfm.lines_of(os.path.join(self.runs, "78-" + H[:8]), "1991", 78, H)


class Doc(unittest.TestCase):
    def test_doc_names_inputs_switch_and_the_scope_gap(self):
        with open(os.path.join(ROOT, "docs", "qa-facts-install.md")) as f:
            t = f.read()
        for needle in ("tools/qa_facts_make.py", "--bodies", "--repo", "--runs", "/home/creaite/bifrost2/qa-runs/facts", "--live-file", "--max-runs",
                       "the switch stays off until a person creates it", "origin/main"):
            self.assertIn(needle, t, needle)
        low = t.lower()
        self.assertTrue("scope" in low and "no producer" in low)                  # the scope gap
        for item in ("the box", "gh", "load gate", "checkout"):                    # what the QA Server owner provides
            self.assertIn(item, low, item)


if __name__ == "__main__":
    unittest.main()
