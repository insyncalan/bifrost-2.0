"""P2-10 (cli pickup), P2-06 (an unlisted move is refused AND logged in `rejected`), P2-08 (HEAD_CHANGED sets void_results and rerun_checks).
Run: cd engine && python3 -m unittest tests.test_p2_pickup_06_08
P2-18a-2 closed the open question: row T38 takes PICKUP_REQUESTED in stage 1 from the owner role or the delegate role; the ticket stays in 1 and BUILD_ENTRY_CHECKED (T05-T07) moves it."""
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bifrost import cli, decider, dume  # noqa: E402

RULES = json.loads((decider.ROOT / "rules" / "transitions.json").read_text())
QUOTE = "the owner 23:40: go with the pickup"
NO_WORD = "go with the pickup"          # a relay quote without the owner word


def at(stage, work="active"):
    return {"state": stage, "work": work, "done_check_failed": False}


def run_cli(*argv):
    lines = []
    code = cli.main(list(argv), out=lines.append)
    return code, "\n".join(lines)


class Pickup10(unittest.TestCase):
    def test_a_pickup_by_the_owner_is_an_event_with_no_relay(self):
        self.assertEqual(decider.pickup_event("owner"), {"type": "PICKUP_REQUESTED", "actor": "owner"})

    def test_a_relay_needs_a_by_and_a_non_empty_quote_that_has_the_owner_word(self):
        ev = decider.pickup_event("delegate", "delegate", QUOTE)
        self.assertEqual((ev["relay_by"], ev["quote"]), ("delegate", QUOTE))
        for bad in (("delegate", "delegate", ""), ("delegate", "delegate", "  "), ("delegate", "delegate", None), ("delegate", "delegate", NO_WORD), ("other", "other", QUOTE), ("other",)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                decider.pickup_event(*bad)

    def test_cli_pickup_by_the_owner_asks_the_decider_and_writes_nothing(self):
        code, out = run_cli("pickup", "1700", "--by", "owner", "--stage", "1")
        self.assertEqual(code, 0, out)
        self.assertTrue(out.startswith("OK row 1700 pickup (by owner): row T38, stage 1"), out)
        code, out = run_cli("pickup", "1700", "--by", "owner", "--stage", "2")
        self.assertIn("no row for state 2 and event PICKUP_REQUESTED", out)      # only stage 1 takes a pickup
        self.assertEqual(code, 1)

    def test_cli_pickup_relay_needs_a_quote_that_has_the_owner_word(self):
        for argv in (("--by", "delegate"), ("--by", "delegate", "--quote", " "), ("--by", "delegate", "--quote", NO_WORD), ("--by", "other", "--quote", QUOTE), ("--quote", QUOTE)):
            with self.subTest(argv=argv):
                code, out = run_cli("pickup", "1700", "--stage", "1", *argv)
                self.assertEqual(code, 1)
                self.assertTrue(out.startswith("REFUSED: row 1700"), out)
                self.assertNotIn("decider", out)      # refused before the decider is asked
        code, out = run_cli("pickup", "1700", "--stage", "1", "--by", "delegate", "--quote", QUOTE)
        self.assertEqual((code, out.startswith("OK row 1700 pickup (by delegate, relay quoting the owner): row T38")), (0, True), out)      # a valid relay reaches the decider and its row

    def test_cli_pickup_needs_a_row_and_a_stage_0_to_6(self):
        for argv in (("pickup", "x", "--by", "owner", "--stage", "1"), ("pickup", "1700", "--by", "owner"), ("pickup", "1700", "--by", "owner", "--stage", "9")):
            with self.subTest(argv=argv):
                code, out = run_cli(*argv)
                self.assertEqual((code, out.startswith("REFUSED:")), (1, True), out)


class Refused06(unittest.TestCase):
    @staticmethod
    def engine_decide(state, env):
        """Dum-E's seam: the real decider (decide.mjs) answers; a refusal is the Gateway's Refused."""
        cur = None if state is None else at(str(state["stage"]))
        got = decider.decide(cur, {"type": env["event"]["kind"]})
        if not got["ok"]:
            raise dume.Refused(got["refused"])
        return dict(state or {"since": env["ts"], "sub_state": None, "work_state": "active"}, stage=int(got["state"]["state"]), since=env["ts"])

    def env(self, seq, kind):
        return {"ticket": "1700", "seq": seq, "source": "engine", "source_id": "1700-%d" % seq, "event": {"kind": kind}, "actor": "dume-bot", "role": "Engine", "ts": 1_000_000 + seq}

    def test_an_unlisted_move_is_refused_logged_in_rejected_and_the_state_is_unchanged(self):
        with tempfile.TemporaryDirectory() as d:
            gw = dume.Gateway(str(Path(d) / "l.db"), now=lambda: 1_000_100, backup=False, catch_up=False, decide=self.engine_decide)
            self.assertEqual(gw.append(self.env(1, "TICKET_CREATED"))["status"], "accepted")
            before = (gw.state("1700"), gw.con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0])
            r = gw.append(self.env(2, "QA_PASSED"))      # no row for stage 0 and QA_PASSED
            self.assertEqual(r["status"], "rejected")
            rows = gw.con.execute("SELECT ticket, reason, payload FROM rejected").fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["ticket"], "1700")
            self.assertIn("no row for state 0 and event QA_PASSED", rows[0]["reason"])
            self.assertEqual(json.loads(rows[0]["payload"])["event"], {"kind": "QA_PASSED"})
            self.assertEqual((gw.state("1700"), gw.con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0]), before)
            gw.close()


class HeadChanged08(unittest.TestCase):
    def test_the_row_sets_void_results_and_rerun_checks_by_name(self):
        rows = [r for r in RULES["rows"] if r["event"] == "HEAD_CHANGED"]
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["from"], rows[0]["to"]), (["3", "4", "4R"], "="))
        self.assertIs(rows[0]["effect"]["void_results"], True)
        self.assertIs(rows[0]["effect"]["rerun_checks"], True)

    def test_every_new_head_in_3_4_4r_voids_and_reruns_on_the_same_stage(self):
        for stage in ("3", "4", "4R"):
            for ev in ({"type": "HEAD_CHANGED"}, {"type": "HEAD_CHANGED", "only_merge_of_main": True}):
                with self.subTest(stage=stage, ev=ev):
                    got = decider.decide(at(stage), ev)
                    self.assertTrue(got["ok"], got)
                    self.assertEqual(got["state"]["state"], stage)
                    self.assertIs(got["effects"]["void_results"], True)
                    self.assertIs(got["effects"]["rerun_checks"], True)
        self.assertEqual(decider.decide(at("3"), {"type": "HEAD_CHANGED"})["effects"]["read"], "delta_on_new_commits")
        self.assertEqual(decider.decide(at("3"), {"type": "HEAD_CHANGED", "only_merge_of_main": True})["effects"]["read"], "none")

    def test_a_typed_merge_claim_is_ignored_and_other_stages_have_no_void(self):
        self.assertEqual(decider.decide(at("3"), {"type": "HEAD_CHANGED", "only_merge_of_main": "yes"})["effects"]["read"], "delta_on_new_commits")
        for stage in ("0", "1", "5", "6"):
            with self.subTest(stage=stage):
                self.assertFalse(decider.decide(at(stage), {"type": "HEAD_CHANGED"})["ok"])


if __name__ == "__main__":
    unittest.main()
