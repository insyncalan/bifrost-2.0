"""Row 2146: pickup wires the row-branch head reader into entry_check (INJECTED, default None; nothing here builds a live reader or touches cron).
gather() sets facts["branch"]="row-<ticket>" only when a head_reader is injected AND the KV row says the branch exists (Jarvis: no reader = never set, fail-open until the reader is wired; the live tick passes none). The real field is row["gate_results"]["branch_exists"]["result"]=="pass"
(written by pickup_path.leave_results via gate_results.pickup_results), not a top-level row["branch_exists"]; a literal top-level True is also read.
PREMISE: ticket AP2 as literally written would make every normal stage 1 row (no branch yet, it is ordered at the 1->2 move) NOT CHECKED. The safe reading is tested:
branch unset = facts and entry check exactly as today."""
import os
import sys
from pathlib import Path
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import entry_check, kv_ledger  # noqa: E402
import digest_tick  # noqa: E402
import pickup_path  # noqa: E402
import reentry_tick  # noqa: E402
from test_g11_digest_tick import GOOD_FACTS  # noqa: E402

HEAD, BH = "a" * 40, "b" * 40
QUOTE = "pick up 1 (30-11-2026 10:00)"
PICKUP = pickup_path.kv_pickup(QUOTE, now=0)
DATA = dict(queue=["1", "2"], claims={"1": ["x"], "2": ["x"]}, deps={"1": [], "2": []}, files={"1": ["a.py"], "2": ["b.py"]}, bodies={"1": "body", "2": "body"},
            stamps={"1": "current", "2": "current"}, adds={"1": [], "2": []}, on_main=[])
PASS_GR = {"branch_exists": {"result": "pass", "basis": "Dum-E done for row-1"}}


class Rd:
    def __init__(self, ans=BH):
        self.ans, self.calls = ans, []

    def __call__(self, ticket, f=None):
        self.calls.append(ticket)
        if isinstance(self.ans, Exception):
            raise self.ans
        return self.ans


def rows(**r1):
    return {"1": dict({"row": 1, "stage": 1, "stage_numbering": 2}, **r1), "2": {"row": 2, "stage": 1, "stage_numbering": 2}}


def decide(r, reader=None, tickets=("1",), **kw):
    return pickup_path.kv_decide(r, list(tickets), HEAD, PICKUP, DATA, head_reader=reader, **kw)


def failing(row, check):
    return [x for x in row["check"]["failing"] if x["check"] == check]


