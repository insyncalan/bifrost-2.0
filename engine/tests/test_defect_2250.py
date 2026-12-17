"""Row 2250: who writes gh_state on a row linked to a MERGED PR, and the writer that was missing.

AP1 (writer answer, origin/main 4a2c30fc): the only writer is engine/bifrost/gh_state_writer.py write_gh_state (:184), reached by tools/gh_state_write.py (main :43, lines :15); its facts come from tools/gh_facts_collect.py (OPEN PRs only); no cron calls it; tools/pr_link_merged.py:277 writes only the row pr (pr_set.kv_writer). For a merged-linked row nothing wrote gh_state, so tools/merged_to_5.py:171 refused 'the row pr is not the gh_state pr None'. The new tools/merged_gh_state.py writes it through write_gh_state.
LIMIT: the merged feed has no check runs; merged_to_5.py:188-195 needs Tests and Scan on the row, so a 2 to 5 move needs a feed entry with checks (tested below) or another writer of the row checks.
Fake bucket under the real KVLedger and the tower-ref guard (tests/kvfake_merge.py); no live KV, no GitHub."""
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import gh_state_writer  # noqa: E402
from tests import kvfake_merge as fk  # noqa: E402
from tests.test_defect_2198 import HEAD, MSHA, feed_of, rec  # noqa: E402
import merged_gh_state as mg  # noqa: E402
import merged_to_5 as m5  # noqa: E402

LINKED = dict(row=1, stage=4, pr=7, title="t", owner="o", stage_numbering=2)
OTHER = "d" * 40


def srow(**k):
    return dict(LINKED, **k)


FAKE_RUNS = [["Bifrost CI", "success", 1], ["Scan", "success", 2]]


def fake_reader(runs=FAKE_RUNS, why="no checks"):
    """injected read-only checks reader (no Dum-E, no gh): reader(head) -> (runs, None) | (None, why); records the heads it was asked for"""
    seen = []

    def read(head):
        seen.append(head)
        return ([list(r) for r in runs], None) if runs is not None else (None, why)
    read.seen = seen
    return read


def tool_rows(rows, prs, apply=False, reader="default"):
    k = fk.kvl(rows)
    feed, _wf = m5.feed_to_prs(feed_of(prs))
    lines, nc, w = mg.run(k, {t: k.bucket.row(t) for t in rows}, feed, apply=apply, reader=fake_reader() if reader == "default" else reader)
    return k, lines, nc, w


