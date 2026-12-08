"""Row 2219 (Bifrost defect): the merge done-check wired into the merge path (T28). After merge_tick_run has recorded a merge, the done-check runs on the merged PR from the stored Dum-E PR doc (no gh call);
an unmet case becomes ONE MERGE_DONE_CHECK_FAILED record on the row and ONE DONE-CHECK line to Wanda through notifier.notify; a pass is recorded on the row; unreadable input is NOT CHECKED; dry unless DIR/done-check.live is a regular non-empty file.
Stubs and tmp dirs only: no live KV, no live send, no GitHub, no mirror."""
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, os.path.join(HERE, ".."))
try:
    import dume_reads  # noqa: F401  (the tower module, when this box has it)
except ImportError:
    _stub = types.ModuleType("dume_reads")      # CI has no ~/wo: a stand-in with the one name done_check catches
    _stub.NotChecked = type("NotChecked", (Exception,), {})
    sys.modules["dume_reads"] = _stub
from tests import kvfake_merge as fk  # noqa: E402
from tests.test_kv_merge_event import krow  # noqa: E402
from tests.test_w9_4b_poller import EVENTS, Fake, H  # noqa: E402
from bifrost import merge_event  # noqa: E402
from tower import done_check  # noqa: E402
import merge_tick_run  # noqa: E402
from tests.fake_stage_sender import with_fake_sender  # noqa: E402

PLAN = "org/plan"
MERGE_SHA = "%040x" % 8
TESTFILE = "engine/tests/test_x.py"
TEXT = "def test_x():\n    pass\n"
MET = "## Point map\n| AP1 | Met | `%s:1` | `test_x` |\n| AP2 | Met | `%s:2` | `test_x` |\n" % (TESTFILE, TESTFILE)
UNMET = "## Point map\n| AP1 | Met | `%s:1` | `test_x` |\n| AP2 | Partial | `%s:2` | `test_x` |\n" % (TESTFILE, TESTFILE)


def doc(body, head=H, merged=True):
    return {"pr_state": "closed", "pr_merged": merged, "head_sha": head, "pr_body": body, "comments": []}


def fake_file_at(repo, path, ref):
    return TEXT if path == TESTFILE else None


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.sd = d.name
        Path(self.sd, "poll.json").write_text(json.dumps({"last_id": 50}))
        Path(self.sd, "items.json").write_text("[]")
        p = mock.patch.object(done_check, "file_at", fake_file_at)
        p.start()
        self.addCleanup(p.stop)
        self.kv = fk.kvl({"7": krow(pr=11)})
        self.sent = []
        self.docs = {11: doc(MET)}
        self.fetch = Fake(EVENTS[:2], per_page=30)

    def sender(self, to, text, key):
        self.sent.append((to, text, key))

    def again(self):
        Path(self.sd, "poll.json").write_text(json.dumps({"last_id": 50}))
        self.fetch = Fake(EVENTS[:2], per_page=30)

    def reopen(self, by):
        n = with_fake_sender(fk.kv_ledger.KVLedger(self.kv.bucket, self.kv.guard, by="t"))
        n.bucket = self.kv.bucket
        return n

    def live(self):
        Path(self.sd, "done-check.live").write_text("live\n")

    def doc_of(self, pr):
        if pr not in self.docs:
            raise RuntimeError("NOT_CHECKED: no stored pr doc for %s" % pr)
        return self.docs[pr]

    def run_it(self, extra=(), sender=None, doc_of=None, check_of=None):
        lines = []
        rc = merge_tick_run.main(["--repo", PLAN, "--state-dir", self.sd] + list(extra), fetch=self.fetch, opener=self.reopen, client=lambda *a: {"status": "done"},
                                 out=lines.append, sender=sender or self.sender, doc_of=doc_of or self.doc_of, check_of=check_of)
        return rc, "\n".join(lines)

    def row(self):
        return self.kv.bucket.row("7")

    def state(self):
        p = Path(self.sd, "done-check-state.json")
        return json.loads(p.read_text()) if p.exists() else None


