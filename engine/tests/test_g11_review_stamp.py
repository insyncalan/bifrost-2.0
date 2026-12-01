"""Row 1884: the board REVIEW stamp the fixer writes (PM ruling 01-12): `REVIEW APPROVE ready-fix v<points_hash>`, only where a REVIEW APPROVE line already exists in the body, else one escalation. Fakes only."""
import importlib.util
import os
import re
import sys
import types
import unittest
from unittest import mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "tools"))
from bifrost import notifier, points_hash as ph, ready, ready_fix, ready_fix_live as live, review_stamp  # noqa: E402
import ready_fix_tick as tick  # noqa: E402
from test_g11_ready_fix_tick import Rig, clean_env  # noqa: E402
from test_ready_fix_live import BROKEN  # noqa: E402


BASE = BROKEN.replace("**Five items**", "## Numbered points\n| AP1 | a | b |\n\n**Five items**")      # the five-item block sits under the points section: repairing it moves the tower points hash
H0 = ph.points_hash(BASE)
NAMES = re.compile(r"REVIEW APPROVE\s+(\S+)\s+v([0-9a-fA-F]{6,40})")


def with_stamp(name, hexa, base=BASE):
    return base + "\n## Review\nREVIEW APPROVE %s v%s\n" % (name, hexa)


NONE = {"pass": True, "codes": [], "stamp": "none"}
HUMAN = with_stamp("some-person", H0)


def tower():
    path = os.environ.get("BIFROST_WO", os.path.expanduser("~/wo")) + "/gates/ticket_lint.py"
    if not os.path.isfile(path):
        return None
    spec = importlib.util.spec_from_file_location("tower_ticket_lint", path)
    tl = importlib.util.module_from_spec(spec)
    stub = "d7_reads" not in sys.modules      # the tower file imports a reader module that the test does not need
    if stub:
        sys.modules["d7_reads"] = types.ModuleType("d7_reads")
    try:
        spec.loader.exec_module(tl)
    finally:
        if stub:
            sys.modules.pop("d7_reads", None)
    return tl


def edits(r):
    return [c for c in r.dume.calls if c[0] == "issue.body.edit"]


def cm(hexa, name="some-person"):
    return {"id": 1, "user": "x", "created_at": "t", "body": "REVIEW APPROVE %s v%s" % (name, hexa)}


def run(body, comments=(), verdict=None):
    r = Rig(body, comments=comments, **({"verdict": verdict} if verdict else {}))
    with clean_env():
        r.run(["--kv", "--apply", "--state", r.state_file()])
    return r


