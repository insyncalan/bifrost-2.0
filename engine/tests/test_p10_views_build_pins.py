"""P10 D8: pins for 14 one-line mutants of tower/views_build.py that no other test killed. Each test builds its events as plain dicts (the shape of readapi.ledger_events) and calls the
builder function the line belongs to, so no database is needed. One test per mutant, named for the line it pins.
LIMIT: one-line hand-picked mutants on fixtures, not a full sweep of views_build.py."""
import copy
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tower"))

import views_build as vb  # noqa: E402

T0 = 1_795_000_000
RULES = vb.load_rules()


def ev(seq, kind, stage=None, **kw):
    """one event as readapi.ledger_events returns it; `body` gets its `kind` as the engine writes it."""
    body = dict(kw.pop("body", {}))
    body.setdefault("kind", kind)
    e = dict(id=seq, ticket="9001", seq=seq, kind=kind, body=body, stage=stage, head=None, actor="a", role="Engine", ts=T0 + seq, time_dubai="t%d" % seq,
             result=None, evidence=None, run_id=None, finished_ts=None, source="engine")
    e.update(kw)
    return e


def state(stage, sub=None, work="active"):
    return dict(ticket="9001", seq=99, stage=stage, sub_state=sub, work_state=work, state={}, since=T0)


def sections(s, evs, rules=RULES):
    return vb._sections(s, evs, rules, T0 + 100, ())


class Pins(unittest.TestCase):
    def test_state_key_no_4r_in_rules(self):                       # :78
        r = copy.deepcopy(RULES)
        del r["states"]["4R"]
        self.assertEqual(vb.state_key(4, "Rework", r), "4")
        self.assertEqual(vb.state_key(4, "Rework", RULES), "4R")

    def test_state_key_stage_7_and_beyond(self):                   # :80
        self.assertEqual(vb.state_key(6, None, RULES), "6")
        self.assertEqual(vb.state_key(7, None, RULES), "REV")

    def test_panel_unknown_stage_no_crash(self):                   # :83
        self.assertIsNone(vb.state_key(8, None, RULES))
        sec, why, key, _ = sections(state(8), [])
        self.assertIsNone(key)
        self.assertEqual(sec["next_action"], vb.NC)
        self.assertIn("stage 8", why["next_action"])

    def test_phases_include_final_state(self):                     # :71
        p = vb.phases(RULES)
        self.assertEqual(p[-1], "Reverted after release")
        self.assertEqual(len(p), 8)

    def test_owner_claim_beats_created(self):                      # :132
        evs = [ev(1, "BUILD_REASSIGNED", body={"owner": "lead-claim"}), ev(2, "TICKET_CREATED", body={"owner": "lead-created"})]
        self.assertEqual(vb._facts(evs)["owner"], "lead-claim")

    def test_facts_empty_string_does_not_overwrite(self):          # :124
        evs = [ev(1, "TICKET_CREATED", body={"title": "T", "release": "1.2.0", "pr": "77"}), ev(2, "PR_OPENED", body={"title": "", "release": "", "pr": ""})]
        f = vb._facts(evs)
        self.assertEqual((f["title"], f["release"], f["pr"]), ("T", "1.2.0", "77"))

    def test_moves_repeat_stage_is_one_move(self):                 # :197
        evs = [ev(1, "TICKET_CREATED", 1), ev(2, "PR_OPENED", 1), ev(3, "QA_PASSED", 2)]
        m = vb._moves(evs, RULES, "2", 2)
        self.assertEqual([x["seq"] for x in m], [1, 3])

    def test_moves_key_now_only_when_stage_matches(self):          # :202
        evs = [ev(1, "TICKET_CREATED", 2), ev(2, "PR_OPENED", 3)]
        m = vb._moves(evs, RULES, "4R", 4)                           # the state is at stage 4, the last event names 3: its `to` stays 3
        self.assertEqual(m[-1]["to"], "3 QA")
        m = vb._moves([ev(1, "TICKET_CREATED", 3), ev(2, "MERGE_FAILED", 4)], RULES, "4R", 4)
        self.assertEqual(m[-1]["to"], "4 Rework")

    def test_why_this_stage_key_now_only_when_stage_matches(self):  # :249
        evs = [ev(1, "TICKET_CREATED", 2), ev(2, "NO_SUCH_EVENT", 3)]
        w = sections(state(4, "Rework"), evs)[0]["why_this_stage"]
        self.assertEqual(w["words"], "NO_SUCH_EVENT: 2 Build -> 3 QA")

    def test_history_work_change_reason(self):                     # :218
        evs = [ev(1, "TICKET_CREATED", 0), ev(2, "HOLD_SET", body={"reason": "waiting"}), ev(3, "HOLD_RELEASED")]
        ch = vb._work_changes(evs)
        self.assertEqual([c["to"] for c in ch], ["hold", "active"])
        self.assertEqual(ch[0]["reason"], "waiting")
        self.assertNotIn("reason", ch[1])

    def test_why_this_stage_rows_match_from_state(self):           # :258
        evs = [ev(1, "TICKET_CREATED", 0), ev(2, "QA_PASSED", 4), ev(3, "MERGED", 5)]
        w = sections(state(5), evs)[0]["why_this_stage"]
        self.assertEqual(w["rows"], ["T26"])                        # T27 is also MERGED to 5, but from 1, 2 and 3 only

    def test_next_action_who_none_when_one_row_open(self):         # :277
        r = copy.deepcopy(RULES)
        r["rows"] += [dict(id="X1", event="X_EV", **{"from": ["0"]}, to="0", when={"actor": "Zed"}, effect={}), dict(id="X2", event="X_EV", **{"from": ["0"]}, to="0", when={}, effect={})]
        na = {x["event"]: x for x in sections(state(0), [], r)[0]["next_action"]}
        self.assertIsNone(na["X_EV"]["who"])
        self.assertEqual(na["X_EV"]["rows"], ["X1", "X2"])

    def test_next_action_self_transition_names_current_state(self):  # :278
        na = {x["event"]: x for x in sections(state(0), [])[0]["next_action"]}
        self.assertEqual(na["HOLD_SET"]["to"], ["0 Backlog"])

    def test_merge_state_pr_reverted(self):                        # :41
        evs = [ev(1, "MERGED", 5), ev(2, "PR_REVERTED", 2)]
        self.assertEqual(sections(state(2), evs)[0]["merge_state"]["event"], "PR_REVERTED")


if __name__ == "__main__":
    unittest.main()