class Defect2219(Base):
    def test_an_unmet_case_gives_one_event_and_one_line_to_wanda(self):
        self.docs[11] = doc(UNMET)
        self.live()
        rc, out = self.run_it()
        dc = self.row()["done_check"]
        self.assertEqual(dc["result"], "fail")
        self.assertEqual([dc["envelope"]["event"]["type"]], ["MERGE_DONE_CHECK_FAILED"])
        self.assertEqual((dc["envelope"]["ticket"], dc["envelope"]["event"]["pr"], dc["envelope"]["event"]["sha"]), ("7", 11, MERGE_SHA))
        self.assertEqual(len(self.sent), 1)
        to, text, _key = self.sent[0]
        self.assertEqual(to, "Wanda")
        for word in ("DONE-CHECK", "11", "7", "AP2"):
            self.assertIn(word, text)

    def test_all_met_records_a_pass_and_a_repeat_sends_nothing(self):
        self.live()
        self.run_it()
        self.assertEqual(self.row()["done_check"]["result"], "pass")
        self.assertEqual(self.sent, [])
        rev = self.kv.bucket.rev
        self.again()
        self.run_it()      # the same merge offered again
        self.assertEqual((self.kv.bucket.rev, self.sent), (rev, []))
        self.assertEqual(len(self.state()), 1)      # one key (row + merge sha), no second entry

    def test_an_unreadable_case_is_not_checked_never_a_pass(self):
        def pending(doc_):
            return lambda pr: doc_
        cases = {"no doc": pending(None), "doc raises": None, "no body": pending(doc("")), "mirror pending": None}
        for name, d_of in cases.items():
            state, rec, note = {}, [], []
            ev = {"event_id": "m", "name": "MERGED", "source": "github", "ticket": "7", "pr": 11, "evidence": MERGE_SHA, "head_sha": H, "time": "2026-11-28T10:00:00Z", "actor": "x"}

            def boom(pr):
                raise RuntimeError("NOT_CHECKED: pr.diff pending")

            def mirror(repo, path, ref):
                raise done_check.DR.NotChecked("NOT_CHECKED: head not in the mirror")
            if name == "doc raises":
                d_of = boom
            if name == "mirror pending":
                d_of = pending(doc(MET))
            with mock.patch.object(done_check, "file_at", mirror if name == "mirror pending" else fake_file_at):
                rep = merge_event.done_check_wire([ev], state, d_of, done_check.check_merged, live=True, record=lambda t, p: rec.append((t, p)), notify=lambda t, r, k: note.append((t, r, k)) or "sent")
            self.assertEqual((rec, note), ([], []), name)
            self.assertEqual([v["status"] for v in state.values()], ["not_checked"], name)
            self.assertTrue(any("NOT CHECKED" in ln for ln in rep["lines"]), name)
            self.assertFalse(any("pass" in str(v.get("status")) for v in state.values()), name)

    def test_a_failed_send_keeps_the_event_and_marks_nothing_sent(self):
        self.docs[11] = doc(UNMET)
        self.live()

        def bad(to, text, key):
            raise RuntimeError("send down")
        self.run_it(sender=bad)
        st = self.state()
        self.assertEqual([(v["status"], v["recorded"], v["sent"]) for v in st.values()], [("fail", True, False)])
        first = dict(self.row()["done_check"])
        rev = self.kv.bucket.rev
        self.run_it(sender=bad)      # still down: nothing marked sent, the event is not written again
        self.assertEqual([v["sent"] for v in self.state().values()], [False])
        self.assertEqual((self.kv.bucket.rev, self.row()["done_check"]), (rev, first))
        self.sent.clear()
        self.run_it()      # the sender is back: the same line goes out once and is marked sent
        self.assertEqual([v["sent"] for v in self.state().values()], [True])
        self.assertEqual(len([s for s in self.sent if s[0] == "Wanda" and "DONE-CHECK" in s[1]]), 1)
        self.assertEqual((self.kv.bucket.rev, self.row()["done_check"]), (rev, first))

    def test_hostile_pr_input_is_not_checked_without_a_crash(self):
        big = "x\n" * 100000
        fake_closes = "Closes allowed\n"
        base = {"event_id": "m", "name": "MERGED", "source": "github", "ticket": "7", "pr": 11, "evidence": MERGE_SHA, "head_sha": H, "time": "2026-11-28T10:00:00Z", "actor": "x"}
        cases = [("100000 lines", dict(base), doc(big + MET)), ("bool pr", dict(base, pr=True), doc(MET)), ("negative pr", dict(base, pr=-3), doc(MET)),
                 ("ticket None", dict(base, ticket=None), doc(MET)), ("fake Closes allowed", dict(base), doc(UNMET + fake_closes)),
                 ("head with newline", dict(base, head_sha=H[:-1] + "\n"), doc(MET, head=H[:-1] + "\n"))]
        got = 0
        for name, ev, d in cases:
            state, rec, note = {}, [], []
            rep = merge_event.done_check_wire([ev], state, lambda pr, d=d: d, done_check.check_merged, live=True, record=lambda t, p: rec.append(p), notify=lambda t, r, k: note.append(r) or "sent")
            self.assertEqual((rec, note), ([], []), name)
            self.assertTrue(any("NOT CHECKED" in ln for ln in rep["lines"]), name)
            got += 1
        self.assertEqual(got, 6)
        for bad in (doc(MET, head="short"), doc(MET, merged=False), "not a dict", None, {"pr_body": 5}):
            self.assertEqual(done_check.check_merged(bad, 11, "7")["verdict"], "not_checked")

    def test_dry_is_the_default_and_the_flag_is_checked_each_run(self):
        self.docs[11] = doc(UNMET)
        flag = Path(self.sd, "done-check.live")
        self.assertFalse(merge_tick_run.live_flag(self.sd))      # absent
        flag.write_text("")
        self.assertFalse(merge_tick_run.live_flag(self.sd))      # empty file
        flag.unlink()
        target = Path(self.sd, "elsewhere")
        target.write_text("live")
        flag.symlink_to(target)
        self.assertFalse(merge_tick_run.live_flag(self.sd))      # symlink
        flag.unlink()
        flag.mkdir()
        self.assertFalse(merge_tick_run.live_flag(self.sd))      # directory
        flag.rmdir()
        rc, out = self.run_it()      # dry: lists what it would do, writes and sends nothing
        self.assertNotIn("done_check", self.row())
        self.assertEqual((self.sent, self.state()), ([], None))
        self.assertIn("DONE-CHECK dry", out)
        self.assertIn("AP2", out)
        flag.write_text("live\n")
        self.assertTrue(merge_tick_run.live_flag(self.sd))
        self.kv = fk.kvl({"7": krow(pr=11)})      # the flag is read again at this run
        self.again()
        self.run_it()
        self.assertEqual(self.row()["done_check"]["result"], "fail")
        self.assertEqual(len(self.sent), 1)

    def test_a_failed_done_check_never_changes_the_recorded_merge(self):
        self.docs[11] = doc(UNMET)
        self.run_it(["--no-done-check"])
        base = dict(self.row())
        self.assertNotIn("done_check", base)
        self.kv = fk.kvl({"7": krow(pr=11)})
        self.again()
        self.live()
        self.run_it()
        after = dict(self.row())
        self.assertEqual(after.pop("done_check")["result"], "fail")
        self.assertEqual(after, base)      # the merge write is the same, stage included
        self.assertEqual(Path(self.sd, "merge-events.json").read_text(), "[]")      # the merge event is dropped as before
        self.kv = fk.kvl({"7": krow(pr=11)})      # a check that raises: the merge is still recorded, the run says NOT CHECKED
        self.again()

        def raises(*a, **k):
            raise RuntimeError("boom")
        rc, out = self.run_it(check_of=raises)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", out)
        self.assertEqual({k: v for k, v in self.row().items() if k != "done_check"}, base)