class Ap(unittest.TestCase):
    def test_gather_sets_the_branch_when_branch_exists(self):      # AP1
        out = decide(rows(gate_results=PASS_GR), Rd())[0]
        self.assertEqual(out["facts"]["branch"], "row-1")

    def test_no_reader_keeps_a_stage1_row_with_an_old_pass_unblocked(self):      # pin: the live tick (no reader)
        r = rows(gate_results=PASS_GR)
        out = decide(r)[0]
        self.assertNotIn("branch", out["facts"])
        self.assertEqual(failing(out, "branch_head"), [])
        self.assertNotIn("branch_head", out["check"])
        self.assertEqual(out["check"], entry_check.entry_check(out["facts"]))
        self.assertEqual(out, decide(rows(gate_results={}))[0])      # same result as a row with no pass at all

    def test_reader_and_pass_sets_branch_and_reads_once(self):      # (ii)
        rd = Rd()
        out = decide(rows(gate_results=PASS_GR), rd)[0]
        self.assertEqual(out["facts"]["branch"], "row-1")
        self.assertEqual(rd.calls, ["1"])

    def test_reader_and_no_pass_leaves_branch_unset_and_unread(self):      # (iii)
        for gr in ({}, {"branch_exists": {"result": "fail"}}, {"branch_exists": {"result": "not_checked"}}):
            rd = Rd()
            out = decide(rows(gate_results=gr), rd)[0]
            self.assertNotIn("branch", out["facts"])
            self.assertEqual(rd.calls, [])

    def test_gather_leaves_the_branch_unset_when_missing(self):      # AP2
        # ticket AP2 literal reading would block all stage 1 rows; Romanoff ruled YES to the safe reading (Jarvis relay 06-12 23:22, WO-M49898); AP2 amended, test name kept. Safe reading: branch unset = facts and check exactly as today, NOT blocked.
        for r in (rows(), rows(gate_results={}), rows(gate_results={"branch_exists": {"result": "fail"}}), rows(gate_results={"branch_exists": {"result": "not_checked"}})):
            out = decide(r)[0]
            self.assertNotIn("branch", out["facts"])
            self.assertEqual(failing(out, "branch_head"), [])
            self.assertNotIn("branch_head", out["check"])
            self.assertEqual(out["check"], entry_check.entry_check(out["facts"]))
        rd = Rd()
        self.assertEqual(failing(decide(rows(), rd)[0], "branch_head"), [])
        self.assertEqual(rd.calls, [])

    def test_branch_without_a_reader_is_not_checked(self):      # AP3
        facts = dict(decide(rows(gate_results=PASS_GR), Rd())[0]["facts"])      # facts with branch set, entry_check called directly with no reader (only a direct caller gets here)
        self.assertEqual(facts["branch"], "row-1")
        out = {"check": entry_check.entry_check(facts)}
        f = failing(out, "branch_head")
        self.assertEqual(len(f), 1)
        self.assertTrue(f[0]["why"].startswith(entry_check.NC))
        self.assertEqual(out["check"]["result"], "fail")

    def test_the_reader_is_passed_at_the_call_sites(self):      # AP4
        # pickup_path (kv path: one_kv through kv_decide)
        rd = Rd()
        out = decide(rows(gate_results=PASS_GR), rd)[0]
        self.assertEqual((rd.calls, out["check"]["branch_head"], out["check"]["head"]), (["1"], BH, BH))
        self.assertEqual(failing(out, "branch_head"), [])
        # pickup_path (run_kv / kv_run take it too)
        import inspect
        for fn in (pickup_path.run_kv, pickup_path.kv_run, pickup_path.kv_decide, pickup_path.one_kv, pickup_path.one, pickup_path.run, pickup_path.gather):
            self.assertIn("head_reader", inspect.signature(fn).parameters, fn.__name__)
        # reentry_tick.plan
        facts = {"5": dict(GOOD_FACTS, branch="row-5")}
        rows5 = {"5": {"row": 5, "stage": 1, "stage_numbering": 2, "stopped": {"at": 100, "reason": "r", "by": "Stark"}}}
        rd = Rd()
        got = reentry_tick.plan(rows5, ["5"], facts, "Stark", 0, 10, head_reader=rd)
        self.assertEqual(rd.calls, ["5"])
        self.assertEqual(got["enter"][0]["ticket"], "5")
        got0 = reentry_tick.plan(rows5, ["5"], facts, "Stark", 0, 10)      # default None: branch set = not entered
        self.assertEqual(got0["enter"], [])
        # digest_tick.entries_of
        bad = dict(GOOD_FACTS, branch="row-5", lint={"pass": False, "codes": ["L1"]})
        rd = Rd()
        ents = digest_tick.entries_of(rows5, ["5"], {"5": bad}, head_reader=rd)
        self.assertEqual((rd.calls, [t for t, _ in ents]), (["5"], ["5"]))
        self.assertEqual(ents[0][1]["branch_head"], BH)
        self.assertEqual(digest_tick.entries_of(rows5, ["5"], {"5": dict(GOOD_FACTS, branch="row-5")}, head_reader=Rd()), [])      # branch head read, passes: no entry
        self.assertEqual(len(digest_tick.entries_of(rows5, ["5"], {"5": dict(GOOD_FACTS, branch="row-5")})), 1)      # no reader: NOT CHECKED fails it

    def test_the_wiring_adds_no_writer(self):      # AP5
        import ast
        import subprocess
        from unittest import mock
        from bifrost import gate_results
        rd, r = Rd(), rows(gate_results=PASS_GR)
        before = repr(r)
        calls = []

        def rec(name):
            return lambda *a, **k: calls.append(name)
        kvl = mock.MagicMock()
        kvl.rows.return_value = r
        kvl.failed = ()
        with mock.patch.object(gate_results, "write_gate_results", rec("write_gate_results")), \
                mock.patch.object(pickup_path.gate_results, "write_gate_results", rec("write_gate_results")), \
                mock.patch.object(kv_ledger.KVLedger, "move", rec("KVLedger.move"), create=True), \
                mock.patch.object(kv_ledger.KVLedger, "write", rec("KVLedger.write"), create=True):
            f = pickup_path.gather(None, "1", HEAD, PICKUP, DATA, kv={"rows": r, "top": "1", "passed": frozenset(), "failed": frozenset()}, head_reader=rd)
            out = decide(r, rd)      # kv_decide is dry (apply False)
        self.assertEqual(f["branch"], "row-1")
        self.assertGreaterEqual(len(rd.calls), 1)
        self.assertEqual(calls, [])
        self.assertEqual(kvl.mock_calls, [])
        self.assertEqual(repr(r), before)
        import inspect
        self.assertIs(inspect.signature(pickup_path.kv_decide).parameters["apply"].default, False)      # kv_decide is dry by default
        self.assertIn(out[0]["action"], ("pick", "skip", "resume"))
        # no new writer call in the 2146 diff of the three tools
        root = os.path.join(HERE, "..", "..")
        diff = subprocess.run(["git", "diff", "9e257ed0", "--", "tools/pickup_path.py", "tools/reentry_tick.py", "tools/digest_tick.py"], cwd=root, capture_output=True, text=True)
        self.assertEqual(diff.returncode, 0, diff.stderr)      # base 9e257ed0 must be in the checkout (drop this test body when 2145/2146 are squashed)
        diff = diff.stdout
        added = [ln[1:] for ln in diff.splitlines() if ln.startswith("+") and not ln.startswith("+++")]
        # when HEAD is a merge of main, lines that main itself brought (second parent of the latest merge) are not 2146's
        theirs = set()
        mg = subprocess.run(["git", "rev-list", "--merges", "-n1", "HEAD"], cwd=root, capture_output=True, text=True).stdout.strip()
        main_side = (mg + "^2") if mg else "HEAD^2"
        for fn in ("tools/pickup_path.py", "tools/reentry_tick.py", "tools/digest_tick.py"):
            sp = subprocess.run(["git", "show", main_side + ":" + fn], cwd=root, capture_output=True, text=True)
            if sp.returncode == 0:
                theirs.update(sp.stdout.splitlines())
        added = [ln for ln in added if ln not in theirs]
        self.assertTrue(added)
        for ln in added:
            code = ln.split("#")[0]
            for bad in (".write(", "write_gate_results(", "submit(", "mover(", ".move("):
                self.assertNotIn(bad, code, ln)
        # AST: the 2146 source has the same writer call sites as before (write_gate_results called once)
        names = [n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "") for n in ast.walk(ast.parse(Path(root, "tools", "pickup_path.py").read_text())) if isinstance(n, ast.Call)]
        self.assertEqual(names.count("write_gate_results"), 1)


