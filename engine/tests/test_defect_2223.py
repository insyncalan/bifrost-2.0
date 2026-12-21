"""Row 2223 (Bifrost headless pipeline, N5a): tools/qa_facts_run.py runs qa_facts_make, qa_scope and qa_tick in one pass (one lock, one run log, dry by default), and
tools/qa_submit.py --kv --runs DIR makes the QA verdict of a stage-3 row from its QA run folder and writes it only through the guarded qa_record write.
Everything runs on fake run folders in temp dirs, a fake KV, an injected runner and injected git readers: no real KV, QA box, GitHub, crontab or clock."""
import contextlib
import hashlib
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import time
import unittest
import weakref
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import qa_facts_make as qfm  # noqa: E402
import qa_facts_run as W  # noqa: E402
import qa_submit as S  # noqa: E402
from bifrost import kv_ledger  # noqa: E402
from tests import kvfake_merge as fk  # noqa: E402
from tests.fake_stage_sender import with_fake_sender  # noqa: E402

H, H2, BASE = "a" * 40, "b" * 40, "c" * 40
STAMP = int(time.time()) - 100      # a run finished a moment ago: the freshness bound of qa_facts_make (24 h) is part of what is tested
NOW = STAMP + 100
BODY = ("## Scope in and out\n\nIn: tools/x.py, engine/tests/test_x.py\nOut: docs/y.md\n\n## Definition of done\n\n"
        "DoD-1 | AP1: the entry | engine/tests/test_x.py::Entry::test_a\n\n## Five items\n\nSize: S\nRisk: none\n")
CHANGED = ["tests/test_x.py::test_a"]
NUMSTAT = "1\t0\ttools/x.py\0"
GOOD = {"ok": True, "files": ["tests/test_x.py"], "deleted": [], "skips": [], "asserts": [], "errors": []}
CI_OK = [{"name": "engine", "status": "completed", "conclusion": "success"}]


def row(n, pr, head=H, stage=3):
    return {"row": int(n), "stage": stage, "stage_numbering": 2, "sub_state": "qa", "qa_assignee": "hawkeye", "pr": pr, "gh_state": {"head_sha": head}, "title": "t%s" % n}


def make_run(runs, pr, head, verdict, honesty=GOOD, ci=CI_OK):
    d = os.path.join(runs, "%s-%s" % (pr, head[:8]))
    os.makedirs(d, exist_ok=True)
    vp = os.path.join(d, "verdict.txt")
    with open(vp, "w") as f:
        f.write("an earlier line\n" + verdict + "\n")
    os.utime(vp, (STAMP, STAMP))
    if honesty is not None:
        with open(os.path.join(d, "test_honesty.json"), "w") as f:
            json.dump(honesty, f)
    if ci is not None:
        with open(os.path.join(d, "ci_runs.json"), "w") as f:
            json.dump(ci, f)
    return d


def green(runs, pr, head=H):
    return make_run(runs, pr, head, "QA %s %s PASS" % (pr, head[:8]))


def red(runs, pr, head=H):
    return make_run(runs, pr, head, "QA %s %s QA_FAILED test_honesty" % (pr, head[:8]))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = self.tmp.name
        self.runs = os.path.join(self.t, "runs")
        os.makedirs(self.runs)

    def submit(self, kvl, tickets, bodies, apply=False, state=None, runs=None):
        return S.run_kv(kvl, tickets, apply=apply, runs=runs or self.runs, bodies=bodies, repo="/some/checkout", state=state, now=NOW,
                        merge_base=lambda repo, head: BASE, numstat=lambda repo, base, head: NUMSTAT, changed=lambda repo, base, head: list(CHANGED))

    def tree(self):
        out = []
        for r, ds, fs in os.walk(self.t):
            out += [os.path.join(r, x) for x in ds + fs]
        return sorted(out)