class Defect2250(unittest.TestCase):
    def test_the_gh_state_writer_is_named(self):
        """AP1 by symbols, not line numbers"""
        def text(*parts):
            with open(os.path.join(ROOT, *parts)) as f:
                return f.read()
        self.assertIn("\ndef write_gh_state(", text("engine", "bifrost", "gh_state_writer.py"))
        wr = text("tools", "gh_state_write.py")
        self.assertIn("\ndef lines(", wr)
        self.assertIn("\ndef main(", wr)
        self.assertIn("pr_set.kv_writer", text("tools", "pr_link_merged.py"))
        self.assertNotIn("write_gh_state", text("tools", "pr_link_merged.py"))      # the linker writes only the row pr
        callers = []
        for f in os.listdir(os.path.join(ROOT, "tools")):
            if f.endswith(".py") and "write_gh_state" in text("tools", f):
                callers.append(f)
        self.assertEqual(sorted(callers), ["gh_state_write.py", "merged_gh_state.py", "pr_link.py"])      # the old CLI, this row's tool, and pr_link (PR 1397, needs Alan/Wanda approval R4)

    def test_a_linked_row_gets_its_gh_state(self):
        k, lines, nc, w = tool_rows({"1": srow()}, {"7": rec(checks=None)}, apply=True)
        after = dict(k.bucket.row("1"))
        g = after.pop("gh_state")
        self.assertEqual(after, srow())      # AP6: only the row gh_state key changed
        g = k.bucket.row("1")["gh_state"]
        self.assertEqual((nc, w), (0, 1))
        self.assertEqual((g["pr"], g["head_sha"], g["merge_sha"], g["pr_state"]), (7, HEAD, MSHA, "merged"))
        self.assertEqual(g["checks"]["runs"], [["Tests passed", "success", 1], ["Scan", "success", 2]])      # R4 (was assertNotIn checks): the tool now writes the fetched Tests and Scan
        self.assertEqual(k.bucket.row("1")["stage"], 4)      # the stage is never touched
        self.assertEqual(k.bucket.updates, ["1"])      # one write through the guard
        self.assertTrue(any("WROTE" in x for x in lines))

    def test_dry_writes_nothing(self):
        k, lines, nc, w = tool_rows({"1": srow()}, {"7": rec(checks=None)})
        self.assertEqual((k.bucket.updates, w), ([], 1))
        self.assertTrue(any("WOULD WRITE" in x for x in lines))

    def test_the_mover_still_refuses_a_mismatch(self):
        feed, wf = m5.feed_to_prs(feed_of({"7": rec(checks=None)}))
        base = dict(LINKED, gh_state=dict(pr=7, head_sha=HEAD, repo="insyncalan/bifrost-2.0", checks={"runs": [["Tests passed", "success", 1], ["Scan", "success", 2]]}))
        bad = {"pr": dict(base, gh_state=dict(base["gh_state"], pr=8)),
               "head": dict(base, gh_state=dict(base["gh_state"], head_sha=OTHER)),
               "checks": dict(base, gh_state=dict(base["gh_state"], checks={"runs": [["Tests passed", "success", 1], ["Scan", "failure", 2]]}))}
        for name, row in bad.items():
            kind, env, line = m5.plan_row("1", row, feed, window_from=wf)
            self.assertNotEqual(kind, "candidate", name)
            self.assertIsNone(env, name)
        self.assertEqual(m5.plan_row("1", base, feed, window_from=wf)[0], "candidate")      # the same row without the defect would move

    def test_a_foreign_gh_state_is_not_overwritten(self):
        foreign = dict(pr=5, head_sha=OTHER, repo="insyncalan/bifrost-2.0")
        k, lines, nc, w = tool_rows({"1": srow(gh_state=foreign)}, {"7": rec(checks=None)}, apply=True)
        self.assertEqual((nc, w, k.bucket.updates), (1, 0, []))
        self.assertEqual(k.bucket.row("1")["gh_state"], foreign)
        self.assertEqual(len(lines), 1)
        self.assertTrue(re.search(r"NOT CHECKED: ticket 1: gh_state is for PR 5, the row pr is 7", lines[0]), lines[0])

    def test_one_not_checked_row_never_stops_the_rest(self):
        rows = {"1": srow(pr=None), "2": srow(row=2, pr=7), "3": srow(row=3, pr=9, gh_state=dict(pr=4, head_sha=OTHER, repo="insyncalan/bifrost-2.0"))}
        prs = {"7": rec(title="Row 2", checks=None), "9": rec(title="Row 3", pr=9, checks=None)}
        k, lines, nc, w = tool_rows(rows, prs, apply=True)      # 1 no pr (skipped), 2 good, 3 foreign gh_state
        self.assertEqual((w, nc), (1, 1))
        self.assertEqual(k.bucket.updates, ["2"])
        self.assertTrue(any("gh_state is for PR 4, the row pr is 9" in x for x in lines))
        rows["4"] = srow(row=4, pr=11)      # a PR missing from the feed: NOT CHECKED, the good row still written
        k, lines, nc, w = tool_rows(rows, prs, apply=True)
        self.assertEqual((w, nc), (1, 2))
        self.assertEqual(k.bucket.updates, ["2"])

    def _one_nc(self, row, rec_, needle):
        k, lines, nc, w = tool_rows({"1": row}, {"7": rec_} if rec_ is not None else {}, apply=True)
        self.assertEqual((nc, w, k.bucket.updates), (1, 0, []), lines)
        self.assertEqual(k.bucket.row("1"), row)
        self.assertTrue(lines[0].startswith("NOT CHECKED: ticket 1"), lines)
        self.assertIn(needle, lines[0])

    def test_unreadable_or_failed_checks_are_not_written_as_passing(self):
        """AP3: every fail-closed path of plan_row: NOT CHECKED, no write, nc=1"""
        self._one_nc(srow(), None, "is not in the merged feed")
        self._one_nc(srow(), rec(title="Fix a thing", checks=None), "ticket 1")
        self._one_nc(srow(), rec(head_sha=None, checks=None), "partial")
        self._one_nc(srow(), rec(merge_sha=None, checks=None), "partial")
        self._one_nc(srow(), rec(merged_at="2026-12-01T10:00:00", checks=None), "partial")
        self._one_nc(srow(), rec(checks="green"), "not [name, conclusion, ts]")
        self._one_nc(srow(), rec(checks=[["Tests"]]), "not [name, conclusion, ts]")
        self._one_nc(srow(gh_state=dict(pr=7, head_sha=OTHER, repo="insyncalan/bifrost-2.0")), rec(checks=None), "is not the merged head")

    def test_main_rc_2_on_not_checked_and_0_on_clean(self):
        import json
        import tempfile
        out = []
        for rows, prs, want in (({"1": srow()}, {"7": rec(checks=None)}, 0), ({"1": srow(), "2": srow(row=2, pr=9)}, {"7": rec(checks=None)}, 2)):
            k = fk.kvl(rows)
            with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
                json.dump(feed_of(prs), f)
            try:
                rc = mg.main(["--kv", "--prs", f.name], opener=lambda name, k=k: k, reader=fake_reader())
            finally:
                os.unlink(f.name)
            self.assertEqual(rc, want)
            self.assertEqual(k.bucket.updates, [])      # dry run writes nothing
        self.assertEqual(mg.main(["--prs", "x"]), 2)      # --kv is required

    def test_a_feed_entry_with_checks_lets_the_row_move(self):
        k, lines, nc, w = tool_rows({"1": srow()}, {"7": rec()}, apply=True)      # rec() carries Bifrost CI and Scan success
        row = k.bucket.row("1")
        self.assertEqual(nc, 0)
        feed, wf = m5.feed_to_prs(feed_of({"7": rec()}))
        self.assertEqual(m5.plan_row("1", row, feed, window_from=wf)[0], "candidate")

    def test_without_checks_the_mover_stays_not_checked(self):
        # R4: was: tool wrote gh_state without checks, mover said 'no gh_state.checks runs'. Now the tool writes nothing when no checks can be read (AP3); the mover on a gh_state without checks still says it.
        k, lines, nc, w = tool_rows({"1": srow()}, {"7": rec(checks=None)}, apply=True, reader=fake_reader(None))
        self.assertEqual((nc, w, k.bucket.updates), (1, 0, []))
        feed, wf = m5.feed_to_prs(feed_of({"7": rec(checks=None)}))
        hand = srow(gh_state=dict(pr=7, head_sha=HEAD, repo="insyncalan/bifrost-2.0"))
        kind, _e, line = m5.plan_row("1", hand, feed, window_from=wf)
        self.assertEqual(kind, "not_checked")
        self.assertIn("no gh_state.checks runs", line)

    def test_the_writer_is_the_guarded_one(self):
        """the write goes through the guard (one update, compare-and-set); a foreign write is refused by write_gh_state"""
        k, lines, nc, w = tool_rows({"1": srow()}, {"7": rec(checks=None)}, apply=True)
        self.assertEqual(k.bucket.updates, ["1"])
        r = gh_state_writer.write_gh_state(k, "1", dict(pr=8, head_sha=HEAD, merged_at="2026-12-01T10:00:00Z", merge_sha=MSHA, repo="insyncalan/bifrost-2.0"), by="t", cmd="t", reason="t", apply=True)
        self.assertTrue(r["refused"])
        self.assertEqual(k.bucket.updates, ["1"])      # still one update: the foreign write did not land
        self.assertEqual(k.bucket.row("1")["gh_state"]["pr"], 7)

    # ---- Hawkeye CHANGES 1-4 (row 2250) ----
    def _mover(self, k, prs=None):
        feed, wf = m5.feed_to_prs(feed_of(prs or {"7": rec(checks=None)}))
        return m5.plan_row("1", k.bucket.row("1"), feed, window_from=wf)

    def test_p1_after_apply_the_real_mover_moves_the_row(self):
        rd = fake_reader()
        k, lines, nc, w = tool_rows({"1": srow()}, {"7": rec(checks=None)}, apply=True, reader=rd)
        self.assertEqual((nc, w, rd.seen), (0, 1, [HEAD]))
        self.assertEqual(self._mover(k)[0], "candidate")      # WOULD MOVE
        feed, wf = m5.feed_to_prs(feed_of({"7": rec(checks=None)}))
        lines2, nc2, moved = m5.run({"1": k.bucket.row("1")}, feed, window_from=wf)      # the real mover, dry
        self.assertEqual((nc2, moved), (0, 1), lines2)
        self.assertTrue(any("WOULD MOVE" in x for x in lines2), lines2)
        # without checks the real mover does not move
        k2, _l, nc, _w = tool_rows({"1": srow()}, {"7": rec(checks=None)}, apply=True, reader=fake_reader(None))
        lines3, nc3, moved3 = m5.run({"1": k2.bucket.row("1")}, feed, window_from=wf)
        self.assertEqual((nc3, moved3), (1, 0), lines3)

    def test_p1_unreadable_incomplete_or_failing_checks_write_nothing_rc2(self):
        for name, runs in (("unread", None), ("no scan", [["Bifrost CI", "success", 1]]), ("no tests", [["Scan", "success", 2]]),
                           ("scan failed", [["Bifrost CI", "success", 1], ["Scan", "failure", 2]]), ("tests pending", [["Bifrost CI", "in_progress", 1], ["Scan", "success", 2]]),
                           ("junk", "green")):
            k, lines, nc, w = tool_rows({"1": srow()}, {"7": rec(checks=None)}, apply=True, reader=fake_reader(runs))
            self.assertEqual((nc, w, k.bucket.updates), (1, 0, []), name)
            self.assertNotIn("gh_state", k.bucket.row("1"), name)
            self.assertTrue(lines[0].startswith("NOT CHECKED: ticket 1"), lines)
            self.assertNotIn("WOULD WRITE", " ".join(lines))
        k, lines, nc, w = tool_rows({"1": srow()}, {"7": rec(checks=None)}, reader=None)      # no reader at all
        self.assertEqual((nc, w), (1, 0))

    def test_p1_main_rc_2_when_checks_unread(self):
        import json
        import tempfile
        k = fk.kvl({"1": srow()})
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(feed_of({"7": rec(checks=None)}), f)
        try:
            rc = mg.main(["--kv", "--prs", f.name, "--apply"], opener=lambda name, k=k: k, reader=fake_reader(None))
        finally:
            os.unlink(f.name)
        self.assertEqual((rc, k.bucket.updates), (2, []))

    def test_p1_dume_reader_uses_only_the_read_op_and_maps_engine(self):
        class C:
            calls = []

            def checks(self, sha):
                C.calls.append(sha)
                return {"status": "done", "detail": {"sha": sha, "check_runs": [{"name": "engine", "status": "completed", "conclusion": "success", "completed_at": "2026-12-01T10:00:00Z"},
                                                                          {"name": "Scan", "status": "completed", "conclusion": "success", "completed_at": "2026-12-01T10:01:00Z"}],
                                                      "check_total": 2, "complete": True, "statuses": [], "status_total": 0, "statuses_complete": True}}
        runs, why = mg.dume_checks_reader(C())(HEAD)
        self.assertEqual((C.calls, why), ([HEAD], None))
        self.assertEqual([r[:2] for r in runs], [["Bifrost CI", "success"], ["Scan", "success"]])

        class Partial(C):
            def checks(self, sha):
                r = C.checks(self, sha)
                r["detail"]["complete"] = False
                return r
        self.assertIsNone(mg.dume_checks_reader(Partial())(HEAD)[0])
        self.assertIsNone(mg.dume_checks_reader(type("Q", (), {"checks": lambda s, h: {"status": "queued"}})())(HEAD)[0])
        self.assertIsNone(mg.dume_checks_reader(type("R", (), {"checks": lambda s, h: 1 / 0})())(HEAD)[0])

    def test_p2_live_checks_are_never_overwritten(self):
        live = dict(pr=7, head_sha=HEAD, repo="insyncalan/bifrost-2.0", checks={"runs": [["Tests passed", "success", 1], ["Scan", "failure", 2]]})
        k, lines, nc, w = tool_rows({"1": srow(gh_state=live)}, {"7": rec(checks=None)}, apply=True)      # fetched Scan is success
        self.assertEqual((nc, w, k.bucket.updates), (1, 0, []))
        self.assertEqual(k.bucket.row("1")["gh_state"]["checks"]["runs"][1][1], "failure")
        self.assertIn("failure", lines[0])
        self.assertIn("success", lines[0])
        self.assertIn("never overwritten", lines[0])
        same = dict(live, checks={"runs": [["Tests passed", "success", 1], ["Scan", "success", 2]], "extra": 1})
        k, lines, nc, w = tool_rows({"1": srow(gh_state=same)}, {"7": rec(checks=None)}, apply=True)      # same result: live kept
        self.assertEqual(nc, 0)
        self.assertEqual(k.bucket.row("1")["gh_state"]["checks"], same["checks"])
        self.assertEqual(k.bucket.row("1")["gh_state"]["merge_sha"], MSHA)

    def test_p3_writer_keeps_keys_of_a_gh_state_without_pr_for_the_same_head(self):
        ck = {"runs": [["Tests passed", "success", 1], ["Scan", "success", 2]], "source": "Bifrost CI", "repo": "insyncalan/bifrost-2.0"}
        old = dict(head_sha=HEAD, repo="insyncalan/bifrost-2.0", checks=ck, issue_state="open")
        facts = dict(pr=7, head_sha=HEAD, merged_at="2026-12-01T10:00:00Z", merge_sha=MSHA, repo="insyncalan/bifrost-2.0")
        g, notes = gh_state_writer.gh_state_patch(srow(gh_state=old), facts)
        self.assertEqual((g["head_sha"], g["repo"], g["checks"], g["issue_state"], g["pr"]), (HEAD, "insyncalan/bifrost-2.0", ck, "open", 7))
        g2, _n = gh_state_writer.gh_state_patch(srow(gh_state=dict(old, head_sha=OTHER)), facts)      # another head: not carried
        self.assertNotIn("checks", g2)
        g3, _n = gh_state_writer.gh_state_patch(srow(gh_state={"checks": ck}), facts)      # no head recorded: not carried
        self.assertNotIn("checks", g3)

    def test_p3_tool_keeps_the_row_checks_when_gh_state_has_no_pr(self):
        ck = {"runs": [["Tests passed", "success", 1], ["Scan", "success", 2]], "source": "Bifrost CI", "repo": "insyncalan/bifrost-2.0"}
        k, lines, nc, w = tool_rows({"1": srow(gh_state=dict(head_sha=HEAD, repo="insyncalan/bifrost-2.0", checks=ck))}, {"7": rec(checks=None)}, apply=True, reader=fake_reader(None))
        # unreadable fetch but live checks exist: still NOT CHECKED (no checks read), row untouched
        self.assertEqual((nc, k.bucket.updates), (1, []))
        k, lines, nc, w = tool_rows({"1": srow(gh_state=dict(head_sha=HEAD, repo="insyncalan/bifrost-2.0", checks=ck))}, {"7": rec(checks=None)}, apply=True)
        self.assertEqual(nc, 0)
        self.assertEqual(k.bucket.row("1")["gh_state"]["checks"], ck)
        self.assertEqual(k.bucket.row("1")["gh_state"]["pr"], 7)

    def test_p4_the_repo_must_be_bifrost_exactly(self):
        for repo in ("x/y", None, "insyncalan/clark", "insyncalan/bifrost-2.0 ", "INSYNCALAN/bifrost-2.0"):
            k, lines, nc, w = tool_rows({"1": srow()}, {"7": rec(checks=None, repo=repo)}, apply=True)
            self.assertEqual((nc, w, k.bucket.updates), (1, 0, []), repr(repo))
            self.assertIn("repo", lines[0])
        k, lines, nc, w = tool_rows({"1": srow(gh_state=dict(pr=7, head_sha=HEAD, repo="x/y"))}, {"7": rec(checks=None)}, apply=True)
        self.assertEqual((nc, w, k.bucket.updates), (1, 0, []))


if __name__ == "__main__":
    unittest.main()
