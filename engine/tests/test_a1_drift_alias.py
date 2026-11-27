"""A1: the board keeps the OLD numbering (0 to 8) until cutover; the ledger uses the new names. An old-numbering status that the seed STAGE_MAP maps to the ledger's stage is equal
(no board fix order, a log line explained by the alias map); an old stage the names do not settle stays a diff 'ambiguous old stage'; a real divergence keeps its order.
Counts by kind (kind, explained, count). Run: cd engine && python3 -m unittest tests.test_a1_drift_alias"""
import json
import os
import tempfile
import unittest

from bifrost import drift, drift_job, dume

NOW = 1795000000
ALIAS = "board old numbering (alias map)"


def led(stage, release="1.4"):
    return {"stage": stage, "release": release, "seq": 3}


def run(board, ledger):
    return drift.board_vs_ledger({t: {"status": s, "release": "v1.4"} for t, s in board.items()}, ledger, NOW)


class Alias(unittest.TestCase):
    def test_1_old_numbering_equals_the_ledger_name_by_the_seed_map(self):
        for board, stage in (("8 Released", "6"), ("7 Merged", "5"), ("6 Merge ready", "4"), ("5 Reads passed", "4")):
            got = run({"1": board}, {"1": led(stage)})
            self.assertEqual(got["fixes"], [], board)      # the board is untouched until the cutover: no order
            self.assertEqual([(l["reason"], l["explained"], l["kind"]) for l in got["log"]], [(ALIAS, True, "status_alias")], board)
            self.assertEqual(got["diffs"], [], board)

    def test_2_an_old_stage_the_names_do_not_settle_stays_a_diff(self):
        got = run({"1": "8 Shipped"}, {"1": led("6")})      # number 8 but not the old name
        self.assertEqual([(f["ticket"], f["value"]) for f in got["fixes"]], [("1", "6 Released")])
        self.assertEqual([(l["reason"], l["explained"], l["kind"]) for l in got["log"]], [("ambiguous old stage", False, "status_ambiguous")])

    def test_3_a_real_divergence_keeps_diff_and_order(self):
        for board in ("2 Build", "8 Released", "7 Merged"):      # old 8 / 7 map to 6 / 5, the ledger says 4: not explained
            got = run({"1": board}, {"1": led("4")})
            self.assertEqual([f["value"] for f in got["fixes"]], ["4 Ready to Merge"], board)
            self.assertEqual([(l["explained"], l["kind"]) for l in got["log"]], [(False, "status")], board)
            self.assertNotEqual(got["log"][0]["reason"], ALIAS)
        rel = drift.board_vs_ledger({"1": {"status": "6 Released", "release": "v1.9"}}, {"1": led("6")}, NOW)
        self.assertEqual([(l["kind"], l["explained"]) for l in rel["log"]], [("release", False)])
        orphan = drift.board_vs_ledger({"9": {"status": "2 Build", "release": "v1.4"}}, {}, NOW)
        self.assertEqual([(l["kind"], l["explained"]) for l in orphan["log"]], [("no_ledger_row", False)])

    def test_4_the_same_input_twice_gives_the_same_lines(self):
        board, ledger = {"1": "8 Released", "2": "2 Build", "3": "8 Shipped"}, {"1": led("6"), "2": led("3"), "3": led("6")}
        self.assertEqual(run(board, ledger), run(board, ledger))

    def test_5_counts_by_kind(self):
        got = run({"1": "8 Released", "2": "7 Merged", "3": "2 Build", "4": "8 Shipped"}, {"1": led("6"), "2": led("5"), "3": led("3"), "4": led("6")})
        self.assertEqual(drift_job.counts_by_kind(got["log"] + [{"line": "NOT CHECKED: x", "key": "k", "hour": 1}]),
                         [("status", False, 1), ("status_alias", True, 2), ("status_ambiguous", False, 1)])
        self.assertEqual(drift_job.summary_line([("status", False, 1), ("status_alias", True, 2)]), "drift kinds: status unexplained 1; status_alias explained 2")

    def test_6_the_job_logs_reason_and_explained_and_orders_only_real_diffs(self):
        with tempfile.TemporaryDirectory() as d:
            gw = dume.Gateway(os.path.join(d, "l.db"), now=lambda: NOW, alert=lambda a: None)
            self.addCleanup(gw.close)
            gw.append({"ticket": "1", "seq": 1, "source": "engine", "source_id": "1-1", "event": {"kind": "TICKET_CREATED"}, "stage": 0, "actor": "x", "role": "Engine", "ts": NOW})
            for s in (1, 2, 3, 4, 5, 6):
                gw.append({"ticket": "1", "seq": 1 + s, "source": "engine", "source_id": f"1-{1 + s}", "event": {"kind": "STAGE"}, "stage": s, "actor": "x", "role": "Engine", "ts": NOW})
            ledger = drift_job.ledger_rows(gw)
            stage = ledger["1"]["stage"]

            class T:
                def __init__(s, status):
                    s.status = status

                def board(s):
                    return {"1": {"status": s.status, "release": ledger["1"]["release"]}}

                def github_facts(s, since):
                    return []
            old = {"6": "8 Released", "5": "7 Merged", "4": "6 Merge ready"}.get(stage)
            if old is None:
                self.skipTest("fixture stage " + stage)
            out, log = [], os.path.join(d, "log.jsonl")
            got = drift_job.run_hour(T(old), gw, log, NOW, out.append)
            lines = [json.loads(x) for x in open(log)]
            self.assertEqual([(l["reason"], l["explained"]) for l in lines], [(ALIAS, True)])
            self.assertEqual([o for o in out if o["kind"] == "BOARD_SET"], [])
            self.assertEqual(got["kinds"], [("status_alias", True, 1)])
            out2, log2 = [], os.path.join(d, "log2.jsonl")
            drift_job.run_hour(T("0 Backlog"), gw, log2, NOW, out2.append)
            self.assertEqual([(json.loads(x)["explained"]) for x in open(log2)], [False])
            self.assertEqual(len([o for o in out2 if o["kind"] == "BOARD_SET"]), 1)


if __name__ == "__main__":
    unittest.main()