class Wrapper(Base):
    """tools/qa_facts_run.py: one pass of the three tools, behind a stop file, a lock, 3 clean dry runs and a run log"""

    def setUp(self):
        super().setUp()
        self.sd = os.path.join(self.t, "state")
        os.makedirs(self.sd)
        self.bodies = os.path.join(self.t, "bodies.json")
        with open(self.bodies, "w") as f:
            json.dump({"2231": BODY}, f)
        self.calls, self.rcs = [], {}

    def runner(self, cmd):
        step = os.path.basename(cmd[1])[:-3]
        self.calls.append(cmd)
        return self.rcs.get(step, 0), "ok line\nNOT CHECKED: ticket 9: x\n" if self.rcs.get(step) == 2 else "ok line\n"

    def go(self, *extra, runs=None):
        buf = io.StringIO()
        argv = ["--state-dir", self.sd, "--bodies", self.bodies, "--repo", "/some/checkout", "--runs", runs or self.runs] + list(extra)
        with contextlib.redirect_stderr(io.StringIO()):
            code = W.main(argv, runner=self.runner, now=lambda: __import__("datetime").datetime(2026, 12, 7, 10, 0), out=lambda x: print(x, file=buf))
        return code, buf.getvalue()

    def log(self, *modes):
        with open(os.path.join(self.sd, "qa_facts_run-runs.jsonl"), "a") as f:
            for m, rc in modes:
                f.write(json.dumps({"ts": "x", "job": "qa_facts_run", "mode": m, "rc": rc}) + "\n")

    def facts_file(self):
        with open(os.path.join(self.sd, "qa-facts.json"), "w") as f:
            f.write("{}")

    def steps(self):
        return [os.path.basename(c[1])[:-3] for c in self.calls]

    def real_make_runner(self, rows):
        """qa_facts_make really runs (injected KV and git readers); the other two steps are recorded only"""
        class H_:
            def rows(self_):
                return rows

            def close(self_):
                pass

        def run(cmd):
            self.calls.append(cmd)
            if os.path.basename(cmd[1]) != "qa_facts_make.py":
                return 0, "ok line\n"
            buf = io.StringIO()
            with contextlib.redirect_stderr(io.StringIO()):
                code = qfm.main(cmd[2:], out=lambda x: print(x, file=buf), kv_open=lambda: H_(), merge_base=lambda r, h: BASE, changed=lambda r, b, h: list(CHANGED))
            return code, buf.getvalue()
        return run

    def test_a_stale_1970_verdict_through_the_wrapper_makes_no_pass_facts_and_no_qa_tick_apply(self):
        d = green(self.runs, 77)
        os.utime(os.path.join(d, "verdict.txt"), (0, 0))
        self.log(("dry", 0), ("dry", 0), ("dry", 0))
        self.runner = self.real_make_runner({"2231": row(2231, 77)})
        code, text = self.go("--apply")
        self.assertEqual(code, 2, text)
        self.assertEqual(self.steps(), ["qa_facts_make"])          # no qa_scope, no qa_tick --apply
        self.assertNotIn("--apply", [x for c in self.calls for x in c])
        self.assertIn("stopped=qa_facts_make", text)
        facts = os.path.join(self.sd, "qa-facts.json")
        if os.path.exists(facts):
            with open(facts) as f:
                self.assertEqual(json.load(f), {})          # no entry, so no pass fact

    def test_the_wrapper_passes_now_to_qa_facts_make_so_the_24_hour_rule_applies(self):
        self.facts_file()
        self.go()
        make = [c for c in self.calls if os.path.basename(c[1]) == "qa_facts_make.py"][0]
        self.assertIn("--now", make)
        self.assertLess(abs(int(make[make.index("--now") + 1]) - time.time()), 120)

    def test_the_wrapper_runs_the_steps_in_order_and_stops_on_a_failed_step(self):
        self.facts_file()
        code, text = self.go()
        self.assertEqual((code, self.steps()), (0, ["qa_facts_make", "qa_scope", "qa_tick"]))
        self.assertIn("stopped=-", text)
        self.calls.clear()
        self.rcs = {"qa_scope": 2}
        code, text = self.go()
        self.assertEqual((code, self.steps()), (2, ["qa_facts_make", "qa_scope"]))          # 3 steps in order, 1 stop at step 2, 0 later steps
        self.assertIn("stopped=qa_scope", text)
        self.assertIn("exit=2", text)
        self.calls.clear()
        self.rcs = {"qa_facts_make": 2}
        code, text = self.go()
        self.assertEqual((code, self.steps()), (2, ["qa_facts_make"]))
        self.assertIn("stopped=qa_facts_make", text)

    def test_dry_is_default_and_apply_needs_three_clean_dry_runs(self):
        before = set(self.tree())
        code, text = self.go()
        self.assertEqual(code, 0, text)
        made = set(self.tree()) - before
        self.assertEqual(made, {os.path.join(self.sd, "qa_facts_run-runs.jsonl"), os.path.join(self.sd, "qa_facts_run.lock")})      # 1 dry, 0 writes: only the run log and the lock
        for c in self.calls:
            self.assertFalse({"--write", "--apply", "--run"} & set(c), c)
        self.assertEqual(self.steps(), ["qa_facts_make"])                                    # no facts file yet: the later dry steps have nothing to read
        self.assertIn("qa_scope", text)
        self.calls.clear()
        self.go()
        self.calls.clear()
        code, text = self.go("--apply")                                                      # 2 dry runs only
        self.assertEqual((code, self.calls), (2, []))
        self.assertIn("REFUSED", text)
        self.go()
        self.assertEqual(self.go("--apply")[0], 0)                                           # 3 clean dry runs: the apply goes
        flags = [c for c in self.calls if "--apply" in c or "--write" in c]
        self.assertEqual(len(flags), 3)
        self.assertTrue(all(c[0] == sys.executable or c[0] for c in flags))
        # a stop file: nothing runs, even a dry run
        self.calls.clear()
        open(os.path.join(self.sd, "qa_facts_run.stop"), "w").close()
        self.log(("dry", 0), ("dry", 0), ("dry", 0))
        code, text = self.go("--apply")
        self.assertEqual((code, self.calls), (0, []))
        self.assertIn("stopped", text)
        os.unlink(os.path.join(self.sd, "qa_facts_run.stop"))
        # a symlink or a folder in place of a state file is refused, nothing runs
        for name, kind in (("qa_facts_run.lock", "link"), ("qa_facts_run-runs.jsonl", "link"), ("qa-tick-state.json", "dir")):
            p = os.path.join(self.sd, name)
            if os.path.lexists(p):
                os.unlink(p)
            os.symlink(os.path.join(self.t, "elsewhere"), p) if kind == "link" else os.mkdir(p)
            self.calls.clear()
            code, text = self.go()
            self.assertEqual((code, self.calls), (2, []), name)
            self.assertIn("REFUSED", text, name)
            os.unlink(p) if kind == "link" else os.rmdir(p)

    def test_the_run_folder_is_made_only_in_apply_and_never_through_a_link(self):
        new = os.path.join(self.t, "newruns")
        self.go(runs=new)
        self.assertFalse(os.path.lexists(new))                                               # dry never creates it
        self.log(("dry", 0), ("dry", 0), ("dry", 0))
        code, _ = self.go("--apply", runs=new)
        self.assertEqual(code, 0)
        self.assertEqual(stat.S_IMODE(os.lstat(new).st_mode), 0o700)                         # apply creates 1 folder, mode 0700
        self.assertTrue(all(new in c for c in self.calls if "qa_facts_make" in c[1]))
        link = os.path.join(self.t, "linkruns")
        os.symlink(self.runs, link)
        afile = os.path.join(self.t, "fileruns")
        open(afile, "w").close()
        for bad in (link, afile):                                                            # 2 bad paths refused
            self.calls.clear()
            code, text = self.go("--apply", runs=bad)
            self.assertEqual((code, self.calls), (2, []), bad)
            self.assertIn("REFUSED", text)
            self.assertTrue(os.path.islink(bad) or os.path.isfile(bad))


