"""Row 2164 (Bifrost 2.0 defect): a wrong-type or deeply nested pickup input file aborted the WHOLE run (traceback, exit 1) for every ticket.
Now (tools/pickup_path.py): a wrong-type entry of an input file is dropped before the decision and named in the `not_checked` lines of the rows (one line per entry, input and ticket), so only the facts it feeds are NOT CHECKED and the other tickets are planned as before;
a whole file of the wrong type (queue, on_main, open_prs ...) is unread; a string where a list of paths is expected is unread (never split into characters); a RecursionError or MemoryError from json.load is a ValueError (said NOT CHECKED, exit 2 by main_kv);
with --apply a row is not moved while the open-prs fact is unread. Reproduced on main 06359e15: each shape below raised (see the PR body).
Fixtures only: dicts, tmp files, a fake pickup_tick_run runner; no KV, no network."""
import json
import math
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import pickup_path  # noqa: E402
from tests.test_entry_facts_queue_rows import HEAD, data, kvrows  # noqa: E402

PICKUP = pickup_path.kv_pickup("go", now=0)


def decide(d, apply=False, stages=None):
    rows = kvrows(stages or {"1": 1, "2": 1})
    return pickup_path.kv_decide(rows, ["1", "2"], HEAD, PICKUP, d, apply=apply)


def good():
    return data(["1", "2"], {"1": ["a.py"], "2": ["b.py"]})


def lines(row):
    return " | ".join(row.get("not_checked") or []) + " | " + row.get("skipped", "")


class WrongTypes(unittest.TestCase):
    CASES = (
        ("claims", {"1": [["a", "b"]]}),
        ("claims", {"1": [{}]}),
        ("files", {"1": [["a"]], "2": ["b.py"]}),
        ("deps", {"1": [9]}),
        ("deps", {"1": [None]}),
        ("bodies", {"1": ["x"]}),
        ("stamps", {"1": {"a": 1}}),
        ("adds", {"1": "a.py"}),
        ("ready_hash", {"1": 5}),
    )

    def test_each_wrong_type_input_is_not_checked_for_that_ticket(self):      # AP1: one test per shape, the other ticket still planned
        for key, val in self.CASES:
            d = good()
            d[key] = dict(d.get(key) or {}, **val)
            try:
                rows = decide(d)
            except Exception as e:      # noqa: BLE001
                self.fail("%s %r aborted the run: %s: %s" % (key, val, type(e).__name__, e))
            self.assertEqual([r["ticket"] for r in rows], ["1", "2"], (key, val))
            self.assertTrue(any("NOT CHECKED" in x and key.replace("_", "-") in x.replace("_", "-") and "ticket 1" in x for x in rows[0].get("not_checked") or []), (key, val, rows[0].get("not_checked")))

    def test_whole_files_of_the_wrong_type_are_unread_not_a_crash(self):
        for key, val in (("queue", True), ("queue", 1.5), ("queue", math.nan), ("on_main", {"a": 1}), ("open_prs", [{"pr": 5, "files": ["a"]}]), ("claims", [1]), ("deps", "x"), ("files", ["a"])):
            d = good()
            d[key] = val
            rows = decide(d)
            self.assertEqual([r["ticket"] for r in rows], ["1", "2"], (key, val))
            self.assertTrue(any("NOT CHECKED" in x for r in rows for x in r.get("not_checked") or []) or any("NOT CHECKED" in r.get("skipped", "") for r in rows), (key, val))

    def test_the_good_ticket_is_still_planned_when_the_other_one_is_wrong(self):
        d = good()
        d["claims"]["2"] = [["a", "b"]]
        rows = decide(d)
        self.assertEqual(rows[0]["action"], "pick", rows[0])      # ticket 1 (ahead in the queue) is planned as before
        self.assertFalse(any("ticket 1" in x for x in rows[0].get("not_checked") or []), rows[0].get("not_checked"))
        self.assertTrue(any("ticket 2" in x for x in rows[1].get("not_checked") or []), rows[1])
        self.assertNotEqual(rows[1]["action"], "pick", rows[1])      # ticket 2 has no readable claim: not picked

    def test_a_nested_input_file_is_not_checked_rc_2(self):      # AP1: RecursionError / MemoryError from json.load
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, "claims.json")
            with open(p, "w") as f:
                f.write("[" * 100000)
            with self.assertRaises(ValueError) as cm:
                pickup_path._load({"claims": p}, "claims")
            self.assertIn("not checked", str(cm.exception).lower())
            self.assertIn("claims", str(cm.exception))
            for junk in ("{bad", "", "[" * 100000 + "]" * 100000, '{"a": [1,'):      # any parser or python depth: every unreadable file is the same NOT CHECKED line
                with open(p, "w") as f:
                    f.write(junk)
                with self.assertRaises(ValueError) as cm2:
                    pickup_path._load({"claims": p}, "claims")
                self.assertIn("not checked", str(cm2.exception).lower(), junk[:12])
                self.assertIn("claims", str(cm2.exception))
            with open(p, "w") as f:
                f.write('{"1": ["a"]}')
            self.assertEqual(pickup_path._load({"claims": p}, "claims"), {"1": ["a"]})