class Stamp(unittest.TestCase):
    def test_restamp_writes_review_approve_ready_fix_with_the_points_hash(self):
        r = run(HUMAN)
        final = r.dume.live
        self.assertEqual(len(edits(r)), 2)                                # the body fix, then the guarded carry-over edit
        self.assertEqual(NAMES.findall(final), [("some-person", H0), ("ready-fix", ph.points_hash(final))])      # the human line stays, one line is appended
        self.assertTrue(ready.ready_lint(final)[0])
        self.assertIn("wrote.7.%s" % review_stamp.live.body_sha(final), r.hist.b.d)
        self.assertEqual(r.items.b.d["7"][0]["ready_hash"], ready.five_items_hash(final))      # the KV field stays the engine's own record
        self.assertEqual(r.sent, [])
        n = (len(r.kv_writes()), len(edits(r)))
        with clean_env():
            r.run(["--kv", "--apply", "--state", r.state_file()])
        self.assertEqual((len(r.kv_writes()), len(edits(r))), n)           # once only

    def test_no_existing_review_approve_means_escalate_not_stamp(self):
        self.assertEqual(self.escalated(BASE).dume.live.count("REVIEW APPROVE"), 0)

    def test_a_first_approval_is_never_written(self):
        r = self.escalated(BASE)
        self.assertEqual(len(edits(r)), 1)
        self.assertEqual(NAMES.findall(r.dume.live), [])

    def test_a_stamp_by_ready_fix_is_never_chained(self):
        body = with_stamp("ready-fix", H0)
        r = self.escalated(body)
        self.assertEqual(NAMES.findall(r.dume.live), [("ready-fix", H0)])      # the line is untouched
        self.assertEqual(len(edits(r)), 1)

    def test_a_stale_human_stamp_is_not_carried_over(self):
        r = self.escalated(with_stamp("some-person", "1234abcd5678"))
        self.assertEqual(NAMES.findall(r.dume.live), [("some-person", "1234abcd5678")])
        self.assertEqual(len(edits(r)), 1)

    def test_a_fix_that_changes_the_points_hash_restamps_after_the_relint(self):
        fixed = run(BASE).dume.live
        self.assertNotEqual(ph.points_hash(fixed), H0)                    # in this body the five-item repair moves the hash
        r = run(HUMAN)
        final = r.dume.live
        self.assertEqual(NAMES.findall(final), [("some-person", H0), ("ready-fix", ph.points_hash(final))])      # restamped on the fixed body, below the human line
        self.assertTrue(ready.ready_lint(final)[0])                       # after the re-lint passed
        pre = review_stamp.pre_record("7", HUMAN, "s", [])
        post = fixed + "\n## Review\nREVIEW APPROVE some-person v%s\n" % H0
        self.assertEqual(review_stamp.decide(pre, post, [])[0], "write")
        self.assertEqual(review_stamp.decide(None, post, [])[0], "escalate")           # the pre-fix facts must be saved
        self.assertEqual(review_stamp.decide(review_stamp.pre_record("7", HUMAN, "s", None), post, [])[0], "escalate")      # comments not read before the fix: unknown
        stale = review_stamp.pre_record("7", with_stamp("some-person", "1234abcd5678"), "s", [])
        self.assertEqual(review_stamp.decide(stale, post.replace(H0, "1234abcd5678"), [])[0], "escalate")

    def test_an_unchanged_points_hash_needs_no_restamp(self):
        pre = review_stamp.pre_record("7", HUMAN, "s", [])
        self.assertEqual(review_stamp.decide(pre, HUMAN, []), ("keep", None, "stamp still valid, no write"))
        body = "## Numbered points\n| AP1 | a | b |\n\n## Five items\nSize: M\n"
        stamped_ = body + "\n## Review\nREVIEW APPROVE some-person v%s\n" % ph.points_hash(body)
        self.assertEqual(review_stamp.decide(None, stamped_, [])[0], "keep")

    def test_a_stamp_only_in_a_comment_escalates_with_the_exact_line(self):
        r = self.escalated(BASE, comments=[cm(H0)])
        self.assertEqual(len(edits(r)), 1)                                # no body edit for the stamp, no comment op invented
        self.assertEqual(NAMES.findall(r.dume.live), [])
        line = "REVIEW APPROVE ready-fix v%s" % ph.points_hash(r.dume.live)
        self.assertTrue(any(line in t for t in r.texts), r.texts)         # the note carries the exact line to post
        self.assertEqual({c[0] for c in r.dume.calls}, {"issue.body.edit"})

    def test_a_body_stamp_then_a_later_comment_stamp_is_reported_as_the_tower_does(self):
        body = with_stamp("some-person", H0)
        r = self.escalated(body, comments=[cm("1234abcd5678")])           # the LAST stamp is the stale one in the comment: not fixed
        self.assertEqual(NAMES.findall(r.dume.live), [("some-person", H0)])
        self.assertEqual(len(edits(r)), 1)
        self.assertEqual(review_stamp.last_stamp(body, ["x", cm("1234abcd5678")["body"]])[:3], ("some-person", "1234abcd5678", 1))
        tl = tower()
        if tl:
            self.assertNotEqual(tl.review_status(r.dume.live, [cm("1234abcd5678")["body"]])[0], "CURRENT")

    def test_a_comment_stamp_then_the_fix_turns_it_stale_uses_the_last_stamp(self):
        r = self.escalated(with_stamp("some-person", "aaaaaa11"), comments=[cm(H0)])      # the body stamp is older than the comment one: the comment one decides
        self.assertEqual(NAMES.findall(r.dume.live), [("some-person", "aaaaaa11")])
        self.assertTrue(any("post this line as a comment" in t for t in r.texts), r.texts)

    def test_a_body_failing_the_board_lint_gets_no_stamp_and_an_escalation(self):
        r = self.escalated(HUMAN, verdict={"pass": False, "codes": [], "stamp": "none"})
        self.assertEqual(NAMES.findall(r.dume.live), [("some-person", H0)])
        self.assertEqual(len(edits(r)), 1)
        self.assertTrue(any("fails the board lint" in t for t in r.texts), r.texts)
        r2 = self.escalated(HUMAN, verdict=[NONE, None])      # the lint did not run on the fixed body: no pass
        self.assertEqual(len(edits(r2)), 1)

    def test_a_failed_stamp_edit_is_finished_by_the_next_sweep_from_the_history_copy(self):
        r = Rig(HUMAN)
        r.dume.fail_edit_n = 2                                            # the body fix lands, the stamp edit fails
        with clean_env():
            r.run(["--kv", "--apply", "--state", r.state_file()])
        self.assertEqual(NAMES.findall(r.dume.live), [("some-person", H0)])
        saved = [k for k in r.hist.b.d if k.startswith("stamppre.7.")]
        self.assertEqual(len(saved), 1)                                   # written before the body edit
        rec = r.hist.b.d[saved[0]][0]
        self.assertEqual((rec["points_hash"], rec["stamp_name"], rec["stamp_hex"]), (H0, "some-person", H0))
        r.dume.fail_edit_n = None
        with clean_env():
            r.run(["--kv", "--apply", "--state", r.state_file()])         # a new process: nothing in memory, only the stores and the state file
        self.assertEqual(NAMES.findall(r.dume.live), [("some-person", H0), ("ready-fix", ph.points_hash(r.dume.live))])
        self.assertEqual(len(edits(r)), 3)

    def test_the_last_stamp_order_is_the_towers(self):
        tl = tower()
        if not tl:
            return      # NOT CHECKED on a box without the tower file (docs/ready-fix-install.md)
        for body, comments in ((HUMAN, [cm(H0)["body"]]), (HUMAN, [cm("1234abcd5678")["body"]]), (BASE, [cm(H0)["body"]]), (with_stamp("some-person", "aaaaaa11"), [cm(H0)["body"]])):
            st = review_stamp.last_stamp(body, comments)
            ours = "CURRENT" if st and ph.points_hash(body).startswith(st[1]) else "STALE"
            want = tl.review_status(body, comments)[0]
            self.assertEqual(ours == "CURRENT", want in ("CURRENT", "CURRENT-BUT-L8-ORDER") and want == "CURRENT", (ours, want))

    def test_a_stamp_counts_only_at_a_line_start_in_the_review_section(self):
        line = "REVIEW APPROVE reviewer-a v%s" % H0
        ok = lambda body, cs=(): review_stamp.last_stamp(body, cs)
        self.assertEqual(ok(BASE + "\n## Review\n" + line + "\n")[:2], ("reviewer-a", H0))
        forms = {
            "fenced": "```\n" + line + "\n```",
            "tilde fence": "~~~\n" + line + "\n~~~",
            "blockquote": "> " + line,
            "backticks": "`" + line + "`",
            "indented code": "    " + line,
            "tab indented": "\t" + line,
            "mid line": "see " + line,
        }
        for k, f in forms.items():
            self.assertIsNone(ok(BASE + "\n## Review\n" + f + "\n"), k)
            self.assertIsNone(ok(BASE, [f]), "comment " + k)
        self.assertIsNone(ok(BASE + "\n## Notes\n" + line + "\n"))                     # a stamp outside the Review section
        self.assertIsNone(ok(BASE + "\n## Review\nx\n## Notes\n" + line + "\n"))      # the Review section ended
        self.assertEqual(ok(BASE, [line])[:3], ("reviewer-a", H0, 0))                    # a comment: line start, no section needed
        self.assertEqual(ok(BASE, ["text\n" + line])[:3], ("reviewer-a", H0, 0))

    def test_an_ignored_stamp_form_is_never_written_over(self):
        r = self.escalated(BASE + "\n## Review\n```\nREVIEW APPROVE reviewer-a v%s\n```\n" % H0)
        self.assertEqual(len(edits(r)), 1)                                                # the body fix only, no stamp edit
        self.assertEqual(NAMES.findall(r.dume.live)[-1:], [("reviewer-a", H0)])

    def test_confusable_names_and_short_hashes_are_never_a_human_approval(self):
        for name in ("Ready-Fix", "ready\u200bfix".replace("fix", "-fix"), "ready\u2011fix", "ready-f\u200dix", "\uff52\uff45\uff41\uff44\uff59-fix"):
            self.assertEqual(review_stamp.name_kind(name), "own", repr(name))
        for name in ("r\u0435ady-fix", "reviewer\u00e9", "alice\u200b\u0430"):
            self.assertEqual(review_stamp.name_kind(name), "bad", repr(name))
        self.assertEqual(review_stamp.name_kind("reviewer-a"), "human")
        self.assertEqual(review_stamp.name_kind("Reviewer_2"), "human")
        pre = review_stamp.pre_record("7", HUMAN, "s", [])
        fixed = run(BASE).dume.live
        for name in ("Ready-Fix", "ready\u200b-fix", "r\u0435ady-fix"):
            post = fixed + "\n## Review\nREVIEW APPROVE %s v%s\n" % (name, H0)
            pre2 = review_stamp.pre_record("7", with_stamp(name, H0), "s", [])
            self.assertEqual(review_stamp.decide(pre2, post, [])[0], "escalate", repr(name))
        short = fixed + "\n## Review\nREVIEW APPROVE reviewer-a v%s\n" % H0[:4]
        self.assertEqual(review_stamp.decide(pre, short, [])[0], "escalate")
        cur = BASE + "\n## Review\nREVIEW APPROVE reviewer-a v%s\n" % H0[:6]
        self.assertEqual(review_stamp.decide(None, cur, [])[0], "escalate")               # 6 hex is not enough, even when it matches
        self.assertEqual(review_stamp.decide(None, cur.replace(H0[:6], H0[:8]), [])[0], "keep")
        r = self.escalated(with_stamp("r\u0435ady-fix", H0))
        self.assertEqual(len(edits(r)), 1)

    def test_a_stamp_already_current_after_the_fix_is_not_rewritten(self):
        """The fix changes the body, the stamp line is byte-identical before and after and still current: no stamp edit, 'stamp still valid'."""
        h = ph.points_hash(BROKEN)
        body = BROKEN + "\n## Review\nREVIEW APPROVE reviewer-a v%s\n" % h
        r = run(body)
        self.assertEqual(ph.points_hash(r.dume.live), h)                                  # this fix leaves the points hash alone
        self.assertEqual(len(edits(r)), 1)                                                # the body fix only
        self.assertEqual(NAMES.findall(r.dume.live), [("reviewer-a", h)])
        self.assertNotEqual(r.dume.live, body)
        self.assertEqual(review_stamp.decide(None, r.dume.live, []), ("keep", None, "stamp still valid, no write"))
        with mock.patch.object(review_stamp, "decide", lambda pre, b, c: ("write", b.replace("reviewer-a", "ready-fix"), None)):
            self.assertEqual(len(edits(run(body))), 2)                                    # a decide that always writes is caught by the count above

    def test_a_stamp_line_changed_by_the_fix_itself_escalates(self):
        pre = review_stamp.pre_record("7", HUMAN, "s", [])
        fixed = run(BASE).dume.live
        for changed in ("REVIEW APPROVE reviewer-b v%s" % H0, "REVIEW APPROVE some-person v%s" % ph.points_hash(fixed)[:8] + "0"):
            post = fixed + "\n## Review\n" + changed + "\n"
            self.assertEqual(review_stamp.decide(pre, post, [])[0], "escalate", changed)

    def test_the_human_line_stays_byte_identical_and_one_line_is_appended_below_it(self):
        human_line = "REVIEW APPROVE some-person v%s" % H0
        r = run(HUMAN)
        final = r.dume.live
        lines = final.split("\n")
        i = lines.index(human_line)                                       # byte-identical, still there
        self.assertEqual(lines[i + 1], "REVIEW APPROVE ready-fix v%s" % ph.points_hash(final))      # directly below
        self.assertEqual(final.count("REVIEW APPROVE"), 2)                # only one added
        self.assertEqual(review_stamp.decide(None, final, []), ("keep", None, "stamp still valid, no write"))      # a later sweep: still valid, no write
        n = len(edits(r))
        with clean_env():
            r.run(["--kv", "--apply", "--state", r.state_file()])
        self.assertEqual(len(edits(r)), n)
        crlf = HUMAN.replace("\n", "\r\n")
        out = review_stamp.decide(review_stamp.pre_record("7", crlf, "s", []), run(crlf).dume.live, [])
        self.assertEqual(out[0], "keep")                                  # CRLF bodies: the appended line is seen too

    def test_a_stale_own_line_below_the_human_line_is_not_chained(self):
        fixed = run(BASE).dume.live
        stale_below = fixed + "\n## Review\nREVIEW APPROVE some-person v%s\nREVIEW APPROVE ready-fix v%s\n" % (H0, "1234abcd5678")
        pre = review_stamp.pre_record("7", stale_below, "s", [])          # the last stamp before this fix was the fixer's own
        self.assertEqual(review_stamp.decide(pre, stale_below + "x", [])[0], "escalate")
        both = "\n## Review\nREVIEW APPROVE some-person v%s\nREVIEW APPROVE ready-fix v%s\n" % (H0, H0)      # the last stamp before the fix was the fixer's own: never chained
        self.assertEqual(review_stamp.decide(review_stamp.pre_record("7", BASE + both, "s", []), fixed + both, [])[0], "escalate")
        tail = "\n## Review\nREVIEW APPROVE some-person v%s\n\nnotes\n" % H0
        pre_h = review_stamp.pre_record("7", BASE + tail, "s", [])
        how, new, _ = review_stamp.decide(pre_h, fixed + tail, [])
        self.assertEqual(how, "write")                                    # the line goes directly below the last stamp line, not at the end
        self.assertIn("v%s\nREVIEW APPROVE ready-fix v%s\n\nnotes\n" % (H0, ph.points_hash(fixed + tail)), new)

    def test_a_change_inside_five_items_only_restamps(self):
        a = BASE.replace("**Five items**\nSize : m", "## Five items\nSize: M", 1)
        pre_body = a + "\n## Review\nREVIEW APPROVE some-person v%s\n" % ph.points_hash(a)
        post = pre_body.replace("Size: M", "Size: S")
        self.assertNotEqual(ph.points_hash(post), ph.points_hash(pre_body))      # the five-item text is hashed through the section above
        pre = review_stamp.pre_record("7", pre_body, "s", [])
        how, new, _ = review_stamp.decide(pre, post, [])
        self.assertEqual(how, "write")
        self.assertIn("REVIEW APPROVE ready-fix v%s" % ph.points_hash(post), new)

    def test_a_change_to_points_words_or_dod_outside_five_items_escalates(self):
        a = BASE.replace("**Five items**", "## Five items", 1)
        pre_body = a + "\n## Review\nREVIEW APPROVE some-person v%s\n" % ph.points_hash(a)
        pre = review_stamp.pre_record("7", pre_body, "s", [])
        for k, post in (("point", pre_body.replace("| AP1 | a | b |", "| AP1 | a | c |")),
                        ("words", pre_body.replace("## Review", "## Words\nnew words\n\n## Review")),
                        ("dod", pre_body.replace("## Review", "## Definition of done\n- x\n\n## Review"))):
            how, new, why = review_stamp.decide(pre, post, [])
            self.assertEqual((how, new), ("escalate", None), k)

    def five(self, *edit):
        a = BASE.replace("**Five items**", "## Five items", 1)
        if edit:
            a = a.replace(*edit)
        return a + "\n## Review\nREVIEW APPROVE some-person v%s\n" % ph.points_hash(a)

    def verdict(self, pre_body, post):
        pre = review_stamp.pre_record("7", pre_body, "s", [])
        return review_stamp.decide(pre, post, [])[0]

    def test_a_prose_line_that_starts_with_five_items_is_not_the_section_and_escalates(self):
        pb = self.five("## Scope", "## Words\nFive items are below the table.\nold words\n\n## Scope")
        self.assertEqual(self.verdict(pb, pb.replace("old words", "new words")), "escalate")

    def test_a_second_five_items_block_escalates(self):
        pb = self.five("## Source of truth", "## Five items\nSize: M\n\n## Source of truth")
        self.assertEqual(self.verdict(pb, pb.replace("Size: M\n\n## Source", "Size: S\n\n## Source").replace("Size : m", "Size : s")), "escalate")      # both blocks change, the hash moves

    def test_text_after_the_five_items_block_is_outside_it_even_under_an_unknown_bold_heading(self):
        pb = self.five("\n\n## Scope", "\n\n**Rollback**\nold plan\n\n## Scope")
        self.assertEqual(self.verdict(pb, pb.replace("old plan", "new plan")), "escalate")
        pb2 = self.five("\n\n## Scope", "\nstray line after the block\n\n## Scope")
        self.assertEqual(self.verdict(pb2, pb2.replace("stray line", "other line")), "escalate")

    def test_a_trailing_space_change_outside_the_section_escalates(self):
        pb = self.five()
        self.assertEqual(self.verdict(pb, pb.replace("in: the box", "in: the box ").replace("Size : m", "Size : s")), "escalate")      # the hash moves through the five items, and a space is added outside

    def test_the_human_line_needs_eight_hex_too(self):
        a = BASE.replace("**Five items**", "## Five items", 1)
        short = ph.points_hash(a)[:4]
        post = a + "\n## Review\nREVIEW APPROVE some-person v%s\nREVIEW APPROVE ready-fix v%s\n" % (short, "deadbeef")
        pre = {"comments_read": True, "outside": review_stamp.outside_five_items(post), "stamp_name": "some-person", "stamp_hex": short, "points_hash": ph.points_hash(a)}
        self.assertEqual(review_stamp.decide(pre, post, [])[0], "escalate")
        ok = post.replace("v" + short, "v" + ph.points_hash(a)[:8])
        pre.update(stamp_hex=ph.points_hash(a)[:8], outside=review_stamp.outside_five_items(ok))
        self.assertEqual(review_stamp.decide(pre, ok, [])[0], "write")      # the same with 8 hex: the gate itself works

    def test_the_stamp_name_is_never_a_person(self):
        self.assertEqual(review_stamp.NAME, "ready-fix")
        self.assertEqual({n for n, _h in NAMES.findall(run(HUMAN).dume.live)} - {"some-person"}, {"ready-fix"})      # the machine only ever adds its own name

    def escalated(self, body, comments=(), verdict=None):
        r = run(body, comments, verdict)
        notes = [to for to, _k in r.sent if to in notifier.ESCALATE_TO]
        self.assertEqual(sorted(notes), sorted(notifier.ESCALATE_TO))      # one note to each recipient
        total = len(r.sent)
        self.assertEqual(r.items.b.d["7"][0]["ready_hash"], "old")
        with clean_env():
            r.run(["--kv", "--apply", "--state", r.state_file()])
        self.assertEqual(len(r.sent), total)                              # once per body sha: nothing more goes out
        return r


