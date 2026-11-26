"""25-11: (Q18, the Head 03:40, provisional) only a gate event ends an imported row's imported state; (Lang list 8) a second import of the same hold or pin keeps its time; (Lang F5) the machine refuses gate files
with a stage that does not exist (8, -3, 'x'). LIMIT: which events are gate events is read from the gate files: a name that is only ever in not_voided_by, with no data of its own, is not one."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, importer, ledger, rulesets  # noqa: E402
from bifrost.xengine import XEngine  # noqa: E402
from xhelpers import H1, XE  # noqa: E402

SIGNER = {"CHASE": "Scheduler", "STALLED": "Scheduler", "SHARD_FAILED": "CI", "ARGOS_RESULT": "CI", "ACTIVITY": "FDE", "MERGE_REFUSED": "Head", "REVIEW_CHANGES": "FDE", "BY_EYE_NOTE": "Head", "HEADER_EDITED": "FDE"}
DATA = {"ACTIVITY": {"what": "a push"}, "ARGOS_RESULT": {"result": "red"}, "BY_EYE_NOTE": {"point": "AP1"}}


def imported(stage, **over):
    con = db.migrate(db.connect())
    importer.import_rows(con, [dict({"row": 9, "stage": stage, "title": "t", "owner": "cap", "release": "1.3", "src": "x"}, **over)], "f.json", 1_700_000_000, XE)
    return con


def send(con, by, ev, ref, ts=1_700_000_100):
    return ledger.submit(con, {"ticket": "9", "event": ev, "signed_by": by, "order_ref": ref, "ts": ts}, XE)


def ctx(con):
    return json.loads(con.execute("SELECT snapshot FROM tickets").fetchone()[0])["context"]


class OnlyAGateEvent(unittest.TestCase):
    def test_no_fact_and_no_keep_line_ends_the_imported_state_at_any_stage(self):
        voids = {v["event"] for rs in rulesets.load_all().values() for v in rs["voided_by"]}
        keeps = {v["event"] for rs in rulesets.load_all().values() for v in rs["not_voided_by"]}
        kinds = sorted((keeps - voids) & set(XE.generic)) + ["ACTIVITY", "CHASE", "SHARD_FAILED", "ARGOS_RESULT", "REVIEW_CHANGES", "MERGE_REFUSED", "BY_EYE_NOTE", "HEADER_EDITED", "STALLED", "NAMED_TEST_FLAKY"]
        self.assertGreater(len(kinds), 14)
        taken = 0
        for stage in (0, 1, 2, 3, 4, 5, 6):
            for k in kinds:
                con = imported(stage)
                at = ctx(con)["stage"]
                r = send(con, SIGNER.get(k, "CI"), dict(DATA.get(k, {}), kind=k), "e", 1_700_010_000)      # past the 2 h of Building: the machine takes STALLED and CHASE there (RR:133)
                if stage == 2 and k in ("STALLED", "CHASE"):
                    self.assertEqual(r["status"], "accepted", k)
                taken += r["status"] == "accepted"
                self.assertEqual((ctx(con)["stage"], bool(ctx(con)["legacy"])), (at, True), (stage, k, r.get("reason")))
        self.assertGreater(taken, 60)

    def test_a_gate_event_still_takes_the_row_over(self):
        for by, ev in (("FDE", {"kind": "BODY_EDITED", "hash": "v2", "points": ["AP1"]}), ("FDE", {"kind": "REVIEW_APPROVE", "hash": "legacy", "actor": "fde-2", "lint_ok": True}), ("Product Manager", {"kind": "READY_CHECK_WITHDRAWN"}), ("CI", {"kind": "POINT_MAP_CHANGED"})):
            con = imported(4)
            self.assertEqual(send(con, by, ev, "g")["status"], "accepted", ev["kind"])
            self.assertIsNone(ctx(con)["legacy"], ev["kind"])


class SecondImport(unittest.TestCase):
    def test_the_same_hold_and_pin_keep_their_time_and_a_new_one_gets_its_own(self):
        con = imported(2, hold="waits for the Human", pin={"by": "w", "reason": "k", "stage": 2})
        was = ctx(con)
        for n, over in enumerate(({"title": "another title"}, {"title": "third"})):
            importer.import_rows(con, [dict({"row": 9, "stage": 2, "title": "t", "owner": "cap", "release": "1.3", "src": "x", "hold": "waits for the Human", "pin": {"by": "w", "reason": "k", "stage": 2}}, **over)], "g.json",
                                 1_700_005_000 + n, XE, append=True)
        s = ctx(con)
        self.assertEqual((s["held"]["since"], s["pinned"]["ts"], s["stage_since"]), (was["held"]["since"], was["pinned"]["ts"], was["stage_since"]))
        importer.import_rows(con, [{"row": 9, "stage": 2, "title": "t", "owner": "cap", "release": "1.3", "src": "x", "hold": "another reason", "pin": {"by": "w", "reason": "other", "stage": 2}}], "h.json", 1_700_009_000, XE, append=True)
        s = ctx(con)
        self.assertEqual((s["held"]["since"], s["held"]["reason"], s["pinned"]["ts"], s["pinned"]["reason"]), (1_700_009_000, "another reason", 1_700_009_000, "other"))

    def test_an_old_pin_of_a_stage_is_shown_in_the_new_ids(self):
        con = imported(8, pin={"by": "w", "reason": "k", "stage": 8}, pr=5, tagged=True)
        self.assertEqual(ctx(con)["pinned"]["stage"], 7)
        self.assertEqual(ctx(imported(7, pin={"by": "w", "reason": "k", "stage": 7}, pr=5))["pinned"]["stage"], 6)
        self.assertEqual(ctx(imported(6, pin={"by": "w", "reason": "k", "stage": 6}))["pinned"]["stage"], ctx(imported(6))["stage"])
        self.assertEqual(ctx(imported(2, pin={"by": "w", "reason": "k", "stage": 2}))["pinned"]["stage"], 2)


class Stages(unittest.TestCase):
    def test_the_machine_refuses_a_stage_that_does_not_exist(self):
        for gate, change in (("READ", lambda r, v: r.update(stage_from=v)), ("READ", lambda r, v: r.update(stage_to=v)), ("READ", lambda r, v: r["voided_by"][0].update(to_stage=v))):
            for v in (8, -3, "x", 2.5, True, None):
                d = tempfile.mkdtemp()
                self.addCleanup(shutil.rmtree, d, True)
                for f in (ROOT / "rulesets").glob("*.json"):
                    shutil.copy(f, d)
                p = Path(d) / f"{gate}.json"
                rs = json.loads(p.read_text())
                change(rs, v)
                p.write_text(json.dumps(rs))
                with self.assertRaises(RuntimeError, msg=str(v)) as e:
                    XEngine(d)
                self.assertIn("stage", str(e.exception))


if __name__ == "__main__":
    unittest.main()
