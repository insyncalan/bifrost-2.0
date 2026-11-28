"""P10-03 (docs/implementation-plan.md :320): the panel shows one line per check, "exactly as today": pass / fail / not checked, the head, the time.

OLD writer of the line. The tower's own panel writer (the live page) is not in this repo and cannot be called from tests (NOT COVERED). The line it showed came from the
collector's check-run line, which is in this repo and needs no live system: bifrost/collector.py:194 Collector._check emits
    dict(name="CI_RESULT", head_sha=<head>, result=_result(conclusion), check=<check run name>, finished_at=dubai(completed_at), ...)
with result from collector.py:56 _result (pass / fail / "not checked"), the head at collector.py:198 and the finish time as a Dubai ISO stamp
(collector.py:34 dubai(): "2026-11-27T02:00:00+04:00"). The design (docs/Bifrost 2.0 Framework Design.md:162) names the shape: one line per check with its own
result, the head it ran on, and the time.
NEW writer: views_build.build_panel (tower/views_build.py:322) -> _lines (:176) -> dume.dubai (bifrost/dume.py:109, "2026-11-27 02:00:00 +04:00"), read from the ledger
through qa.ci_result (bifrost/qa.py:235).

What is compared, from ONE ledger with one check per outcome (pass, fail, not checked), by calling the old writer and the new path on the same three check runs:
exactly one new line per check (none lost, none doubled), the same result word, the same head, the same instant in Dubai (+04:00), token by token on the date, the clock and the offset.
NOT COVERED: the tower panel's own text (not reachable); the date/time separator, which the two writers spell differently ("T" and no space against a space before the offset),
is not pinned as a difference or as the same here: the instant and the +04:00 offset are."""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tower"))

NOW = 1795730300
HEAD = "a" * 40
# (ticket, GitHub check name, conclusion, finish stamp, the QA check it is, the word the line must carry)
RUNS = [
    ("11", "Tests passed", "success", "2026-11-27T02:00:00Z", "ci", "pass"),
    ("12", "Tests passed", "failure", "2026-11-27T02:05:00Z", "ci", "fail"),
    ("13", "macOS 14", "cancelled", "2026-11-27T02:10:00Z", "mac", "not checked"),
]


def tokens(stamp):
    """a Dubai stamp (either spelling) -> (date, clock, offset)"""
    m = re.match(r"^(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d:\d\d) ?([+-]\d\d:\d\d)$", stamp)
    assert m, stamp
    return m.groups()


class PanelLineAsToday(unittest.TestCase):
    def setUp(self):
        from bifrost import collector, dume, qa
        import views_build
        self.qa, self.vb = qa, views_build
        tmp = tempfile.TemporaryDirectory(prefix="p10-03-")
        self.addCleanup(tmp.cleanup)
        self.db = os.path.join(tmp.name, "ledger.db")
        self.old = []                                                   # the OLD writer's line for each run
        col = collector.Collector(self.old.append)
        for t, name, concl, fin, _, _ in RUNS:
            col.ingest({"event": "check_run", "delivery": "d" + t, "payload": {"check_run": {
                "status": "completed", "conclusion": concl, "head_sha": HEAD, "name": name, "id": int(t), "completed_at": fin,
                "pull_requests": [{"number": 100 + int(t)}], "check_suite": {"head_branch": "row-" + t}}}})
        gw = dume.Gateway(self.db, now=lambda: NOW + 86400, backup=False, catch_up=False)
        self.addCleanup(gw.close)
        seq = {}
        for t, *_ in RUNS:
            for env in (
                    {"ticket": t, "source": "engine", "source_id": t + "-c", "event": {"kind": "TICKET_CREATED", "title": "t" + t}, "actor": "dume-bot", "role": "Engine", "ts": NOW, "stage": 0},
                    {"ticket": t, "source": "github", "source_id": t + "-p", "event": {"kind": "PR_OPENED", "pr": 100 + int(t)}, "head": HEAD, "actor": "dume-bot", "role": "Engine", "ts": NOW + 1, "stage": 3}):
                seq[t] = seq.get(t, 0) + 1                              # the ledger numbers events per ticket
                self.assertEqual(gw.append(dict(env, seq=seq[t]))["status"], "accepted")
        for line in self.old:                                           # the real path from the old line to the ledger: qa.ci_result, the gateway
            env = qa.ci_result(line)
            self.assertIsNotNone(env, line)
            t = env["ticket"]
            seq[t] += 1
            self.assertEqual(gw.append(dict(env, seq=seq[t], actor="dume-bot"))["status"], "accepted")
        self.panel = views_build.build_panel(self.db, now=NOW + 86400)["tickets"]

    def test_one_line_per_check_with_the_old_writers_result_head_and_time(self):
        self.assertEqual(len(self.old), 3)
        for (t, _, _, _, check, word), old in zip(RUNS, self.old):
            with self.subTest(ticket=t, outcome=word):
                self.assertEqual(old["result"], word)                  # the old writer's own word: the reference
                ci = self.panel[t]["sections"]["ci"]
                self.assertEqual([x["check"] for x in ci], [check])    # exactly one line for the one check
                new = ci[0]
                self.assertEqual(set(new), {"check", "result", "head", "time"})
                self.assertEqual((new["result"], new["head"]), (old["result"], old["head_sha"]))
                self.assertEqual(tokens(new["time"]), tokens(old["finished_at"]))     # date, clock and +04:00 offset, one by one

    def test_a_check_that_never_ran_is_one_not_checked_line_with_the_head_and_no_time_never_a_pass(self):
        panel = self.vb.build_panel(self.db, now=NOW + 86400, required=("ci", "mac"))["tickets"]
        gates = {x["check"]: x for x in panel["11"]["sections"]["gates"]}
        self.assertEqual(gates["mac"], {"check": "mac", "result": "not checked", "head": HEAD, "time": None})   # the old writer wrote no line for it


if __name__ == "__main__":
    unittest.main()