class Depth(unittest.TestCase):
    def test_the_depth_limit_is_fixed_and_independent_of_the_python(self):      # CI engine run 47736984703: a balanced 100000-deep file parses on a new python
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, "claims.json")
            ok = "[" * pickup_path.MAX_DEPTH + "]" * pickup_path.MAX_DEPTH
            deep = "[" * (pickup_path.MAX_DEPTH + 1) + "]" * (pickup_path.MAX_DEPTH + 1)
            for text, good in ((ok, True), (deep, False), ('{"a": "' + "[" * 5000 + '\\"[{"}', True), ("[" * 100000 + "]" * 100000, False)):
                with open(p, "w") as f:
                    f.write(text)
                if good:
                    pickup_path._load({"claims": p}, "claims")      # brackets inside a string do not count
                else:
                    with self.assertRaises(ValueError) as cm:
                        pickup_path._load({"claims": p}, "claims")
                    self.assertIn("not checked", str(cm.exception).lower())

    def test_too_deep_is_one_pass_and_pure(self):
        self.assertFalse(pickup_path._too_deep("[" * 200))
        self.assertTrue(pickup_path._too_deep("[" * 201))
        self.assertFalse(pickup_path._too_deep("[" * 300 + "]" * 300 + "[" * 10, limit=300))


class Strings(unittest.TestCase):
    def test_a_string_for_a_path_list_is_unread(self):      # AP2: 1 string, 1 NOT CHECKED, 0 character sets
        for bad in ("engine/x.py", "", 0, False, {}, "x"):
            d = good()
            d["files"]["2"] = bad
            rows = decide(d, stages={"1": 1, "2": 3})      # ticket 2 is busy (stage 3): its files feed the clash check of ticket 1
            self.assertTrue(any("NOT CHECKED" in x for x in rows[0].get("not_checked") or []) or "not checked" in lines(rows[0]).lower() or "NOT CHECKED" in lines(rows[0]), (bad, rows[0]))
            self.assertNotEqual(rows[0]["action"], "pick", (bad, rows[0]))
        d = good()
        d["files"]["1"] = "ab"
        facts = decide(d)[0].get("facts") or {}
        self.assertIsNone(facts.get("files"), facts.get("files"))


class OpenPrs(unittest.TestCase):
    def test_apply_does_not_move_a_row_with_unread_open_prs(self):      # AP3
        for bad in ({"30": {"pr": 5, "files": "engine/x.py"}}, {"30": "x"}, {"30": {"pr": 5}}, [{"pr": 5}], "x"):
            d = good()
            d["open_prs"] = bad
            rows = decide(d, apply=True)
            self.assertEqual([r["action"] for r in rows], ["skip", "skip"], (bad, rows))
            self.assertTrue(all("NOT CHECKED" in lines(r) and "open-prs" in lines(r) for r in rows), (bad, [lines(r) for r in rows]))
        d = good()
        d["open_prs"] = {"30": {"pr": 5, "files": ["z.py"]}}
        self.assertEqual([r["action"] for r in decide(d, apply=True)], ["pick", "pick"])      # a good open-prs still picks

    def test_a_missing_repo_is_a_not_checked_line(self):      # AP3: unchanged behaviour, pinned
        d = good()
        d["repos"], d["heads"] = {"1": "code"}, {"code": "d" * 40}
        with self.assertRaises(ValueError) as cm:
            pickup_path.branch_target("2", {"action": "pick"}, HEAD, d)
        self.assertIn("no repo for ticket 2", str(cm.exception))


