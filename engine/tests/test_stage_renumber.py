"""Row 1878 step 3 (AP5): tools/stage_renumber.py is a DRY plan: it writes nothing, plans all rows or none. (No tools/tests folder exists: this lives with the other tools tests in engine/tests.)"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger  # noqa: E402
import stage_renumber as sr  # noqa: E402

ROWS = {
    "10": {"stage": 0, "title": "a"}, "11": {"stage": 1}, "12": {"stage": 2},
    "13": {"stage": 3, "sub_state": "qa"}, "14": {"stage": 4, "sub_state": "qa"}, "15": {"stage": 5, "sub_state": "qa"},
    "16": {"stage": 6, "sub_state": "ready_to_merge"}, "17": {"stage": 4, "sub_state": "ready_to_merge"},
    "18": {"stage": 3, "sub_state": "rework"}, "19": {"stage": 6, "sub_state": "rework"},
    "20": {"stage": 7, "pr": 5}, "21": {"stage": 8, "release": "1.0"}, "22": {"stage": 5, "stage_numbering": 2},
    "23": {"stage": 1, "stage_numbering": 1},
}


def run(argv, kvl=None):
    out = []
    code = sr.main(argv, out=out.append, kvl=kvl)
    return code, out


class Dry(unittest.TestCase):
    def test_the_plan_maps_every_row_by_engine_stage_and_refuses_a_provisional_row(self):
        res = sr.plan_rows(ROWS)
        self.assertEqual(res["refused"], [])
        got = {p["ticket"]: (p["new"], p["new_sub"]) for p in res["plan"]}
        self.assertEqual(got, {"10": (0, None), "11": (1, None), "12": (2, None), "13": (3, "qa"), "14": (3, "qa"), "15": (3, "qa"), "16": (4, "ready_to_merge"),
                               "17": (4, "ready_to_merge"), "18": (4, "rework"), "19": (4, "rework"), "20": (5, None), "21": (6, None), "23": (1, None)})
        self.assertEqual(res["skipped"], [("22", "already 2")])
        for p in res["plan"]:      # the engine stage never changes, the row is changed only in stage, sub_state and stage_numbering
            self.assertEqual(kv_ledger.engine_view(p["new_row"])[0], sr._old_engine_view(ROWS[p["ticket"]])[0])      # the old row goes through the tool's own reader (kv_ledger.engine_view refuses it, row 1878 step 6b)
            self.assertEqual(p["new_row"]["stage_numbering"], 2)
            self.assertEqual({k: v for k, v in p["new_row"].items() if k not in ("stage", "sub_state", "stage_numbering")}, {k: v for k, v in ROWS[p["ticket"]].items() if k not in ("stage", "sub_state", "stage_numbering")})
        self.assertEqual(res["counts"][(7, 5)], 1)
        self.assertEqual(res["counts"][(5, 3)], 1)
        self.assertEqual(sum(res["counts"].values()), 13)
        # a provisional row (3..6 with no sub_state), a pair outside the rules, an unknown numbering, a non-row: REFUSED, nothing planned for ANY ticket
        for bad in ({"stage": 3}, {"stage": 6}, {"stage": 6, "sub_state": "qa"}, {"stage": 7, "sub_state": "qa"}, {"stage": 9}, {"stage": 1, "stage_numbering": 3}, {"stage": 7, "stage_numbering": True}, {"stage": 4, "sub_state": "x"}, "text"):
            r = sr.plan_rows(dict(ROWS, **{"99": bad}))
            self.assertEqual((r["plan"], r["counts"]), ([], {}), bad)
            self.assertEqual(len(r["refused"]), 1, bad)
            self.assertIn("99", r["refused"][0])
        # a provisional row is placed only when asked
        r = sr.plan_rows({"1": {"stage": 5}, "2": {"stage": 6}, "3": {"stage": 3}}, place_provisional=True)
        self.assertEqual([(p["new"], p["new_sub"]) for p in r["plan"]], [(3, "qa"), (4, "ready_to_merge"), (3, "qa")])

    def test_the_cli_prints_and_exits(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "rows.json")
            json.dump(ROWS, open(f, "w"))
            code, out = run(["--rows-json", f])
            self.assertEqual(code, 0)
            self.assertIn("plan: ticket 20 stage 7 sub_state - -> stage 5 sub_state - stage_numbering 2", out)
            self.assertIn("skipped: ticket 22: already 2", out)
            self.assertIn("count: old 7 -> new 5: 1", out)
            self.assertEqual(out[-1], "stage_renumber dry: 13 planned, 1 skipped, nothing written")
            before = open(f).read()
            json.dump(dict(ROWS, **{"99": {"stage": 3}}), open(f, "w"))
            code, out = run(["--rows-json", f])
            self.assertEqual(code, 1)
            self.assertEqual(out, ["REFUSED: ticket 99: KV stage 3 with no sub_state is provisional, a person places it first", "REFUSED: 1 row(s) refused, NOTHING planned for any ticket"])
            open(f, "w").write("not json")
            self.assertEqual(run(["--rows-json", f])[0], 2)
            self.assertEqual(run(["--rows-json", os.path.join(d, "nope.json")])[0], 2)
            json.dump([1], open(f, "w"))
            self.assertEqual(run(["--rows-json", f])[0], 2)
            self.assertNotEqual(before, "")

    def test_the_kv_path_reads_an_injected_ledger_and_a_failed_read_is_not_checked(self):
        class K:
            failed = {}

            def rows(self):
                return dict(ROWS)

            def failed_lines(self):
                return kv_ledger.failed_lines(self.failed)
        code, out = run(["--kv"], kvl=K())
        self.assertEqual((code, out[-1]), (0, "stage_renumber dry: 13 planned, 1 skipped, nothing written"))
        k = K()
        k.failed = {"7": "TimeoutError"}
        code, out = run(["--kv"], kvl=k)
        self.assertEqual(code, 2)
        self.assertEqual(out[0], "NOT CHECKED: read of ticket 7 failed: TimeoutError")
        self.assertFalse(any(x.startswith("plan:") for x in out))
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            run(["--kv", "--rows-json", "x"])
        self.assertFalse(hasattr(sr, "apply") or hasattr(sr, "back"))


if __name__ == "__main__":
    unittest.main()