class Hostile(unittest.TestCase):
    def test_only_a_true_branch_exists_sets_the_branch(self):
        for bad in ("true", 1, None, "false", False, 0, [], {}, "PASS"):
            self.assertIsNone(pickup_path.row_branch("1", {"branch_exists": bad}), repr(bad))
            self.assertIsNone(pickup_path.row_branch("1", {"gate_results": {"branch_exists": bad}}), repr(bad))
            self.assertIsNone(pickup_path.row_branch("1", {"gate_results": {"branch_exists": {"result": bad}}}), repr(bad))
        self.assertIsNone(pickup_path.row_branch("1", {"gate_results": "pass"}))
        self.assertIsNone(pickup_path.row_branch("1", None))
        self.assertEqual(pickup_path.row_branch("1", {"branch_exists": True}), "row-1")
        self.assertEqual(pickup_path.row_branch("1", {"gate_results": PASS_GR}), "row-1")

    def test_ticket_id_must_be_a_plain_number(self):
        for t in ("1; rm", "../x", "", " 1", "1\n", "1.5", "-1", "a1", 1, None, "١٢"):
            self.assertIsNone(pickup_path.row_branch(t, {"gate_results": PASS_GR}), repr(t))

    def test_a_reader_that_raises_is_not_checked_not_a_crash(self):
        out = decide(rows(gate_results=PASS_GR), Rd(RuntimeError("boom")))[0]
        self.assertEqual(len(failing(out, "branch_head")), 1)
        self.assertEqual(out["check"]["result"], "fail")

    def test_a_reader_answer_that_is_no_sha_is_not_checked(self):
        for ans in (None, "", "xyz", "B" * 40, "b" * 39, 5):
            out = decide(rows(gate_results=PASS_GR), Rd(ans))[0]
            self.assertEqual(len(failing(out, "branch_head")), 1, repr(ans))

    def test_queue_rows_get_the_reader_but_never_read_ahead(self):
        r = rows()
        r["1"].update(gate_results=PASS_GR)
        r["2"].update(gate_results=PASS_GR)      # ticket 2 has a branch; it is the ROW ahead of nothing, ticket 1 is ahead of it
        rd = Rd()
        out = decide(r, rd, tickets=("2",))[0]
        self.assertEqual(rd.calls, ["2"])      # only the ticket itself, never queue row 1
        self.assertEqual(out["facts"]["branch"], "row-2")
        self.assertEqual([x.get("ticket") for x in out["facts"]["queue_rows"]], ["1", "2"])      # the walk is built by gather, the reader is not called for any of them

    def test_gather_passes_the_reader_to_queue_rows_without_reading(self):
        rd = Rd()
        kv = {"rows": dict(rows(gate_results=PASS_GR), **{"2": dict(rows()["2"], gate_results=PASS_GR)}), "top": "1", "passed": frozenset(), "failed": frozenset()}
        f = pickup_path.gather(None, "2", HEAD, PICKUP, DATA, kv=kv, head_reader=rd)
        self.assertEqual(rd.calls, [])      # gather itself never reads
        self.assertEqual(f["branch"], "row-2")

    def test_default_none_keeps_every_call_identical(self):
        r = rows()
        a = decide(r)
        b = decide(r, None)
        self.assertEqual(a, b)
        self.assertNotIn("branch", a[0]["facts"])


if __name__ == "__main__":
    unittest.main()