class Keep(unittest.TestCase):
    """The merged tree: the fix loop of ready_fix.py calls keep(ticket, old_body, old_sha) before the fixer and keep(ticket, old_body, old_sha, new_sha, try_no) before each write."""

    def adapter(self, r):
        reader = tick.Reader(r.dume, r.hist, "req-test", 0, lambda: 1000)
        return review_stamp.StampAdapters(r.dume, r.hist, r.items, "t", lambda: 1000, "req-test", 0, reader.fresh_body, notify=lambda t, x: True, doc_of=reader.doc, board_of=r.board_of)

    def test_keep_takes_the_new_sha_and_the_try_number_and_writes_the_history_row_of_the_write(self):
        r = Rig(HUMAN)
        ad = self.adapter(r)
        old = live.body_sha(HUMAN)
        self.assertIs(ad.keep("7", HUMAN, old), True)
        self.assertIn("stamppre.7.%s" % old, r.hist.b.d)
        self.assertIs(ad.keep("7", HUMAN, old, "n" * 64, 1), True)
        row = r.hist.b.d["history.7.%s.%s" % (old, "n" * 64)][0]
        self.assertEqual((row["new_sha"], row["try"]), ("n" * 64, 1))
        self.assertIs(ad.keep("7", HUMAN, old, "n" * 64, 1), True)             # the same row again is the same
        self.assertIs(ad.keep("7", HUMAN, old, "n" * 64, 2), False)            # another try number for the same pair: not kept
        self.assertIs(ad.keep("7", HUMAN, old, "n" * 64, 0), False)
        self.assertIs(ad.keep("7", HUMAN, "0" * 64, "n" * 64, 1), False)       # an old sha that is not the body's

    def test_fix_ticket_driven_through_the_stamp_adapters_makes_an_edit(self):
        r = Rig(HUMAN)
        ad = self.adapter(r)
        fixed = run(HUMAN).dume.live
        calls = []
        def fixer(t, b, reasons):
            calls.append(reasons)
            return fixed
        res = ready_fix.fix_ticket("7", HUMAN, fixer=fixer, lint=ready.ready_lint, write_body=ad.write_body, keep=ad.keep, restamp=ad.restamp, escalate=lambda *a: True, stage=1)
        self.assertEqual((len(calls), res["wrote"]), (1, True), res)
        self.assertEqual(len(edits(r)) >= 1, True)
        self.assertTrue(any(k.startswith("history.7.%s." % live.body_sha(HUMAN)) for k in r.hist.b.d))      # the row of the write
        self.assertEqual(NAMES.findall(r.dume.live)[-1][0], "ready-fix")