class Verdict(Base):
    def kv(self, rows):
        return fk.kvl(rows)

    def sha(self, path):
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()

    def test_a_green_run_folder_gives_qa_passed_and_a_red_one_qa_failed(self):
        green(self.runs, 77)
        red(self.runs, 78, H2)
        k = self.kv({"2231": row(2231, 77), "2232": row(2232, 78, H2)})
        code, lines = self.submit(k, ["2231", "2232"], {"2231": BODY, "2232": BODY}, apply=True, state={"apply_done": []})
        self.assertEqual(code, 0, lines)
        a, b = k.bucket.row("2231"), k.bucket.row("2232")
        self.assertEqual((a["stage"], a["qa_events"][-1]["type"]), (4, "QA_PASSED"))        # 1 pass row to QA_PASSED
        self.assertEqual((b["stage"], b["qa_events"][-1]["type"]), (2, "QA_FAILED"))        # 1 fail row to QA_FAILED

    def test_a_bad_run_folder_is_not_checked_and_moves_nothing(self):
        make_run(self.runs, 71, H, "QA 71 %s PASS" % H[:8])                                  # fine, for the control
        os.makedirs(os.path.join(self.runs, "73-%s" % H[:8]))                                # empty folder
        make_run(self.runs, 74, H, "QA 74 %s PA" % H[:8])                                    # half-written verdict
        make_run(self.runs, 75, H, "QA 75 %s PASS" % H2[:8])                                 # verdict of another head
        os.makedirs(os.path.join(self.runs, "76-%s" % H[:8], "verdict.txt"))                 # a verdict that cannot be read
        rows = {"2301": row(2301, 71), "2302": row(2302, 72), "2303": row(2303, 73), "2304": row(2304, 74), "2305": row(2305, 75), "2306": row(2306, 76)}
        k = self.kv(rows)
        before = {t: json.dumps(k.bucket.row(t), sort_keys=True) for t in rows}
        bodies = {t: BODY for t in rows}
        code, lines = self.submit(k, ["2302", "2303", "2304", "2305", "2306"], bodies, apply=True, state={"apply_done": []})
        text = "\n".join(lines)
        self.assertEqual(code, 2, text)
        for t in ("2302", "2303", "2304", "2305", "2306"):
            self.assertIn("NOT CHECKED: ticket %s" % t, text)                                # 5 bad folders (4 kinds, plus a missing one), all NOT CHECKED
            self.assertEqual(json.dumps(k.bucket.row(t), sort_keys=True), before[t])
        self.assertEqual(k.bucket.updates, [])                                               # 0 moves
        # the other tickets go on: a bad one beside a good one does not stop the good one
        code, lines = self.submit(k, ["2302", "2301"], bodies, apply=True, state={"apply_done": []})
        self.assertEqual(k.bucket.row("2301")["stage"], 4)
        self.assertIn("NOT CHECKED: ticket 2302", "\n".join(lines))

    def test_qa_submit_apply_writes_only_through_the_guarded_path(self):
        green(self.runs, 77)
        green(self.runs, 78, H2)
        facts = os.path.join(self.t, "facts.json")
        with open(facts, "w") as f:
            f.write('{"old": 1}')
        digest = self.sha(facts)
        rows = {"2231": row(2231, 77), "2232": row(2232, 78, H2)}
        k = self.kv(rows)
        before = {t: k.bucket.row(t) for t in rows}
        code, lines = self.submit(k, ["2231", "2232"], {"2231": BODY, "2232": BODY}, apply=True, state={"apply_done": []})
        self.assertEqual(code, 0, lines)
        self.assertEqual(sorted(k.bucket.updates), ["2231", "2232"])                         # 2 rows applied, one write each
        for t in rows:
            after = k.bucket.row(t)
            changed = {x for x in set(after) | set(before[t]) if after.get(x) != before[t].get(x)}
            self.assertTrue(changed <= {"qa", "qa_events", "stage", "sub_state", "entered"}, changed)   # 0 other fields changed
        # a failed write keeps the old row byte for byte and the old facts file
        green(self.runs, 79)
        k2 = self.kv({"2233": row(2233, 79)})
        was = json.dumps(k2.bucket.row("2233"), sort_keys=True)

        def boom(key):
            raise OSError("write failed")
        k2.bucket.before_update = boom
        state = {"apply_done": []}
        code, lines = self.submit(k2, ["2233"], {"2233": BODY}, apply=True, state=state)
        self.assertEqual(code, 2, lines)
        self.assertEqual(json.dumps(k2.bucket.row("2233"), sort_keys=True), was)
        self.assertEqual(state["apply_done"], [])
        self.assertEqual(self.sha(facts), digest)

    def test_hostile_qa_input_is_not_checked_without_a_crash(self):
        green(self.runs, 77)
        opened = []
        real = qfm._read

        def spy(path, cap):
            opened.append(os.path.realpath(path))
            return real(path, cap)
        cases = {
            "control": ("2231", row(2231, 77), "x\x00y\x1b[31m" + BODY),
            "head": ("2232", row(2232, 77, "g" * 40), BODY),
            "dots": ("2233", dict(row(2233, 77), pr="../../etc"), BODY),
            "long": ("2234", row(2234, 77), BODY + "x" * 100000),
        }
        rows = {t: r for t, r, _ in cases.values()}
        bodies = {t: b for t, _, b in cases.values()}
        k = self.kv(rows)
        with mock.patch.object(qfm, "_read", spy):
            code, lines = self.submit(k, sorted(rows), bodies, apply=True, state={"apply_done": []})
        text = "\n".join(lines)
        self.assertEqual(code, 2, text)
        for t in rows:
            self.assertIn("NOT CHECKED: ticket %s" % t, text)
        self.assertNotIn("Traceback", text)
        self.assertTrue(all(p.startswith(os.path.realpath(self.runs) + os.sep) for p in opened), opened)      # 0 paths outside the run folder
        self.assertEqual(k.bucket.updates, [])
        # a bodies file that is a list is NOT CHECKED too, through the CLI, with no traceback
        bf = os.path.join(self.t, "bodies.json")
        with open(bf, "w") as f:
            json.dump(["a"], f)
        err = io.StringIO()
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: k), contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = S.main(["--kv", "--ticket", "2231", "--runs", self.runs, "--bodies", bf, "--repo", "/r"], numstat=lambda *a: NUMSTAT, merge_base=lambda *a: BASE)
        self.assertEqual(code, 2)
        self.assertIn("NOT CHECKED", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())

    def test_a_second_pass_over_the_same_run_writes_nothing(self):
        green(self.runs, 77)
        k = self.kv({"2231": row(2231, 77)})
        state = {"apply_done": []}
        self.assertEqual(self.submit(k, ["2231"], {"2231": BODY}, apply=True, state=state)[0], 0)
        n, snap = len(k.bucket.updates), json.dumps(k.bucket.row("2231"), sort_keys=True)
        self.assertEqual(n, 1)
        self.submit(k, ["2231"], {"2231": BODY}, apply=True, state=state)                    # 2 passes, 1 write
        self.assertEqual((len(k.bucket.updates), json.dumps(k.bucket.row("2231"), sort_keys=True)), (n, snap))
        # also with a fresh state: the row has left stage 3, so nothing is selected
        self.submit(k, ["2231"], {"2231": BODY}, apply=True, state={"apply_done": []})
        self.assertEqual(len(k.bucket.updates), 1)

    def test_qa_submit_is_dry_by_default_and_apply_needs_the_gate(self):
        green(self.runs, 77)
        k = self.kv({"2231": row(2231, 77)})
        code, lines = self.submit(k, ["2231"], {"2231": BODY})
        self.assertEqual((code, k.bucket.updates, k.bucket.row("2231")["stage"]), (0, [], 3))
        bf = os.path.join(self.t, "bodies.json")
        with open(bf, "w") as f:
            json.dump({"2231": BODY}, f)
        sd = os.path.join(self.t, "sd")
        os.makedirs(sd)
        argv = ["--kv", "--ticket", "2231", "--runs", self.runs, "--bodies", bf, "--repo", "/r", "--state-dir", sd]

        def again(by, wo_dir=None):      # the CLI closes its handle: a new one over the same bucket
            h = with_fake_sender(kv_ledger.KVLedger(k.bucket, fk.ledger_guard, by="t"))
            weakref.finalize(h, h.loop.close)
            return h

        def main(*more):
            err = io.StringIO()
            with mock.patch.object(kv_ledger, "open_live", again), contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                self.err = err
                return S.main(argv + list(more), numstat=lambda *a: NUMSTAT, merge_base=lambda *a: BASE, changed=lambda *a: list(CHANGED))
        self.assertEqual(main("--apply"), 2)                                                 # no dry runs in the log: refused
        self.assertEqual(k.bucket.updates, [])
        for _ in range(3):
            self.assertEqual(main(), 0, self.err.getvalue())
        open(os.path.join(sd, "qa_submit.stop"), "w").close()
        self.assertEqual(main("--apply"), 2)                                                 # a stop file refuses
        self.assertEqual(k.bucket.updates, [])
        os.unlink(os.path.join(sd, "qa_submit.stop"))
        self.assertEqual(main("--apply"), 0)
        self.assertEqual(k.bucket.row("2231")["stage"], 4)