class Defect2219Resolved(Base):
    """The done-check call site takes the ticket the tick used (the KV pr field), never a blocked event."""
    def merged(self, **k):
        return dict({"event_id": "m", "name": "MERGED", "source": "github", "ticket": None, "pr": 11, "evidence": MERGE_SHA, "head_sha": H, "time": "2026-11-28T10:00:00Z", "actor": "x"}, **k)

    def run_with(self, ev, extra_patch=None):
        Path(self.sd, "merge-events.json").write_text(json.dumps([ev]))
        self.fetch = Fake([], per_page=30)
        self.live()
        seen = []

        def check(d, pr, t, head=None):
            seen.append((pr, t))
            return done_check.check_merged(d, pr, t, head=head, repo=PLAN)
        if extra_patch:
            with extra_patch:
                rc, out = self.run_it(check_of=check)
        else:
            rc, out = self.run_it(check_of=check)
        return seen, rc, out

    def test_a_merged_event_with_no_ticket_reaches_the_done_check_with_the_kv_ticket(self):
        seen, rc, out = self.run_with(self.merged())
        self.assertEqual(seen, [(11, "7")])
        self.assertEqual(self.row()["done_check"]["result"], "pass")

    def test_a_blocked_event_is_never_recorded(self):
        seen, rc, out = self.run_with(self.merged(ticket="9"))      # the event names row 9, the KV pr field row 7
        self.assertEqual(seen, [])
        self.assertNotIn("done_check", self.row())
        self.assertEqual(self.sent, [])

    def test_rows_that_are_not_a_mapping_skip_all_and_do_not_crash(self):
        real = merge_tick_run.merge_tick.resolve_tickets
        calls = []

        def second_raises(events, rows):
            calls.append(1)
            if len(calls) == 1:
                return real(events, rows)      # the prune sees the rows as a mapping and drops the merge
            raise merge_tick_run.merge_tick.kv_ledger.NotChecked("NOT CHECKED: the KV rows are not a mapping (list)")
        seen, rc, out = self.run_with(self.merged(ticket="7"), mock.patch.object(merge_tick_run.merge_tick, "resolve_tickets", second_raises))
        self.assertEqual(len(calls), 2)
        self.assertEqual(seen, [])
        self.assertNotIn("done_check", self.row())
        self.assertIn("merge-tick-run", out)


