"""W8-1: the ticket panel is the event list of the ticket: one row per ledger event (event, head, result, time Dubai), in ledger order."""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import db, panel  # noqa: E402

HEAD = "a" * 40
DUBAI = "28-11-2026 10:00"


def add(con, ticket, kind, head=None, result=None, time_dubai=DUBAI, body=None):
    """One event_log row, written the way the ledger table takes it (the next seq of the ticket)."""
    seq = con.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM event_log WHERE ticket = ?", (ticket,)).fetchone()[0]
    con.execute(
        "INSERT INTO event_log (ticket, seq, event_id, source, source_id, kind, body, head, actor, role, ts, time_dubai, result, content_sha, writer) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (ticket, seq, f"t:{ticket}-{seq}", "t", f"{ticket}-{seq}", kind, json.dumps(body or {}), head, "bot", "CI", 1_795_000_000 + seq, time_dubai, result, "x", "Dum-E"))


class Panel(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())

    def test_a_four_event_ticket_shows_exactly_those_four_rows_in_order(self):
        add(self.con, "7", "TICKET_CREATED", time_dubai="28-11-2026 09:01")
        add(self.con, "7", "PR_OPENED", head=HEAD, time_dubai="28-11-2026 09:02")
        add(self.con, "7", "CI_RESULT", head=HEAD, result="fail", time_dubai="28-11-2026 09:03")
        add(self.con, "7", "CI_RESULT", head=HEAD, result="pass", time_dubai="28-11-2026 09:04")
        add(self.con, "8", "TICKET_CREATED")
        rows = panel.ticket_panel(self.con, "7")
        self.assertEqual([(r["event"], r["head"], r["result"], r["time"]) for r in rows], [
            ("TICKET_CREATED", None, None, "28-11-2026 09:01"), ("PR_OPENED", HEAD, None, "28-11-2026 09:02"),
            ("CI_RESULT", HEAD, "fail", "28-11-2026 09:03"), ("CI_RESULT", HEAD, "pass", "28-11-2026 09:04")])

    def test_no_events_same_time_and_a_malformed_event(self):
        self.assertEqual(panel.ticket_panel(self.con, "404"), "no events")
        self.assertEqual(panel.build_events([]), "no events")
        add(self.con, "9", "B_SECOND_NAME_FIRST")
        add(self.con, "9", "A_FIRST_NAME_SECOND")
        self.assertEqual([r["event"] for r in panel.ticket_panel(self.con, "9")], ["B_SECOND_NAME_FIRST", "A_FIRST_NAME_SECOND"])   # same time: ledger order
        bad = panel.build_events([None, "x", {"kind": None}, {"kind": "MERGED", "head": HEAD, "result": "pass", "time_dubai": DUBAI}])
        self.assertEqual([r["event"] for r in bad], ["not checked"] * 3 + ["MERGED"])
        self.assertTrue(all(r["result"] == "not checked" for r in bad[:3]))

    def test_a_path_is_read_only_creates_nothing_and_changes_nothing(self):
        sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
        nc = [dict(event="not checked", head=None, result="not checked", time=None)]
        with tempfile.TemporaryDirectory() as tmp:
            missing = os.path.join(tmp, "none.db")
            self.assertEqual(panel.ticket_panel(missing, "7"), nc)
            self.assertFalse(os.path.exists(missing))                      # (a) nothing created
            odd = os.path.join(tmp, "a b#c?d%e")                           # (c) space, #, ?, % in the directory name
            os.mkdir(odd)
            ledger = os.path.join(odd, "ledger.db")
            con = db.migrate(db.connect(ledger))
            add(con, "7", "PR_OPENED", head=HEAD)
            con.close()
            before = sha(ledger)
            self.assertEqual([(r["event"], r["head"]) for r in panel.ticket_panel(ledger, "7")], [("PR_OPENED", HEAD)])   # (b)
            self.assertEqual(sha(ledger), before)
            junk = os.path.join(tmp, "junk.db")                            # (d) not a database
            Path(junk).write_text("this is not an sqlite file, just text\n" * 20)
            before = sha(junk)
            self.assertEqual(panel.ticket_panel(junk, "7"), nc)
            self.assertEqual(sha(junk), before)


if __name__ == "__main__":
    unittest.main()
