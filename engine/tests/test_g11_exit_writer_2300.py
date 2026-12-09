"""Row 2300 (bifrost-2.0): the READY_FOR_QA writer for the exit tick, stage 2 to 3 (feed run log, exit-facts, bodies).
Fakes only: kvfake_merge bucket under the real KVLedger, temp files, an injected runner and body reader. No live KV, GitHub, Dum-E or tower."""
import json
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from tests import kvfake_merge as fk  # noqa: E402
import exit_facts  # noqa: E402
import exit_facts_run  # noqa: E402

BIFROST = "insyncalan/bifrost-2.0"
H = "b" * 40
BODY = "Row 2300\nDoD-1 | the writer | engine/tests/test_g11_exit_writer_2300.py::Writer::test_a"
URL = "https://github.com/insyncalan/bifrost-2.0/pull/7"
LOCK = "exit-facts-run.lock"      # made even when dry: pinned by test_defect_2139.py (not changed here)
ROWS = {t: {"stage": 2, "stage_numbering": 2, "gh_state": {"head_sha": H}, "builder": "parker"} for t in ("2300", "2301", "2302", "2303")}


def gh(ticket):
    return {ticket: {"ticket": ticket, "pr": 7, "head_sha": H, "head8": H[:8], "read_at": "2026-12-08T21:00:00+04:00", "repo": BIFROST,
                     "approvals": {"pr": 7, "sha": H, "tests": "pass", "scan": "pass", "read_approve_head": "not checked"}}}


def trig(ticket, actor="builder-login", time="2026-12-08T21:00:00+04:00"):
    return {"name": "READY_FOR_QA", "ticket": ticket, "head_sha": H, "actor": actor, "time": time, "evidence": URL, "event_id": "github:pr:7:ready:%s:t" % H}


def snapshot(d):
    """{relative path: (size, mtime_ns)} of every file under d, the lock file left out"""
    got = {}
    for root, _dirs, files in os.walk(d):
        for n in files:
            p = os.path.join(root, n)
            if n != LOCK:
                st = os.stat(p)
                got[os.path.relpath(p, d)] = (st.st_size, st.st_mtime_ns)
    return got


