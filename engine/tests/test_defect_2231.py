"""Row 2231 (plan N46): tools/acceptance_driver.py, a READ-ONLY script: given a ticket number it prints the evidence list from KV, logs and GitHub.
Section 2.7 of the Fix Plan is NOT on this box: the field list is taken from what the existing tools collect (kv_ledger row fields, feed run log trigger_log, gh_facts facts). NOT CHECKED: that it equals section 2.7.

AP list (what must be true / exact value / test name):
AP1  One line per field, 'field | value | source', in the fixed order ad.FIELDS, every field exactly once: test_ap1_all_fields_in_order
AP2  A field that cannot be read is 'field | NOT CHECKED | reason', never a default or a pass; exit 2 if any: test_ap2_*
AP3  Every field read: exit 0, no NOT CHECKED line: test_ap3_all_read_rc0
AP4  The ticket arg is exact ASCII digits (1 to 18), no strip: ' 5', '5\\n', '+5', '5.0', fullwidth digits, '', 19 digits, non-str: rc 2, no source read: test_ap4_*
AP5  Writes nothing (the tmp dir is unchanged), no network (sources injected; the default gh reader is never built in tests): test_ap5_*
AP6  A source that raises, or returns a wrong type, is NOT CHECKED for each of its fields, rc 2, no traceback: test_ap6_*
AP7  Hostile KV row values (bool, NaN, huge int, wrong types, stage 7, no stage_numbering 2, two PRs) are NOT CHECKED, never printed as read: test_ap7_*
AP8  Run log path traps (symlink, folder, empty file, bad json, line not an object, trigger_log not a list) are NOT CHECKED: test_ap8_*
AP9  Output is one line per field even when a value holds a newline or is huge (cut): test_ap9_*
AP10 The helpers are imported, not copied: kv_ledger, gh_facts_collect, exit_tick: test_ap10_helpers_imported
"""
import io
import json
import math
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, HERE)
import acceptance_driver as ad  # noqa: E402
import gh_facts_collect  # noqa: E402
from test_gh_facts import PR, CHECKS, COMMENTS, H  # noqa: E402

ROW = {"stage": 4, "sub_state": "ready_to_merge", "stage_numbering": 2, "owner": "parker", "entered": 1765000000, "ts": 1765000100, "pr": 7,
       "fix_log": [{"cmd": "pr-set", "by": "pr-set", "ts": 1765000050, "reason": "PR 7 opened: set pr"}]}
EVENTS = [{"name": "READY_FOR_QA", "ticket": "2231", "head_sha": H, "time": "2026-12-07T08:00:00Z"}]
FACTS = {"ticket": "2231", "pr": 7, "head8": H[:8], "pr_state": "open", "merge_state": "CLEAN", "pr_author": "builder-a", "repo": "insyncalan/bifrost-2.0",
         "approvals": {"tests": "pass", "scan": "pass"}, "gh_state": {"merged_at": None, "merge_sha": None}, "not_checked": [], "not_checked_why": {}}


def kv(rows=None):
    return lambda: {"2231": ROW} if rows is None else rows


def logs(ev=None):
    return lambda t: EVENTS if ev is None else ev


def gh(f=None, why=None):
    return lambda n, t: (FACTS if f is None and why is None else f, why)


def run(ticket="2231", **kw):
    out, err = [], io.StringIO()
    src = dict(kv_rows=kv(), logs=logs(), gh=gh())
    src.update(kw)
    rc = ad.main([ticket] if not isinstance(ticket, list) else ticket, out=out.append, err=err, **src)
    return rc, out, err.getvalue()


def line_of(out, field):
    got = [l for l in out if l.startswith(field + " | ")]
    assert len(got) == 1, (field, out)
    return got[0]


