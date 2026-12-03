"""Row 1937: tools/merge_marker_backfill.py writes the top-level merge_event marker {pr, merged_at, sha} on a merged row (engine 5/6, KV 7/8) that has none, from its gh_state (pr, merged_at, merge_sha).
API pinned here: merge_event.backfill_plan(rows) -> {"missing": [{"ticket", "marker"}], "not_checked": [text], "lines": [text]} (pure, writes nothing);
merge_event.backfill_apply(kvl, plan, by="merge-marker-backfill") -> {"written": [tickets], "changed": [tickets], "lines": [text]} (one compare-and-set write per row, only the marker key);
tools/merge_marker_backfill.py main(argv, opener) with --kv and --apply (dry by default): exit 0 = ok, 2 = anything NOT CHECKED or no KV. Fake KV only: no live KV, no GitHub, no network."""
import contextlib
import io
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger, merge_event as me  # noqa: E402
from tests import kvfake_merge as fk  # noqa: E402
from tests.test_kv_merge_event import SHA, col, krow  # noqa: E402
import merge_marker_backfill as mb  # noqa: E402

AT = "2026-12-01T10:00:00Z"


def merged(pr=7, at=AT, sha=SHA, stage=7, **k):
    g = {"pr": pr, "pr_state": "merged", "merged_at": at, "merge_sha": sha}
    return krow(stage=stage, sub=None, gh_state={a: b for a, b in g.items() if b is not None}, **k)


def marked(**k):
    return dict(merged(**k), merge_event={"pr": 7, "merged_at": AT, "sha": SHA})


def run(kv, args=()):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        rc = mb.main(["--kv"] + list(args), opener=lambda by: kv)
    return rc, [x for x in out.getvalue().splitlines() if x]


class Plan(unittest.TestCase):
    def test_the_dry_list_names_each_missing_marker_and_writes_nothing(self):
        k = fk.kvl({"1": marked(), "2": merged(), "3": marked(stage=8), "4": merged(stage=8, pr=9, sha="b" * 40, row=4)})
        k.bucket.d["4"] = (json.dumps(dict(k.bucket.row("4"), pr=9)).encode(), 4)
        plan = me.backfill_plan(k.rows())
        self.assertEqual([m["ticket"] for m in plan["missing"]], ["2", "4"])
        self.assertEqual(plan["missing"][0]["marker"], {"pr": 7, "merged_at": AT, "sha": SHA})
        self.assertEqual((len(plan["lines"]), plan["not_checked"]), (2, []))
        self.assertTrue(plan["lines"][0].find("2") >= 0 and plan["lines"][1].find("4") >= 0)
        rc, lines = run(k)
        self.assertEqual((rc, len([x for x in lines if "NOT CHECKED" not in x and ("2" in x or "4" in x)]) >= 2, k.bucket.updates), (0, True, []))
        self.assertNotIn("merge_event", k.bucket.row("2"))

    def test_a_row_with_missing_facts_is_not_checked(self):
        cases = {"no readable pr": merged(pr=None), "no merge time": merged(at=None), "no merge sha": merged(sha=None), "row pr differs": merged(pr=7, **{})}
        cases["row pr differs"]["pr"] = 8
        for why, row in cases.items():
            k = fk.kvl({"1": row})
            plan = me.backfill_plan(k.rows())
            self.assertEqual((plan["missing"], len(plan["not_checked"])), ([], 1), why)
            for flag in ((), ("--apply",)):
                rc, lines = run(fk.kvl({"1": row}) if flag else k, flag)
                self.assertEqual((rc, len([x for x in lines if x.startswith("NOT CHECKED")])), (2, 1), why)
            self.assertEqual(k.bucket.updates, [], why)
        bad = fk.kvl({"1": merged(at="not a time")})
        self.assertEqual((len(me.backfill_plan(bad.rows())["not_checked"]), me.backfill_plan(bad.rows())["missing"]), (1, []))


class Apply(unittest.TestCase):
    def apply(self, k, rows=None):
        plan = me.backfill_plan(rows if rows is not None else k.rows())
        return plan, me.backfill_apply(k, plan)

    def test_apply_writes_only_the_marker(self):
        k = fk.kvl({"1": merged(), "2": merged(stage=8, at="2026-12-01T14:00:00+04:00"), "3": merged(row=3)})
        before = {t: k.bucket.row(t) for t in ("1", "2", "3")}
        plan = me.backfill_plan(k.rows())
        k.bucket.d["3"] = (json.dumps(dict(before["3"], title="moved")).encode(), k.bucket.rev + 1)      # changed between read and write
        k.bucket.rev += 1
        res = me.backfill_apply(k, plan)
        self.assertEqual((res["written"], res["changed"], sorted(k.bucket.updates)), (["1", "2"], ["3"], ["1", "2"]))
        self.assertTrue(any("3" in x for x in res["lines"]))
        for t in ("1", "2"):
            after = k.bucket.row(t)
            for key in ("stage", "sub_state", "gh_state"):
                self.assertEqual(after.get(key), before[t].get(key), key)
            self.assertEqual(set(after) - set(before[t]), {"merge_event"})
        self.assertEqual(k.bucket.row("2")["merge_event"], {"pr": 7, "merged_at": AT, "sha": SHA})      # +04:00 form -> UTC whole seconds, Z
        self.assertNotIn("merge_event", k.bucket.row("3"))

    def test_an_old_event_after_a_send_back_writes_nothing(self):
        k = fk.kvl({"1": merged(), "2": merged(row=2)})
        self.apply(k)
        for t, st, sub in (("1", 2, None), ("2", 6, "ready_to_merge")):      # 1: sent back to stage 2; 2: in rework, a queued merge event offered
            r = dict(k.bucket.row(t), stage=st)
            r.pop("sub_state", None)
            if sub:
                r["sub_state"] = sub
            k.bucket.rev += 1
            k.bucket.d[t] = (json.dumps(r).encode(), k.bucket.rev)
        rev, rules = k.bucket.rev, me.back_move.load_rules()
        for t, hand in (("1", True), ("2", False)):
            ev = dict(col(ticket=t, by="human" if hand else "mergify[bot]", outside=hand), time="2026-12-01T10:00:00+00:00")
            env = me.drive_collector_merges([ev])["events"][0]
            self.assertEqual(me.kv_plan(k.bucket.row(t), env, rules), (None, ["already recorded: no change"]), t)
            self.assertEqual(me.kv_writer(k)(env)["notes"], ["already recorded: no change"], t)
        self.assertEqual((k.bucket.rev, len(k.bucket.updates)), (rev, 2))      # the two backfill writes only

    def test_a_second_apply_writes_nothing(self):
        k = fk.kvl({"1": merged(), "2": merged(stage=8, row=2)})
        self.assertEqual(self.apply(k)[1]["written"], ["1", "2"])
        rev = k.bucket.rev
        plan, res = self.apply(k)
        self.assertEqual((plan["missing"], res["written"], k.bucket.rev, len(k.bucket.updates)), ([], [], rev, 2))
        rc, lines = run(k, ("--apply",))
        self.assertEqual((rc, k.bucket.rev), (0, rev))


if __name__ == "__main__":
    unittest.main()