class Defect2219BadHead(Base):
    """Review CHANGES at fad7c5b1: a bad event head is NOT CHECKED rc 2 (also dry); the pending file is written after the done-check."""
    def merged(self, **k):
        return dict({"event_id": "m", "name": "MERGED", "source": "github", "ticket": None, "pr": 11, "evidence": MERGE_SHA, "head_sha": H, "time": "2026-11-28T10:00:00Z", "actor": "x"}, **k)

    def pend(self):
        return Path(self.sd, "merge-events.json")

    def start(self, ev, live=False):
        self.pend().write_text(json.dumps([ev]))
        self.fetch = Fake([], per_page=30)
        if live:
            self.live()

    def test_a_bad_event_head_is_not_checked_rc_2_never_a_skip(self):
        bad = {"short": H[:12], "UPPER": ("ab" * 20).upper(), "newline": H + "\n", "None": None, "list": [H], "empty": ""}
        for name, head in bad.items():
            for live in (False, True):
                self.kv = fk.kvl({"7": krow(pr=11)})
                self.state_reset()
                self.start(self.merged(head_sha=head), live)
                seen = []
                rc, out = self.run_it(check_of=lambda d, pr, t, head=None: seen.append(head) or done_check.check_merged(d, pr, t, head=head, repo=PLAN))
                tag = "%s live=%s" % (name, live)
                self.assertEqual(rc, 2, tag)
                self.assertIn("NOT CHECKED", out, tag)
                self.assertEqual(seen, [], tag)      # the check is never called with head None (= skip)
                self.assertNotIn("done_check", self.row(), tag)
                self.assertEqual(len(json.loads(self.pend().read_text())), 1, tag)      # kept for retry

    def state_reset(self):
        p = Path(self.sd, "done-check-state.json")
        if p.exists():
            p.unlink()
        lf = Path(self.sd, "done-check.live")
        if lf.exists():
            lf.unlink()

    def test_a_dry_run_gives_rc_2_on_a_not_checked_and_writes_nothing(self):
        self.docs[11] = doc(None)
        self.start(self.merged(ticket="7"))
        rc, out = self.run_it(doc_of=lambda pr: None)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", out)
        self.assertEqual((self.state(), len(json.loads(self.pend().read_text()))), (None, 1))

    def test_a_dry_run_leaves_the_pending_file_intact(self):
        self.start(self.merged(ticket="7"))
        before = self.pend().read_text()
        rc, out = self.run_it()
        self.assertNotIn("NOT CHECKED: done-check", out)      # (rc 2 here is the dry board sweep, not the done-check)
        self.assertEqual(self.pend().read_text(), before)
        self.assertEqual(self.sent, [])

    def test_a_crash_between_the_check_and_the_write_leaves_pending_intact(self):
        self.start(self.merged(ticket="7"), live=True)
        before = self.pend().read_text()
        with mock.patch.object(merge_tick_run, "_done_check", side_effect=RuntimeError("crash")):
            rc, out = self.run_it()
        self.assertEqual(rc, 2)
        self.assertEqual(self.pend().read_text(), before)
        rc, out = self.run_it()      # the next run: the check completes, now the event is dropped
        self.assertEqual(self.row()["done_check"]["result"], "pass")
        self.assertEqual(self.pend().read_text(), "[]")

    def test_the_write_comes_after_the_check(self):
        self.start(self.merged(ticket="7"), live=True)
        order = []
        real_w, real_c = merge_tick_run.atomic_write, merge_tick_run._done_check
        merge_tick_run.atomic_write = lambda p, v: (order.append("write:" + os.path.basename(p)), real_w(p, v))[1]
        merge_tick_run._done_check = lambda *a, **k: (order.append("check"), real_c(*a, **k))[1]
        try:
            self.run_it()
        finally:
            merge_tick_run.atomic_write, merge_tick_run._done_check = real_w, real_c
        self.assertLess(order.index("check"), order.index("write:merge-events.json"))

    def test_no_sender_leaves_the_pending_file_intact(self):
        self.start(self.merged(ticket="7"), live=True)
        before = self.pend().read_text()
        with mock.patch.dict(os.environ, {}, clear=False), mock.patch.object(merge_tick_run, "_dc_sender", lambda: None):
            lines = []
            rc = merge_tick_run.main(["--repo", PLAN, "--state-dir", self.sd], fetch=self.fetch, opener=self.reopen, client=lambda *a: {"status": "done"},
                                     out=lines.append, sender=None, doc_of=self.doc_of)
        self.assertEqual(rc, 2)
        self.assertIn("no sender", "\n".join(lines))
        self.assertEqual(self.pend().read_text(), before)



