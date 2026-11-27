"""P2-10 (cli pickup), P2-06 (an unlisted move is refused AND logged in `rejected`), P2-08 (HEAD_CHANGED sets void_results and rerun_checks).
Run: cd engine && python3 -m unittest tests.test_p2_pickup_06_08
OPEN QUESTION (design 'Stage 1' table): PICKUP_REQUESTED has no row of its own in rules/transitions.json; the design moves the ticket by BUILD_ENTRY_CHECKED (T05-T07).
So the decider refuses PICKUP_REQUESTED today ('no row'), and the cli pickup stops there. No row is invented here."""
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
        self.assertIn("no row for state 1 and event PICKUP_REQUESTED", out)      # stops at the decider's refusal (OPEN QUESTION above)
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("REFUSED: row 1700"), out)

    def test_cli_pickup_relay_needs_a_quote_that_has_the_owner_word(self):
        for argv in (("--by", "delegate"), ("--by", "delegate", "--quote", " "), ("--by", "delegate", "--quote", NO_WORD), ("--by", "other", "--quote", QUOTE), ("--quote", QUOTE)):
            with self.subTest(argv=argv):
                code, out = run_cli("pickup", "1700", "--stage", "1", *argv)
                self.assertEqual(code, 1)
                self.assertTrue(out.startswith("REFUSED: row 1700"), out)
                self.assertNotIn("decider", out)      # refused before the decider is asked
        code, out = run_cli("pickup", "1700", "--stage", "1", "--by", "delegate", "--quote", QUOTE)
        self.assertIn("decider", out)      # a valid relay reaches the decider

    def test_cli_pickup_needs_a_row_and_a_stage_0_to_6(self):
        for argv in (("pickup", "x", "--by", "owner", "--stage", "1"), ("pickup", "1700", "--by", "owner"), ("pickup", "1700", "--by", "owner", "--stage", "9")):
            with self.subTest(argv=argv):
                code, out = run_cli(*argv)
                self.assertEqual((code, out.startswith("REFUSED:")), (1, True), out)


