"""P10 D6: release and pr of a release.json row come from the events the real writers make, newest wins, and a row with no such event says "not checked" (never a guessed value).
Writers used, not hand-made dicts: the legacy RELEASE_SET / PR_SET bodies (`release`, `pr`; the first from bifrost.cli.plan, the second built by hand: setpr is retired), bifrost.github_lines.envelope of a bifrost.collector.Collector line
(READY_FOR_QA, PR_REVERTED: body.pr), all sent through dume.Gateway.append. Temp files only; no network.
Run: cd engine && python3 -m unittest tests.test_p10_d6_release_pr"""
import datetime
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tower"))

T0 = 1_795_000_000
SHA = "a" * 40
CTX = dict(owner="", release="none", ledger_pr=None, pinned=None, stage=2, disposition=None, size_reason=None, blocked_by="")


class D6(unittest.TestCase):
    def setUp(self):
        from bifrost import cli, collector, dume, github_lines
        import views_build
        self.cli, self.col, self.dume, self.gl, self.vb = cli, collector, dume, github_lines, views_build
        self.tmp = tempfile.TemporaryDirectory(prefix="p10d6-")
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "ledger.db")
        self.keeper = os.path.join(self.tmp.name, "keeper.json")
        self.gw = dume.Gateway(self.db, now=lambda: T0 + 100_000, backup=False, catch_up=False)
        self.addCleanup(self.gw.close)
        self.n, self.t = {}, T0
        self.send("1801", "x1", dict(kind="TICKET_CREATED", title="row one"))
        self.send("1802", "x2", dict(kind="TICKET_CREATED", title="row two"))

    def send(self, ticket, sid, body):
        self.n[ticket] = self.n.get(ticket, 0) + 1
        self.t += 10
        got = self.gw.append({"ticket": ticket, "seq": self.n[ticket], "source": "engine", "source_id": sid, "event": body, "actor": "dume-bot", "role": "Engine", "ts": self.t})
        self.assertEqual(got["status"], "accepted", got)

    def legacy(self, ticket, cmd, value, **o):
        """the body of the legacy event, sent through the gateway (release: what cli.plan writes; setpr is retired in the CLI, so its PR_SET body is built here)"""
        if cmd == "release":
            ev, _ = self.cli.plan(cmd, ticket, ["", "", value], dict(by="head", reason="r", **o), dict(CTX))
        else:
            ev = {"kind": "PR_SET", "pr": int(value), "reason": "r", "by": "head"}
        self.send(ticket, "%s-%s-%s" % (ticket, cmd, self.n.get(ticket, 0)), ev)
        return ev

    def set_pr(self, ticket, n):
        return self.legacy(ticket, "setpr", str(n))

    def collector_pr(self, ticket, pr, head=SHA, action="ready_for_review"):
        when = datetime.datetime.fromtimestamp(T0 + 100_000 - 60, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        out = []
        c = self.col.Collector(out.append)
        c.ingest({"event": "pull_request", "payload": {"action": action, "sender": {"login": "lead-a"}, "pull_request": {
            "number": pr, "title": "Row %s fix" % ticket, "state": "open", "head": {"sha": head, "ref": "row-%s-fix" % ticket}, "updated_at": when, "ready_for_review_at": when, "html_url": "https://example.invalid/%d" % pr}}})
        self.assertEqual(len(out), 1)
        env = self.gl.envelope(out[0])
        self.assertIsNotNone(env)
        self.n[ticket] = self.n.get(ticket, 0) + 1
        got = self.gw.append(dict(env, seq=self.n[ticket]))
        self.assertEqual(got["status"], "accepted", got)

    def row(self, ticket):
        doc = self.vb.build_release(self.db, now=T0 + 1000)
        r = {str(r["id"]): r for rows in doc["rels"].values() for r in rows}[ticket]
        self.assertNotIn("sources", r)                              # a row keeps the old view's fields (the side by side compares them)
        return dict(r, sources=doc["sources"][ticket])

    def test_the_writers_body_shape_is_release_and_pr(self):
        self.assertEqual(self.legacy("1801", "release", "1.4")["release"], "1.4")
        self.assertEqual(self.set_pr("1801", 2100)["pr"], 2100)

    def test_release_and_pr_from_the_legacy_events(self):
        self.legacy("1801", "release", "1.4")
        self.set_pr("1801", 2100)
        r = self.row("1801")
        self.assertEqual((r["release"], r["pr"], r["prs"]), ("1.4", 2100, [2100]))
        self.assertEqual(r["sources"], {"release": "RELEASE_SET", "pr": "PR_SET"})
        self.assertIn("1.4", self.vb.build_release(self.db, now=T0 + 1000)["rels"])

    def test_pr_from_the_collectors_ready_for_qa(self):
        self.collector_pr("1802", 2200)
        r = self.row("1802")
        self.assertEqual((r["pr"], r["sources"]["pr"]), (2200, "READY_FOR_QA"))

    def test_an_older_event_is_superseded_by_the_newer(self):
        self.legacy("1801", "release", "1.3")
        self.legacy("1801", "release", "1.4")
        self.collector_pr("1801", 2300)
        self.set_pr("1801", 2301)
        r = self.row("1801")
        self.assertEqual((r["release"], r["pr"], r["sources"]), ("1.4", 2301, {"release": "RELEASE_SET", "pr": "PR_SET"}))
        self.collector_pr("1801", 2302, head="b" * 40)
        r = self.row("1801")
        self.assertEqual((r["pr"], r["sources"]["pr"]), (2302, "READY_FOR_QA"))

    def test_no_event_means_not_checked_never_a_guess(self):
        r = self.row("1802")
        self.assertEqual((r["release"], r["pr"], r["prs"]), ("", "", []))
        self.assertEqual(r["sources"], {"release": "not checked", "pr": "not checked"})

    def test_an_event_of_another_ticket_does_not_leak(self):
        self.legacy("1801", "release", "1.4")
        self.set_pr("1801", 2100)
        self.assertEqual(self.row("1802")["sources"], {"release": "not checked", "pr": "not checked"})


if __name__ == "__main__":
    unittest.main()