class Defect2219DefaultOn(Base):
    """A tick run WITHOUT --no-done-check executes the done-check (dry and live); only the flag turns it off."""
    def counting(self):
        seen = []

        def check(d, pr, t, head=None):
            seen.append((pr, t, head))
            return done_check.check_merged(d, pr, t, head=head, repo=PLAN)
        return seen, check

    def test_the_done_check_runs_by_default_without_the_off_flag(self):
        seen, check = self.counting()
        rc, out = self.run_it(check_of=check)      # no --no-done-check, no live flag: dry, but the check is called
        self.assertEqual(seen, [(11, "7", H)])
        self.assertIn("DONE-CHECK dry", out)
        self.assertNotIn("NOT CHECKED: done-check", out)      # (rc 2 here is the dry board sweep with no items)
        self.assertEqual((self.sent, self.state()), ([], None))
        self.kv = fk.kvl({"7": krow(pr=11)})
        self.again()
        seen2, check2 = self.counting()
        self.run_it(["--no-done-check"], check_of=check2)      # only the flag turns it off
        self.assertEqual(seen2, [])

    def test_a_live_default_run_records_a_failing_check_and_a_not_checked_head_blocks_the_record(self):
        self.docs[11] = doc(UNMET)
        self.live()
        seen, check = self.counting()
        rc, out = self.run_it(check_of=check)
        self.assertEqual(len(seen), 1)
        self.assertEqual(self.row()["done_check"]["result"], "fail")
        self.assertEqual(len(self.sent), 1)
        self.kv = fk.kvl({"7": krow(pr=11)})      # a NOT CHECKED head (the stored doc has no head): nothing recorded, nothing sent, rc 2, event kept
        self.state_reset()
        self.sent.clear()
        self.live()
        self.pend = Path(self.sd, "merge-events.json")
        self.pend.write_text(json.dumps([{"event_id": "m", "name": "MERGED", "source": "github", "ticket": "7", "pr": 11, "evidence": MERGE_SHA, "head_sha": "zz", "time": "2026-11-28T10:00:00Z", "actor": "x"}]))
        self.fetch = Fake([], per_page=30)
        rc, out = self.run_it(check_of=check)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", out)
        self.assertNotIn("done_check", self.row())
        self.assertEqual(self.sent, [])
        self.assertEqual(len(json.loads(self.pend.read_text())), 1)

    def test_an_empty_tick_never_imports_the_done_check_modules(self):
        import builtins
        real = builtins.__import__

        def no_reader(name, g=None, l=None, fromlist=(), level=0):
            if name == "tower" and "done_check" in (fromlist or ()):
                raise ModuleNotFoundError("No module named 'dume_reads'")
            return real(name, g, l, fromlist, level)
        ns = types.SimpleNamespace(repo=PLAN)
        with mock.patch.object(builtins, "__import__", no_reader):
            self.assertIs(merge_tick_run._done_check(ns, self.sd, [], None, None, None, None, lambda s: None, None), False)

    def state_reset(self):
        for n in ("done-check-state.json", "done-check.live"):
            p = Path(self.sd, n)
            if p.exists():
                p.unlink()

if __name__ == "__main__":
    unittest.main()