class HawkeyeChanges(unittest.TestCase):      # Hawkeye CHANGES on 59421435
    def test_a_non_text_claim_lead_keeps_the_old_reason(self):      # (a): test_g11_pickup_owner_type pins the words
        d = good()
        d["claims"] = {"1": [5], "2": [True]}
        rows = decide(d)
        for r in rows:
            self.assertEqual(r["action"], "skip", r)
            self.assertIn("owner is not a name", r["skipped"], r)
        d["claims"] = {"1": [["a", "b"]]}      # a list inside stays dropped and NOT CHECKED, no crash
        self.assertTrue(any("claims" in x for x in decide(d)[0].get("not_checked") or []))

    def test_apply_with_an_open_prs_file_that_says_null_moves_nothing(self):      # (b)
        with tempfile.TemporaryDirectory() as tmp:
            f = os.path.join(tmp, "open-prs.json")
            open(f, "w").write("null")
            d = good()
            d["open_prs"] = pickup_path._load({"open_prs": f}, "open_prs")
        rows = decide(d, apply=True)
        self.assertEqual([r["action"] for r in rows], ["skip", "skip"], rows)
        self.assertTrue(all("open-prs" in lines(r) and "NOT CHECKED" in lines(r) for r in rows))
        self.assertEqual([r["action"] for r in decide(d, apply=False)], ["pick", "pick"])      # a dry run still reports

    def test_a_missing_open_prs_input_moves_nothing_under_apply_and_a_dry_run_is_unchanged(self):      # Romanoff 02:33
        d = good()
        d.pop("open_prs", None)
        rows = decide(d, apply=True)
        self.assertEqual([r["action"] for r in rows], ["skip", "skip"], rows)
        self.assertTrue(all("NOT CHECKED" in lines(r) and "open-prs" in lines(r) for r in rows))
        self.assertEqual([r["action"] for r in decide(d, apply=False)], ["pick", "pick"])

    def test_an_unread_ready_hash_skips_it_never_picks(self):      # (c)
        for bad in ([5], [["a"]], [None], True, 0, [], float("nan"), {}):
            d = good()
            d["ready_hash"] = {"1": bad}
            r = decide(d)[0]
            self.assertEqual(r["action"], "skip", (bad, r))
            self.assertTrue(any("ready-hash" in x for x in r.get("not_checked") or []), bad)


class PrFiles(unittest.TestCase):
    def test_a_pr_whose_files_hold_a_list_is_no_crash(self):      # Hawkeye smaller note
        import pickup_inputs as pi

        class Src:
            def pr_list(self, repo):
                return {"complete": True, "prs": [{"number": 3, "title": "Row 4: x", "head": {"ref": "row-4"}, "files": [["a"], {"filename": "b.py"}, "c.py", 5]}] if repo == pi.BIFROST_REPO else []}
        out = pi.open_prs(Src(), [])
        self.assertEqual(out["4"]["files"], ["b.py", "c.py"])


class PrTitle(unittest.TestCase):
    def test_a_pr_title_that_is_not_text_is_no_crash(self):
        import pickup_inputs as pi
        for t in (["Row 5"], 5, {"a": 1}, None):
            self.assertEqual(pi.pr_row_of({"title": t, "head": {"ref": "row-7"}}), "7", t)
            self.assertIsNone(pi.pr_row_of({"title": t, "head": {"ref": "x"}}), t)


class TickRun(unittest.TestCase):
    def test_pickup_tick_run_exit_1_handling_is_pinned(self):      # AP4: what the tick does with an exit 1 from an uncaught traceback
        import pickup_tick_run
        out, state = [], tempfile.mkdtemp()
        q = os.path.join(state, "q.json")
        with open(q, "w") as f:
            json.dump(["1"], f)
        import datetime
        tb = "Traceback (most recent call last):\n  File \"x\", line 1\nRecursionError: maximum recursion depth exceeded\n"
        rc = pickup_tick_run.main(["--state-dir", state, "--checkout", "/x/co", "--queue", q], run=lambda argv, timeout, env: (1, tb), now=datetime.datetime(2026, 12, 7, 2, 0), out=out.append)
        text = "\n".join(out)
        log = [json.loads(x) for x in open(os.path.join(state, "pickup-tick-runs.jsonl")).read().splitlines()]
        # pinned as it is today: exit 1 is passed through as 1 (not turned into 2), the run is not clean, and no NOT CHECKED line says the traceback was a crash
        self.assertEqual((rc, log[-1]["rc"], log[-1]["clean"]), (1, 1, False), (rc, log, text))
        self.assertNotIn("NOT CHECKED", text)


if __name__ == "__main__":
    unittest.main()
