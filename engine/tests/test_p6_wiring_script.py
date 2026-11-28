"""P6 wiring script (fakes only): qa_checks.run_order reads ONE order file written by qa.orders, runs the matching clark script through an injected runner
(a fake returning (exit_code, stdout); no real script, no network), maps the result with qa_map.result and writes it to <facts>/qa-results/<ticket>-<head>-<check>.json
(a JSON list, whole-file write, one line per order). The CLI run-orders walks the orders that have no decided line yet."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
T0 = 1795000000
A = "a" * 40
SCOPE_EXTRA = {"ok": False, "ticket": "1712", "changed": ["src/a.py", "src/b.py"], "extra": ["src/b.py"]}
SCOPE_OK = {"ok": True, "ticket": "1712", "changed": ["src/a.py"], "extra": []}
HON_OK = {"ok": True, "files": ["tests/test_a.py"], "deleted": [], "skips": [], "asserts": [], "errors": []}


def fake(code, out, seen=None):
    def run(argv, timeout):
        if seen is not None:
            seen.append((list(argv), timeout))
        return code, out if isinstance(out, str) else json.dumps(out)
    return run


def boom(exc):
    def run(argv, timeout):
        raise exc
    return run


class Wiring(unittest.TestCase):
    def setUp(self):
        from bifrost import qa_checks
        self.m = qa_checks
        self.dir = tempfile.TemporaryDirectory(prefix="p6w-")
        self.addCleanup(self.dir.cleanup)
        self.facts, self.orders = self.at("facts"), self.at("orders")
        self.spec = self.at("ticket.json")
        Path(self.spec).write_text(json.dumps({"ticket": "1712", "files": ["src/a.py"]}))

    def at(self, *p):
        return os.path.join(self.dir.name, *p)

    def order(self, check="scope", head=A, ticket="1712"):
        path = self.at("orders", check, f"{ticket}-{head}.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        Path(path).write_text(json.dumps({"ticket": ticket, "head": head, "check": check, "blocking": True, "ordered_at": T0}))
        return path

    def go(self, check="scope", runner=None, spec="default", **kw):
        return self.m.run_order(self.order(check, **{k: kw.pop(k) for k in ("head",) if k in kw}), repo="/r", base="b" * 40,
                                ticket_spec=self.spec if spec == "default" else spec, facts_dir=self.facts, runner=runner or fake(0, SCOPE_OK),
                                now=T0 + 5, run_id=11, tools_dir="/t", **kw)

    def lines(self, check="scope", ticket="1712", head=A):
        return json.loads(Path(self.facts, "qa-results", f"{ticket}-{head}-{check}.json").read_text())

    def test_a_scope_pass_is_written_as_the_mapped_line_in_a_json_list(self):
        self.go()
        got = self.lines()
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]["source"], got[0]["event"]["kind"], got[0]["event"]["check"], got[0]["event"]["result"], got[0]["event"]["run_id"], got[0]["head"]),
                         ("qa", "QA_CHECK_RESULT", "scope", "pass", 11, A))
        self.assertFalse(list(Path(self.facts, "qa-results").glob("*.part")))

    def test_runner_exit_2_is_not_checked_never_a_pass(self):
        self.go(runner=fake(2, ""))
        self.assertEqual(self.lines()[0]["event"]["result"], "not checked")

    def test_the_same_order_twice_writes_one_line(self):
        self.go()
        self.go()
        self.assertEqual(len(self.lines()), 1)

    def test_a_not_checked_line_is_replaced_by_the_next_run_not_added_to(self):
        self.go(runner=fake(2, ""))
        self.go(runner=fake(0, SCOPE_OK))
        got = self.lines()
        self.assertEqual([x["event"]["result"] for x in got], ["pass"])

    def test_a_decided_line_is_not_run_again(self):
        self.go()
        seen = []
        self.go(runner=fake(1, SCOPE_EXTRA, seen))
        self.assertEqual((seen, self.lines()[0]["event"]["result"]), ([], "pass"))

    def test_each_order_is_mapped_under_its_own_check_name(self):
        self.go("test_honesty", runner=fake(0, HON_OK))
        self.assertEqual(self.lines("test_honesty")[0]["event"]["check"], "test_honesty")
        self.go("scope")
        self.assertEqual(self.lines("scope")[0]["event"]["check"], "scope")

    def test_scope_extras_and_changed_files_reach_the_line(self):
        self.go(runner=fake(1, SCOPE_EXTRA))
        ev = self.lines()[0]["event"]
        self.assertEqual((ev["result"], ev["extra_files"], ev["changed"]), ("pass", ["src/b.py"], ["src/a.py", "src/b.py"]))

    def test_a_runner_that_raises_or_times_out_gives_a_not_checked_line(self):
        for n, exc in enumerate((OSError("no python"), subprocess.TimeoutExpired("x", 1), RuntimeError("x"))):
            with self.subTest(exc=type(exc).__name__):
                got = self.go(runner=boom(exc), head=chr(ord("a") + n) * 40)
                self.assertEqual(self.lines(head=chr(ord("a") + n) * 40)[0]["event"]["result"], "not checked")
                self.assertEqual(got["event"]["result"], "not checked")

    def test_a_none_line_from_the_mapper_is_refused_and_no_results_file_is_written(self):
        from unittest import mock
        with mock.patch.object(self.m._map, "result", return_value=None):
            with self.assertRaises(ValueError):
                self.go()
        self.assertFalse(Path(self.facts, "qa-results", f"1712-{A}-scope.json").exists())
        self.assertFalse(list(Path(self.facts).rglob("*")) and any(p.is_file() for p in Path(self.facts).rglob("*")))

    def test_a_head_that_is_not_a_full_sha_is_refused_and_nothing_runs(self):
        seen = []
        for head in ("abc123", "g" * 40, "A" * 40, "a" * 39):
            with self.subTest(head=head), self.assertRaises(ValueError):
                self.go(runner=fake(0, SCOPE_OK, seen), head=head)
        self.assertEqual(seen, [])
        self.assertFalse(Path(self.facts, "qa-results").exists())

    def test_unknown_check_missing_spec_and_a_broken_order_are_refused(self):
        seen = []
        with self.assertRaises(ValueError):
            self.go("ci", runner=fake(0, SCOPE_OK, seen))
        with self.assertRaises(ValueError):
            self.go("read", runner=fake(0, SCOPE_OK, seen))
        for spec in (None, "", self.at("nope.json")):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                self.go(spec=spec, runner=fake(0, SCOPE_OK, seen))
        Path(self.at("bad.json")).write_text("[1]")
        with self.assertRaises(ValueError):
            self.m.run_order(self.at("bad.json"), repo="/r", base="b" * 40, ticket_spec=self.spec, facts_dir=self.facts, runner=fake(0, SCOPE_OK, seen),
                             now=T0, run_id=1, tools_dir="/t")
        self.assertEqual(seen, [])

    def test_honesty_needs_no_ticket_spec(self):
        self.go("test_honesty", runner=fake(0, HON_OK), spec=None)
        self.assertEqual(self.lines("test_honesty")[0]["event"]["result"], "pass")

    def test_the_runner_gets_the_script_and_its_arguments(self):
        seen = []
        self.go(runner=fake(0, SCOPE_OK, seen))
        self.go("test_honesty", runner=fake(0, HON_OK, seen))
        scope, hon = seen[0][0], seen[1][0]
        self.assertTrue(scope[1].endswith("scope_check.py") and hon[1].endswith("honesty_check.py"))
        for argv in (scope, hon):
            self.assertEqual((argv[argv.index("--repo") + 1], argv[argv.index("--base") + 1], argv[argv.index("--head") + 1], "--json" in argv), ("/r", "b" * 40, A, True))
        self.assertEqual(scope[scope.index("--ticket") + 1], self.spec)
        self.assertNotIn("--ticket", hon)
        self.assertTrue(all(isinstance(t, (int, float)) and t > 0 for _, t in seen))

    def cli(self, *extra, runner=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = self.m.main(["run-orders", "--orders", self.orders, "--repo", "/r", "--base", "b" * 40, "--facts", self.facts, "--tools", "/t",
                                "--ticket-specs", self.at("specs"), "--now", str(T0), *extra], runner=runner)
        return code, [json.loads(x) for x in out.getvalue().splitlines() if x.strip()]

    def test_the_cli_runs_only_the_orders_without_a_decided_line(self):
        os.makedirs(self.at("specs"))
        Path(self.at("specs", "1712.json")).write_text("{}")
        self.order("scope")
        self.order("test_honesty")
        os.makedirs(self.at("orders", "scope", "taken"))
        Path(self.at("orders", "scope", "taken", f"9-{A}.json")).write_text("{}")             # taken orders are not walked
        seen = []
        runner = lambda argv, t: (seen.append(argv[1]), (0, json.dumps(SCOPE_OK) if "scope" in argv[1] else json.dumps(HON_OK)))[1]
        code, said = self.cli(runner=runner)
        self.assertEqual((code, sorted(os.path.basename(s) for s in seen)), (0, ["honesty_check.py", "scope_check.py"]))
        self.assertEqual(sorted(s["check"] for s in said), ["scope", "test_honesty"])
        seen.clear()
        self.assertEqual(self.cli(runner=runner), (0, []))
        self.assertEqual(seen, [])

    def test_the_cli_says_a_scope_order_with_no_spec_file_and_exits_2(self):
        self.order("scope")
        code, said = self.cli(runner=fake(0, SCOPE_OK))
        self.assertEqual((code, said[0]["check"], said[0]["exit"]), (2, "scope", 2))
        self.assertFalse(Path(self.facts, "qa-results").exists())

    def test_the_cli_refuses_missing_required_arguments(self):
        out = io.StringIO()
        with contextlib.redirect_stderr(out):
            self.assertEqual(self.m.main(["run-orders", "--orders", self.orders]), 2)

    def test_round_trip_order_to_qa_results_to_tick_reader_to_verdict(self):
        """qa.orders writes the order, run_order (fake scope: exit 1 + extras) writes the file, qa.main results (the code tick runs on <facts>/qa-results) reads it.
        The reader takes these lines in (it used to drop them: qa.ready_result, test_p6_results_reader); the verdict, fed what it
        read, is no QA_PASSED."""
        from bifrost import dume, qa, sweep
        ledger = self.at("ledger.db")
        gw = dume.Gateway(ledger, now=lambda: T0)
        try:
            for seq, ev in enumerate([{"kind": "TICKET_CREATED"}] + [{"kind": "QA_CHECK_STARTED", "check": c, "blocking": True} for c in ("scope", "test_honesty")], 1):
                env = {"ticket": "1712", "seq": seq, "source": "engine" if seq == 1 else "qa", "source_id": "1712-%d" % seq, "event": ev, "actor": "dume-bot",
                       "role": "Engine", "ts": T0 + seq, "head": A if seq > 1 else None}
                if seq == 1:
                    env["stage"] = 0
                env = {k: v for k, v in env.items() if v is not None}
                self.assertEqual(gw.append(env)["status"], "accepted")
        finally:
            gw.close()
        made = qa.orders(ledger, self.orders, T0 + 10)
        self.assertEqual(sorted(o["check"] for o in made), ["scope", "test_honesty"])
        order = os.path.join(self.orders, "scope", f"1712-{A}.json")
        self.m.run_order(order, repo="/r", base="b" * 40, ticket_spec=self.spec, facts_dir=self.facts, runner=fake(1, SCOPE_EXTRA), now=T0 + 20, run_id=5, tools_dir="/t")
        self.m.run_order(os.path.join(self.orders, "test_honesty", f"1712-{A}.json"), repo="/r", base="b" * 40, ticket_spec=None, facts_dir=self.facts,
                         runner=fake(0, HON_OK), now=T0 + 21, run_id=6, tools_dir="/t")
        taken = []
        for f in sorted(Path(self.facts, "qa-results").glob("*.json")):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = qa.main([ledger, "results", str(f), "--now", str(T0 + 30)])
            taken += [json.loads(x) for x in out.getvalue().splitlines() if x.strip()]
            self.assertEqual(code, 0)
        self.assertEqual(sorted(e["source_id"] for e in taken), ["1712:result:scope:5", "1712:result:test_honesty:6"])      # the reader now takes them in (test_p6_results_reader)
        files = [json.loads(f.read_text())[0] for f in sorted(Path(self.facts, "qa-results").glob("*.json"))]
        res = qa.results([e["event"] for e in files])
        need = {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False}
        self.assertIsNone(qa.verdict("1712", need, res, A, T0 + 40))                          # ci is owed and the extra file makes the read required
        self.assertTrue(res[A]["scope"]["extra_files"])
        ci = {"kind": "QA_CHECK_RESULT", "check": "ci", "head": A, "result": "pass", "run_id": 1, "finished_at": "2026-11-28T09:30:00+04:00"}
        res2 = qa.results([e["event"] for e in files] + [ci])
        self.assertIsNone(qa.verdict("1712", need, res2, A, T0 + 40))                         # still no QA_PASSED without the read
        read = {"kind": "QA_CHECK_RESULT", "check": "read", "head": A, "result": "pass", "run_id": 2, "finished_at": "2026-11-28T09:31:00+04:00"}
        self.assertEqual(qa.verdict("1712", need, qa.results([e["event"] for e in files] + [ci, read]), A, T0 + 40)["event"]["kind"], "QA_PASSED")


if __name__ == "__main__":
    unittest.main()
