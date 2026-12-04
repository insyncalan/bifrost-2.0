"""P0 intake (ticket 1795, plan C1, goal G11): every event type in transitions.json has a writer or is marked human-only; a queued PR gives MERGE_QUEUED; a failed merge gives
MERGE_FAILED; a PR with no row-N in branch or title still maps to its ticket through its plan-issue link or its body; a release check result is taken in; what the feed cannot place
is kept in the run log and counted. Pure: a recorded stream, a fake events.list, a temp ledger."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import db, feed  # noqa: E402
from bifrost import collector  # noqa: E402
from bifrost.collector import Collector  # noqa: E402
from release.in_tag import check_tag  # noqa: E402
from test_w9_4e_feed import Fake, S0, ev  # noqa: E402

PLAN = "org/plan"
H, M = "%040x" % 7, "%040x" % 8


def pr(n=11, branch="row-7", title="t", body=None, labels=(), author="insyncalan", **more):
    return dict(number=n, title=title, body=body, head=dict(sha=H, ref=branch), user={"login": author}, html_url="https://x/pull/%d" % n, updated_at="2026-11-28T09:00:00Z",
                labels=[{"name": x} for x in labels], **more)


def pr_item(action, who="builder", label=None, **kw):
    p = {"action": action, "sender": {"login": who}, "pull_request": pr(**kw)}
    if label:
        p["label"] = {"name": label}
    return {"event": "pull_request", "delivery": "d", "payload": p}


def merged_item(**kw):
    return pr_item("closed", who="mergify[bot]", merged=True, merged_by={"login": "mergify[bot]"}, merge_commit_sha=M, merged_at="2026-11-28T10:00:00Z", **kw)


def check_item(name, conclusion, who, prs=(11,)):
    return {"event": "check_run", "delivery": "c", "payload": {"sender": {"login": who}, "check_run": {
        "id": 501, "name": name, "status": "completed", "conclusion": conclusion, "head_sha": H, "completed_at": "2026-11-28T09:30:00Z",
        "pull_requests": [{"number": n} for n in prs], "html_url": "https://x/run/501"}}}


def names(events):
    return [e["name"] for e in events]


class Coverage(unittest.TestCase):
    def test_every_event_type_has_a_writer_or_is_human_only(self):
        self.assertEqual(sorted(set(feed.LIST) - set(feed.WRITER)), [])      # AP1: 0 event types with neither
        self.assertEqual(sorted(set(feed.WRITER) - set(feed.LIST)), [])      # no stale name
        self.assertLessEqual(set(feed.WRITER.values()), {"feed", "engine", "human"})
        # what the feed claims to write, the Collector really makes from a recorded stream
        c = Collector(plan_repo=PLAN)
        made = set()
        for item in (pr_item("labeled", label="queue"), check_item("Queue: Embarked in merge queue", "failure", "mergify[bot]"), merged_item(),
                     {"event": "release_check", "delivery": "r", "payload": {"tag": "v1", "ticket": "7", "result": "pass", "sender": {"login": "x"}, "checked_at": "2026-11-28T13:00:00Z"}},
                     {"event": "release_check", "delivery": "r", "payload": {"tag": "v1", "ticket": "8", "result": "fail", "sender": {"login": "x"}, "checked_at": "2026-11-28T13:00:00Z"}},
                     {"event": "issues", "delivery": "i", "payload": {"action": "opened", "repository": {"full_name": PLAN}, "sender": {"login": "lead"},
                                                                       "issue": {"number": 7, "html_url": "https://x/7", "created_at": "2026-11-28T08:00:00Z"}}},
                     {"event": "push", "delivery": "p", "payload": {"ref": "refs/heads/row-7-x", "before": H, "after": M, "sender": {"login": "b"}, "repository": {"pushed_at": 1795000000}}},
                     {"event": "release", "delivery": "l", "payload": {"action": "published", "sender": {"login": "github-actions[bot]"}, "release": {
                         "id": 9, "tag_name": "v1", "target_commitish": M, "published_at": "2026-11-28T13:00:00Z"}}},
                     pr_item("closed", n=12, merged=True, merged_by={"login": "m"}, merge_commit_sha="%040x" % 9, merged_at="2026-11-28T10:00:00Z", branch="revert-11-x", title="Revert t", body="Reverts #11")):
            made |= set(names(c.ingest(item)))
        self.assertEqual(sorted(made & set(feed.LIST)), sorted(n for n, w in feed.WRITER.items() if w == "feed" and n != "BODY_CHANGED_IN_FLIGHT" and n != "BODY_CHANGED"))


class Merge(unittest.TestCase):
    def test_a_queued_pr_makes_merge_queued(self):
        c = Collector(plan_repo=PLAN)
        got = c.ingest(pr_item("labeled", label="queue"))
        self.assertEqual((names(got), got[0]["ticket"], got[0]["head_sha"], got[0]["actor"]), (["MERGE_QUEUED"], "7", H, "builder"))
        self.assertEqual(c.ingest(pr_item("labeled", label="queue")), [])      # the same head twice is one event
        self.assertEqual(c.ingest(pr_item("labeled", label="bug", labels=("bug",))), [])      # another label is not a queue
        self.assertEqual(c.ingest(pr_item("unlabeled", label="queue")), [])

    def test_a_failed_merge_makes_merge_failed(self):
        c = Collector(plan_repo=PLAN)
        c.ingest(pr_item("labeled", label="queue"))
        got = c.ingest(check_item("Queue: Embarked in merge queue", "failure", "mergify[bot]"))
        self.assertEqual((names(got), got[0]["ticket"], got[0]["head_sha"], got[0]["result"]), (["MERGE_FAILED"], "7", H, "fail"))
        self.assertEqual(c.ingest(check_item("Queue: Embarked in merge queue", "failure", "mergify[bot]")), [])      # the same run twice is one event
        self.assertEqual(names(Collector(plan_repo=PLAN).ingest(check_item("engine", "failure", "github-actions[bot]"))), ["CI_RESULT"])      # an ordinary red check stays a CI fact
        self.assertEqual(names(Collector(plan_repo=PLAN).ingest(check_item("Queue: Embarked in merge queue", "success", "mergify[bot]"))), [])      # a green queue check is neither MERGE_FAILED nor a CI fact


class Ticket(unittest.TestCase):
    def merged(self, **kw):
        c = Collector(plan_repo=PLAN)
        return c.ingest(merged_item(**kw))[0], c

    def test_a_pr_with_no_row_n_still_has_its_ticket(self):
        e, c = self.merged(branch="feature-y", title="plain title", body="Closes org/plan#42")
        self.assertEqual((e["name"], e["ticket"]), ("MERGED", "42"))      # the plan issue link
        e, _ = self.merged(branch="feature-y", title="plain title", body="see https://github.com/org/plan/issues/43 for the ticket")
        self.assertEqual(e["ticket"], "43")
        e, c = self.merged(branch="feature-y", title="plain title", body="What changed\nRow 44, PR 1 of 3")      # the row named in the body
        self.assertEqual((e["ticket"], c.pr_row), (None, {}))      # a row named only in the body does not attribute
        e, _ = self.merged(branch="row-7", title="plain", body="Closes org/plan#42")
        self.assertEqual(e["ticket"], "7")      # the branch still wins
        e, _ = self.merged(branch="feature-y", title="plain", body="after #2591 and org/other#5")      # a bare #N is a PR, another repo is not the plan: never guessed
        self.assertIsNone(e["ticket"])


class Release(unittest.TestCase):
    def item(self, ticket, result, tag="v1"):
        return {"event": "release_check", "delivery": "r", "payload": {"tag": tag, "ticket": ticket, "result": result, "sender": {"login": "release-script"}, "checked_at": "2026-11-28T13:00:00Z"}}

    def test_a_release_check_is_taken_in(self):
        c = Collector(plan_repo=PLAN)
        a, b = c.ingest(self.item("7", "pass"))[0], c.ingest(self.item("8", "fail"))[0]
        self.assertEqual((a["name"], a["ticket"], a["result"], a["tag"], a["evidence"]), ("RELEASE_CHECK_PASSED", "7", "pass", "v1", "v1"))
        self.assertEqual((b["name"], b["ticket"], b["result"], b["tag"]), ("RELEASE_CHECK_FAILED", "8", "fail", "v1"))
        self.assertEqual(c.ingest(self.item("7", "pass")), [])      # the same result twice is one event
        self.assertEqual(c.ingest(self.item("9", "not checked")), [])
        self.assertEqual(c.dropped, [("release_check", "not checked")])      # counted, not an event
        envs = [feed.envelope(e) for e in (a, b)]
        self.assertEqual([(x["ticket"], x["event"]["type"], x["event"]["tag"]) for x in envs], [("7", "RELEASE_CHECK_PASSED", "v1"), ("8", "RELEASE_CHECK_FAILED", "v1")])

    def test_release_items_come_from_the_in_tag_check(self):
        class R:      # git says: first sha in the tag, second not, third unreadable
            codes = iter((0, 1, 128))

            @staticmethod
            def run(*a, **k):
                return type("P", (), {"returncode": next(R.codes)})
        s = lambda n: "%040x" % n
        out = check_tag([{"ticket": "7", "merge_sha": s(1)}, {"ticket": "8", "merge_sha": s(2)}, {"ticket": "9", "merge_sha": s(3)}], "v1", "/x", run=R)
        got = Collector(plan_repo=PLAN)
        events = [e for it in collector.release_items(out, "v1", "release-script", "2026-11-28T13:00:00Z") for e in got.ingest(it)]
        self.assertEqual([(e["name"], e["ticket"]) for e in events], [("RELEASE_CHECK_PASSED", "7"), ("RELEASE_CHECK_FAILED", "8")])
        self.assertEqual(got.dropped, [("release_check", "not checked")])


class Dropped(unittest.TestCase):
    def test_an_unplaced_event_is_counted(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        con = db.migrate(db.connect(os.path.join(t.name, "l.db")))
        merge = ev(104, "PullRequestEvent", {"action": "closed", "pull_request": pr(branch="feature-y", title="plain", merged=True, merged_by={"login": "mergify[bot]"},
                                                                                     merge_commit_sha=M, merged_at="2026-11-28T10:00:00Z")}, who="mergify[bot]")
        fake, st = Fake([merge]), dict(S0)
        c = feed.run_once(con, fake, PLAN, st, 5000)
        self.assertEqual((c["unplaced"], c["inbox"], c["accepted"], c["rejected"]), (1, 0, 0, 0))      # AP6: 1 count, nothing sent, nothing silent
        self.assertEqual([(u["name"], u["head_sha"], u["actor"], u["evidence"]) for u in c["unplaced_log"]], [("MERGED", H, "mergify[bot]", M)])
        self.assertTrue(c["unplaced_log"][0]["time"] and c["unplaced_log"][0]["event_id"])
        self.assertIn("unplaced=1", feed.line(c))
        self.assertEqual(con.execute("SELECT COUNT(*) FROM rejected").fetchone()[0], 0)
        again = feed.run_once(con, fake, PLAN, st, 5000)
        self.assertEqual((again["poll"], again["unplaced"]), ("unchanged", 0))      # the same poll again counts it once


if __name__ == "__main__":
    unittest.main()