class Strict(Base):
    """a body with CR or a Unicode line/bidi/zero-width control, a verdict line with words after PASS, a verdict.txt of 1970 or of the future, and a missing honesty or ci file
    are all NOT CHECKED (exit 2, a NOT CHECKED line, no write, no move)"""

    def one(self, bodies=None, **kw):
        k = self.kv({"2231": row(2231, 77)})
        code, lines = self.submit(k, ["2231"], {"2231": bodies if bodies is not None else BODY}, apply=True, state={"apply_done": []}, **kw)
        return k, code, "\n".join(lines)

    def kv(self, rows):
        return fk.kvl(rows)

    def assert_nc(self, k, code, text, why=None):
        self.assertEqual(code, 2, text)
        self.assertIn("NOT CHECKED: ticket 2231", text)
        if why:
            self.assertIn(why, text)
        self.assertEqual((k.bucket.updates, k.bucket.row("2231")["stage"]), ([], 3))

    def test_a_body_with_any_control_character_is_not_checked(self):
        green(self.runs, 77)
        bad = ["\r", "\r\n", "\x85", "\u2028", "\u2029", "\u202e", "\u202a", "\u2066", "\u2069", "\u200b", "\u200d", "\ufeff", "\x7f", "\x80", "\x9f", "\x00", "\x1b", "\t"]
        for c in bad:
            with self.subTest(c=repr(c)):
                k, code, text = self.one(BODY + c)
                self.assert_nc(k, code, text, "control character")
        k, code, text = self.one(BODY.replace("\n", "\r\n"))         # a CRLF body
        self.assert_nc(k, code, text, "control character")
        k, code, text = self.one(BODY)                                 # the control: a body with plain newlines (the ticket body is multi-line) passes
        self.assertEqual((code, k.bucket.row("2231")["stage"]), (0, 4), text)

    def test_a_body_with_a_format_control_tag_or_lone_surrogate_is_not_checked(self):
        green(self.runs, 77)
        for c in ["\ud800", "\udfff", "\u206a", "\u206f", "\ufff9", "\ufffb", "\U000e0001", "\U000e007f", "\u00ad", "\u180e"]:
            with self.subTest(c=repr(c)):
                k, code, text = self.one(BODY + c)
                self.assert_nc(k, code, text, "control character")

    def test_the_verdict_line_must_be_exactly_the_four_words(self):
        for tail in ("PASS", ".", "ED", "\tx"):      # row 2406: a word that merely starts with PASS, or a tab, is still refused; a space and free text after PASS (what qa_run.sh writes) is a pass now
            with self.subTest(tail=repr(tail)):
                make_run(self.runs, 77, H, "QA 77 %s PASS%s" % (H[:8], tail))
                k, code, text = self.one()
                self.assert_nc(k, code, text)
        for tail in (" NOT CHECKED", " x", " PASS", " 1"):
            with self.subTest(tail=repr(tail)):
                make_run(self.runs, 77, H, "QA 77 %s PASS%s" % (H[:8], tail))
                k, code, text = self.one()
                self.assertEqual((code, k.bucket.row("2231")["stage"]), (0, 4), text)
        make_run(self.runs, 77, H, "QA 77 %s QA_FAILED test_honesty extra words" % H[:8])
        k = self.kv({"2231": row(2231, 77)})
        code, lines = self.submit(k, ["2231"], {"2231": BODY}, apply=True, state={"apply_done": []})
        self.assertEqual(k.bucket.row("2231")["stage"], 2)            # a QA_FAILED line keeps its cause names and still fails closed

    def test_a_stale_or_future_verdict_file_is_not_checked(self):
        for mtime in (0, NOW - 86400 - 120, NOW + 3600):
            with self.subTest(mtime=mtime):
                d = green(self.runs, 77)
                os.utime(os.path.join(d, "verdict.txt"), (mtime, mtime))
                k, code, text = self.one()
                self.assert_nc(k, code, text, "verdict.txt")
        d = green(self.runs, 77)
        os.utime(os.path.join(d, "verdict.txt"), (NOW - 86400 + 600, NOW - 86400 + 600))      # inside the 24 h bound: passes
        k, code, text = self.one()
        self.assertEqual((code, k.bucket.row("2231")["stage"]), (0, 4), text)

    def test_a_missing_honesty_or_ci_file_or_a_skipped_ci_is_not_checked_with_a_line(self):
        for name, kw in (("no honesty", {"honesty": None}), ("no ci", {"ci": None}), ("ci skipped", {"ci": [{"name": "engine", "status": "completed", "conclusion": "skipped"}]})):
            with self.subTest(name):
                shutil.rmtree(os.path.join(self.runs, "77-%s" % H[:8]), ignore_errors=True)
                make_run(self.runs, 77, H, "QA 77 %s PASS" % H[:8], **kw)
                k, code, text = self.one()
                self.assertEqual(code, 2, text)
                self.assertIn("NOT CHECKED", text)
                self.assertEqual((k.bucket.updates, k.bucket.row("2231")["stage"]), ([], 3))