class Writer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.gh = os.path.join(self.d, "gh-facts")
        os.mkdir(self.gh)
        for t in ROWS:
            with open(os.path.join(self.gh, "%s-%s.json" % (t, H[:8])), "w") as fh:
                json.dump(gh(t), fh)
        self.runlog = os.path.join(self.d, "feed-runs.jsonl")
        self.bodyof = {"2300": BODY, "2301": BODY, "2302": None, "2303": BODY}
        self.calls = []

    def write_runlog(self, entries):
        with open(self.runlog, "w") as fh:
            fh.write(json.dumps({"trigger_log": entries}) + "\n")

    def read_body(self, t):
        if self.bodyof.get(t) is None:
            raise ValueError("no document")
        return self.bodyof[t]

    def runner(self, argv, timeout, env):
        self.calls.append(argv)
        if os.path.basename(argv[1]) == "gh_facts_collect.py":
            return 0, ""
        lines = []
        rc = exit_facts.main(argv[2:], out=lines.append, changed_reader=lambda head: ["tests/test_g11_exit_writer_2300.py::test_a"], kv_opener=lambda by: fk.kvl(ROWS))
        return rc, "\n".join(lines)

    def go(self, *extra):
        lines = []
        rc = exit_facts_run.main(["--state-dir", self.d, "--runlog", self.runlog, "--kv", *extra], run=self.runner, out=lines.append, read_body=self.read_body)
        return rc, "\n".join(lines)

    def facts(self):
        with open(os.path.join(self.d, "exit-facts.json")) as fh:
            return json.load(fh)

    # AP1: one state dir, the three files (PIN: bodies file is exit-bodies.json, the consumer exit_facts --state-bodies reads that name; Wanda 21:31, the ticket text said bodies.json, it is exit-bodies.json)
    def test_one_state_dir_holds_the_three_files_by_exact_name(self):
        self.write_runlog([trig("2300")])
        rc, text = self.go("--apply")
        names = sorted(n for n in os.listdir(self.d) if os.path.isfile(os.path.join(self.d, n)) and n != LOCK)
        self.assertEqual(names, ["exit-bodies.json", "exit-facts.json", "feed-runs.jsonl"], text)
        with open(os.path.join(self.d, "exit-bodies.json")) as fh:
            self.assertEqual(json.load(fh)["bodies"]["2300"], BODY)
        with open(exit_facts.__file__) as fh:
            self.assertIn("exit-bodies.json", fh.read())      # the consumer reads the same name

    # AP7b: a dry run with no DIR/exit-bodies.json says so, names the file and says how to make it (--apply is typed by a person)
    def test_a_dry_run_without_the_bodies_file_names_it_and_the_apply_step(self):
        self.write_runlog([trig("2300")])
        rc, text = self.go()
        self.assertEqual(rc, 2, text)
        self.assertIn("NOT CHECKED: %s does not exist: a dry run never writes it, make it once with --apply (typed by a person) or give --bodies FILE" % os.path.join(self.d, "exit-bodies.json"), text)
        self.assertNotIn("a source could not be read (FileNotFoundError)", text)      # exit_facts names the missing file too
        self.assertIn("NOT CHECKED: the bodies file %s does not exist, nothing written" % os.path.join(self.d, "exit-bodies.json"), text)

    # AP7c: a body that cannot be read says why when the reader's own ValueError text is the reason (fixed strings of the reader, never body content)
    def test_a_body_not_read_names_the_reason_of_a_value_error(self):
        self.write_runlog([trig("2300"), trig("2302")])
        rc, text = self.go("--apply")
        self.assertIn("NOT CHECKED: 2302: ticket body not read (ValueError: no document)", text)

    def test_a_body_not_read_with_another_error_keeps_the_type_only(self):
        self.write_runlog([trig("2300")])

        def boom(t):
            raise OSError("secret path /x")
        lines = []
        exit_facts_run.main(["--state-dir", self.d, "--runlog", self.runlog, "--kv", "--apply"], run=self.runner, out=lines.append, read_body=boom)
        text = "\n".join(lines)
        self.assertIn("ticket body not read (OSError)", text)
        self.assertNotIn("secret path", text)

    # AP6 input (Jarvis 22:50): a SCRATCH sqlite ledger with ONE stage 2 row plus a run log line with its READY_FOR_QA gives a facts file through --db, the live KV never read
    def test_a_scratch_ledger_with_a_stage_2_row_and_a_ready_for_qa_line_gives_facts_with_db(self):
        import sqlite3
        from bifrost import db, ledger
        dbp = os.path.join(self.d, "LEDGER2300b.db")
        con = db.migrate(db.connect(dbp))
        con.execute("INSERT INTO ticket_state (ticket, seq, stage, sub_state, work_state, state, since) VALUES ('2300', 1, 2, NULL, 'active', '{}', 1)")
        ledger.outbox_put(con, "2300", "BOARD_SET", {"field": "team", "value": "parker"}, "BOARD_SET:2300:team:parker", 5)
        con.commit()
        con.close()
        self.write_runlog([trig("2300")])
        lines = []
        rc = exit_facts_run.main(["--state-dir", self.d, "--runlog", self.runlog, "--db", dbp, "--apply"], run=self.runner, out=lines.append, read_body=self.read_body)
        self.assertEqual(rc, 0, lines)
        got = self.facts()
        self.assertEqual(sorted(got), ["2300"])
        self.assertEqual((got["2300"]["head"], got["2300"]["ready_for_qa"]["actor"]), (H, "builder-login"))
        self.assertNotIn("--kv", self.calls[-1])
        self.assertIn(dbp, self.calls[-1])
        self.assertEqual(sqlite3.connect(dbp).execute("SELECT stage FROM ticket_state WHERE ticket='2300'").fetchone()[0], 2)      # the ledger file is read only: still stage 2

    # AP2: a dry run writes 0 data files and changes 0 (the lock is allowed, Wanda 21:31; test_defect_2139.py:144 pins it)
    def test_a_dry_run_writes_no_file(self):
        self.write_runlog([trig("2300")])
        before = snapshot(self.d)
        rc, text = self.go()
        self.assertEqual(snapshot(self.d), before, text)
        self.assertEqual(sorted(os.listdir(self.d)), sorted(["gh-facts", LOCK, "feed-runs.jsonl"]))
        self.assertEqual([n for n in os.listdir(self.d) if n.endswith(".tmp") or n.startswith(".exit_facts")], [])

    # AP3: --kv rows from the fake KV, signal from the run log, file only with --apply
    def test_the_kv_path_writes_facts_only_with_apply(self):
        self.write_runlog([trig("2300")])
        rc, text = self.go()
        self.assertFalse(os.path.exists(os.path.join(self.d, "exit-facts.json")))
        self.assertIn("written=-", text)
        self.assertIn("--kv", self.calls[-1])
        self.go("--apply")
        got = self.facts()
        self.assertEqual(sorted(got), ["2300"])
        self.assertEqual((got["2300"]["head"], got["2300"]["ready_for_qa"]["actor"]), (H, "builder-login"))
        self.assertEqual(got["2300"]["pre_ci"], {"head": H, "result": "pass"})

    # AP4: no signal, no body, bad actor or time: NOT CHECKED with the reason, left out, rc 2
    def test_a_missing_signal_body_or_actor_time_is_not_checked_rc_2(self):
        self.write_runlog([trig("2300"), trig("2302"), trig("2303", actor="", time=None)])      # 2301: no entry; 2302: no body
        for extra in (("--apply",), ()):      # apply first: a dry run reads the bodies file the apply run wrote
            rc, text = self.go(*extra)
            self.assertEqual(rc, 2, text)
            self.assertRegex(text, r"NOT CHECKED: 2301: no READY_FOR_QA event")
            self.assertRegex(text, r"NOT CHECKED: 2302: .*(no ticket body|body not read)")
            self.assertRegex(text, r"NOT CHECKED: 2303: .*actor and time as text")
        self.assertEqual(sorted(self.facts()), ["2300"])
        self.write_runlog([trig("2300", time=12345)])
        rc, text = self.go("--apply")
        self.assertEqual(rc, 2, text)
        self.assertRegex(text, r"NOT CHECKED: 2300: .*actor and time as text")
        self.assertEqual(self.facts(), {})

    # AP5: the docstring names the writer and tells the truth about --kv
    def test_the_exit_facts_run_docstring_names_the_writer(self):
        doc = exit_facts_run.__doc__
        self.assertNotRegex(doc, r"is NOT made here")
        self.assertNotRegex(doc, r"it has no --kv|exit_facts has no --kv|exit_facts has no KV mode")
        self.assertIn("tools/feed_events.py --run-log FILE", doc)
        self.assertRegex(doc, r"\(--db FILE \| --kv\)")
        limit = "\n".join(l for l in doc.splitlines() if l.startswith("LIMIT"))
        self.assertTrue(limit)
        self.assertRegex(limit, r"(?i)feed_events\.py --run-log")      # the LIMIT line names the writer too
        self.assertNotRegex(limit, r"(?i)no KV mode|has no --kv")
        self.assertRegex(limit, r"(?i)live KV")


if __name__ == "__main__":
    unittest.main()
