"""P3-03 gap tests (plan row: the sweep's envelopes, what a sweep hands over per check: kind and fields). Tests only, no production code.
What tests/test_p3_sweep.py already pins is not repeated: the kinds in order per rung, the hour-2 BUILD_REASSIGNED envelope, to and live of an escalation, one HELD_LINE a day,
the re-handing of an action whose tick alone was written, a measure that raises, and the command printing one envelope a line.
This file pins the rest of the envelope: its exact key set, every source_id text, the why text, the bodies of a waiting tick, a made-up tick, a stop, the not-checked envelope,
the held line's clock and wording, the order of tickets, and the command's text on a refusal.
Run: cd engine && python3 -m unittest tests.test_p3_03_gaps"""
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests import test_p3_sweep as base  # noqa: E402

T0, H = base.T0, base.H
KEYS = ["actor", "event", "role", "source", "source_id", "stage", "ticket", "ts"]


class P303Gaps(base.Case):
    """One class: the envelope's fields, its ids, the held line, the not-checked envelope and the command's text."""

    def test_every_envelope_has_one_key_set_and_its_id_texts(self):
        self.build()
        clock = f"1800:2:{T0}"
        out0 = self.run_sweep(0)
        self.assertEqual([e["source_id"] for e in out0], [f"{clock}:0:tick", f"{clock}:0:BUILD_PROGRESS_MEASURED"])
        for e in out0:
            self.assertEqual(sorted(e), KEYS)                          # an on-time "always" rung has no result key
            self.assertEqual((e["actor"], e["role"], e["source"], e["stage"]), ("sweep", "Sweep", "sweep", 2))
        self.run_sweep(2)
        out4 = self.run_sweep(4)
        self.assertEqual([e["source_id"] for e in out4], [f"{clock}:4:tick", f"{clock}:4:BUILD_PROGRESS_MEASURED", f"{clock}:4:BUILD_STOPPED:end", f"{clock}:4:ESCALATED"])
        self.assertEqual([sorted(e) for e in out4], [sorted(KEYS + ["result"])] * 3 + [KEYS])      # an escalation carries no result
        self.assertEqual([e["ts"] for e in out4], [T0 + 4 * H] * 4)

    def test_the_why_text_and_the_fields_of_an_escalation_and_a_stop(self):
        self.build()
        self.run_sweep(0)
        self.run_sweep(2)
        out = self.run_sweep(4)
        stop, esc = out[2], out[3]
        self.assertEqual(stop["event"], {"kind": "BUILD_STOPPED", "stop": "first", "hour": 4,
                                         "gathered": {"branch_exists": True, "tests_passing": 0, "commits": 0, "lines_changed": 0, "last_commit_ts": T0},
                                         "movement": {"tests_passing": 0, "commits": 0, "moved": False}})
        self.assertEqual(stop["result"], "fail")
        self.assertEqual(esc["event"]["why"], "stage 2, hour 4: movement failed")
        self.assertEqual(sorted(esc["event"]), ["gathered", "hour", "kind", "live", "movement", "to", "why"])

    def test_a_pass_that_escalates_says_passed_and_a_once_id_has_no_hour(self):
        self.build()
        self.measures[("1800", "build_progress")]["tests_passing"] = 1
        self.run_sweep(0)
        self.measures[("1800", "build_progress")]["tests_passing"] = 2
        self.run_sweep(2)
        self.measures[("1800", "build_progress")]["tests_passing"] = 3
        out = self.run_sweep(4)
        self.assertEqual([e["event"]["kind"] for e in out], ["HOURLY_TICK", "BUILD_PROGRESS_MEASURED", "ESCALATED"])
        self.assertEqual(out[2]["event"]["why"], "stage 2, hour 4: movement passed")
        self.assertEqual(out[0]["result"], "pass")
        self.put("1801", "TICKET_CREATED", T0, 0)
        self.put("1801", "MERGED", T0, 5, done_check="fail")
        got = [e for e in self.run_sweep(0, write=False) if e["ticket"] == "1801"]
        self.assertEqual(got[1]["source_id"], f"1801:5:{T0}:0:ESCALATED")
        self.assertEqual(got[1]["event"]["why"], "stage 5, hour 0: done_check_passes failed")
        self.measures[("1801", "cut")] = {"cut_ran": True, "merge_in_cut": False}
        self.put("1802", "TICKET_CREATED", T0, 0)
        self.put("1802", "MERGED", T0, 5, done_check="pass")
        self.measures[("1802", "cut")] = {"cut_ran": True, "merge_in_cut": True}
        late = [e for e in self.run_sweep(1, write=False) if e["ticket"] == "1802" and e["event"]["kind"] == "ESCALATED"]
        self.assertEqual([e["source_id"] for e in late], [f"1802:5:{T0}:once:ESCALATED"])

    def test_a_waiting_tick_has_three_fields_and_no_result(self):
        self.build()
        self.run_sweep(0)
        out = self.run_sweep(1)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["event"], {"kind": "HOURLY_TICK", "hour": 1, "act": "waiting"})
        self.assertNotIn("result", out[0])
        self.assertEqual((out[0]["source_id"], out[0]["ts"]), (f"1800:2:{T0}:1:tick", T0 + 1 * H))

    def test_a_rung_with_no_gather_has_no_gathered_key_and_one_with_no_script_has_a_null(self):
        self.put("1702", "TICKET_CREATED", T0, 0, active_sprint=True)
        tick = self.run_sweep(0, write=False)[0]["event"]
        self.assertEqual(tick, {"kind": "HOURLY_TICK", "act": "ready_work", "verify": "always", "hour": 0})
        self.build()
        self.measure = None
        self.sweep_out = self.sweep.sweep(self.path, T0, measure=None)
        mine = [e for e in self.sweep_out if e["ticket"] == "1800"]
        self.assertEqual(mine[0]["event"], {"kind": "HOURLY_TICK", "act": "baseline", "verify": "always", "hour": 0, "gathered": None})
        self.assertEqual(mine[1]["event"]["measures"], None)
        self.assertEqual(mine[1]["result"], "not checked")

    def test_a_measure_that_is_not_json_is_not_checked_and_never_a_guess(self):
        self.build()
        self.measures[("1800", "build_progress")] = {"tests_passing": float("nan")}
        out = self.run_sweep(0, write=False)
        self.assertEqual(out[0]["event"]["gathered"], None)
        self.assertEqual((out[1]["event"]["measures"], out[1]["result"]), (None, "not checked"))

    def test_a_made_up_rung_says_missed_and_a_made_up_always_rung_passes(self):
        self.put("1702", "TICKET_CREATED", T0, 0, active_sprint=True)
        out = self.run_sweep(3, write=False)
        self.assertEqual([(e["event"]["hour"], e["event"].get("missed"), e.get("result")) for e in out], [(0, True, "pass"), (2, True, "pass"), (3, None, None)])
        self.assertEqual(out[0]["event"], {"kind": "HOURLY_TICK", "act": "ready_work", "verify": "always", "hour": 0, "missed": True})
        self.assertEqual(out[2]["event"], {"kind": "HOURLY_TICK", "hour": 3, "act": "waiting"})
        self.assertEqual([e["ts"] for e in out], [T0, T0 + 2 * H, T0 + 3 * H])

    def test_a_made_up_checks_rung_keeps_its_view_since_the_state_holds_it(self):
        self.build()
        self.put("1800", "BUILD_EXIT_CHECKED", T0, 3, checks={"ci": {"result": "pass", "blocking": True}, "odd": "x", "mac": {"blocking": False}})
        out = self.run_sweep(3, write=False)
        first = out[0]
        self.assertEqual((first["event"]["hour"], first["event"]["missed"], first["event"]["gathered"]), (0, True, {"ci": "pass", "mac": "not run", "odd": "not checked"}))
        self.assertEqual(first["result"], "pass")
        self.assertEqual(out[1]["event"]["hour"], 1)
        self.assertEqual(out[1]["result"], "fail")                     # a check that is no object has no result: it fails the rule, on time or late
        self.assertEqual([e["event"]["kind"] for e in out], ["HOURLY_TICK", "HOURLY_TICK", "QA_CHECK_START_DUE", "HOURLY_TICK", "QA_CHECK_RERUN_DUE", "HOURLY_TICK"])

    def test_the_stop_is_second_once_the_ledger_holds_a_stop(self):
        self.build()
        self.run_sweep(0)
        self.run_sweep(2)
        self.run_sweep(4)
        self.seq["1800"] = self.gw.last_seq("1800")
        self.put("1800", "BRANCH_CREATED", T0 + 10 * H, 2, branch="t-1800", base="a" * 40)
        self.run_sweep(10)
        self.run_sweep(12)
        out = self.run_sweep(14)
        stops = [e["event"].get("stop") for e in out if e["event"]["kind"] == "BUILD_STOPPED"]
        self.assertEqual(stops, ["second"])
        self.assertTrue(any(e["source_id"].endswith(":BUILD_STOPPED:end") for e in out))

    def test_a_first_hard_stop_names_hard_8h_and_a_moving_build_is_not_stopped_early(self):
        self.build()
        self.run_sweep(0)
        for hour, n in ((2, 1), (4, 2), (6, 3)):
            self.measures[("1800", "build_progress")]["tests_passing"] = n
            self.assertNotIn("BUILD_STOPPED", self.kinds(self.run_sweep(hour)))
        self.measures[("1800", "build_progress")]["tests_passing"] = 4
        stop = [e for e in self.run_sweep(8) if e["event"]["kind"] == "BUILD_STOPPED"][0]
        self.assertEqual((stop["event"]["stop"], stop["event"]["hour"], stop["result"]), ("hard_8h", 8, "fail"))
        self.assertEqual(stop["source_id"], f"1800:2:{T0}:8:BUILD_STOPPED:end")

    def test_after_a_stop_is_in_the_ledger_the_later_hours_only_wait(self):
        self.build()
        for hour in (0, 2, 4):
            self.run_sweep(hour)
        out = self.run_sweep(6)
        self.assertEqual([(e["event"]["kind"], e["event"]["act"], e["event"]["hour"]) for e in out], [("HOURLY_TICK", "waiting", 6)])

    def test_a_clock_in_the_future_gives_no_envelope(self):
        self.build()
        self.assertEqual(self.run_sweep(-1, write=False), [])
        self.assertEqual(self.kinds(self.run_sweep(0, write=False)), ["HOURLY_TICK", "BUILD_PROGRESS_MEASURED"])

    def test_a_stage_with_no_rungs_and_a_sprint_flag_that_is_not_true_give_nothing(self):
        self.put("1700", "TICKET_CREATED", T0, 1)
        self.put("1701", "TICKET_CREATED", T0, 0, active_sprint="yes")
        self.put("1702", "TICKET_CREATED", T0, 0, active_sprint=1)
        self.put("1703", "TICKET_CREATED", T0, 6)
        for hour in (0, 4):
            self.assertEqual(self.run_sweep(hour, write=False), [], hour)

    def test_tickets_come_in_ticket_order_not_in_the_order_they_were_made(self):
        for t in ("1900", "1703", "1800"):
            self.put(t, "TICKET_CREATED", T0, 0, active_sprint=True)
        out = self.run_sweep(0, write=False)
        self.assertEqual([e["ticket"] for e in out], ["1703", "1800", "1900"])
        self.assertEqual(self.sweep.sweep(self.path, T0, measure=self.measure), out)

    def test_an_empty_ledger_gives_an_empty_list(self):
        self.assertEqual(self.sweep.sweep(self.path, T0, measure=self.measure), [])

    def test_an_hour_swept_twice_gives_the_same_envelopes_to_the_second(self):
        self.build()
        self.put("1750", "TICKET_CREATED", T0, 0, active_sprint=True)
        a = self.sweep.sweep(self.path, T0 + 2 * H, measure=self.measure)
        b = self.sweep.sweep(self.path, T0 + 2 * H + 1799, measure=self.measure)
        self.assertEqual(a, b)
        self.assertEqual({e["ts"] for e in a if e["ticket"] == "1800"}, {T0, T0 + 2 * H})      # the hour 0 rung made up, and the hour 2 one


    def hold(self, reason, at=1):
        self.build()
        self.put("1800", "HOLD_SET", T0 + at * H, 2, actor="lead", reason=reason)

    def test_a_held_line_runs_from_the_hold_not_from_the_stage_and_its_id_and_time_follow_the_day(self):
        self.hold("waiting", at=10)
        self.assertEqual(self.run_sweep(30, write=False), [])          # 20 hours held; 30 hours in the stage
        out = self.run_sweep(34, write=False)
        self.assertEqual(len(out), 1)
        e = out[0]
        self.assertEqual(e["event"], {"kind": "HELD_LINE", "days": 1, "line": "held 1 day: waiting"})
        self.assertEqual((e["source_id"], e["ts"], e["stage"], sorted(e)), (f"1800:held:{T0 + 10 * H}:1", T0 + 10 * H + 86400, 2, KEYS))
        two = self.run_sweep(60, write=False)[0]
        self.assertEqual((two["source_id"], two["ts"], two["event"]["line"]), (f"1800:held:{T0 + 10 * H}:2", T0 + 10 * H + 2 * 86400, "held 2 days: waiting"))

    def test_a_hold_with_no_reason_or_no_hold_record_says_so_and_counts_from_the_row(self):
        self.hold(None)
        self.assertEqual(self.run_sweep(30, write=False)[0]["event"]["line"], "held 1 day: no reason given")
        self.gw.con.execute("UPDATE ticket_state SET state = json_remove(state, '$.hold') WHERE ticket = '1800'")
        self.gw.con.commit()
        got = self.run_sweep(30, write=False)[0]
        self.assertEqual((got["event"]["days"], got["event"]["line"]), (1, "held 1 day: no reason given"))
        self.assertEqual(got["source_id"], f"1800:held:{T0}:1")

    def test_a_held_row_of_a_stage_with_no_rungs_is_still_given_its_line(self):
        self.put("1700", "TICKET_CREATED", T0, 1)
        self.put("1700", "HOLD_SET", T0, 1, actor="lead", reason="r")
        out = self.run_sweep(25, write=False)
        self.assertEqual([(e["stage"], e["event"]["kind"]) for e in out], [(1, "HELD_LINE")])

    def test_the_not_checked_envelope_is_one_and_has_its_own_id_time_and_error(self):
        self.hold("r")
        self.gw.con.execute("UPDATE ticket_state SET state = '[]' WHERE ticket = '1800'")
        self.gw.con.commit()
        now = T0 + 5 * H + 1234
        out = self.sweep.sweep(self.path, now, measure=self.measure)
        self.assertEqual(len(out), 1)
        e = out[0]
        self.assertEqual(sorted(e), sorted(KEYS + ["result"]))
        self.assertEqual((e["source_id"], e["ts"], e["stage"], e["result"], e["actor"], e["role"]), ("1800:not-checked:" + str((T0 + 5 * H) // H), (T0 + 5 * H) // H * H, 2, "not checked", "sweep", "Sweep"))
        self.assertEqual(sorted(e["event"]), ["error", "kind"])
        self.assertTrue(e["event"]["error"].startswith("AttributeError: "), e["event"]["error"])
        self.assertEqual(self.dume.problems(e, numbered=False), [])
        self.assertEqual(self.sweep.sweep(self.path, now + 1000, measure=self.measure), out)       # the same hour gives the same id and time

    def test_an_error_longer_than_200_characters_is_cut_there(self):
        self.build()
        rules = {"rungs": [{"stage": 2, "hour": 0, "gather": "none", "act": "a", "verify": "x" * 500, "action": {}}], "clocks": {"2": []}}
        out = self.sweep.sweep(self.path, T0, rules=rules)
        self.assertEqual(len(out), 1)
        err = out[0]["event"]["error"]
        self.assertEqual((len(err), err[:12]), (len("KeyError: ") + 200, "KeyError: 'x"))

    def test_an_envelope_already_in_the_ledger_is_left_out_and_the_rest_is_handed_over(self):
        self.build()
        out = self.run_sweep(0, write=False)
        self.dume.queue_out(self.path, out[1], self.now)               # only the log line was taken in
        self.gw.replay()
        again = self.sweep.sweep(self.path, T0, measure=self.measure)
        self.assertEqual([e["event"]["kind"] for e in again], ["HOURLY_TICK"])
        self.assertEqual(again[0], out[0])


    def call(self, fn, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = fn([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def test_options_refuse_a_double_and_a_valueless_option_in_these_words(self):
        for args, why in ((["--now", "1", "--now", "2"], "--now is given twice"), (["--now"], "--now needs a value"), (["--now", "--rules", "f"], "--now needs a value"),
                          (["--queue", "--queue"], "--queue is given twice")):
            with self.subTest(args), self.assertRaises(ValueError) as cm:
                self.sweep.options(args, ("--now", "--rules"))
            self.assertEqual(str(cm.exception), why)
        self.assertEqual(self.sweep.options(["a", "--queue", "--now", "5", "b"], ("--now",)), (["a", "b"], {"--queue": True, "--now": "5"}))
        self.assertEqual(self.sweep.options([], ("--now",)), ([], {}))

    def test_a_bad_command_line_prints_the_usage_or_the_reason_and_exits_2(self):
        self.build()
        usage = "usage: python3 -m bifrost.sweep <ledger file> [--now SECONDS] [--rules FILE] [--repo CLONE --bundles FOLDER [--tests FILE]] [--queue]"
        for args in ((), (self.path, "extra"), (self.path, "--repo", "x"), (self.path, "--bundles", "x"), (self.path, "--tests", "t.json")):
            with self.subTest(args):
                code, out, err = self.call(self.sweep.main, *args)
                self.assertEqual((code, out, err), (2, "", f"ValueError: {usage}\n"))
        code, out, err = self.call(self.sweep.main, self.path, "--now", "x")
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("ValueError: "), err)
        code, out, err = self.call(self.sweep.main, self.path + ".no", "--now", T0)
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("FileNotFoundError: the ledger file "), err)

    def test_the_command_prints_sorted_keys_and_keeps_non_ascii_text(self):
        self.build()
        self.put("1800", "HOLD_SET", T0 + 1 * H, 2, actor="lead", reason="attente é")
        self.gw.close()
        code, out, err = self.call(self.sweep.main, self.path, "--now", T0 + 30 * H)
        self.assertEqual((code, err), (0, ""))
        line = out.splitlines()[0]
        self.assertIn("attente é", line)
        self.assertEqual(line, json.dumps(json.loads(line), sort_keys=True, ensure_ascii=False))
        self.assertEqual(len(out.splitlines()), 1)

    def test_the_command_with_queue_says_the_refused_one_prints_the_rest_and_exits_2(self):
        self.build()
        self.gw.close()
        first = self.sweep.sweep(self.path, T0)
        other = dict(first[0], ts=first[0]["ts"] + 1)
        self.assertEqual(self.sweep.queue(self.path, other, T0), "queued")
        code, out, err = self.call(self.sweep.main, self.path, "--now", T0, "--queue")
        self.assertEqual(code, 2)
        self.assertEqual([json.loads(x)["event"]["kind"] for x in out.splitlines()], ["BUILD_PROGRESS_MEASURED"])
        self.assertEqual(err, f"ValueError: not queued: the outbox already holds sweep:1800:2:{T0}:0:tick with other content (it is in the refused list)\n")

    def test_queue_gives_the_outbox_answer_and_refuses_other_content_in_these_words(self):
        self.build()
        env = self.sweep.sweep(self.path, T0)[0]
        self.assertEqual(self.sweep.queue(self.path, env, T0), "queued")
        self.assertEqual(self.sweep.queue(self.path, env, T0), "duplicate")
        with self.assertRaises(ValueError) as cm:
            self.sweep.queue(self.path, dict(env, ts=env["ts"] + 1), T0)
        self.assertEqual(str(cm.exception), f"not queued: the outbox already holds sweep:{env['source_id']} with other content (it is in the refused list)")

    def test_the_command_without_queue_makes_no_outbox_row_and_a_rules_file_of_its_own_is_used(self):
        self.build()
        self.gw.close()
        rules = base.rules_copy(self.dir.name, lambda r: r["rungs"].__setitem__(slice(None), [x for x in r["rungs"] if x["stage"] != 2]))
        code, out, err = self.call(self.sweep.main, self.path, "--now", T0, "--rules", rules)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual([json.loads(x)["event"] for x in out.splitlines()], [{"kind": "HOURLY_TICK", "hour": 0, "act": "waiting"}])
        code, out, err = self.call(self.sweep.main, self.path, "--now", T0, "--rules", self.path + ".none.json")
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("FileNotFoundError: "), err)


if __name__ == "__main__":
    unittest.main()
