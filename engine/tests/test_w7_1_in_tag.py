"""W7-1: the release check. A Merged row whose merge sha is an ancestor of the tag is Released; the rest stay Merged and are listed."""
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from release import in_tag  # noqa: E402

ENV = {"GIT_AUTHOR_NAME": "clark", "GIT_AUTHOR_EMAIL": "clark@users.noreply.github.com",
       "GIT_COMMITTER_NAME": "clark", "GIT_COMMITTER_EMAIL": "clark@users.noreply.github.com"}


class Recorder:
    """a run stub that records every git command and runs nothing"""
    def __init__(self):
        self.calls = []

    def run(self, cmd, **kw):
        self.calls.append(cmd)
        raise AssertionError("git must not run: %r" % (cmd,))


class InTag(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.repo = cls.tmp.name
        env = dict(os.environ, **ENV)

        def git(*a):
            return subprocess.run(["git", "-C", cls.repo, *a], check=True, capture_output=True, text=True, env=env).stdout.strip()
        git("init", "-q")
        shas = []
        for name in "ABC":
            open(os.path.join(cls.repo, name), "w").write(name)
            git("add", name)
            git("commit", "-q", "-m", name)
            shas.append(git("rev-parse", "HEAD"))
            if name == "B":
                git("tag", "v1")
        cls.a, cls.b, cls.c = shas

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def rows(self, *shas):
        return [{"ticket": "T%d" % i, "merge_sha": s} for i, s in enumerate(shas)]

    def test_in_tag_released_after_tag_listed(self):
        r = in_tag.check_tag(self.rows(self.a, self.b, self.c), "v1", self.repo)
        self.assertEqual(r["released"], ["T0", "T1"])
        self.assertEqual(r["not_in_tag"], [{"ticket": "T2", "merge_sha": self.c}])
        self.assertEqual(r["not_checked"], [])

    def test_sha_not_in_repo_is_not_checked(self):
        r = in_tag.check_tag(self.rows("1" * 40), "v1", self.repo)
        self.assertEqual((r["released"], r["not_in_tag"]), ([], []))
        self.assertEqual(r["not_checked"][0]["ticket"], "T0")
        self.assertTrue(r["not_checked"][0]["reason"])

    def test_missing_tag_is_not_checked(self):
        r = in_tag.check_tag(self.rows(self.a), "v9", self.repo)
        self.assertEqual((r["released"], r["not_in_tag"]), ([], []))
        self.assertEqual(len(r["not_checked"]), 1)

    def test_bad_values_never_reach_git(self):
        rec = Recorder()
        for bad in ("", "abc123", "z" * 40, "--all", "HEAD", None, 7):
            r = in_tag.check_tag(self.rows(bad), "v1", self.repo, run=rec)
            self.assertEqual(r["not_checked"][0]["ticket"], "T0", bad)
            self.assertTrue(r["not_checked"][0]["reason"])
            self.assertEqual((r["released"], r["not_in_tag"]), ([], []))
        for tag in ("-x", "", None):
            r = in_tag.check_tag(self.rows(self.a), tag, self.repo, run=rec)
            self.assertEqual(len(r["not_checked"]), 1, tag)
        self.assertEqual(rec.calls, [])

    def test_empty_rows(self):
        self.assertEqual(in_tag.check_tag([], "v1", self.repo),
                         {"released": [], "not_in_tag": [], "not_checked": [], "notes": [], "events": []})

    def test_failed_done_check_in_tag_stays_released_with_note(self):
        r = in_tag.check_tag(self.rows(self.a, self.c), "v1", self.repo, done_check_failed={"T0", "T1"})
        self.assertEqual(r["released"], ["T0"])
        self.assertEqual(r["notes"], [{"ticket": "T0", "note": "merge done-check failed"}])
        self.assertEqual(r["not_in_tag"], [{"ticket": "T1", "merge_sha": self.c}])

    def test_a_released_row_carries_the_tag_into_the_ledger(self):
        import json
        from bifrost import db, ledger
        r = in_tag.check_tag(self.rows(self.a, self.c), "v1", self.repo)
        self.assertEqual(r["events"], [{"type": "RELEASE_CHECK_PASSED", "result": "pass", "tag": "v1"}])
        con = db.migrate(db.connect())
        con.execute("INSERT INTO ticket_state (ticket, seq, stage, sub_state, work_state, state, since) VALUES ('T0', 1, 5, NULL, 'active', ?, 1)",
                    (json.dumps({"state": "5", "work": "active", "done_check_failed": False}),))
        out = ledger.submit(con, {"ticket": "T0", "source": "release", "source_id": "v1:T0", "event": r["events"][0], "actor": "login", "role": "Builder", "ts": 2000}, writer="Builder")
        self.assertEqual(out["status"], "accepted", out)
        self.assertEqual(con.execute("SELECT stage FROM ticket_state WHERE ticket = 'T0'").fetchone()[0], 6)
        body = con.execute("SELECT body FROM event_log WHERE ticket = 'T0' AND kind = 'RELEASE_CHECK_PASSED'").fetchone()[0]
        self.assertEqual(json.loads(body)["tag"], "v1")

    def test_the_drift_check_and_the_shadow_read_that_tag_from_the_ledger(self):
        from bifrost import db, drift, ledger, shadow
        con = db.migrate(db.connect())
        for t in ("T0", "T1"):
            con.execute("INSERT INTO ticket_state (ticket, seq, stage, sub_state, work_state, state, since) VALUES (?, 1, 5, NULL, 'active', ?, 1)",
                        (t, '{"state": "5", "work": "active", "done_check_failed": false}'))
        for t in ("T0", "T1"):
            ev = in_tag.check_tag(self.rows(self.a), "v1", self.repo)["events"][0]
            self.assertEqual(ledger.submit(con, {"ticket": t, "source": "release", "source_id": "v1:" + t, "event": ev, "actor": "login", "role": "Builder", "ts": 2000}, writer="Builder")["status"], "accepted")
        self.assertEqual(drift.ledger_release(con, []), {"T0": "1", "T1": "1"})
        self.assertEqual({t: v["release"] for t, v in shadow.engine_side(con, {})["tickets"].items()}, {"T0": "1", "T1": "1"})
        board = {"T0": {"status": "6 Released", "release": "v1"}, "T1": {"status": "6 Released", "release": "1"}}      # with and without the v: both are the ledger's release
        ok = drift.run_daily(con, board, [], "2026-11-28", 5000)
        self.assertEqual((ok["diffs"], ok["not_checked"]), ([], []))
        board["T1"]["release"] = "v2"
        bad = drift.run_daily(con, board, [], "2026-11-28", 5000)
        self.assertEqual([(d["ticket"], d["kind"], d["ledger"], d["board"]) for d in bad["diffs"]], [("T1", "release_fix", "1", "2")])



if __name__ == "__main__":
    unittest.main()