class Gaps(Base):
    """the open items of the read on ab2aa323: the facts-writer CLI age line, an exact PASS line, the space-like controls, a NaN or inf now"""

    def cli(self, rows, *args):
        class H_:
            def rows(self_):
                return rows

            def close(self_):
                pass
        bodies = os.path.join(self.t, "bodies.json")
        with open(bodies, "w") as f:
            json.dump({"2231": BODY}, f)
        buf = io.StringIO()
        argv = ["--repo", "/some/checkout", "--runs", self.runs, "--bodies", bodies] + list(args)
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            code = qfm.main(argv, out=print, kv_open=lambda: H_(), merge_base=lambda r, h: BASE, changed=lambda r, b, h: list(CHANGED))
        return code, buf.getvalue()

    def test_the_cli_without_now_says_the_verdict_age_is_not_checked(self):
        d = green(self.runs, 77)
        os.utime(os.path.join(d, "verdict.txt"), (0, 0))
        code, text = self.cli({"2231": row(2231, 77)})
        self.assertIn("NOT CHECKED: ticket 2231: verdict age NOT CHECKED (no now given)", text)

    def test_the_cli_with_now_refuses_a_verdict_of_1970(self):
        d = green(self.runs, 77)
        os.utime(os.path.join(d, "verdict.txt"), (0, 0))
        code, text = self.cli({"2231": row(2231, 77)}, "--now", str(NOW))
        self.assertEqual(code, 2, text)
        self.assertIn("NOT CHECKED: ticket 2231", text)
        self.assertIn("stale", text)
        self.assertIn("would write 0 tickets", text)
        d = green(self.runs, 77)
        code, text = self.cli({"2231": row(2231, 77)}, "--now", str(NOW))
        self.assertEqual(code, 0, text)
        self.assertNotIn("age NOT CHECKED", text)

    def test_a_pass_line_with_trailing_space_or_blank_lines_is_not_a_pass(self):
        for tail in ("\n", " \n", " ", "\n\n", "\n \n"):
            with self.subTest(tail=repr(tail)):
                d = green(self.runs, 77)
                with open(os.path.join(d, "verdict.txt"), "w") as f:
                    f.write("an earlier line\nQA 77 %s PASS%s" % (H[:8], tail))
                os.utime(os.path.join(d, "verdict.txt"), (STAMP, STAMP))
                if tail == "\n":
                    qfm.lines_of(d, "2231", 77, H, NOW)
                else:
                    with self.assertRaises(qfm.NotChecked):
                        qfm.lines_of(d, "2231", 77, H, NOW)
                    code, lines = self.submit(fk.kvl({"2231": row(2231, 77)}), ["2231"], {"2231": BODY})
                    self.assertEqual(code, 2, lines)

    def test_space_like_and_filler_characters_fail_the_body_check(self):
        green(self.runs, 77)
        for c in ["\u00a0", "\u3000", "\u034f", "\u115f", "\ufe0f", "\u2800"]:
            with self.subTest(c=repr(c)):
                k = fk.kvl({"2231": row(2231, 77)})
                code, lines = self.submit(k, ["2231"], {"2231": BODY + c}, apply=True, state={"apply_done": []})
                self.assertEqual(code, 2, lines)
                self.assertIn("control character", "\n".join(lines))
                self.assertEqual((k.bucket.updates, k.bucket.row("2231")["stage"]), ([], 3))

    def test_a_nan_or_inf_now_is_not_checked_not_an_exception(self):
        d = green(self.runs, 77)
        for now in (float("nan"), float("inf"), float("-inf"), "x", True):
            with self.subTest(now=repr(now)):
                with self.assertRaises(qfm.NotChecked):
                    qfm.lines_of(d, "2231", 77, H, now)


if __name__ == "__main__":
    unittest.main()
