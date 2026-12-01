"""Row 1884, piece d: tools/ready_fix_tick.py, the tower call site of the ready fixer. Every handle is a fake: a fake Dum-E, fake KV handles with a guard, a fake sender. No network, no git, no real KV."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "tools"))
from bifrost import kv_ledger, notifier, points_hash, ready, ready_fix_live as live  # noqa: E402
from test_ready_fix_live import BROKEN, GOOD, UNFIXABLE, Dume, Handle  # noqa: E402
import ready_fix_tick as tick  # noqa: E402

STAMPED = BROKEN + "\n## Review\nREVIEW APPROVE some-person v%s\n" % points_hash.points_hash(BROKEN)      # a body that already holds a REVIEW APPROVE line: the restamp may write
NONE_STAMP = {"pass": True, "codes": [], "stamp": "none"}
CURRENT = {"pass": True, "codes": [], "stamp": "current"}


class ItemsHandle(Handle):
    """The ITEMS bucket as the tool reads it: rows(), failed_lines(), close()."""

    def rows(self):
        return {k: dict(v[0]) for k, v in self.b.d.items() if str(k).isdigit()}

    def failed_lines(self):
        return []

    def close(self):
        pass


class TDume(Dume):
    """A fake Dum-E that also answers issue.get. get_mode: ok | failed | raise."""

    def __init__(self, events, body, get_mode="ok", mode="ok"):
        super().__init__(events, body, mode)
        self.get_mode, self.gets = get_mode, []

    def __call__(self, op, repo, target, payload, requester, key, reason="", wait=90):
        if op == "issue.get":
            self.gets.append((op, repo, target, payload, requester, key, reason))
            self.events.append(("dume", op))
            if self.get_mode == "raise":
                raise OSError("down")
            if self.get_mode == "failed":
                return {"status": "failed", "_data": {str(target): {"body": self.live, "comments": []}}}      # even a reply that carries a body is not trusted when the status is not done
            return {"status": "done", "_data": {str(target): {"body": self.live, "comments": []}}}
        return super().__call__(op, repo, target, payload, requester, key, reason, wait)


class Rig:
    def __init__(self, body, stage=1, owner="owner-a", get_mode="ok", dume_mode="ok", ready_hash="old", store_body=None, verdict=NONE_STAMP):
        self.events = []
        self.items = ItemsHandle(self.events, "items", {"7": ({"stage": stage, "owner": owner, "ready_hash": ready_hash}, 1)})
        self.hist = ItemsHandle(self.events, "hist", {"7": ({"body": body if store_body is None else store_body, "comments": [], "fetched_at": 1}, 1)})
        self.dume = TDume(self.events, body, get_mode, dume_mode)
        self.sent = []
        self.verdict = verdict
        self.tmp = tempfile.mkdtemp()

    def kv_writes(self):
        return [e for e in self.events if e[0] == "kv"]

    def run(self, argv, outbox=None, dume_loader="own", opener=None):
        out = []
        argv = list(argv) + ["--outbox", outbox or os.path.join(self.tmp, "outbox.db")]
        rc = tick.main(argv, out=out.append, opener=opener or (lambda: (self.items, self.hist)), dume_loader=(lambda: self.dume) if dume_loader == "own" else dume_loader,
                       sender=lambda to, text, key: self.sent.append((to, key)), now=lambda: 1000, board_of=lambda doc: self.verdict, clock=lambda: 1000)
        return rc, out

    def state_file(self):
        return os.path.join(self.tmp, "state.json")


def clean_env():
    return mock.patch.dict("os.environ", {}, clear=False)


class DryRun(unittest.TestCase):
    def test_dry_run_writes_nothing_and_sends_nothing(self):
        r = Rig(BROKEN)
        def no_dume():
            raise AssertionError("the dry run must not even load the Dum-E client")
        with clean_env():
            rc, out = r.run(["--kv"], dume_loader=no_dume)
        self.assertEqual((r.dume.calls, r.dume.gets, r.kv_writes(), r.sent), ([], [], [], []))
        self.assertEqual(r.items.b.d["7"][0]["ready_hash"], "old")
        self.assertFalse(os.path.exists(os.path.join(r.tmp, "outbox.db")))
        self.assertTrue(any(x.startswith("WOULD job 7") for x in out), out)
        self.assertIn("dry-run", out[-1])
        self.assertEqual(rc, 0)


class Apply(unittest.TestCase):
    def test_apply_needs_state_and_calls_drive_live(self):
        r = Rig(STAMPED)
        with clean_env(), self.assertRaises(SystemExit) as cm:
            r.run(["--kv", "--apply"])
        self.assertEqual(cm.exception.code, 2)
        self.assertEqual((r.dume.calls, r.dume.gets, r.kv_writes()), ([], [], []))
        with clean_env():
            rc, out = r.run(["--kv", "--apply", "--state", r.state_file()])
        self.assertEqual(r.dume.calls[0][0], "issue.body.edit")           # drive ran live: the fix wrote through Dum-E
        self.assertTrue(ready.ready_lint(r.dume.live)[0])
        self.assertEqual(r.items.b.d["7"][0]["ready_hash"], ready.five_items_hash(r.dume.live))
        self.assertTrue(any(x.startswith("fix 7: fixed") for x in out), out)
        self.assertIn("applied", out[-1])
        self.assertEqual(r.sent, [])
        self.assertTrue(os.path.isfile(r.state_file()))
        self.assertEqual(rc, 0)

    def test_the_kill_switch_turns_the_fix_off(self):
        for off in ("0", "off", "stop"):
            r = Rig(BROKEN)
            with mock.patch.dict("os.environ", {live.ENV: off}):
                rc, out = r.run(["--kv", "--apply", "--state", r.state_file()])
            self.assertEqual([c for c in r.dume.calls if c[0] == "issue.body.edit"], [], off)
            self.assertEqual(r.items.b.d["7"][0]["ready_hash"], "old", off)
            self.assertEqual(len(r.sent), 1, off)                          # as before: the one job to the owner
            self.assertIn("fix=off", out[-1])
        r = Rig(BROKEN)
        with clean_env():
            r.run(["--kv", "--apply", "--state", r.state_file()])
        self.assertEqual(len([c for c in r.dume.calls if c[0] == "issue.body.edit"]), 1)      # the same run without the switch edits

    def test_a_failed_issue_get_is_not_checked_and_nothing_is_edited(self):
        for mode in ("failed", "raise"):
            r = Rig(BROKEN, get_mode=mode)
            with clean_env():
                rc, out = r.run(["--kv", "--apply", "--state", r.state_file()])
            self.assertEqual([c for c in r.dume.calls if c[0] == "issue.body.edit"], [], mode)
            self.assertEqual(r.kv_writes(), [], mode)
            self.assertEqual(r.sent, [], mode)
            self.assertTrue(any("NOT CHECKED: ticket 7: the body was not read" in x for x in out), out)
            self.assertEqual(rc, 1)


class Reading(unittest.TestCase):
    def test_fresh_body_is_dume_issue_get_with_the_given_requester(self):
        r = Rig(BROKEN)
        got = []

        def send(op, repo, target, payload, requester, key, reason="", wait=90):
            got.append((op, repo, target, payload, requester, key, wait))
            return r.dume(op, repo, target, payload, requester, key, reason, wait)
        rd = tick.Reader(send, r.hist, "someone-else", 33, clock=lambda: 1000)
        self.assertEqual(rd.fresh_body("7"), BROKEN)
        self.assertEqual(rd.fresh_body("7"), BROKEN)
        self.assertEqual([g[:5] for g in got], [("issue.get", "plan", "7", {}, "someone-else")] * 2)
        self.assertEqual(got[0][6], 33)
        self.assertNotEqual(got[0][5], got[1][5])                          # a new key per read: a repeat would be answered with the old result
        r.dume.get_mode = "raise"
        self.assertIsNone(rd.fresh_body("7"))                              # never raises
        r.dume.get_mode = "failed"
        self.assertIsNone(rd.fresh_body("7"))
        self.assertEqual(tick.REQUESTER_DEFAULT, "jarvis")
        out = []
        r2 = Rig(BROKEN)
        with clean_env():
            tick.main(["--kv", "--apply", "--state", r2.state_file(), "--requester", "req-x", "--outbox", os.path.join(r2.tmp, "o.db")], out=out.append, opener=lambda: (r2.items, r2.hist),
                      dume_loader=lambda: r2.dume, sender=lambda *a: None, now=lambda: 1000, board_of=lambda d: NONE_STAMP, clock=lambda: 1000)
        self.assertTrue(r2.dume.gets and all(g[4] == "req-x" for g in r2.dume.gets))     # the flag reaches the issue.get
        self.assertEqual({c[0] for c in r2.dume.calls}, {"issue.body.edit"})

    def test_the_store_copy_counts_only_when_fetched_after_the_request(self):
        """No cache inside the compare-and-set: an issue.get reply with no _data body is None even when a fresh stored copy exists, and the fix is then NOT CHECKED with no edit."""
        r = Rig(BROKEN)
        send = lambda *a, **k: {"status": "done"}
        r.hist.b.d["7"] = ({"body": BROKEN, "comments": [], "fetched_at": 1001}, 1)      # fresh: newer than the request
        self.assertIsNone(tick.Reader(send, r.hist, "x", clock=lambda: 1000).fresh_body("7"))
        self.assertEqual(tick.Reader(lambda *a, **k: r.dume(*a, **k), r.hist, "x", clock=lambda: 1000).fresh_body("7"), BROKEN)      # a body in the reply is read
        r2 = Rig(BROKEN)
        r2.hist.b.d["7"] = ({"body": BROKEN, "comments": [], "fetched_at": 10 ** 9}, 1)
        out = []
        with clean_env():
            rc = tick.main(["--kv", "--apply", "--state", r2.state_file(), "--outbox", os.path.join(r2.tmp, "o.db")], out=out.append, opener=lambda: (r2.items, r2.hist),
                           dume_loader=lambda: send, sender=lambda *a: None, now=lambda: 1000, board_of=lambda d: NONE_STAMP, clock=lambda: 1000)
        self.assertEqual((rc, r2.kv_writes(), r2.dume.calls), (1, [], []))
        self.assertTrue(any("NOT CHECKED: ticket 7: the body was not read" in x for x in out), out)


class Between(unittest.TestCase):
    def test_live_state_survives_between_runs_one_job_per_body(self):
        r = Rig(UNFIXABLE, stage=0)
        st = r.state_file()
        with clean_env():
            r.run(["--kv", "--apply", "--state", st], outbox=os.path.join(r.tmp, "o1.db"))
            self.assertEqual(len(r.sent), len(notifier.ESCALATE_TO))      # the one note to each recipient
            saved = json.load(open(st))["state"]
            self.assertIn("7", saved)
            r2 = Rig(UNFIXABLE, stage=0)                                   # a new process: new handles, the same state file, another outbox (so the notifier's own dedupe is not what holds)
            r2.tmp = r.tmp
            rc, out = r2.run(["--kv", "--apply", "--state", st], outbox=os.path.join(r.tmp, "o2.db"))
            self.assertEqual(r2.sent, [])                                  # once per body: no second job
            self.assertEqual(r2.dume.calls, [])
            r3 = Rig(UNFIXABLE, stage=0)                                   # without the state file the job goes out again
            r3.tmp = r.tmp
            r3.run(["--kv", "--apply", "--state", os.path.join(r.tmp, "fresh.json")], outbox=os.path.join(r.tmp, "o3.db"))
            self.assertEqual(len(r3.sent), len(notifier.ESCALATE_TO))

    def test_the_state_is_saved_atomically_after_every_apply_sweep(self):
        r = Rig(UNFIXABLE, stage=0)
        with clean_env():
            r.run(["--kv", "--apply", "--state", r.state_file()])
        self.assertFalse(os.path.exists(r.state_file() + ".tmp"))
        self.assertIsInstance(json.load(open(r.state_file()))["state"], dict)


class Notify(unittest.TestCase):
    def test_notify_is_bound_to_the_sender_and_the_clock(self):
        tmp = tempfile.mkdtemp()
        calls = []
        n = tick.make_notify(os.path.join(tmp, "o.db"), lambda to, text, key: calls.append((to, text)), lambda: 1000)
        res = n("7", "the note")
        self.assertEqual((res["status"], res["sent"]), ("sent", list(notifier.ESCALATE_TO)))
        self.assertEqual(calls, [(to, "the note") for to in notifier.ESCALATE_TO])
        self.assertEqual(n("7", "the note")["status"], "duplicate")        # same ticket, text and day (the clock is the bound one): nothing goes out again
        self.assertEqual(len(calls), len(notifier.ESCALATE_TO))
        con = notifier.open_outbox(os.path.join(tmp, "o.db"))
        self.assertEqual({r[0] for r in con.execute("SELECT created_ts FROM outbox")}, {1000})
        con.close()
        r = Rig(UNFIXABLE, stage=0)                                        # and the tool hands it to Live: the text is the AP7 text
        with clean_env():
            r.run(["--kv", "--apply", "--state", r.state_file()])
        self.assertEqual(len(r.sent), len(notifier.ESCALATE_TO))

    def test_a_failing_sender_is_not_checked_and_does_not_stop_the_sweep(self):
        r = Rig(UNFIXABLE, stage=0)
        r.items.b.d["8"] = ({"stage": 0, "owner": "owner-b", "ready_hash": "old"}, 1)
        r.hist.b.d["8"] = ({"body": UNFIXABLE, "comments": [], "fetched_at": 1}, 1)
        def boom(*a):
            raise RuntimeError("send failed")
        out = []
        with clean_env():
            rc = tick.main(["--kv", "--apply", "--state", r.state_file(), "--outbox", os.path.join(r.tmp, "o.db")], out=out.append, opener=lambda: (r.items, r.hist),
                           dume_loader=lambda: r.dume, sender=boom, now=lambda: 1000, board_of=lambda d: NONE_STAMP, clock=lambda: 1000)
        self.assertEqual(rc, 1, out)
        self.assertTrue(any(x.startswith("fix 7") for x in out), out)      # the failed send is listed, not hidden
        self.assertTrue(any(x.startswith("fix 8") for x in out), out)      # the sweep went on to the next ticket


class Exits(unittest.TestCase):
    def test_exit_codes(self):
        r = Rig(GOOD, verdict=CURRENT, ready_hash=ready.five_items_hash(GOOD))
        with clean_env():
            rc, out = r.run(["--kv"])
            self.assertEqual(rc, 0, out)                                   # a clean dry sweep
            r_nb = Rig(GOOD, verdict=CURRENT, store_body="x")
            r_nb.hist.b.d.pop("7")
            rc, out = r_nb.run(["--kv"])
            self.assertEqual(rc, 1, out)                                   # a body not read is NOT CHECKED
            with self.assertRaises(SystemExit) as cm:
                tick.main([], out=lambda x: None)
            self.assertEqual(cm.exception.code, 2)                         # no --kv
            opened = []
            self.assertEqual(r.run(["--kv", "--db", "x.db"], opener=lambda: opened.append(1))[0], 2)
            self.assertEqual(opened, [])                                   # --db with --kv: refused before anything is opened
            bad = os.path.join(r.tmp, "bad.json")
            Path(bad).write_text("{not json")
            self.assertEqual(r.run(["--kv", "--state", bad])[0], 2)
            def unreachable():
                raise kv_ledger.NotChecked("NOT CHECKED: live KV not reachable: test")
            self.assertEqual(r.run(["--kv"], opener=unreachable)[0], 2)
            self.assertEqual(r.run(["--kv", "--apply", "--state", r.state_file()], dume_loader=unreachable)[0], 2)      # the tower Dum-E client is not there
            self.assertEqual(r.dume.calls, [])


class ReadyHashPin(unittest.TestCase):
    """Row 1884 (the proof Jarvis asked for): ready_hash is NOT the board REVIEW stamp. See docs/ready-fix-install.md, section 'ready_hash vs the board review stamp'."""

    def test_the_kv_restamp_changes_only_the_kv_field_and_sends_no_comment(self):
        r = Rig(STAMPED)
        before = dict(r.items.b.d["7"][0])
        with clean_env():
            r.run(["--kv", "--apply", "--state", r.state_file()])
        after = r.items.b.d["7"][0]
        self.assertEqual({k for k in after if after[k] != before.get(k)}, {"ready_hash"})
        self.assertEqual({c[0] for c in r.dume.calls}, {"issue.body.edit"})        # no issue.comment (the board line is written by the body edit, see test_g11_review_stamp)

    def test_ready_hash_is_sha256_of_the_section_the_board_stamp_is_sha1_of_other_text(self):
        wo = os.environ.get("BIFROST_WO") or os.path.expanduser("~/wo")
        path = os.path.join(wo, "gates", "ticket_lint.py")
        h = ready.five_items_hash(GOOD)
        self.assertEqual(len(h), 64)
        self.assertEqual(h, ready.five_items_hash(GOOD + "\n## Words\nx\n"))      # text outside the five items does not change it (the board stamp covers points, words and DoD)
        if not os.path.isfile(path):
            return      # NOT CHECKED on a box without the tower file (said in docs/ready-fix-install.md); the checks above are repo-only
        sys.path.insert(0, os.path.dirname(path))
        import ticket_lint as tl
        secs, _ = tl.split_sections(GOOD)
        self.assertEqual(len(tl.points_hash(secs)), 40)
        body = GOOD + "\nREVIEW APPROVE x v%s\n" % h[:8]
        self.assertNotEqual(tl.review_status(body, [])[0], "CURRENT")          # a stamp made from ready_hash is not a current board stamp


if __name__ == "__main__":
    unittest.main()
