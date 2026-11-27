"""P9a merged facts: at MERGED the collector's line carries what GitHub said about the merge (PR, merge sha, tree, changed files, who merged, the queue's
draft and its combined run); bifrost/merged.py writes it to the ledger as the MERGED event and reads it back by PR number, with the ticket's stage, hold
state and release (the fields engine/release/cut_snapshot.py and cut_plan.py need). One test per done box of docs/p9a-merged-facts/done.json.
A fact that was not read is null, never a guess and never an empty list. Fixtures only: nothing here reads GitHub."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
MERGED_AT = 1795766400                                                  # 2026-11-27T08:00:00Z, the merge time of the fixture
T0 = MERGED_AT - 3600
HEAD, MERGE, TREE, QHEAD = "a" * 40, "b" * 40, "c" * 40, "d" * 40
QUEUE = {"pr": 2601, "head_sha": QHEAD, "head_ref": "mergify/merge-queue/abc", "tree": TREE, "conclusion": "success",
         "run_url": "https://github.com/insyncalan/clark/actions/runs/77/job/9", "run_id": 77}
FILES = ["src/clark/web/app.js", "tests/test_app.py"]


def merged_item(n=2600, row="1712", facts="given", by="mergify[bot]", merge=MERGE, repo="insyncalan/clark"):
    pr = {"number": n, "title": "Row %s: a change" % row, "state": "closed", "merged": True, "merged_at": "2026-11-27T08:00:00Z", "merge_commit_sha": merge,
          "head": {"sha": HEAD, "ref": "row-%s" % row}, "merged_by": {"login": by} if by else None, "html_url": "https://github.com/insyncalan/clark/pull/%d" % n}
    if facts == "given":
        pr["merge_facts"] = {"tree": TREE, "files": list(FILES), "queue": dict(QUEUE)}
    elif isinstance(facts, dict):
        pr["merge_facts"] = facts
    return {"event": "pull_request", "delivery": "d-%d" % n, "payload": {"action": "closed", "number": n, "pull_request": pr, "sender": {"login": by or "someone"}, "repository": {"full_name": repo}}}


class MergedFacts(unittest.TestCase):
    def setUp(self):
        from bifrost import collector, dume, merged
        self.collector, self.dume, self.merged = collector, dume, merged
        self.dir = tempfile.TemporaryDirectory(prefix="p9am-")
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "ledger.db")
        self.now = T0

    def gateway(self):
        return self.dume.Gateway(self.path, now=lambda: self.now)

    def ticket(self, ticket="1712", stage=4, **body):
        """A ticket the ledger knows, at a stage (the P1 stand-in moves on the stage an envelope names)."""
        gw = self.gateway()
        try:
            self.now += 60
            got = gw.append({"ticket": ticket, "seq": gw.last_seq(ticket) + 1, "source": "engine", "source_id": "%s-%d" % (ticket, self.now),
                             "event": dict(body, kind=body.pop("kind", "TICKET_CREATED")), "stage": stage, "actor": "dume-bot", "role": "Engine", "ts": self.now})
        finally:
            gw.close()
        self.assertEqual(got["status"], "accepted", got)

    def lines(self, *items):
        out = []
        c = self.collector.Collector(out.append, merge_facts=True)
        for item in items:
            c.ingest(item)
        return [x for x in out if x["name"] in ("MERGED", "MERGE_FACTS")]

    def take(self, *items):
        """collector -> envelopes -> queued -> taken in. -> the replay counts."""
        self.now = max(self.now, MERGED_AT) + 60                                 # the ledger refuses an event dated ahead of its clock
        for line in self.lines(*items):
            env = self.merged.envelope(line)
            if env:
                self.dume.queue_out(self.path, env, self.now)
        gw = self.gateway()
        try:
            return gw.replay()
        finally:
            gw.close()

    def test_the_merge_line_of_the_collector_carries_the_merge_facts(self):
        line, said = self.lines(merged_item())
        self.assertEqual((said["name"], said["files"], line["repo"]), ("MERGE_FACTS", FILES, "insyncalan/clark"))
        self.assertEqual((line["pr"], line["merge_sha"], line["tree"], line["files"], line["merged_by"], line["queue"]), (2600, MERGE, TREE, FILES, "mergify[bot]", QUEUE))
        bare, = self.lines(merged_item(facts=None, by=None))                                     # the read gave no tree, no files, no queue facts, no merger
        self.assertEqual((bare["pr"], bare["merge_sha"], bare["tree"], bare["files"], bare["merged_by"], bare["queue"]), (2600, MERGE, None, None, None, None))
        odd = self.lines(merged_item(facts={"tree": "not a sha", "files": "src/clark/x.py", "queue": {"pr": "2601", "head_sha": QHEAD}}))[0]
        self.assertEqual((odd["tree"], odd["files"]), (None, None))                              # a value of the wrong shape is not read, never passed on
        self.assertEqual(odd["queue"], {"pr": None, "head_sha": QHEAD, "head_ref": None, "tree": None, "conclusion": None, "run_url": None, "run_id": None})

    def test_the_merge_is_in_the_ledger_and_read_back_by_pr_number(self):
        self.ticket()
        got = self.take(merged_item())
        self.assertEqual((got["applied"], got["rejected"]), (2, 0), got)                         # the move and what the read said about it
        rows = self.merged.rows(self.path)
        self.assertEqual(rows, {"2600": {"row": "1712", "repo": "insyncalan/clark", "pr": 2600, "merge_sha": MERGE, "files": FILES, "stage": "5", "work": "active", "release": None,
                                         "merged_by": "mergify[bot]", "tree": TREE, "head_sha": HEAD, "queue": QUEUE, "merged_at": "2026-11-27T12:00:00+04:00"}})

    def test_a_fact_not_read_is_null_and_an_empty_list_stays_empty(self):
        self.ticket("1712")
        self.ticket("1713")
        self.take(merged_item(2600, "1712", facts=None), merged_item(2602, "1713", facts={"tree": TREE, "files": []}, merge="e" * 40))
        rows = self.merged.rows(self.path)
        self.assertEqual((rows["2600"]["files"], rows["2600"]["tree"], rows["2600"]["queue"]), (None, None, None))
        self.assertEqual((rows["2602"]["files"], rows["2602"]["tree"], rows["2602"]["queue"]), ([], TREE, None))

    def test_the_same_merge_seen_again_adds_nothing(self):
        self.ticket()
        self.take(merged_item())
        before = self.merged.rows(self.path)
        again = self.take(merged_item(), merged_item())                                          # a new collector (a restart) sees the merge again
        self.assertEqual((again["applied"], again["rejected"], self.merged.rows(self.path)), (0, 0, before), again)

    def test_the_row_says_the_stage_the_hold_and_the_release_of_now(self):
        self.ticket()
        self.take(merged_item())
        self.ticket(kind="HOLD_SET", stage=5, reason="waiting")
        self.assertEqual([(r["stage"], r["work"]) for r in self.merged.rows(self.path).values()], [("5", "hold")])
        self.ticket(kind="HOLD_RELEASED", stage=5)
        self.ticket(kind="RELEASE_PUBLISHED", stage=6)
        self.assertEqual([(r["stage"], r["work"]) for r in self.merged.rows(self.path).values()], [("6", "active")])

    def test_a_merge_with_no_ticket_is_not_written_and_is_said(self):
        item = merged_item(2603, "1714")
        item["payload"]["pull_request"].update(title="a change", head={"sha": HEAD, "ref": "fix-things"})      # nothing names a row
        for line in self.lines(item):
            self.assertIsNone(line["ticket"])
            self.assertIsNone(self.merged.envelope(line))
        self.ticket()
        self.assertEqual(self.merged.rows(self.path), {})

    def test_through_the_state_engine_the_merge_is_the_move_to_merged(self):
        """The engine gate (P1 wiring) decides: MERGED is a row of the transition list from Ready to Merge only."""
        from bifrost import engine_gate
        gw = self.dume.Gateway(self.path, now=lambda: self.now, decide=engine_gate.decide)
        try:
            for ticket, kinds in (("1712", ("TICKET_CREATED", "READY_CHECK_PASSED", "BUILD_ENTRY_CHECKED", "BUILD_EXIT_CHECKED", "QA_PASSED")), ("1713", ("TICKET_CREATED",))):
                for kind in kinds:
                    self.now += 60
                    got = gw.append({"ticket": ticket, "seq": gw.last_seq(ticket) + 1, "source": "engine", "source_id": "%s-%d" % (ticket, self.now),
                                     "event": {"kind": kind, "result": "pass"}, "actor": "dume-bot", "role": "Engine", "ts": self.now})
                    self.assertEqual(got["status"], "accepted", (kind, got))
            self.now = MERGED_AT + 60
            for line in self.lines(merged_item(2600, "1712"), merged_item(2602, "1713", merge="e" * 40)):
                self.assertEqual(self.dume.queue_out(self.path, self.merged.envelope(line), self.now), "queued")
            got = gw.replay()
        finally:
            gw.close()
        self.assertEqual((got["applied"], got["rejected"]), (3, 1), got)                         # 1713 is in the backlog: the engine has no row for its merge
        rows = self.merged.rows(self.path)
        self.assertEqual((sorted(rows), rows["2600"]["stage"], rows["2600"]["work"], rows["2600"]["files"]), (["2600"], "5", "active", FILES))

    def test_a_later_read_adds_what_the_first_did_not_have_and_replaces_nothing(self):
        """Own review: the second read of a merge, with the files, was refused as the same event with other content, and the files were lost for good."""
        self.ticket()
        first = self.take(merged_item(facts=None, by=None))                                      # read at the merge: no files, no tree, no merger
        self.assertEqual((first["applied"], self.merged.rows(self.path)["2600"]["files"]), (1, None))
        second = self.take(merged_item(facts={"tree": TREE, "queue": {"pr": 2601, "head_sha": QHEAD}}))
        third = self.take(merged_item(facts={"tree": "f" * 40, "files": FILES, "queue": dict(QUEUE, head_sha="9" * 40)}, by="someone"))
        self.assertEqual((second["applied"], second["rejected"], third["applied"], third["rejected"]), (1, 0, 1, 0), (second, third))
        row = self.merged.rows(self.path)["2600"]
        self.assertEqual((row["tree"], row["files"], row["merged_by"], row["queue"]), (TREE, FILES, "mergify[bot]", dict(QUEUE, head_sha=QHEAD)))
        con = self.dume.Gateway(self.path, now=lambda: self.now)
        try:
            # the first read named no merger, so its move is by the sender; the second read's move names the bot: the same event with another actor is
            # refused and listed, the first stays. What the second read said (MERGE_FACTS) is its own event and is in the row above.
            self.assertEqual([r[0][:60] for r in con.con.execute("SELECT reason FROM rejected")], ["event id 'github:pr:2600:merged:" + MERGE[:28]])
        finally:
            con.close()

    def test_the_same_pr_number_in_two_repos_is_two_merges(self):
        self.ticket("1712")
        self.ticket("1713")
        self.take(merged_item(2600, "1712"), merged_item(2600, "1713", merge="e" * 40, repo="insyncalan/clark-plan", facts={"files": ["docs/x.md"]}))
        with self.assertRaises(ValueError):
            self.merged.rows(self.path)                                                          # never one row over the other
        clark, plan = self.merged.rows(self.path, "insyncalan/clark"), self.merged.rows(self.path, "insyncalan/clark-plan")
        self.assertEqual([(r["row"], r["merge_sha"], r["files"]) for r in (clark["2600"], plan["2600"])], [("1712", MERGE, FILES), ("1713", "e" * 40, ["docs/x.md"])])
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            codes = (self.merged.main([self.path, "rows"]), self.merged.main([self.path, "rows", "--repo", "insyncalan/clark-plan"]))
        self.assertEqual((codes, json.loads(out.getvalue())), ((2, 0), plan))

    def test_the_release_of_a_row_is_the_one_the_ticket_state_keeps(self):
        from bifrost import seed
        gw = self.dume.Gateway(self.path, now=lambda: self.now, decide=seed.decide)
        try:
            self.now += 60
            got = gw.append({"ticket": "1712", "seq": 1, "source": "engine", "source_id": "seed-1712", "event": {"kind": "TICKET_CREATED", "release": "1.3.14"}, "stage": 4,
                             "actor": "dume-bot", "role": "Engine", "ts": self.now})
        finally:
            gw.close()
        self.assertEqual(got["status"], "accepted", got)
        self.take(merged_item())
        self.assertEqual(self.merged.rows(self.path)["2600"]["release"], "1.3.14")

    def test_a_line_that_cannot_be_written_has_no_envelope(self):
        line, said = self.lines(merged_item())
        self.assertTrue(self.merged.envelope(line) and self.merged.envelope(said))
        for bad in (dict(line, time="2026-11-27T12:00:00"), dict(line, time="2026-11-27"), dict(line, time=None), dict(line, merge_sha=5), dict(line, merge_sha="B" * 40),
                    dict(line, pr=True), dict(line, ticket=" "), dict(line, actor="bob\ud800"), dict(line, name="READY_FOR_QA"), dict(said, tree=None, files=None, queue=None, merged_by=None)):
            self.assertIsNone(self.merged.envelope(bad), bad)
        many = self.merged.envelope(dict(said, files=["src/clark/f%d.py" % i for i in range(3001)]))      # a list too long to be known whole is not read
        self.assertEqual((many["event"]["files"], many["event"]["tree"]), (None, TREE))
        item = merged_item()
        item["payload"]["pull_request"]["merged_by"] = "mergify"                                 # a merger that is not an object: no crash, not read
        self.assertEqual(self.lines(item)[0]["merged_by"], None)
        plain = []
        self.collector.Collector(plain.append).ingest(merged_item())                             # not asked for: the collector's lines are the ones of before
        self.assertEqual([x["name"] for x in plain], ["MERGED"])

    def test_the_command_prints_the_rows_and_says_what_it_cannot_read(self):
        self.ticket()
        self.take(merged_item())
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = self.merged.main([self.path, "rows"])
        self.assertEqual((code, json.loads(out.getvalue())), (0, self.merged.rows(self.path)))
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            codes = (self.merged.main([os.path.join(self.dir.name, "none.db"), "rows"]), self.merged.main([self.path, "other"]), self.merged.main([]))
        self.assertEqual((codes, out.getvalue()), ((2, 2, 2), ""))


if __name__ == "__main__":
    unittest.main()