class TryRow(unittest.TestCase):
    """PM ruling (AP13): every body write, the fix and the stamp carry-over, has exactly one try row history.<ticket>.<old sha>.<new sha> (old body, new sha, try number, time), stored BEFORE the write."""

    def rows(self, r):
        return {k: v[0] for k, v in r.hist.b.d.items() if k.startswith("history.7.") and k.count(".") == 3}

    def test_the_carry_over_write_has_its_own_try_row_stored_before_the_edit(self):
        r = run(HUMAN)
        final = r.dume.live
        rows = self.rows(r)
        self.assertEqual(len(rows), 2, sorted(rows))
        first = [v for v in rows.values() if v["old_sha"] == live.body_sha(HUMAN)][0]
        second = [v for v in rows.values() if v["old_sha"] != live.body_sha(HUMAN)][0]
        self.assertEqual(second["new_sha"], live.body_sha(final))
        self.assertEqual(second["old_sha"], first["new_sha"])
        self.assertEqual(second["body"], live.norm(r.dume.calls[0][1]["body"]))      # the old body of this write: the fixed body
        self.assertTrue(isinstance(second["try"], int) and second["at"])
        self.assertNotEqual(first["try"], second["try"])
        ev = r.events
        kv = [i for i, e in enumerate(ev) if e[0] == "kv" and e[2] == "history.7.%s.%s" % (second["old_sha"], second["new_sha"])]
        ed = [i for i, e in enumerate(ev) if e[0] == "dume" and e[1] == "issue.body.edit"]
        self.assertEqual((len(kv), len(ed)), (1, 2))
        self.assertTrue(ed[0] < kv[0] < ed[1], (kv, ed))

    def test_a_failing_try_row_for_the_carry_over_means_no_write(self):
        fixed = run(HUMAN).dume.calls[0][1]["body"]
        r = Rig(HUMAN)
        r.hist.guard.refuse = lambda key, mode: key.startswith("history.7.%s." % live.body_sha(fixed))
        with clean_env():
            r.run(["--kv", "--apply", "--state", r.state_file()])
        self.assertEqual(len(edits(r)), 1)
        self.assertEqual(NAMES.findall(r.dume.live), [("some-person", H0)])

    def test_the_same_pair_with_another_try_number_is_still_refused(self):
        r = run(HUMAN)
        (old, new), = [(v["old_sha"], v["new_sha"]) for v in self.rows(r).values() if v["old_sha"] != live.body_sha(HUMAN)]
        reader = tick.Reader(r.dume, r.hist, "req-test", 0, lambda: 1000)
        ad = review_stamp.StampAdapters(r.dume, r.hist, r.items, "t", lambda: 1000, "req-test", 0, reader.fresh_body, notify=lambda t, x: True, doc_of=reader.doc, board_of=r.board_of)
        body = r.hist.b.d["history.7.%s.%s" % (old, new)][0]["body"]
        tn = r.hist.b.d["history.7.%s.%s" % (old, new)][0]["try"]
        self.assertIs(ad.keep("7", body, old, new, tn), True)
        self.assertIs(ad.keep("7", body, old, new, tn + 1), False)


if __name__ == "__main__":
    unittest.main()
