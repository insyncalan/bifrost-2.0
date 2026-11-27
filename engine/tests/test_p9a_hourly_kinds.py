"""P9a: every collector line the hourly read can give is handed on as a ledger envelope (the gateway takes only envelopes; a raw line was rejected).
Fixtures only: collector lines made by the collector from webhook-shaped items, a temp ledger, a stub http; no network, no token.
Run: cd engine && python3 -m unittest tests.test_p9a_hourly_kinds"""
import os
import tempfile
import time
import unittest

from bifrost import dume, engine_gate, github_lines, hourly
from bifrost.collector import Collector

NOW = 1_795_780_000
PLAN, REPO = "o/clark-plan", "o/clark"
H, M = "b" * 40, "a" * 40


def z(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def issue(action, n=12, at=NOW - 900, title="Row 12: the thing", body="what to build"):
    return {"event": "issues", "payload": {"action": action, "repository": {"full_name": PLAN}, "sender": {"login": "pm"},
            "issue": {"number": n, "title": title, "body": body, "labels": [{"name": "v1.4"}], "html_url": "https://github.com/o/clark-plan/issues/%s" % n, "created_at": z(at), "updated_at": z(at)}}}


def pr(action, n=7, at=NOW - 600, title="Row 12: the thing", ref="row-12", **more):
    p = dict({"number": n, "title": title, "state": "open", "html_url": "https://github.com/o/clark/pull/%s" % n, "updated_at": z(at), "head": {"sha": H, "ref": ref}, "labels": []}, **more)
    return {"event": "pull_request", "payload": {"action": action, "repository": {"full_name": REPO}, "sender": {"login": "dev"}, "pull_request": p}}


def lines(*items):
    out = []
    c = Collector(out.append, plan_repo=PLAN)
    for i in items:
        c.ingest(i)
    return out


def named(ls, name):
    got = [l for l in ls if l["name"] == name]
    assert len(got) == 1, (name, [l["name"] for l in ls])
    return got[0]


READY = lambda: named(lines(pr("ready_for_review", ready_for_review_at=z(NOW - 600))), "READY_FOR_QA")
CONFLICT = lambda: named(lines(pr(None, mergeable_state="dirty", labels=[{"name": "queue"}])), "MERGE_CONFLICT")
REVERT = lambda: named(lines(pr("opened"), pr("closed", n=9, title="Revert \"Row 12: the thing\"", ref="revert-7-row-12", state="closed", merged=True, merged_at=z(NOW - 300),
                                              merge_commit_sha=M, body="Reverts o/clark#7", merged_by={"login": "dev"})), "PR_REVERTED")
CREATED = lambda: named(lines(issue("opened")), "TICKET_CREATED")
EDITED = lambda: named(lines(issue("edited", at=NOW - 800, body="more to build")), "ISSUE_EDITED")


class TheEnvelopeOfALine(unittest.TestCase):
    def test_each_kind_the_hourly_read_gives_is_an_envelope_the_ledger_takes(self):
        want = {"TICKET_CREATED": "TICKET_CREATED", "ISSUE_EDITED": "ISSUE_EDITED", "READY_FOR_QA": "READY_FOR_QA", "MERGE_CONFLICT": "MERGE_FAILED", "PR_REVERTED": "PR_REVERTED"}
        for make in (CREATED, EDITED, READY, CONFLICT, REVERT):
            line = make()
            env = github_lines.envelope(line)
            self.assertIsNotNone(env, line)
            self.assertEqual(dume.problems(env, numbered=False), [], env)
            self.assertEqual((env["event"]["kind"], env["ticket"], env["source"], env["source_id"], env["role"]), (want[line["name"]], "12", "github", line["source_id"], "GitHub"))
            self.assertEqual(github_lines.envelope(make()), env)                         # the same line again is the same envelope

    def test_what_each_envelope_says(self):
        e = github_lines.envelope(CREATED())
        self.assertEqual((e["event"]["issue"], e["event"]["title"], e["event"]["labels"], e["event"]["body"], e["actor"], "stage" in e, e["ts"]),
                         (12, "Row 12: the thing", ["v1.4"], "what to build", "pm", False, NOW - 900))
        e = github_lines.envelope(EDITED())
        self.assertEqual((e["event"]["body"], e["ts"], "stage" in e), ("more to build", NOW - 800, False))
        e = github_lines.envelope(READY())
        self.assertEqual((e["event"]["pr"], e["event"]["head_sha"], e["head"], "stage" in e), (7, H, H, False))
        e = github_lines.envelope(CONFLICT())
        self.assertEqual((e["event"]["reason"], e["event"]["pr"], e["event"]["head_sha"], e["head"]), ("conflict", 7, H, H))
        e = github_lines.envelope(REVERT())
        self.assertEqual((e["event"]["pr"], e["event"]["revert_pr"], e["event"]["reverted_pr"], e["actor"], e["outside_pipeline"]), (7, 9, 7, "dev", True))

    def test_a_merge_line_is_the_envelope_the_merge_module_makes(self):
        from bifrost import merged
        out = []
        Collector(out.append, plan_repo=PLAN, merge_facts=True).ingest(pr("closed", state="closed", merged=True, merged_at=z(NOW - 300), merge_commit_sha=M, merged_by={"login": "dev"},
                                                                          merge_facts={"tree": "c" * 40, "files": ["a.py"]}))
        self.assertEqual([l["name"] for l in out], ["MERGED", "MERGE_FACTS"])
        for line in out:
            self.assertEqual(github_lines.envelope(line), merged.envelope(line))
            self.assertIsNotNone(github_lines.envelope(line))

    def test_a_line_that_cannot_be_an_event_is_none_and_an_envelope_is_left_as_it_is(self):
        release = lines({"event": "release", "payload": {"action": "published", "sender": {"login": "bot"}, "release": {"tag_name": "v1.4.0", "id": 5, "published_at": z(NOW - 100), "target_commitish": "main"}}})[0]
        self.assertEqual((release["name"], github_lines.envelope(release)), ("RELEASE_PUBLISHED", None))      # a release names no ticket
        self.assertIsNone(github_lines.envelope(dict(READY(), ticket=None)))
        self.assertIsNone(github_lines.envelope(dict(READY(), time="27-11-2026 13:00")))
        self.assertIsNone(github_lines.envelope(dict(READY(), time=None)))
        self.assertIsNone(github_lines.envelope(dict(READY(), source_id=None)))
        self.assertIsNone(github_lines.envelope(dict(READY(), name="SOMETHING_NEW")))
        self.assertIsNone(github_lines.envelope(dict(CONFLICT(), head_sha="not a sha")))
        self.assertIsNone(github_lines.envelope(dict(CREATED(), ticket="12", title="x" * 5, body="\ud800")))
        self.assertIsNone(github_lines.envelope("MERGED"))
        env = github_lines.envelope(READY())
        self.assertEqual(github_lines.handed_on([env, dict(READY(), ticket=None), CREATED()]), [env, dict(READY(), ticket=None), github_lines.envelope(CREATED())])

    def test_an_issue_body_too_long_to_keep_is_null_with_its_length_and_hash(self):
        e = github_lines.envelope(named(lines(issue("opened", body="x" * (github_lines.MAX_BODY + 1))), "TICKET_CREATED"))["event"]
        self.assertEqual((e["body"], e["body_chars"], len(e["body_sha256"])), (None, github_lines.MAX_BODY + 1, 64))
        e = github_lines.envelope(named(lines(issue("opened", body=None)), "TICKET_CREATED"))["event"]
        self.assertEqual((e["body"], e["body_chars"], e["body_sha256"]), (None, None, None))


class FromTheOwnReview(unittest.TestCase):
    def test_a_ticket_created_read_late_leaves_a_ticket_in_work_where_it_is_with_the_hourly_scripts_own_gateway(self):
        with tempfile.TemporaryDirectory() as d:
            gw = dume.Gateway(os.path.join(d, "ledger.db"), now=lambda: NOW)
            try:
                gw.append({"ticket": "12", "seq": 1, "source": "seed", "source_id": "12-seed", "event": {"kind": "SEEDED"}, "actor": "dume-bot", "role": "Engine", "ts": NOW - 3000, "stage": 3})
                before = tuple(gw.con.execute("SELECT stage, since FROM ticket_state WHERE ticket = '12'").fetchone())
                self.assertEqual(gw.take_in(github_lines.envelope(CREATED())), "queued")
                got = gw.replay()
                after = tuple(gw.con.execute("SELECT stage, since FROM ticket_state WHERE ticket = '12'").fetchone())
            finally:
                gw.close()
            self.assertEqual((got["applied"], before, after), (1, (3, NOW - 3000), (3, NOW - 3000)))

    def test_a_new_ticket_starts_in_the_backlog_with_the_hourly_scripts_own_gateway(self):
        with tempfile.TemporaryDirectory() as d:
            gw = dume.Gateway(os.path.join(d, "ledger.db"), now=lambda: NOW)
            try:
                gw.take_in(github_lines.envelope(CREATED()))
                gw.replay()
                self.assertEqual(tuple(gw.con.execute("SELECT stage, since FROM ticket_state WHERE ticket = '12'").fetchone()), (0, NOW - 900))
            finally:
                gw.close()

    def test_a_time_without_its_offset_or_a_date_alone_is_no_event(self):
        self.assertIsNone(github_lines.envelope(dict(READY(), time="2026-11-27T10:00:00")))
        self.assertIsNone(github_lines.envelope(dict(READY(), time="2026-11-27")))
        self.assertIsNotNone(github_lines.envelope(dict(READY(), time="2026-11-27T10:00:00+00:00")))

    def test_a_body_of_exactly_the_most_kept_is_kept_and_odd_labels_actor_and_ticket_are_tidied(self):
        e = github_lines.envelope(dict(CREATED(), body="x" * github_lines.MAX_BODY, labels=["v1.4", None, {"name": "x"}], actor=None, ticket=" 12 "))
        self.assertEqual((len(e["event"]["body"]), e["event"]["body_chars"], e["event"]["labels"], e["actor"], e["ticket"], e["event"]["url"]),
                         (github_lines.MAX_BODY, None, ["v1.4"], "github", "12", "https://github.com/o/clark-plan/issues/12"))

    def test_a_revert_that_names_no_reverted_pr_is_handed_on_with_pr_null(self):
        e = github_lines.envelope(dict(REVERT(), reverted_pr=None))
        self.assertEqual((e["event"]["pr"], e["event"]["reverted_pr"], e["event"]["revert_pr"], e["ticket"]), (None, None, 9, "12"))


class ThroughTheStateEngine(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path, self.now = os.path.join(self.dir.name, "ledger.db"), NOW - 5000

    def run_through(self, before, *made):
        gw = dume.Gateway(self.path, now=lambda: self.now, decide=engine_gate.decide)
        try:
            for kind in before:
                self.now += 60
                got = gw.append({"ticket": "12", "seq": gw.last_seq("12") + 1, "source": "engine", "source_id": "12-%d" % self.now, "event": {"kind": kind, "result": "pass"},
                                 "actor": "dume-bot", "role": "Engine", "ts": self.now})
                self.assertEqual(got["status"], "accepted", (kind, got))
            self.now = NOW
            for line in made:
                self.assertEqual(gw.take_in(github_lines.envelope(line)), "queued", line["name"])
            got = gw.replay()
            row = gw.con.execute("SELECT stage, sub_state, work_state FROM ticket_state WHERE ticket = '12'").fetchone()
            return got, tuple(row) if row else None
        finally:
            gw.close()

    def test_a_new_plan_issue_is_a_ticket_in_the_backlog_and_an_edit_and_a_ready_pr_are_records(self):
        got, row = self.run_through((), CREATED(), EDITED(), READY())
        self.assertEqual((got["applied"], got["rejected"], row), (3, 0, (0, None, "active")), got)

    def test_a_conflict_in_the_queue_is_the_engines_merge_failed_and_only_from_ready_to_merge(self):
        got, row = self.run_through(("TICKET_CREATED", "READY_CHECK_PASSED", "BUILD_ENTRY_CHECKED", "BUILD_EXIT_CHECKED", "QA_PASSED"), CONFLICT())
        self.assertEqual((got["applied"], got["rejected"], row[0], row[1]), (1, 0, 4, "rework"), (got, row))

    def test_a_conflict_on_a_ticket_in_the_backlog_is_refused_by_the_engine_not_lost(self):
        got, row = self.run_through(("TICKET_CREATED",), CONFLICT())
        self.assertEqual((got["applied"], got["rejected"], row), (0, 1, (0, None, "active")), got)

    def test_a_revert_of_a_merged_pr_is_the_engines_move_back_to_build(self):
        merged_line = named(lines(pr("closed", state="closed", merged=True, merged_at=z(NOW - 400), merge_commit_sha="e" * 40, merged_by={"login": "mergify[bot]"})), "MERGED")
        got, row = self.run_through(("TICKET_CREATED", "READY_CHECK_PASSED", "BUILD_ENTRY_CHECKED", "BUILD_EXIT_CHECKED", "QA_PASSED"), merged_line, REVERT())
        self.assertEqual((got["applied"], got["rejected"], row[0]), (2, 0, 2), (got, row))


class Http:
    def __init__(self):
        self.calls = []

    def __call__(self, method, url, headers, data=None):
        self.calls.append((method, url))
        path = url.split("api.github.com", 1)[1]
        if path.endswith("/graphql"):
            return 200, None, {"data": {"user": {"projectV2": {"items": {"nodes": [], "pageInfo": {"hasNextPage": False, "endCursor": None}}}}}}
        if "/events?" in path and path.endswith("page=1"):
            if "/o/clark-plan/" in path:
                return 200, None, [{"id": "2", "type": "IssuesEvent", "created_at": z(NOW - 800), "actor": {"login": "pm"}, "payload": dict(issue("edited", at=NOW - 800)["payload"], repository=None)},
                                   {"id": "1", "type": "IssuesEvent", "created_at": z(NOW - 900), "actor": {"login": "pm"}, "payload": dict(issue("opened")["payload"], repository=None)}]
            return 200, None, [{"id": "3", "type": "PullRequestEvent", "created_at": z(NOW - 600), "actor": {"login": "dev"}, "payload": pr("ready_for_review", ready_for_review_at=z(NOW - 600))["payload"]},
                               {"id": "4", "type": "ReleaseEvent", "created_at": z(NOW - 100), "actor": {"login": "bot"}, "payload": {"action": "published", "release": {"tag_name": "v1.4.0", "id": 5, "published_at": z(NOW - 100)}}}]
        if "/pulls?state=open" in path:
            return 200, None, [dict(pr(None, n=8, title="Row 12: second", labels=[{"name": "queue"}])["payload"]["pull_request"])]
        if path.endswith("/pulls/8"):
            return 200, None, dict(pr(None, n=8, title="Row 12: second", mergeable_state="dirty", labels=[{"name": "queue"}])["payload"]["pull_request"])
        return 200, None, []


class TheHourlyRun(unittest.TestCase):
    def test_one_hourly_run_puts_the_tickets_events_in_the_ledger_and_says_what_it_could_not(self):
        with tempfile.TemporaryDirectory() as d:
            p = {k: os.path.join(d, k) for k in ("ledger", "drift", "shadow", "state")}
            args = ["--ledger", p["ledger"], "--drift-log", p["drift"], "--shadow", p["shadow"], "--state", p["state"], "--repos", REPO + "," + PLAN, "--owner", "o"]
            self.assertEqual(hourly.main(args, http=Http(), env={"BIFROST_GH_TOKEN": "tok"}, now=lambda: NOW), 0)
            gw = dume.Gateway(p["ledger"], now=lambda: NOW)
            try:
                took = gw.replay()
                kinds = [r[0] for r in gw.con.execute("SELECT kind FROM event_log WHERE ticket = '12' ORDER BY seq")]
                refused = gw.con.execute("SELECT COUNT(*) FROM rejected").fetchone()[0]
            finally:
                gw.close()
            self.assertEqual(kinds, ["TICKET_CREATED", "ISSUE_EDITED", "READY_FOR_QA", "MERGE_FAILED"], took)
            self.assertEqual((took["applied"], took["rejected"], refused), (4, 0, 1))        # the one refused line is the release: it names no ticket, and it is on record


if __name__ == "__main__":
    unittest.main()