class Pickup10Gaps(unittest.TestCase):
    """P2-10 clauses the first tests let through (each fails under a scratch mutation of the clause)."""

    def test_the_owner_word_in_a_relay_quote_is_a_whole_word_in_any_case(self):
        self.assertEqual(decider.pickup_event("delegate", "delegate", "the Owner said go")["actor"], "owner")
        for q in ("ownership said go", "co-owners said go", "the disowner"):
            with self.subTest(q=q), self.assertRaises(ValueError):
                decider.pickup_event("delegate", "delegate", q)

    def test_a_relay_keeps_the_trimmed_quote_and_names_the_delegate(self):
        ev = decider.pickup_event("delegate", "delegate", "  " + QUOTE + "  ")
        self.assertEqual(ev, {"type": "PICKUP_REQUESTED", "actor": "owner", "relay_by": "delegate", "quote": QUOTE})

    def test_an_owner_pickup_has_no_relay_even_when_a_quote_is_passed(self):
        self.assertEqual(decider.pickup_event("owner", "delegate", QUOTE), {"type": "PICKUP_REQUESTED", "actor": "owner"})

    def test_the_stage_is_accepted_at_0_and_6_and_refused_at_7_and_below_0(self):
        for st in ("0", "6"):
            with self.subTest(st=st):
                code, out = run_cli("pickup", "1700", "--by", "owner", "--stage", st)
                self.assertIn("decider", out)      # reached the decider
        for st in ("7", "-1", "1.5", "x"):
            with self.subTest(st=st):
                code, out = run_cli("pickup", "1700", "--by", "owner", "--stage", st)
                self.assertEqual((code, out.startswith("REFUSED: row 1700"), "decider" in out), (1, True, False), out)

    def test_the_decider_gets_the_stage_given_and_the_event_built(self):
        seen = []
        real = decider.decide
        decider.decide = lambda st, ev: seen.append((st, ev)) or {"ok": True, "row": "T", "state": {"state": "2"}}
        try:
            code, out = run_cli("pickup", "1700", "--by", "delegate", "--quote", QUOTE, "--stage", "4")
        finally:
            decider.decide = real
        self.assertEqual(code, 0)
        self.assertEqual(seen, [({"state": "4", "work": "active", "done_check_failed": False}, {"type": "PICKUP_REQUESTED", "actor": "owner", "relay_by": "delegate", "quote": QUOTE})])
        self.assertIn("relay quoting the owner", out)

    def test_a_decider_that_does_not_answer_is_exit_2_not_checked(self):
        real = decider.decide

        def boom(*a):
            raise RuntimeError("node missing")
        decider.decide = boom
        try:
            code, out = run_cli("pickup", "1700", "--by", "owner", "--stage", "1")
        finally:
            decider.decide = real
        self.assertEqual(code, 2)
        self.assertIn("NOT CHECKED", out)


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


    def test_every_pair_with_no_row_is_refused_by_the_decider_and_the_state_stays(self):
        """P2-06 clause 'unlisted': not one example but every (state, event) with no row in the file."""
        events = sorted({r["event"] for r in RULES["rows"]})
        refused = 0
        for state in ("0", "1", "2", "3", "4", "4R", "5", "6", "REV", "none"):
            listed = {r["event"] for r in RULES["rows"] if state in r["from"]}
            cur = None if state == "none" else at(state)
            unlisted = [ev for ev in events if ev not in listed]
            got = decider.decide_batch(cur, [{"type": ev} for ev in unlisted])      # a refusal keeps the state, so one batch holds them all
            self.assertEqual(len(got["results"]), len(unlisted))
            for ev, res in zip(unlisted, got["results"]):
                with self.subTest(state=state, event=ev):
                    self.assertFalse(res["ok"], res)
                    self.assertEqual(res["state"]["state"], state)      # (for no ticket the answer names state 'none')
                    self.assertIn("no row", res["refused"])
                    refused += 1
        self.assertGreater(refused, 100)

    def test_each_refusal_through_the_gateway_is_one_logged_row_naming_state_and_event(self):
        """P2-06 clause 'logged': stage 1, three refusals, each its own row; nothing else moves."""
        with tempfile.TemporaryDirectory() as d:
            gw = dume.Gateway(str(Path(d) / "l.db"), now=lambda: 1_000_100, backup=False, catch_up=False, decide=self.engine_decide)
            seq = 0
            for kind in ("TICKET_CREATED", "READY_CHECK_PASSED"):
                seq += 1
                self.assertEqual(gw.append(self.env(seq, kind))["status"], "accepted", kind)
            stage = gw.state("1700")["stage"]
            before = (gw.state("1700"), gw.con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0])
            for n, kind in enumerate(("QA_PASSED", "TICKET_CREATED", "READY_CHECK_PASSED"), 1):
                with self.subTest(kind=kind):
                    e = dict(self.env(3, kind), source_id="1700-r%d" % n)      # the next seq each time: nothing was written
                    r = gw.append(e)
                    self.assertEqual(r["status"], "rejected", r)
                    rows = gw.con.execute("SELECT reason FROM rejected ORDER BY id").fetchall()
                    self.assertEqual(len(rows), n)
                    self.assertIn("no row for state %d and event %s" % (stage, kind), rows[-1]["reason"])
            self.assertEqual((gw.state("1700"), gw.con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0]), before)
            gw.close()

    def test_an_unlisted_first_event_is_logged_and_makes_no_ticket(self):
        with tempfile.TemporaryDirectory() as d:
            gw = dume.Gateway(str(Path(d) / "l.db"), now=lambda: 1_000_100, backup=False, catch_up=False, decide=self.engine_decide)
            self.assertEqual(gw.append(self.env(1, "QA_PASSED"))["status"], "rejected")
            rows = gw.con.execute("SELECT ticket, reason FROM rejected").fetchall()
            self.assertEqual([(r["ticket"], "no row for state none" in r["reason"] or "no row" in r["reason"]) for r in rows], [("1700", True)])
            self.assertIsNone(gw.state("1700"))
            self.assertEqual(gw.con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0], 0)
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
