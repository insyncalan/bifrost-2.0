"""Wanda WO-M74180 (22-12): a row with a MERGED PR and no READY_FOR_QA event (2396, 2399) sits at stage 1 with an empty gh_state; gh_facts_collect refuses stage 1 and exit_tick has no event. tools/merged_catchup.py is the 1/2 -> 3 step of the route: merged feed record titled for the row + Romanoff's done-check signed on the merged head8 -> gh_state from the record, stage 2 (when at 1), stage 3 with qa_assignee. Fakes only: no KV, no feed, no network."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import merged_catchup as mc  # noqa: E402
import merged_to_5 as m5  # noqa: E402

HEAD = "c45b12bb" + "0" * 32
REPO = m5.KNOWN_REPOS[0]


def rec(pr=1410, t="2396", head=HEAD, state="MERGED", repo=REPO):
    return {"pr": pr, "state": state, "title_row": (t, None), "head_sha": head, "repo": repo}


def row(stage=1, **kw):
    return dict({"stage": stage, "stage_numbering": 2, "pr": 1410, "owner": "parker", "gh_state": {}}, **kw)


class Fake:
    """a KV that applies write_row and move the way the guard would, and records them"""
    def __init__(self, rows, refuse=None):
        self.r, self.log, self.refuse, self.rev = rows, [], refuse, 1

    def rows(self):
        return self.r

    def get(self, t):
        return (dict(self.r[t]), self.rev) if t in self.r else None

    def write_row(self, t, new, last, old, cmd, reason, by=None):
        if self.refuse == "write":
            raise RuntimeError("guard refused")
        self.log.append(("write", t, new.get("stage")))
        self.r[t] = new
        self.rev += 1
        return self.rev

    def move(self, t, step, cmd, reason, apply=False, fields=None, if_rev=None, **kw):
        if self.refuse == "move3" and step == "3":
            raise RuntimeError("guard refused 3")
        self.log.append(("move", t, step, dict(fields or {})))
        self.r[t] = dict(self.r[t], stage=int(step), **(fields or {}))
        self.rev += 1
        return {"applied": True, "rev": self.rev}


def done(d, t, text):
    with open(os.path.join(d, "%s.md" % t), "w") as f:
        f.write(text)


class Catchup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        done(self.d, "2396", "APPROVE-DONECHECK c45b12bb by Romanoff (row 2396; 22-12 05:00 Dubai; PR bifrost #1410 merged)\n")
        self.out = []

    def tearDown(self):
        self.tmp.cleanup()

    def go(self, rows, prs, apply=True, refuse=None):
        kv = Fake(rows, refuse)
        got = mc.run(kv, prs, self.d, apply, self.out.append)
        return kv, got

    def test_ap1_a_stage_1_row_goes_to_2_then_3_with_gh_state_from_the_record(self):
        kv, got = self.go({"2396": row(1)}, {"1410": rec()})
        self.assertEqual(got, (1, 0))
        self.assertEqual([x[:3] for x in kv.log], [("write", "2396", 1), ("move", "2396", "2"), ("move", "2396", "3")])
        self.assertEqual(kv.log[-1][3], {"qa_assignee": "hawkeye"})
        self.assertEqual(kv.r["2396"]["gh_state"], {"pr": 1410, "head_sha": HEAD, "repo": REPO})

    def test_ap2_a_stage_2_row_goes_to_3_only(self):
        kv, got = self.go({"2396": row(2)}, {"1410": rec()})
        self.assertEqual((got, [x[:3] for x in kv.log]), ((1, 0), [("write", "2396", 2), ("move", "2396", "3")]))

    def test_ap3_missing_or_wrong_evidence_is_not_checked_and_writes_nothing(self):
        cases = {"title of another row": rec(t="2399"), "head not 40 hex": rec(head="c45b12bb"), "unknown repo": rec(repo="x/y")}
        for name, r in cases.items():
            kv, got = self.go({"2396": row(1)}, {"1410": r})
            self.assertEqual((got, kv.log), ((0, 1), []), name)
        kv, got = self.go({"2396": row(1, gh_state={"head_sha": "d" * 40})}, {"1410": rec()})      # the row's own head is another
        self.assertEqual((got, kv.log), ((0, 1), []))
        done(self.d, "2396", "APPROVE-DONECHECK deadbeef by Romanoff\n")      # signed for another head
        kv, got = self.go({"2396": row(1)}, {"1410": rec()})
        self.assertEqual((got, kv.log), ((0, 1), []))
        for text in ("APPROVE-DONECHECK c45b12bb by Wanda\n", "approve-donecheck c45b12bb by Romanoff\n", "nothing\n"):
            done(self.d, "2396", text)
            kv, got = self.go({"2396": row(1)}, {"1410": rec()})
            self.assertEqual((got, kv.log), ((0, 1), []), text)
        os.remove(os.path.join(self.d, "2396.md"))
        kv, got = self.go({"2396": row(1)}, {"1410": rec()})      # no done-check file
        self.assertEqual((got, kv.log), ((0, 1), []))

    def test_ap4_rows_this_route_does_not_own_are_left_alone_without_a_line(self):
        rows = {"2396": row(1, pr=None), "2397": row(1, pr=1411), "2398": row(3), "2399": row(5), "2400": dict(row(1), stage_numbering=1)}
        prs = {"1410": rec(), "1411": rec(1411, "2397", state="OPEN")}
        kv, got = self.go(rows, prs)
        self.assertEqual((got, kv.log, self.out), ((0, 0), [], []))

    def test_ap5_dry_run_writes_nothing_and_says_would_move(self):
        kv, got = self.go({"2396": row(1)}, {"1410": rec()}, apply=False)
        self.assertEqual((got, kv.log), ((0, 0), []))
        self.assertTrue(self.out[0].startswith("WOULD MOVE ticket 2396: stage 1 -> 3, PR 1410 MERGED on c45b12bb"))

    def test_ap6_a_refusal_is_not_checked_as_it_came_and_the_next_row_goes_on(self):
        for refuse in ("write", "move3"):
            self.out.clear()
            done(self.d, "2396", "APPROVE-DONECHECK c45b12bb by Romanoff\n")
            kv, got = self.go({"2396": row(2)}, {"1410": rec()}, refuse=refuse)
            self.assertEqual(got, (0, 1), refuse)
            self.assertIn("NOT CHECKED: ticket 2396:", self.out[0])
            self.assertIn("guard refused", self.out[0])

    def test_ap9_a_clark_pr_row_is_caught_through_the_clark_feed(self):      # Stark's gap: 2397 = clark #2927
        clark = m5.KNOWN_REPOS[1]
        prs = {"insyncalan/clark#2927": rec(2927, "2397", repo=clark, head="e1" * 20)}
        done(self.d, "2397", "APPROVE-DONECHECK e1e1e1e1 by Romanoff (row 2397)\n")
        kv, got = self.go({"2397": row(1, pr=2927)}, prs)
        self.assertEqual(got, (1, 0))
        self.assertEqual(kv.r["2397"]["gh_state"], {"pr": 2927, "head_sha": "e1" * 20, "repo": clark})
        kv, got = self.go({"2397": row(1, pr=2927, gh_state={"repo": m5.KNOWN_REPOS[0]})}, prs)      # the row says bifrost: no clark record is taken
        self.assertEqual(kv.log, [])

    def test_ap10_a_replaced_pr_rewrites_gh_state_from_the_new_record(self):      # row 2398: setpr --replace-merged 1413 -> 1415 left the old gh_state
        new = "96f89bfc" + "5" * 32
        old_gs = {"pr": 1413, "head_sha": "0c778a94" + "6" * 32, "repo": REPO, "checks": {"runs": [["Bifrost CI", "failure", "t"]]}}
        prs = {"1413": rec(1413, "2398", head="0c778a94" + "6" * 32), "1415": rec(1415, "2398", head=new)}
        done(self.d, "2398", "APPROVE-DONECHECK 96f89bfc by Romanoff (row 2398)\n")
        kv, got = self.go({"2398": row(2, pr=1415, gh_state=old_gs)}, prs)
        self.assertEqual(got, (1, 0))
        self.assertEqual(kv.r["2398"]["gh_state"], {"pr": 1415, "head_sha": new, "repo": REPO})      # the old checks are gone
        self.assertEqual([x[:3] for x in kv.log], [("write", "2398", 2), ("move", "2398", "3")])

    def test_ap11_every_other_gh_state_mismatch_stays_not_checked(self):
        new = "96f89bfc" + "5" * 32
        done(self.d, "2398", "APPROVE-DONECHECK 96f89bfc by Romanoff\n")
        base = {"pr": 1413, "head_sha": "0c778a94" + "6" * 32, "repo": REPO}
        cases = {"old PR not merged": ({"1413": rec(1413, "2398", state="OPEN"), "1415": rec(1415, "2398", head=new)}, base),
                 "old PR not in the feeds": ({"1415": rec(1415, "2398", head=new)}, base),
                 "old PR titled for another row": ({"1413": rec(1413, "2399"), "1415": rec(1415, "2398", head=new)}, base),
                 "old PR of another repo": ({"1413": rec(1413, "2398"), "1415": rec(1415, "2398", head=new)}, dict(base, repo=m5.KNOWN_REPOS[1])),
                 "same pr, other head": ({"1415": rec(1415, "2398", head=new)}, {"pr": 1415, "head_sha": "d" * 40, "repo": REPO}),
                 "gh_state pr not a whole number": ({"1415": rec(1415, "2398", head=new)}, dict(base, pr="1413"))}
        for name, (prs, gs) in cases.items():
            kv, got = self.go({"2398": row(2, pr=1415, gh_state=gs)}, prs)
            self.assertEqual((got, kv.log), ((0, 1), []), name)
            self.assertIn("NOT CHECKED: ticket 2398", self.out[-1], name)

    def test_ap7_the_cli_reads_the_feed_and_a_bad_feed_is_not_checked(self):
        out = []
        rc = mc.main(["--prs", os.path.join(self.d, "nofile.json"), "--donechecks", self.d], opener=lambda by: None, out=out.append)
        self.assertEqual(rc, 2)
        self.assertTrue(out[0].startswith("NOT CHECKED: the merged feed is not read"))



class Wiring(unittest.TestCase):
    def test_ap8_the_cron_runs_the_tool_dry_unless_its_own_flag_file_has_content(self):
        with open(os.path.join(HERE, "..", "..", "tools", "pr_merged_cron.sh")) as f:
            s = f.read()
        self.assertIn('step catchup "$PY" "$CATCHUP" "${MOVEPRS[@]}" "${APPLYC[@]}"', s)
        self.assertLess(s.index('MOVEPRS+=(--prs "$LISTC")'), s.index("step catchup"))      # the clark list is in MOVEPRS before the step
        self.assertIn("FLAGC=$D/apply-catchup", s)
        self.assertIn('if [ -f "$FLAGC" ] && [ ! -L "$FLAGC" ] && [ -s "$FLAGC" ]; then APPLYC=(--apply)', s)
        self.assertIn('if [ -f "$CATCHUP" ]; then', s)      # a checkout without the tool skips it, as before


if __name__ == "__main__":
    unittest.main()
