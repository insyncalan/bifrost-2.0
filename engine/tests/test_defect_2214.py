"""Row 2214 (Bifrost 2.0, stage 0): the lint tick takes the lead of the one `make it compliant` job from the KV owner (read only).
Stub KV, stub facts, tmp dirs, fake write/send commands. No live KV, no network, no real state."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import auto_stamp_tick as tick  # noqa: E402
from test_g11_auto_stamp import BODY, CODES, H  # noqa: E402

PY = sys.executable
LOGGER = "import sys;open(sys.argv[1],'a').write(sys.stdin.read()+'\\n')"
FAILER = "import sys;sys.exit(3)"


def lint(**over):
    r = {c: True for c in CODES + ["READY"]}
    r.update(over)
    return [{"code": c, "ok": ok} for c, ok in r.items()]


def fact(ticket="9", body=BODY, **kw):
    f = {"ticket": ticket, "body": body, "lead": "lead-a", "lint": lint(), "expected": CODES}
    f.update(kw)
    return f


class StubKV:
    """a KV handle that records every call; a write method exists so that a call to it is seen"""
    def __init__(self, rows=None, get_raises=None):
        self.rows, self.get_raises = rows or {}, get_raises
        self.gets, self.writes, self.closed = [], [], 0

    def get(self, t):
        self.gets.append(t)
        if self.get_raises:
            raise self.get_raises
        return (self.rows[t], 7) if t in self.rows else None

    def put(self, *a, **k):
        self.writes.append(("put", a))

    def write(self, *a, **k):
        self.writes.append(("write", a))

    def delete(self, *a, **k):
        self.writes.append(("delete", a))

    def close(self):
        self.closed += 1


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.p = lambda n: os.path.join(self.d, n)
        self.lines = []

    def facts(self, items, name="facts.json"):
        with open(self.p(name), "w") as f:
            json.dump(items, f)
        return self.p(name)

    def cmds(self, write_fail=False, send_fail=False):
        w = [PY, "-c", FAILER if write_fail else LOGGER + ";print('{\"ok\": true}')"] + ([] if write_fail else [self.p("w.log")])
        s = [PY, "-c", FAILER if send_fail else LOGGER] + ([] if send_fail else [self.p("s.log")])
        return ["--write-cmd", json.dumps(w), "--send-cmd", json.dumps(s)]

    def run_tick(self, *args, kv=None, opener=None):
        op = opener or ((lambda: kv) if kv is not None else None)
        return tick.main(list(args), out=self.lines.append, opener=op) if op is not None or "--kv" in args else tick.main(list(args), out=self.lines.append)

    def log(self, n):
        return open(self.p(n)).read().splitlines() if os.path.exists(self.p(n)) else []

    def dry3(self, facts, kv):
        for _ in range(3):
            self.run_tick("--facts", facts, "--state", self.p("st.json"), "--kv", kv=kv)

    def live(self, facts, kv, *extra, **cmd):
        return self.run_tick("--facts", facts, "--state", self.p("st.json"), "--kv", "--live", "--requester", "me", *self.cmds(**cmd), *extra, kv=kv)

    def state(self):
        return json.load(open(self.p("st.json")))

    def test_a_failing_row_gets_one_job_to_its_kv_owner(self):
        f = self.facts([fact("9", lead=None, lint=lint(L1=False, L8=False))])
        kv = StubKV({"9": {"owner": "parker"}})
        self.assertEqual(self.run_tick("--facts", f, "--kv", kv=kv), 1)
        self.assertTrue(any(l.startswith("job 9: make it compliant to parker (L1)") for l in self.lines), self.lines)
        self.assertFalse(any("L8" in l and l.startswith("job") for l in self.lines))
        self.dry3(f, kv)
        self.lines.clear()
        self.assertEqual(self.live(f, kv), 1)
        sent = [json.loads(x) for x in self.log("s.log")]
        self.assertEqual(sent, [{"ticket": "9", "lead": "parker", "job": "make it compliant", "codes": ["L1"]}])
        self.lines.clear()
        self.live(f, kv)
        self.assertEqual(len(self.log("s.log")), 1)      # the second sweep sends nothing more
        self.assertTrue(any("skipped=1" in l for l in self.lines), self.lines)

    def test_a_missing_or_bad_owner_is_not_checked_with_a_reason(self):
        rows = {"1": None, "2": {"owner": None}, "3": {"owner": ""}, "4": {"owner": 5}, "5": {"owner": "two words"}, "6": {"owner": "a\x07b"}, "7": {"nope": 1}}
        rows = {k: v for k, v in rows.items() if k != "1"}      # "1" has no KV row at all
        f = self.facts([fact(t, lint=lint(L1=False)) for t in ["1"] + list(rows)])
        kv = StubKV(rows)
        self.assertEqual(self.run_tick("--facts", f, "--kv", kv=kv), 2)
        nc = [l for l in self.lines if l.startswith("not checked ")]
        self.assertEqual(len(nc), 7, self.lines)
        self.assertFalse([l for l in self.lines if l.startswith("job ") or l.startswith("stamp ")])
        for l in nc:
            self.assertIn("KV", l)
        self.assertIn("no KV row", [l for l in nc if l.startswith("not checked 1:")][0])
        self.assertTrue(any("jobs=0" in l and "not_checked=7" in l for l in self.lines))
        self.assertFalse(any("\x07" in l for l in self.lines))
        # live: nothing is sent or stamped
        self.dry3(self.facts([fact("1", lint=lint())], "ok.json"), StubKV({"1": {"owner": "x"}}))
        self.assertEqual(self.live(f, kv), 2)
        self.assertEqual(self.log("s.log") + self.log("w.log"), [])

    def test_the_kv_owner_wins_over_the_facts_lead(self):
        f = self.facts([fact("9", lead="lead-a", lint=lint(L2=False))])
        kv = StubKV({"9": {"owner": "parker"}})
        self.assertEqual(self.run_tick("--facts", f, "--kv", kv=kv), 1)
        mism = [l for l in self.lines if "lead-a" in l and "parker" in l and not l.startswith("job")]
        self.assertEqual(len(mism), 1, self.lines)
        self.assertTrue(any(l.startswith("job 9: make it compliant to parker") for l in self.lines))
        self.assertFalse(any(" to lead-a" in l for l in self.lines))
        # same owner: no mismatch line
        self.lines.clear()
        self.run_tick("--facts", f, "--kv", kv=StubKV({"9": {"owner": "lead-a"}}))
        self.assertFalse([l for l in self.lines if "differ" in l or "mismatch" in l])
        # the old call (no --kv) still uses the facts lead and never opens a KV
        self.lines.clear()
        opened = []
        self.assertEqual(tick.main(["--facts", f], out=self.lines.append, opener=lambda: opened.append(1)), 1)
        self.assertEqual(opened, [])
        self.assertTrue(any(l.startswith("job 9: make it compliant to lead-a") for l in self.lines))

    def test_the_kv_is_only_read_and_an_unreadable_kv_is_not_checked(self):
        f = self.facts([fact("9", lint=lint(L1=False)), fact("10")])
        kv = StubKV({"9": {"owner": "parker"}, "10": {"owner": "parker"}})
        self.dry3(f, kv)
        self.live(f, kv)
        self.assertEqual(kv.writes, [])
        self.assertGreaterEqual(kv.closed, 1)
        # open fails
        def boom():
            raise RuntimeError("nats down SECRET")
        self.lines.clear()
        os.remove(self.p("w.log")), os.remove(self.p("s.log"))
        self.assertEqual(self.live(f, None, opener=boom) if False else self.run_tick("--facts", f, "--state", self.p("st.json"), "--kv", "--live", "--requester", "me", *self.cmds(), opener=boom), 2)
        self.assertEqual(len([l for l in self.lines if l.startswith("not checked 9:") or l.startswith("not checked 10:")]), 2, self.lines)
        self.assertFalse(any("SECRET" in l for l in self.lines))
        self.assertEqual(self.log("s.log") + self.log("w.log"), [])
        # get raises
        self.lines.clear()
        kv2 = StubKV(get_raises=OSError("x"))
        self.assertEqual(self.run_tick("--facts", f, "--state", self.p("st.json"), "--kv", "--live", "--requester", "me", *self.cmds(), kv=kv2), 2)
        self.assertEqual(len([l for l in self.lines if l.startswith("not checked ")]) >= 2, True)
        self.assertEqual(self.log("s.log") + self.log("w.log"), [])
        self.assertEqual(kv2.writes, [])
        # a shadow run with an unreadable KV resets clean_dry
        self.run_tick("--facts", f, "--state", self.p("st.json"), "--kv", kv=kv2)
        self.assertEqual(self.state()["clean_dry"], 0)

    def test_a_pass_stamps_and_a_failed_send_or_state_write_keeps_old_state(self):
        f = self.facts([fact("9"), fact("8", lint=lint(L3=False))])
        kv = StubKV({"9": {"owner": "x"}, "8": {"owner": "parker"}})
        self.dry3(f, kv)
        # a failed send: the job key is not done, the next sweep tries again; the stamp is done
        self.assertEqual(self.live(f, kv, send_fail=True), 2)
        self.assertEqual([k.split("|")[0] for k in self.state()["done"]], ["stamp"])
        self.assertEqual(len(self.log("w.log")), 1)
        self.assertEqual(json.loads(self.log("w.log")[0])["ticket"], "9")
        self.assertEqual(self.live(f, kv), 1)
        self.assertEqual(len(self.log("s.log")), 1)
        self.assertEqual(len(self.log("w.log")), 1)      # the stamp was not written twice
        # a failed state write keeps the old file and does not raise
        before = open(self.p("st.json")).read()
        os.remove(self.p("st.json.tmp")) if os.path.exists(self.p("st.json.tmp")) else None
        real = tick.json.dump
        def bad(*a, **k):
            a[1].write("{partial")
            raise OSError("disk full")
        tick.json.dump = bad
        try:
            rc = self.run_tick("--facts", f, "--state", self.p("st.json"), "--kv", kv=kv)
        finally:
            tick.json.dump = real
        self.assertEqual(rc, 2)
        self.assertEqual(open(self.p("st.json")).read(), before)
        self.assertFalse(os.path.exists(self.p("st.json.tmp")))
        self.assertTrue(any("state" in l and "not checked" in l.lower() for l in self.lines), self.lines)

    def test_hostile_facts_and_rows_are_refused_without_a_crash(self):
        def go(items, rows, name="h.json"):
            self.lines.clear()
            f = self.facts(items, name)
            kv = StubKV(rows)
            rc = self.run_tick("--facts", f, "--kv", kv=kv)
            self.assertEqual(rc, 2, self.lines)
            self.assertFalse([l for l in self.lines if l.startswith("job ")])
            self.assertEqual(kv.writes, [])
            return kv
        go([fact("9"), fact("9")], {"9": {"owner": "x"}})                                      # a ticket twice
        go([fact("a/b", lint=lint(L1=False))], {"a/b": {"owner": "x"}})                         # a slash in the key
        kv = StubKV({"a/b": {"owner": "x"}})
        go([fact("9", body=["x"], lint=lint(L1=False))], {"9": {"owner": "x"}})                 # a body that is not a string
        go([fact("9", lint=[{"code": "L%d" % i, "ok": True} for i in range(100000)])], {"9": {"owner": "x"}})      # a 100000 lint list
        go([fact("9", lint=lint(L1=False))], {"9": ["owner", "x"]})                               # a KV row that is a list
        self.assertTrue(any("KV" in l for l in self.lines))
        # a slash key is never given to the KV
        self.lines.clear()
        kv = StubKV({})
        self.run_tick("--facts", self.facts([fact("a/b")], "s.json"), "--kv", kv=kv)
        self.assertEqual(kv.gets, [])
        # path traps for the facts file
        os.mkdir(self.p("dir"))
        os.symlink(self.facts([fact("9")], "real.json"), self.p("link.json"))
        open(self.p("empty.json"), "w").close()
        for name in ("dir", "link.json", "empty.json", "missing.json"):
            self.lines.clear()
            self.assertEqual(self.run_tick("--facts", self.p(name), "--kv", kv=StubKV()), 2, name)
            self.assertTrue(any("not readable" in l for l in self.lines))

    def test_shadow_is_the_default_and_the_live_gate_is_unchanged(self):
        f = self.facts([fact("9", lint=lint(L1=False))])
        kv = StubKV({"9": {"owner": "parker"}})
        self.assertEqual(self.run_tick("--facts", f, "--state", self.p("st.json"), "--kv", "--send-cmd", json.dumps([PY, "-c", LOGGER, self.p("s.log")]), kv=kv), 1)
        self.assertTrue(any(l.startswith("summary shadow:") for l in self.lines))
        self.assertTrue(any("(shadow, not sent)" in l for l in self.lines))
        self.assertEqual(self.log("s.log"), [])
        self.assertEqual(self.state()["clean_dry"], 1)
        # live needs 3 clean dry runs, the requester and both commands
        self.lines.clear()
        self.assertEqual(self.live(f, kv), 2)
        self.assertTrue(any("3 clean dry runs" in l for l in self.lines))
        self.assertEqual(self.log("s.log"), [])
        for args in (["--live", "--state", self.p("st.json"), *self.cmds()],                              # no requester
                     ["--live", "--requester", "me", "--state", self.p("st.json"), "--send-cmd", "[]"],   # no write cmd
                     ["--live", "--requester", "me", *self.cmds()]):                                      # no state
            self.lines.clear()
            self.assertEqual(self.run_tick("--facts", f, "--kv", *args, kv=kv), 2)
            self.assertTrue(any("--live needs" in l for l in self.lines), self.lines)


class Hawkeye1060(T):
    """Hawkeye CHANGES on PR 1060: hostile lint code text, fixed ASCII owner roster, save per send, ticket key without a leading zero"""

    HOSTILE = ["@everyone", "`id`", "$(id)", "L1\n@here\nL2", "L1\r\x1b[31mred", "A" * 10240, "[x](http://e.example)", "<b>x</b>", "a|b;c&d", "\u0430\u0431"]

    def test_hostile_lint_code_text_is_one_short_clean_line_in_job_line_and_json(self):
        import re
        bad = re.compile(r"[@`$()<>\[\]|;&\\!*#\x00-\x1f\x7f]")
        for i, text in enumerate(self.HOSTILE):
            self.lines.clear()
            self.setUp()
            f = self.facts([fact("9", lead="parker", lint=lint() + [{"code": text, "ok": False}], expected=CODES)])
            kv = StubKV({"9": {"owner": "parker"}})
            self.run_tick("--facts", f, "--kv", kv=kv)
            job = [l for l in self.lines if l.startswith("job 9:")]
            self.assertEqual(len(job), 1, (text, self.lines))
            self.assertLessEqual(len(job[0]), 200, text[:20])
            codes_txt = re.match(r"job 9: make it compliant to parker \(([^()]*)\)( \(shadow, not sent\))?\Z", job[0])
            self.assertIsNotNone(codes_txt, job[0])
            self.assertFalse(bad.search(codes_txt.group(1)), (text[:20], job[0]))
            self.assertEqual(len(self.lines), 3, self.lines)       # warning line, job line, summary: nothing split by a newline
            self.dry3(f, kv)
            self.assertEqual(self.live(f, kv), 1)
            sent = self.log("s.log")
            self.assertEqual(len(sent), 1, text[:20])
            j = json.loads(sent[0])
            self.assertLessEqual(len(sent[0]), 400)
            for c in j["codes"]:
                self.assertRegex(c, r"\A[A-Za-z0-9._-]{1,32}\Z", text[:20])
            self.assertLessEqual(len(j["codes"]), 50)

    def test_hostile_code_text_in_the_not_checked_line_and_facts_lead_is_clean(self):
        f = self.facts([fact("9", lint=lint() + [{"code": "@everyone\n`x`", "ok": None}]), fact("8", lead="@everyone\n$(x)", lint=lint(L1=False))])
        self.run_tick("--facts", f, "--kv", kv=StubKV({"9": {"owner": "parker"}, "8": {"owner": "parker"}}))
        for l in self.lines:
            self.assertNotIn("@", l)
            self.assertNotIn("`", l)
            self.assertNotIn("$(", l)

    def test_owner_must_be_in_the_fixed_ascii_lower_case_roster(self):
        for o in ["\u0421ap", "cap/stark", "unknownlead", "CAP", "Cap", " cap", "cap\n", "x", "lead-a", "c\u0430p"]:
            self.setUp()
            f = self.facts([fact("9", lint=lint(L1=False))])
            kv = StubKV({"9": {"owner": o}})
            self.dry3(f, kv)
            self.assertEqual(self.live(f, kv), 2, repr(o))
            self.assertEqual(self.log("s.log"), [], repr(o))
            self.assertTrue(any(l.startswith("not checked 9:") for l in self.lines), repr(o))
        for o in ["cap", "banner", "stark", "lang", "wanda", "romanoff", "friday", "jarvis", "hill", "parker", "hawkeye"]:
            self.setUp()
            f = self.facts([fact("9", lint=lint(L1=False))])
            self.assertEqual(self.run_tick("--facts", f, "--kv", kv=StubKV({"9": {"owner": o}})), 1, o)
            self.assertTrue(any(l.startswith("job 9: make it compliant to %s " % o) for l in self.lines), o)

    def test_a_failed_state_save_never_means_a_second_send(self):
        f = self.facts([fact("9", lint=lint(L1=False))])
        kv = StubKV({"9": {"owner": "parker"}})
        self.dry3(f, kv)
        real = tick.save_state
        calls = []

        def ok_then_fail(path, st):
            calls.append(1)
            if len(calls) > 1:
                raise OSError("disk full")
            return real(path, st)
        tick.save_state = ok_then_fail
        try:
            self.live(f, kv)
        finally:
            tick.save_state = real
        self.assertEqual(len(self.log("s.log")), 1)
        self.lines.clear()
        self.live(f, kv)
        self.assertEqual(len(self.log("s.log")), 1, "sent again after a failed save")
        # every save fails: nothing is sent at all (fail closed), and still no second send later
        self.setUp()
        f = self.facts([fact("9", lint=lint(L1=False))])
        self.dry3(f, kv)
        def always(path, st):
            raise OSError("disk full")
        tick.save_state = always
        try:
            self.live(f, kv)
            self.live(f, kv)
        finally:
            tick.save_state = real
        self.assertEqual(self.log("s.log"), [])
        self.assertEqual(self.log("w.log"), [])

    def test_a_transient_first_save_failure_loses_no_job(self):
        f = self.facts([fact("9", lint=lint(L1=False))])
        kv = StubKV({"9": {"owner": "parker"}})
        self.dry3(f, kv)
        real = tick.save_state
        calls = []

        def first_fails(path, st):
            calls.append(1)
            if len(calls) == 1:
                raise OSError("transient")
            return real(path, st)
        tick.save_state = first_fails
        try:
            self.live(f, kv)
        finally:
            tick.save_state = real
        self.assertEqual(self.log("s.log"), [], "run 1 must send nothing")
        self.assertTrue(any("NOT CHECKED" in l or "not checked" in l for l in self.lines))
        self.assertFalse([k for k in self.state()["done"] if k.startswith("job|9|")], "the unsent job key must not be in the state file")
        self.live(f, kv)
        self.assertEqual(len(self.log("s.log")), 1, "run 2 must send the job once")
        self.live(f, kv)
        self.assertEqual(len(self.log("s.log")), 1, "run 3 must send nothing")

    def test_a_ticket_with_a_leading_zero_is_refused(self):
        for t in ["012", "00", "007"]:
            self.setUp()
            self.lines.clear()
            kv = StubKV({t: {"owner": "parker"}})
            self.assertEqual(self.run_tick("--facts", self.facts([fact(t, lint=lint(L1=False))]), "--kv", kv=kv), 2, t)
            self.assertFalse([l for l in self.lines if l.startswith("job ")])
            self.assertEqual(kv.gets, [])
        self.assertEqual(self.run_tick("--facts", self.facts([fact("12", lint=lint(L1=False))], "ok.json"), "--kv", kv=StubKV({"12": {"owner": "parker"}})), 1)
        self.assertEqual(self.run_tick("--facts", self.facts([fact("a012", lint=lint(L1=False))], "ok2.json"), "--kv", kv=StubKV({"a012": {"owner": "parker"}})), 2)



class Parker1060(T):
    """Romanoff R4 10:09: a call counts as sent only on a clean return; live needs --kv; dry without --kv goes through safe_code only"""

    def _drive(self, ret, kind="stamp", persist=None):
        from bifrost import auto_stamp
        from test_g11_auto_stamp import results
        calls = []

        def call(x):
            calls.append(x)
            if isinstance(ret, Exception):
                raise ret
            return ret
        lint_res = results() if kind == "stamp" else results(L2=False)
        t = {"9": {"body": BODY, "lint": lint_res, "expected": CODES, "lead": "lead-a"}}
        other = (lambda x: True)
        w, s = (call, other) if kind == "stamp" else (other, call)
        rep = auto_stamp.drive(t, live=True, write=w, send=s, persist=persist)
        return rep, calls

    def test_none_false_error_dict_error_obj_and_raise_are_failed_true_counts(self):
        class Err:
            error = "x"

        class Fine:
            error = None
        for kind in ("stamp", "job"):
            for ret in (None, False, {"error": "x"}, Err(), OSError("down")):
                for persist in (None, lambda d: None):
                    rep, calls = self._drive(ret, kind, persist)
                    self.assertEqual(len(calls), 1, (kind, ret))
                    self.assertEqual(rep["done"], [], (kind, ret))
                    self.assertEqual(rep["written"], [], (kind, ret))
                    self.assertEqual(len(rep["not_checked"]), 1, (kind, ret))
                    self.assertIn("write failed", rep["not_checked"][0]["why"])
                    rep2, calls2 = self._drive(ret, kind, persist)       # next sweep tries again
                    self.assertEqual(len(calls2), 1)
            for ret in (True, {"ok": 1}, Fine(), 1, "sent"):
                rep, calls = self._drive(ret, kind)
                self.assertEqual((len(rep["done"]), rep["not_checked"]), (1, []), (kind, ret))
                self.assertEqual(rep["written"], ["9"] if kind == "stamp" else [])

    def test_a_failed_return_is_retried_in_the_next_sweep_by_key(self):
        from bifrost import auto_stamp
        from test_g11_auto_stamp import results
        t = {"9": {"body": BODY, "lint": results(L2=False), "expected": CODES, "lead": "lead-a"}}
        r1 = auto_stamp.drive(t, live=True, write=lambda x: True, send=lambda x: None)
        self.assertEqual(r1["done"], [])
        sent = []
        r2 = auto_stamp.drive(t, live=True, write=lambda x: True, send=lambda x: sent.append(x) or True, done=r1["done"])
        self.assertEqual((len(sent), len(r2["done"])), (1, 1))

    def test_live_without_kv_is_refused_rc_2_nothing_sent_or_stamped(self):
        f = self.facts([fact(), fact("8", lint=lint(L1=False))])
        for _ in range(3):
            self.run_tick("--facts", f, "--state", self.p("st.json"))
        self.lines.clear()
        r = self.run_tick("--facts", f, "--state", self.p("st.json"), "--live", "--requester", "me", *self.cmds())
        self.assertEqual(r, 2)
        self.assertTrue(any("not checked" in l.lower() and "--kv" in l for l in self.lines), self.lines)
        self.assertEqual((self.log("w.log"), self.log("s.log")), ([], []))
        self.assertEqual(self.state()["done"], [])

    def test_dry_without_kv_the_facts_lead_goes_through_safe_code_only(self):
        f = self.facts([fact("9", lead="lead-a", lint=lint(L1=False))])
        self.run_tick("--facts", f)
        self.assertTrue(any(l.startswith("job 9: make it compliant to lead-a (L1)") for l in self.lines), self.lines)
        for raw in ("@everyone\n`id`$(id)", "x" * 10000):
            self.lines.clear()
            f = self.facts([fact("9", lead=raw, lint=lint(L1=False))])
            self.assertEqual(self.run_tick("--facts", f, "--state", self.p("st.json")), 1)
            job = [l for l in self.lines if l.startswith("job 9:")]
            self.assertEqual(len(job), 1, self.lines)
            self.assertLessEqual(len(job[0]), 200)
            for l in self.lines:
                for piece in ("@", "`", "$(", "\n", "x" * 33):
                    self.assertNotIn(piece, l)
            from bifrost import auto_stamp
            from test_g11_auto_stamp import results
            rep = auto_stamp.drive({"9": {"body": BODY, "lint": results(L1=False), "expected": CODES, "lead": raw}})
            js = json.dumps(rep)
            self.assertNotIn(raw, js)
            self.assertNotIn("`", js)
            self.assertEqual(rep["items"][0]["jobs"][0]["lead"], auto_stamp.safe_code(raw))


if __name__ == "__main__":
    unittest.main()
