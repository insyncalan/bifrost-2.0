"""W5-1c: the pick-up path (design v2.0, Stage 1 -> 2). The ledger takes PICKUP_REQUESTED in stage 1 (stays 1) and BRANCH_CREATED in stage 2 (stays 2);
tools/pickup_path.py gathers the facts of a row, records the pickup, runs the entry check and, on a pass, orders the branch through Dum-E and records BRANCH_CREATED.
Dry run is the default and writes nothing."""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import pickup_path as pp  # noqa: E402
from bifrost import db, decide, ledger  # noqa: E402
from bifrost.ready import five_items_hash  # noqa: E402

HEAD = "c" * 40
QUOTE = "finish the build of Bifrost ... start development on all of the items in Active Sprint"
BODY = "## Five items\nSize: S\nSplit: none\nRisk: none\nTest cases:\n" + "".join("%d. case %d | test: test_c%d\n" % (i, i, i) for i in range(1, 6))


def st(state):
    return {"state": state, "work": "active", "done_check_failed": False}


class Rows(unittest.TestCase):
    def test_pickup_is_taken_in_stage_1_and_stays_there(self):
        got = decide.decide(st("1"), {"type": "PICKUP_REQUESTED"})
        self.assertEqual((got["ok"], got["state"]["state"]), (True, "1"), got)

    def test_pickup_is_refused_outside_stage_1(self):
        for s in ("0", "2", "3", "4", "5"):
            self.assertFalse(decide.decide(st(s), {"type": "PICKUP_REQUESTED"})["ok"], s)

    def test_branch_created_is_taken_in_stage_2_and_stays_there(self):
        got = decide.decide(st("2"), {"type": "BRANCH_CREATED"})
        self.assertEqual((got["ok"], got["state"]["state"]), (True, "2"), got)

    def test_branch_created_is_refused_outside_stage_2(self):
        for s in ("0", "1", "3", "4", "5"):
            self.assertFalse(decide.decide(st(s), {"type": "BRANCH_CREATED"})["ok"], s)


def facts_files(d, **kw):
    """Input files for ticket 1388: queue, claims, deps, files, bodies, ready hashes."""
    h = five_items_hash(BODY)
    data = {"queue": ["1388", "1389"], "claims": {"1388": ["cap"], "1389": ["cap"]}, "deps": {"1388": [{"ticket": "1300", "merged": True}], "1389": []},
            "files": {"1388": ["a.py"], "1389": ["b.py"], "1500": ["z.py"]}, "bodies": {"1388": BODY, "1389": BODY}, "ready_hash": {"1388": h, "1389": h},
            "stamps": {"1388": "current", "1389": "current"}, "adds": {"1388": ["new.py"], "1389": ["new2.py"]}, "on_main": ["old.py"]}
    data.update(kw)
    out = {}
    for k, v in data.items():
        p = os.path.join(d, k + ".json")
        if v is not None:
            with open(p, "w") as fh:
                json.dump(v, fh)
            out[k] = p
    return out