class T(unittest.TestCase):
    def test_ap1_all_fields_in_order(self):
        rc, out, _ = run()
        self.assertEqual([l.split(" | ")[0] for l in out], list(ad.FIELDS))
        self.assertTrue(all(len(l.split(" | ")) == 3 for l in out), out)
        self.assertGreaterEqual(len(ad.FIELDS), 15)

    def test_ap3_all_read_rc0(self):
        rc, out, err = run()
        self.assertEqual(rc, 0, out)
        self.assertFalse([l for l in out if "NOT CHECKED" in l], out)
        self.assertIn("owner | parker | KV ITEMS[2231].owner", out)
        self.assertEqual(line_of(out, "stage").split(" | ")[1], "4 Ready to Merge")
        self.assertEqual(line_of(out, "gh_head8").split(" | ")[1], H[:8])

    def test_ap2_missing_row_all_kv_fields_nc(self):
        rc, out, _ = run(kv_rows=kv({"1": ROW}))
        self.assertEqual(rc, 2)
        for f in ("stage", "owner", "entered", "ts", "pr", "stage_numbering", "fix_log_last"):
            self.assertIn(" | NOT CHECKED | ", line_of(out, f))
        self.assertIn("NOT CHECKED", line_of(out, "gh_pr_state"))      # no pr known: gh not read

    def test_ap2_missing_owner_and_fix_log(self):
        row = {k: v for k, v in ROW.items() if k not in ("owner", "fix_log")}
        rc, out, _ = run(kv_rows=kv({"2231": row}))
        self.assertEqual(rc, 2)
        self.assertIn(" | NOT CHECKED | ", line_of(out, "owner"))
        self.assertIn(" | NOT CHECKED | ", line_of(out, "fix_log_last"))
        self.assertNotIn("NOT CHECKED", line_of(out, "ts"))

    def test_ap2_gh_facts_not_checked_field(self):
        f = json.loads(json.dumps(FACTS))
        f["merge_state"] = "not checked"
        f["not_checked_why"] = {"merge_state": "no mergeable_state"}
        rc, out, _ = run(gh=gh(f))
        self.assertEqual(rc, 2)
        self.assertEqual(line_of(out, "gh_merge_state"), "gh_merge_state | NOT CHECKED | no mergeable_state")

    def test_ap2_gh_not_read(self):
        rc, out, _ = run(gh=gh(None, "PR 7: NOT CHECKED: the PR was not read"))
        self.assertEqual(rc, 2)
        self.assertIn("the PR was not read", line_of(out, "gh_pr_state"))

    def test_ap2_no_runlog_source(self):
        rc, out, _ = run(logs=None)
        self.assertEqual(rc, 2)
        self.assertIn(" | NOT CHECKED | ", line_of(out, "run_log_events"))

    def test_ap2_no_event_for_ticket_is_zero_read(self):
        rc, out, _ = run(logs=logs([{"name": "X", "ticket": "9"}]))
        self.assertEqual(rc, 2, out)      # run_log_last has nothing to show
        self.assertEqual(line_of(out, "run_log_events").split(" | ")[1], "0")
        self.assertIn(" | NOT CHECKED | ", line_of(out, "run_log_last"))      # nothing to show: not a default

    def test_ap4_bad_ticket_args(self):
        calls = []
        for bad in (" 5", "5 ", "5\n", "\n5", "+5", "-5", "5.0", "٥", "５", "", "1" * 19, "0x5", "5;x", "#5"):
            out, err = [], io.StringIO()
            rc = ad.main([bad], out=out.append, err=err, kv_rows=lambda: calls.append(1) or {}, logs=lambda t: calls.append(1) or [], gh=lambda n, t: calls.append(1) or (None, "x"))
            self.assertEqual(rc, 2, repr(bad))
            self.assertEqual(out, [], repr(bad))
            self.assertIn("NOT CHECKED", err.getvalue())
        self.assertEqual(calls, [])

    def test_ap4_arg_count_and_nonstr(self):
        for argv in ([], ["1", "2"], [None], [5], [True], [b"5"], [["5"]]):
            rc, out, err = run(argv)
            self.assertEqual(rc, 2, argv)
            self.assertEqual(out, [])

    def test_ap4_good_edges(self):
        for t in ("0", "007", "9" * 18):
            rc, out, _ = run(t, kv_rows=kv({t: ROW}))
            self.assertEqual(len(out), len(ad.FIELDS), t)

    def test_ap5_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "run.log")
            with open(p, "w") as f:
                f.write(json.dumps({"trigger_log": EVENTS}) + "\n")
            before = (sorted(os.listdir(d)), os.stat(p).st_mtime_ns, os.path.getsize(p))
            cwd = os.getcwd()
            os.chdir(d)
            try:
                rc, out, _ = run(logs=ad.runlog_reader(p))
            finally:
                os.chdir(cwd)
            self.assertEqual(before, (sorted(os.listdir(d)), os.stat(p).st_mtime_ns, os.path.getsize(p)))
            self.assertEqual(rc, 0, out)
            self.assertEqual(line_of(out, "run_log_events").split(" | ")[1], "1")

    def test_ap5_no_write_calls_in_source(self):
        src = open(os.path.join(HERE, "..", "..", "tools", "acceptance_driver.py")).read()
        for bad in ("open(", "os.replace", "os.rename", "os.remove", "write(", "urllib", "requests", "socket"):
            self.assertNotIn(bad, src.replace("def write_nothing", ""), bad)

    def test_ap6_sources_raise_or_wrong_type(self):
        def boom(*a):
            raise RuntimeError("no source")
        for kw in (dict(kv_rows=boom), dict(logs=boom), dict(gh=boom), dict(kv_rows=lambda: [1]), dict(kv_rows=lambda: None), dict(kv_rows=lambda: "x"),
                   dict(logs=lambda t: "x"), dict(logs=lambda t: None), dict(logs=lambda t: [1]), dict(gh=lambda n, t: None), dict(gh=lambda n, t: "x"), dict(gh=lambda n, t: (1, None)),
                   dict(gh=lambda n, t: ({"x": 1}, None)), dict(gh=lambda n, t: ({}, None))):
            rc, out, err = run(**kw)
            self.assertEqual(rc, 2, kw)
            self.assertEqual(len(out), len(ad.FIELDS), kw)
            self.assertIn("NOT CHECKED", "\n".join(out), kw)
            self.assertNotIn("Traceback", err)

    def test_ap6_kv_raise_keeps_log_lines_read(self):
        rc, out, _ = run(kv_rows=lambda: (_ for _ in ()).throw(OSError("down")))
        self.assertEqual(line_of(out, "run_log_events").split(" | ")[1], "1")

    def test_ap7_hostile_rows(self):
        def row(**kw):
            r = dict(ROW)
            r.update(kw)
            return r
        cases = {
            "stage": [row(stage=True), row(stage=7), row(stage=-1), row(stage=None), row(stage="4"), row(stage=4.0), row(stage_numbering=1), row(stage_numbering=True), row(stage_numbering=None), row(sub_state="bogus"), row(sub_state=5)],
            "owner": [row(owner=""), row(owner="  "), row(owner=None), row(owner=5), row(owner=["a"]), row(owner=True)],
            "entered": [row(entered=True), row(entered=0), row(entered=-1), row(entered=float("nan")), row(entered=1.5), row(entered="5"), row(entered=10 ** 40), row(entered=float("inf"))],
            "ts": [row(ts=True), row(ts=0), row(ts=float("nan")), row(ts="1"), row(ts=10 ** 40), row(ts=None)],
            "pr": [row(pr=True), row(pr=0), row(pr=-3), row(pr=None), row(pr=""), row(pr=1.5), row(pr=float("nan")), row(pr=[7]), row(pr={"a": 1}), row(pr=10 ** 40), row(pr="7x")],
            "stage_numbering": [row(stage_numbering=1), row(stage_numbering="2"), row(stage_numbering=2.0), row(stage_numbering=True)],
            "fix_log_last": [row(fix_log=[]), row(fix_log="x"), row(fix_log=None), row(fix_log={"a": 1}), row(fix_log=[5]), row(fix_log=[None])],
        }
        for field, rows in cases.items():
            for r in rows:
                rc, out, _ = run(kv_rows=kv({"2231": r}))
                self.assertEqual(rc, 2, (field, r))
                self.assertIn(" | NOT CHECKED | ", line_of(out, field), (field, r))

    def test_ap7_nonstr_keys_and_nondict_row(self):
        for rows in ({"2231": None}, {"2231": 5}, {"2231": []}, {2231: ROW}, {"2231 ": ROW}, {}):
            rc, out, _ = run(kv_rows=kv(rows))
            self.assertEqual(rc, 2, rows)
            self.assertIn(" | NOT CHECKED | ", line_of(out, "owner"))

    def test_ap7_pr_passed_to_gh_is_the_row_pr(self):
        seen = []
        run(gh=lambda n, t: seen.append((n, t)) or (FACTS, None), kv_rows=kv({"2231": dict(ROW, pr="7")}))
        self.assertEqual(seen, [(7, "2231")])
        seen.clear()
        run(gh=lambda n, t: seen.append((n, t)) or (FACTS, None), kv_rows=kv({"2231": dict(ROW, pr=True)}))
        self.assertEqual(seen, [])

    def test_ap7_gh_facts_for_another_pr_or_ticket(self):
        for f in (dict(FACTS, ticket="9"), dict(FACTS, pr=8), dict(FACTS, pr=True)):
            rc, out, _ = run(gh=gh(f))
            self.assertEqual(rc, 2, f)
            self.assertIn(" | NOT CHECKED | ", line_of(out, "gh_pr_state"))

    def test_ap7_float_nan_in_facts(self):
        rc, out, _ = run(gh=gh(dict(FACTS, pr_state=math.nan, head8=5, pr_author=["x"])))
        self.assertEqual(rc, 2)
        for f in ("gh_pr_state", "gh_head8", "gh_pr_author"):
            self.assertIn(" | NOT CHECKED | ", line_of(out, f))

    def test_ap8_runlog_traps(self):
        with tempfile.TemporaryDirectory() as d:
            good = os.path.join(d, "good")
            open(good, "w").write(json.dumps({"trigger_log": EVENTS}) + "\n")
            paths = {}
            paths["missing"] = os.path.join(d, "nope")
            paths["dir"] = d
            paths["link"] = os.path.join(d, "link")
            os.symlink(good, paths["link"])
            paths["empty"] = os.path.join(d, "empty")
            open(paths["empty"], "w").close()
            for name, body in (("badjson", b"{nope\n"), ("notobj", b"[1]\n"), ("badlog", b'{"trigger_log": 5}\n'), ("badutf", b"\xff\xfe\n"), ("deep", b"[" * 100000 + b"]" * 100000 + b"\n")):
                paths[name] = os.path.join(d, name)
                open(paths[name], "wb").write(body)
            paths["fifo"] = os.path.join(d, "fifo")
            os.mkfifo(paths["fifo"])
            for name, p in paths.items():
                if name == "empty":
                    continue
                rc, out, err = run(logs=ad.runlog_reader(p))
                self.assertEqual(rc, 2, name)
                self.assertIn(" | NOT CHECKED | ", line_of(out, "run_log_events"), name)
                self.assertNotIn("Traceback", err)
            rc, out, _ = run(logs=ad.runlog_reader(paths["empty"]))      # an empty file is read: zero events for the ticket
            self.assertEqual(line_of(out, "run_log_events").split(" | ")[1], "0")

    def test_ap8_runlog_ticket_match_is_exact(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "r")
            ev = [{"name": "A", "ticket": "2231"}, {"name": "B", "ticket": 2231}, {"name": "C", "ticket": "22310"}, {"name": "D", "ticket": " 2231"}, {"name": "E", "ticket": True}, "junk", None]
            open(p, "w").write(json.dumps({"trigger_log": ev}) + "\n" + "\n" + json.dumps({"trigger_log": [{"name": "F", "ticket": "2231"}]}) + "\n")
            got = ad.runlog_reader(p)("2231")
            self.assertEqual([e["name"] for e in got], ["A", "F"])

    def test_ap9_one_line_per_field(self):
        f = dict(FACTS, pr_author="a\nb | c\r" + "x" * 5000)
        row = dict(ROW, owner="o\nwner", fix_log=[{"reason": "line1\nline2" + "y" * 9000}])
        rc, out, _ = run(gh=gh(f), kv_rows=kv({"2231": row}))
        self.assertEqual(len(out), len(ad.FIELDS))
        for l in out:
            self.assertNotIn("\n", l)
            self.assertNotIn("\r", l)
            self.assertLess(len(l), 600)
            self.assertEqual(len(l.split(" | ")), 3, l)

    def test_ap9_value_cannot_forge_a_field(self):
        row = dict(ROW, owner="x | owner | y")
        rc, out, _ = run(kv_rows=kv({"2231": row}))
        self.assertEqual(len(line_of(out, "owner").split(" | ")), 3)

    def test_ap10_helpers_imported(self):
        self.assertIs(ad.kv_ledger, sys.modules["bifrost.kv_ledger"])
        self.assertIs(ad.gh_facts_collect, gh_facts_collect)
        self.assertIs(ad.exit_tick, sys.modules["exit_tick"])
        src = open(os.path.join(HERE, "..", "..", "tools", "acceptance_driver.py")).read()
        for name in ("def open_regular", "def row_engine_stage", "def kv_rows", "def ticket_for_pr", "def collect_one"):
            self.assertNotIn(name, src)

    def test_ap10_default_gh_reader_uses_collect_one_with_a_fake_client(self):
        class Fake:
            store_get = None

            def pr(self, n):
                return PR

            def checks(self, sha):
                return CHECKS

            def comments(self, n):
                return COMMENTS
        r = ad.gh_reader(Fake(), repo="code", clock=lambda: 1765000000)
        f, why = r(7, "1881")
        self.assertIsNone(why, why)
        self.assertEqual(f["head8"], H[:8])
        f, why = r(7, "9")
        self.assertIsNone(f)
        self.assertIn("NOT CHECKED", why)

    def test_ap2_default_run_without_live_sources_is_not_run(self):
        # the CLI with no injected sources must not touch KV or dume in tests: --no-live makes every source NOT CHECKED
        out, err = [], io.StringIO()
        rc = ad.main(["2231", "--no-live"], out=out.append, err=err)
        self.assertEqual(rc, 2)
        self.assertEqual(len(out), len(ad.FIELDS))
        self.assertFalse([l for l in out if " | NOT CHECKED | " not in l], out)


if __name__ == "__main__":
    unittest.main()