class Tool(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.path = os.path.join(self.d, "l.db")
        con = db.migrate(db.connect(self.path))
        for t in ("1388", "1389", "1500"):
            for i, e in enumerate(({"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": "h0"}), 1):
                assert ledger.submit(con, {"ticket": t, "source": "gh", "source_id": "%s-%d" % (t, i), "event": e, "actor": "dume", "role": "Dum-E", "ts": i})["status"] == "accepted"
        ledger.submit(con, {"ticket": "1500", "source": "gh", "source_id": "1500-3", "event": {"type": "BUILD_ENTRY_CHECKED", "result": "pass"}, "actor": "dume", "role": "Dum-E", "ts": 3})
        con.close()
        self.sent = []

    def client(self, op, payload, key):
        self.sent.append((op, payload, key))
        return {"status": "done"}

    def run_tool(self, tickets=("1388",), submit=False, client=True, **kw):
        files = facts_files(self.d, **kw)
        return pp.run(self.path, list(tickets), head=HEAD, quote=QUOTE, inputs=files, submit=submit, now=1700000000, client=self.client if client else None)

    def kinds(self, t):
        con = db.connect(self.path)
        try:
            return [r[0] for r in con.execute("SELECT kind FROM event_log WHERE ticket = ? ORDER BY seq", (t,))]
        finally:
            con.close()

    def test_facts_have_the_entry_check_schema_and_the_pickup_record(self):
        out = self.run_tool()
        f = out["rows"][0]["facts"]
        self.assertEqual(sorted(f), ["already_on_main", "busy", "claim", "depends_on", "files", "five_hash", "head", "lint", "pickup", "queue_rows", "queue_top", "stamp", "tests", "ticket"])
        self.assertEqual((f["head"], f["queue_top"], f["claim"], f["busy"]), (HEAD, "1388", {"owners": ["cap"]}, [{"ticket": "1500", "stage": 2, "files": ["z.py"]}]))
        self.assertEqual((f["pickup"]["by"], f["pickup"]["quote"], f["pickup"]["pr"]), ("Jarvis", QUOTE, None))
        self.assertEqual(f["five_hash"]["now"], f["five_hash"]["ready"])
        self.assertEqual(out["rows"][0]["check"]["result"], "pass")

    def failing(self, out):
        return [x["check"] for x in out["rows"][0]["check"]["failing"]]

    def test_the_entry_check_refuses_a_stale_stamp_a_lint_fail_no_tests_and_a_file_already_on_main(self):
        self.assertEqual(self.failing(self.run_tool(stamps={"1388": "stale"})), ["review_stamp"])
        self.assertEqual(self.failing(self.run_tool(adds={"1388": ["old.py"]})), ["files_on_main"])
        self.assertEqual(self.failing(self.run_tool(bodies={"1388": "## Five items\nSize: S\n"}, ready_hash={"1388": five_items_hash("## Five items\nSize: S\n")})), ["lint", "named_tests"])

    def test_an_input_not_given_is_not_checked_and_the_ticket_does_not_pass(self):
        for k, check in (("stamps", "review_stamp"), ("adds", "files_on_main"), ("on_main", "files_on_main")):
            self.assertEqual(self.failing(self.run_tool(**{k: None})), [check], k)

    def test_dry_run_is_the_default_and_writes_nothing(self):
        before = Path(self.path).read_bytes()
        out = self.run_tool()
        self.assertEqual((out["submitted"], self.sent, Path(self.path).read_bytes()), (False, [], before))

    def test_submit_records_pickup_check_and_branch_in_order(self):
        out = self.run_tool(submit=True)
        self.assertEqual(self.kinds("1388"), ["TICKET_CREATED", "READY_CHECK_PASSED", "PICKUP_REQUESTED", "BUILD_ENTRY_CHECKED", "BRANCH_CREATED"])
        self.assertEqual(self.sent, [("git.ref.create", {"ref": "refs/heads/row-1388", "sha": HEAD}, "pickup:row-1388:" + HEAD[:12])])
        self.assertEqual(out["rows"][0]["stage"], 2)

    def test_a_failed_check_records_pickup_and_the_fail_but_no_branch(self):
        out = self.run_tool(("1389",), submit=True)      # 1389 is not the top of the queue
        self.assertEqual(self.kinds("1389")[-2:], ["PICKUP_REQUESTED", "BUILD_ENTRY_CHECKED"])
        self.assertEqual((self.sent, out["rows"][0]["check"]["reason"], out["rows"][0]["stage"]), ([], "blocked", 1))

    def test_dum_e_refusal_means_no_branch_event(self):
        self.client = lambda op, payload, key: {"status": "error"}
        out = self.run_tool(submit=True)
        self.assertNotIn("BRANCH_CREATED", self.kinds("1388"))
        self.assertIn("NOT DONE", out["rows"][0]["note"])

    def test_no_dume_client_means_no_branch_event(self):
        out = self.run_tool(submit=True, client=False)
        self.assertNotIn("BRANCH_CREATED", self.kinds("1388"))
        self.assertIn("NOT DONE", out["rows"][0]["note"])

    def test_rerun_after_a_refusal_orders_only_the_branch_then_skips(self):
        self.client = lambda op, payload, key: {"status": "error"}
        r1 = self.run_tool(submit=True)["rows"][0]
        self.assertIn("re-run orders the branch only", r1["note"])
        self.assertEqual(self.kinds("1388")[-2:], ["PICKUP_REQUESTED", "BUILD_ENTRY_CHECKED"])
        self.assertNotIn("BRANCH_CREATED", self.kinds("1388"))
        self.client = self.ok_client
        r2 = self.run_tool(submit=True)["rows"][0]
        k = self.kinds("1388")
        self.assertEqual((k.count("PICKUP_REQUESTED"), k.count("BUILD_ENTRY_CHECKED"), k[-1]), (1, 1, "BRANCH_CREATED"))
        self.assertEqual(self.sent, [("git.ref.create", {"ref": "refs/heads/row-1388", "sha": HEAD}, "pickup:row-1388:" + HEAD[:12])])
        self.assertNotIn("skipped", r2)
        r3 = self.run_tool(submit=True)["rows"][0]
        self.assertEqual((r3["skipped"], len(self.sent), self.kinds("1388").count("BRANCH_CREATED")), ("done", 1, 1))

    def ok_client(self, op, payload, key):
        self.sent.append((op, payload, key))
        return {"status": "done"}

    def test_rerun_uses_the_head_of_the_passed_check_not_the_new_main(self):
        self.client = lambda op, payload, key: {"status": "error"}
        self.run_tool(submit=True)
        self.client = self.ok_client
        pp.run(self.path, ["1388"], head="d" * 40, quote=QUOTE, inputs=facts_files(self.d), submit=True, now=1700000100, client=self.client)
        self.assertEqual(self.sent[-1][1]["sha"], HEAD)

    def test_the_dume_client_has_no_switch_gate(self):
        import types
        calls = []
        fake = types.ModuleType("dume_client")
        fake.switch_on = lambda name: False      # a switch file with no pickup key must change nothing
        fake.send = lambda op, repo, target, payload, by, key, **kw: calls.append((op, repo, payload, key)) or {"status": "done"}
        old = sys.modules.get("dume_client")
        sys.modules["dume_client"] = fake
        try:
            c = pp._dume_client()
            self.assertIsNotNone(c)
            self.assertEqual(c("git.ref.create", {"ref": "refs/heads/row-1", "sha": HEAD}, "k"), {"status": "done"})
        finally:
            if old is None:
                del sys.modules["dume_client"]
            else:
                sys.modules["dume_client"] = old
        self.assertEqual(calls, [("git.ref.create", "code", {"ref": "refs/heads/row-1", "sha": HEAD}, "k")])

    def test_a_missing_input_is_not_checked_and_fails_the_check(self):
        out = self.run_tool(claims=None, submit=True)
        c = out["rows"][0]["check"]
        self.assertEqual(c["result"], "fail")
        self.assertTrue(any(x["check"] == "claim" and x["why"].startswith("not checked") for x in c["failing"]))
        self.assertEqual(self.sent, [])

    def test_no_override_takes_the_hash_the_ledger_recorded_and_a_mismatch_fails(self):      # the setUp ready event carries "h0" (a hashless one is refused by the writer)
        out = self.run_tool(ready_hash=None)
        self.assertEqual(out["rows"][0]["facts"]["five_hash"]["ready"], "h0")
        self.assertEqual(out["rows"][0]["check"]["result"], "fail")

    def test_a_ticket_not_in_stage_1_is_skipped_and_nothing_is_written(self):
        out = self.run_tool(("1500",), submit=True)
        self.assertEqual((out["rows"][0]["skipped"], self.kinds("1500")[-1]), ("stage 2, no passed entry check with a head: not checked", "BUILD_ENTRY_CHECKED"))

    def test_the_second_ticket_of_a_run_sees_the_first_in_build(self):
        out = self.run_tool(("1388", "1389"), submit=True, queue=["1388", "1389"], files={"1388": ["a.py"], "1389": ["a.py"], "1500": ["z.py"]})
        self.assertEqual(out["rows"][0]["stage"], 2)
        self.assertEqual([x["check"] for x in out["rows"][1]["check"]["failing"]], ["file_clash"])

    def test_main_dry_run_prints_json_and_exit_code(self):
        files = facts_files(self.d)
        args = ["1388", "--db", self.path, "--head", HEAD, "--quote", QUOTE] + sum([["--" + k.replace("_", "-"), v] for k, v in files.items()], [])
        self.assertEqual(pp.main(args), 0)
        self.assertEqual(pp.main(["1388", "--db", self.path, "--head", HEAD]), 2)      # no quote: could not run


class ReadyFromLedger(unittest.TestCase):
    """five_hash.ready = the body_hash on the last READY_CHECK_PASSED, else the ledger's last body_hash before it; --ready-hash overrides; none = not checked."""
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.path = os.path.join(self.d, "l.db")
        self.con = db.migrate(db.connect(self.path))
        self.addCleanup(self.con.close)
        self.n = 0
        self.h_now = pp.five_items_hash(BODY)

    def ev(self, t, e):
        self.n += 1
        if e["type"] == "READY_CHECK_PASSED" and not e.get("body_hash"):      # a LEGACY row (the seed wrote 39 such): the writer refuses it now, so it is put in the log by hand, only to test the readers
            seq = ledger.last_seq(self.con, t) + 1
            self.con.execute("INSERT INTO event_log (ticket, seq, event_id, source, source_id, kind, body, actor, role, ts, time_dubai, content_sha, writer) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                             (t, seq, "legacy:%s-%d" % (t, self.n), "legacy", "%s-%d" % (t, self.n), "READY_CHECK_PASSED", json.dumps(e), "dume", "Dum-E", self.n, "x", "x", "Dum-E"))
            self.con.execute("INSERT OR REPLACE INTO ticket_state (ticket, seq, stage, sub_state, work_state, state, since) VALUES (?,?,1,NULL,'active',?,?)", (t, seq, json.dumps({"state": "1", "work": "active", "done_check_failed": False}), self.n))      # the ticket is at stage 1 as the seed left it
            return
        got = ledger.submit(self.con, {"ticket": t, "source": "gh", "source_id": "%s-%d" % (t, self.n), "event": e, "actor": "dume", "role": "Dum-E", "ts": self.n})
        self.assertEqual(got["status"], "accepted", got)

    def ready(self, t, override=None):
        data = {"bodies": {t: BODY}, "ready_hash": override}
        return pp.gather(self.con, t, HEAD, {}, data)["five_hash"]

    def test_ready_is_the_last_hash_before_ready_check_passed(self):
        self.ev("7", {"type": "TICKET_CREATED", "body_hash": "h1"})
        self.ev("7", {"type": "READY_CHECK_PASSED"})
        self.ev("7", {"type": "BODY_CHANGED", "body_hash": "h2"})
        self.assertEqual(self.ready("7"), {"now": self.h_now, "ready": "h1"})

    def test_override_wins(self):
        self.ev("7", {"type": "TICKET_CREATED", "body_hash": "h1"})
        self.ev("7", {"type": "READY_CHECK_PASSED"})
        self.assertEqual(self.ready("7", {"7": "zz"})["ready"], "zz")

    def test_no_ready_check_and_no_override_is_not_checked(self):
        self.ev("7", {"type": "TICKET_CREATED", "body_hash": "h1"})
        self.assertIsNone(self.ready("7")["ready"])
        self.assertIsNone(self.ready("8")["ready"])

    def test_ready_check_without_any_hash_is_not_checked(self):
        self.ev("7", {"type": "TICKET_CREATED"})
        self.ev("7", {"type": "READY_CHECK_PASSED"})
        self.assertIsNone(self.ready("7")["ready"])

    def five(self, t):
        from bifrost import entry_check
        f = {"ticket": t, "head": HEAD, "pickup": {}, "queue_top": t, "depends_on": [], "files": ["a.py"], "busy": [], "claim": {"owners": ["cap"]}, "five_hash": self.ready(t)}
        return [x for x in entry_check.entry_check(f).get("failing", []) if x["check"] == "hash_matches"]

    def test_body_unchanged_since_ready_passes_on_the_hash(self):
        self.ev("7", {"type": "TICKET_CREATED", "body_hash": self.h_now})
        self.ev("7", {"type": "READY_CHECK_PASSED"})
        self.assertEqual(self.five("7"), [])

    def test_body_changed_after_ready_is_a_mismatch(self):
        self.ev("7", {"type": "TICKET_CREATED", "body_hash": "h1"})
        self.ev("7", {"type": "READY_CHECK_PASSED"})
        self.assertEqual(len(self.five("7")), 1)

    # The Ready check (PR #487) records the hash on READY_CHECK_PASSED itself. ready.ready_passed_event is not on this branch, so the event is built by hand in the same shape:
    # {"type": "READY_CHECK_PASSED", "body_hash": five_items_hash(body)}.
    def passed(self, body=BODY):
        return {"type": "READY_CHECK_PASSED", "body_hash": pp.five_items_hash(body)}

    def test_the_hash_on_ready_check_passed_wins_over_an_earlier_one(self):
        self.ev("7", {"type": "TICKET_CREATED", "body_hash": "h0"})
        self.ev("7", {"type": "READY_CHECK_PASSED", "body_hash": "h1"})
        self.assertEqual(self.ready("7")["ready"], "h1")

    def test_the_hash_on_ready_check_passed_wins_when_no_earlier_hash(self):
        self.ev("7", {"type": "TICKET_CREATED"})
        self.ev("7", {"type": "READY_CHECK_PASSED", "body_hash": "h1"})
        self.assertEqual(self.ready("7")["ready"], "h1")

    def test_ready_check_without_a_hash_falls_back_to_the_earlier_hash(self):
        self.ev("7", {"type": "TICKET_CREATED", "body_hash": "h0"})
        self.ev("7", {"type": "READY_CHECK_PASSED"})
        self.assertEqual(self.ready("7")["ready"], "h0")

    def test_a_later_body_change_is_ignored_with_a_recorded_hash(self):
        self.ev("7", {"type": "TICKET_CREATED", "body_hash": "h0"})
        self.ev("7", {"type": "READY_CHECK_PASSED", "body_hash": "h1"})
        self.ev("7", {"type": "BODY_CHANGED", "body_hash": "h2"})
        self.assertEqual(self.ready("7")["ready"], "h1")

    def test_the_last_ready_check_passed_is_the_one_read(self):
        self.ev("7", {"type": "TICKET_CREATED"})
        self.ev("7", {"type": "READY_CHECK_PASSED", "body_hash": "h1"})
        self.ev("7", {"type": "BODY_CHANGED", "body_hash": "h2"})
        self.ev("7", {"type": "READY_CHECK_PASSED", "body_hash": "h3"})
        self.assertEqual(self.ready("7")["ready"], "h3")

    def test_seeded_the_487_way_the_entry_check_passes_the_hash(self):
        self.ev("7", {"type": "TICKET_CREATED"})
        self.ev("7", self.passed())
        self.assertEqual(self.five("7"), [])
        self.ev("7", {"type": "BODY_CHANGED", "body_hash": "h2"})
        self.assertEqual(self.five("7"), [])

    def test_seeded_the_487_way_a_full_run_passes_hash_matches(self):
        self.ev("7", {"type": "TICKET_CREATED"})
        self.ev("7", self.passed())
        f = pp.gather(self.con, "7", HEAD, {}, {"bodies": {"7": BODY}})
        self.assertEqual(f["five_hash"], {"now": self.h_now, "ready": self.h_now})


if __name__ == "__main__":
    unittest.main()
