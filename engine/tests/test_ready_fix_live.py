"""Row 1884, piece c: the live wiring of the ready fixer (ready_fix_live) with a fake Dum-E client and a fake guarded KV (create-once, compare-and-set on the revision)."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import notifier, ready, ready_driver, ready_fix_live as live  # noqa: E402

FX = Path(__file__).resolve().parent / "fixtures" / "ready"
GOOD = (FX / "pass_ten.md").read_text()
UNFIXABLE = (FX / "fail_four.md").read_text()
BROKEN = GOOD.replace("Size: M", "Size : m").replace("## Five items", "**Five items**")      # the deterministic fixer repairs this
OK_LINT = {"pass": True, "codes": [], "stamp": "current"}


class Guard:
    """The guarded write: by required, create fails when the key exists, update needs last == the stored revision. Records every write in the shared event list."""

    def __init__(self, events, name):
        self.events, self.name, self.refuse, self.ret = events, name, None, "rev"

    def write(self, b, key, new, *, by, cmd, mode="update", last=None, old=None, reason="", log_path=None):
        if self.refuse and self.refuse(key, mode):
            raise PermissionError("refused by the guard")
        if not by:
            raise PermissionError("by required")
        if mode == "create" and key in b.d:
            raise KeyError("exists")
        if mode == "update" and (key not in b.d or b.d[key][1] != last):
            raise KeyError("wrong last sequence")
        b.d[key] = (dict(new), b.d.get(key, (None, 0))[1] + 1)
        self.events.append(("kv", self.name, key, cmd, mode))
        return b.d[key][1] if self.ret == "rev" else self.ret


class Bucket:
    def __init__(self, d=None):
        self.d = d or {}


class Handle:
    """KVLedger-like: get, _run, guard, b, by, log_path."""

    def __init__(self, events, name, d=None):
        self.b, self.by, self.log_path = Bucket(d), "sweep", None
        self.guard = Guard(events, name)

    def get(self, key):
        v = self.b.d.get(str(key))
        return None if v is None else (dict(v[0]), v[1])

    def _run(self, x):
        return x


class Dume:
    """A fake Dum-E, real shape: op issue.body.edit, payload {body} only, no sha and no CAS. noop when the body is equal, else it writes. mode: ok | denied | conflict | failed | held | dry_run | silent (says done, writes nothing)."""

    def __init__(self, events, body, mode="ok"):
        self.events, self.live, self.mode, self.calls = events, body, mode, []

    def __call__(self, op, repo, target, payload, requester, key, reason="", wait=90):
        self.calls.append((op, payload))
        self.events.append(("dume", op))
        if self.mode in ("conflict", "failed", "held", "dry_run"):
            return {"status": self.mode}
        if self.mode == "denied":
            return {"status": "error", "detail": {"error": "op not allowed"}}
        if self.mode == "silent":
            return {"status": "done"}
        if self.live == payload["body"]:
            return {"status": "noop"}
        self.live = payload["body"]
        return {"status": "done"}


class Rig:
    def __init__(self, body, stage=1, dume_mode="ok", row_stage=None):
        self.events = []
        self.hist = Handle(self.events, "hist")
        self.items = Handle(self.events, "items", {"7": ({"stage": stage if row_stage is None else row_stage, "stage_numbering": 2, "ready_hash": "old"}, 1)})
        self.dume = Dume(self.events, body, dume_mode)
        self.reads = []
        self.live = live.Live(self.dume, self.hist, self.items, "sweep", lambda: 1000, fresh_body=lambda t: (self.reads.append(t), self.dume.live)[1])
        self.sent, self.moved = [], []

    def tk(self, body, stage=1, stamp="stale", lead="lead-a", stored="x" * 64):
        return {"stage": stage, "body": body, "lead": lead, "lint": {"pass": True, "codes": [], "stamp": stamp}, "stored_hash": stored, "created": 0}

    def drive(self, tickets, **kw):
        return ready_driver.drive(tickets, now=10, live=True, send=self.sent.append, move=self.moved.append, fix=self.live.fix, **kw)


def clean_env():
    return mock.patch.dict("os.environ", {}, clear=False)


class Fixed(unittest.TestCase):
    def test_fixed_end_to_end(self):
        r = Rig(BROKEN)
        with clean_env():
            rep = r.drive({"7": r.tk(BROKEN, stamp="none")})
        self.assertEqual(r.sent, [])
        self.assertEqual(rep["jobs"], [])
        self.assertEqual(rep["fixes"][0]["outcome"], "fixed")
        old = live.body_sha(BROKEN)
        order = [e[:3] if e[0] == "kv" else e for e in r.events]
        self.assertEqual([e[2] for e in order if e[0] == "kv"][:2][0], "history.7.%s" % old)
        i_hist = r.events.index(("kv", "hist", "history.7.%s" % old, "ready_fix.keep", "create"))
        i_edit = r.events.index(("dume", "issue.body.edit"))
        self.assertLess(i_hist, i_edit)                                                   # the history key comes before the edit
        new = r.dume.live
        self.assertEqual(r.dume.calls[0], ("issue.body.edit", {"body": new}))              # the real shape: the body only
        self.assertEqual(len(r.reads), 2)                                                  # the pre-send read (sha = the lint sha) and the post-edit read
        self.assertTrue(ready.ready_lint(new)[0])
        self.assertEqual(r.items.b.d["7"][0]["ready_hash"], ready.five_items_hash(new))   # restamp on the new hash
        self.assertEqual(r.hist.b.d["history.7.%s" % old][0]["body"], BROKEN)             # the full old body is kept

    def test_second_run_writes_nothing(self):
        r = Rig(BROKEN)
        with clean_env():
            r.drive({"7": r.tk(BROKEN, stamp="none")})
            n_ev = len(r.events)
            rep = r.drive({"7": r.tk(r.dume.live, stamp="current", stored=ready.five_items_hash(r.dume.live))})
        self.assertEqual(len(r.events), n_ev)
        self.assertEqual((rep["jobs"], rep["writes"], r.sent), ([], 0, []))

    def test_unfixable_escalates_once_then_is_held(self):
        r = Rig(UNFIXABLE, stage=0)
        with clean_env():
            r.drive({"7": r.tk(UNFIXABLE, stage=0, stamp="none")})
            r.drive({"7": r.tk(UNFIXABLE, stage=0, stamp="none")})
        self.assertEqual(len(r.sent), 1)                       # one job to the lead, the second sweep does not repeat it
        self.assertEqual(r.dume.calls, [])


class Refusals(unittest.TestCase):
    def test_dume_refusal_is_not_checked_no_restamp_one_job(self):
        r = Rig(BROKEN, dume_mode="denied")
        with clean_env():
            rep = r.drive({"7": r.tk(BROKEN, stamp="none")})
        self.assertEqual(r.items.b.d["7"][0]["ready_hash"], "old")
        self.assertEqual(r.dume.live, BROKEN)
        self.assertEqual(len(r.sent), 1)
        self.assertEqual(rep["fixes"][0]["state"], "not_checked")

    def test_failed_held_dry_run_are_not_written_conflict_is_refused(self):
        for mode, want in (("failed", "not_checked"), ("held", "not_checked"), ("dry_run", "not_checked"), ("denied", "not_checked"), ("conflict", "refused")):
            r = Rig(BROKEN, dume_mode=mode)
            with clean_env():
                rep = r.drive({"7": r.tk(BROKEN, stamp="none")})
            self.assertEqual((rep["fixes"][0]["state"], len(r.sent), r.items.b.d["7"][0]["ready_hash"]), (want, 1, "old"), mode)

    def test_stale_cas_not_written_and_escalated(self):
        r = Rig(BROKEN)
        r.dume.live = BROKEN + "\nedited by hand\n"            # the GitHub body moved after the lint ran: our pre-send check catches it
        with clean_env():
            rep = r.drive({"7": r.tk(BROKEN, stamp="none")})
        self.assertEqual(r.dume.live, BROKEN + "\nedited by hand\n")
        self.assertEqual(r.items.b.d["7"][0]["ready_hash"], "old")
        self.assertEqual(len(r.sent), 1)
        self.assertEqual(rep["fixes"][0]["state"], "refused")
        self.assertEqual(r.dume.calls, [])                              # 0 sends

    def test_history_refused_sends_no_edit(self):
        r = Rig(BROKEN)
        r.hist.guard.refuse = lambda key, mode: key.startswith("history.")
        with clean_env():
            r.drive({"7": r.tk(BROKEN, stamp="none")})
        self.assertEqual(r.dume.calls, [])
        self.assertEqual(len(r.sent), 1)

    def test_wrote_record_refused_sends_no_edit(self):
        r = Rig(BROKEN)
        r.hist.guard.refuse = lambda key, mode: key.startswith("wrote.")
        with clean_env():
            r.drive({"7": r.tk(BROKEN, stamp="none")})
        self.assertEqual(r.dume.calls, [])


class Strict(unittest.TestCase):
    def test_keep_returns_a_strict_bool(self):
        for ret in (0, None, False, "rev", 5):
            r = Rig(BROKEN)
            r.hist.guard.ret = ret
            got = r.live.ad.keep("7", BROKEN, live.body_sha(BROKEN))
            self.assertIs(got, ret in ("rev", 5), ret)       # only a revision >= 1 (or True) is written; None, False, 0 are not; always a bool
        r = Rig(BROKEN)
        r.hist.guard.refuse = lambda k, m: True
        self.assertIs(r.live.ad.keep("7", BROKEN, live.body_sha(BROKEN)), False)
        self.assertIs(r.live.ad.keep("7", BROKEN, "0" * 64), False)           # a sha that is not the body's
        for ret in (0, -1, "", True, 1):
            r = Rig(BROKEN)
            r.items.guard.ret = ret
            self.assertIs(r.live.ad.restamp("7", "h" * 64), ret is True or ret == 1, ret)

    def test_keep_with_a_try_number_stores_it_and_is_strict(self):
        r = Rig(BROKEN)
        old, new = live.body_sha(BROKEN), "n" * 64
        for n in (1, 3):
            self.assertIs(r.live.ad.keep("7", BROKEN, old, new + str(n), n), True)
            row = r.hist.b.d["history.7.%s.%s" % (old, new + str(n))][0]
            self.assertEqual((row["try"], row["new_sha"], row["old_sha"], row["body"], row["at"]), (n, new + str(n), old, BROKEN, 1000))
        for bad in ((None, 1), (new, None), (new, 0), (new, True), (new, "1"), ("", 1)):
            self.assertIs(r.live.ad.keep("7", BROKEN, old, *bad), False, bad)

    def test_write_body_and_restamp_are_strict(self):
        r = Rig(BROKEN)
        sha = live.body_sha(BROKEN)
        new = BROKEN.replace("Size : m", "Size: M")
        self.assertIs(r.live.ad.write_body("7", new, expected_sha="1" * 64), False)      # the fresh body is not the one linted: stale
        self.assertEqual(r.dume.calls, [])
        self.assertIs(r.live.ad.write_body("7", new, expected_sha=None), False)
        self.assertIs(r.live.ad.write_body("7", new, expected_sha=sha), True)
        for mode in ("denied", "conflict", "failed", "held", "dry_run", "silent"):
            r2 = Rig(BROKEN, dume_mode=mode)
            self.assertIs(r2.live.ad.write_body("7", new, expected_sha=sha), False, mode)
        orig = Dume.__call__
        Dume.__call__ = lambda self, *a, **k: "queued"
        try:
            self.assertIs(Rig(BROKEN).live.ad.write_body("7", new, expected_sha=sha), False)       # a non-dict reply
        finally:
            Dume.__call__ = orig
        r4 = Rig(BROKEN)
        r4.live.ad.fresh_body = None
        self.assertIs(r4.live.ad.write_body("7", new, expected_sha=sha), False)                    # no reader: no CAS: no send
        self.assertEqual(r4.dume.calls, [])
        r3 = Rig(BROKEN)
        r3.items.guard.ret = None
        self.assertIs(r3.live.ad.restamp("7", "h" * 64), False)
        self.assertIs(Rig(BROKEN).live.ad.restamp("7", "h" * 64), True)


class Switch(unittest.TestCase):
    def test_config_key_values(self):
        for v in (True, "on", "1", "true", "yes", " ON ", "True"):
            self.assertTrue(live.live_enabled(env={}, config={"ready_fix_live": v}), v)
        for v in (False, 0, 1, "false", "off", None, "", [], "no", "0", "maybe", {}):
            self.assertFalse(live.live_enabled(env={}, config={"ready_fix_live": v}), repr(v))
        self.assertTrue(live.live_enabled(env={}, config={}))
        self.assertTrue(live.live_enabled(env={}, config=None))
        self.assertFalse(live.live_enabled(env={live.ENV: "stop"}, config={"ready_fix_live": True}))

    def test_kill_switch_off_gives_the_old_behaviour(self):
        for how in ({"env": {live.ENV: "off"}}, {"cfg": {"ready_fix_live": False}}):
            r = Rig(BROKEN)
            with mock.patch.dict("os.environ", how.get("env", {}), clear=False):
                rep = r.drive({"7": r.tk(BROKEN, stamp="none")}, fix_config=how.get("cfg"))
            self.assertEqual(len(r.sent), 1)
            self.assertEqual((r.dume.calls, r.hist.b.d, rep["fixes"]), ([], {}, []))

    def test_shadow_never_fixes(self):
        r = Rig(BROKEN)
        with clean_env():
            rep = ready_driver.drive({"7": r.tk(BROKEN, stamp="none")}, now=10, live=False, fix=r.live.fix)
        self.assertEqual((r.dume.calls, rep["writes"], len(rep["jobs"])), ([], 0, 1))

    def test_default_is_on(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertTrue(live.live_enabled())


class Stage(unittest.TestCase):
    def test_stage_two_or_more_is_untouched(self):
        r = Rig(BROKEN, stage=2)
        with clean_env():
            rep = r.drive({"7": r.tk(BROKEN, stage=2, stamp="none"), "8": r.tk(BROKEN, stage=3, stamp="none")})
        self.assertEqual((r.sent, r.dume.calls, r.events, rep["fixes"]), ([], [], [], []))
        self.assertEqual(r.live.fix("7", r.tk(BROKEN, stage=2), {"reasons": ["READY_LINT"]}, r.sent.append)["outcome"], "skipped")

    def test_row_past_stage_one_blocks_the_edit(self):
        r = Rig(BROKEN, stage=1, row_stage=3)               # the facts said stage 1, the KV row says 3 by now
        with clean_env():
            r.drive({"7": r.tk(BROKEN, stamp="none")})
        self.assertEqual(r.dume.calls, [])


class Pins(unittest.TestCase):
    def test_restamp_rechecks_the_stage(self):
        for st in (2, 3):
            r = Rig(BROKEN, stage=st)
            self.assertIs(r.live.ad.restamp("7", "h" * 64), False, st)
            self.assertEqual(r.items.b.d["7"][0]["ready_hash"], "old")
        r = Rig(GOOD, stage=1, row_stage=2)       # a lint-clean body, stale stamp, wrote marker present, row now at stage 2
        r.hist.b.d["wrote.7.%s" % live.body_sha(GOOD)] = ({"new_sha": live.body_sha(GOOD)}, 1)
        with clean_env():
            r.drive({"7": r.tk(GOOD, stamp="stale")})
        self.assertEqual(r.items.b.d["7"][0]["ready_hash"], "old")

    def test_keep_with_a_different_body_under_the_same_key_is_false(self):
        r = Rig(BROKEN)
        sha = live.body_sha(BROKEN)
        r.hist.b.d["history.7.%s" % sha] = ({"body": "something else"}, 1)
        self.assertIs(r.live.ad.keep("7", BROKEN, sha), False)
        with clean_env():
            r.drive({"7": r.tk(BROKEN, stamp="none")})
        self.assertEqual(r.dume.calls, [])

    def test_post_edit_verification_is_required(self):
        sha, new = live.body_sha(BROKEN), BROKEN.replace("Size : m", "Size: M")
        r = Rig(BROKEN, dume_mode="silent")                  # Dum-E says done, the body did not change
        self.assertIs(r.live.ad.write_body("7", new, expected_sha=sha), False)
        self.assertEqual(r.live.ad.write_reason, "not_checked")
        with clean_env():
            r = Rig(BROKEN, dume_mode="silent")
            r.drive({"7": r.tk(BROKEN, stamp="none")})
        self.assertEqual(r.items.b.d["7"][0]["ready_hash"], "old")          # no restamp
        r = Rig(new)                                                         # the body is already the new one: noop, verified, written
        r.live.ad.fresh_body = lambda t: (new if r.dume.calls else BROKEN)
        self.assertIs(r.live.ad.write_body("7", new, expected_sha=sha), True)
        self.assertEqual(r.dume.calls[0][0], "issue.body.edit")

    def test_only_done_and_noop_count_conflict_is_stale(self):
        sha, new = live.body_sha(BROKEN), BROKEN.replace("Size : m", "Size: M")
        for st, want in (("conflict", "stale"), ("failed", "not_checked"), ("held", "not_checked"), ("dry_run", "not_checked"), ("DENIED", "not_checked"), (None, "not_checked")):
            r = Rig(BROKEN, dume_mode=st if st in ("conflict", "failed", "held", "dry_run") else "ok")
            if st in ("DENIED", None):
                r.dume.__class__ = type("D", (Dume,), {"__call__": lambda self, *a, _s=st, **k: {"status": _s}})
            self.assertIs(r.live.ad.write_body("7", new, expected_sha=sha), False, st)
            self.assertEqual(r.live.ad.write_reason, want, st)
        for st in ("held", "failed", "dry_run", "conflict"):      # even when the body does look written afterwards, only done / noop count
            r = Rig(BROKEN, dume_mode=st)
            r.live.ad.fresh_body = lambda t, r=r: new if r.dume.calls else BROKEN
            self.assertIs(r.live.ad.write_body("7", new, expected_sha=sha), False, st)


class Reads(unittest.TestCase):
    """The two fresh_body reads: a non-text or failed read is NOT CHECKED (no send before, no restamp after)."""

    NEW = BROKEN.replace("Size : m", "Size: M")

    def _reader(self, r, first, second):
        n = []

        def rd(t):
            n.append(t)
            v = first if len(n) == 1 else second
            if isinstance(v, Exception):
                raise v
            return BROKEN if v == "TEXT" else v
        r.live.ad.fresh_body = rd

    def test_second_read_not_text_or_failing_is_not_written(self):
        for bad in (None, 5, {"body": "x"}, ["x"], RuntimeError("read failed")):
            r = Rig(BROKEN)
            self._reader(r, "TEXT", bad)
            self.assertIs(r.live.ad.write_body("7", self.NEW, expected_sha=live.body_sha(BROKEN)), False, repr(bad))
            self.assertEqual(r.live.ad.write_reason, "not_checked")
            r = Rig(BROKEN)
            self._reader(r, "TEXT", bad)
            with clean_env():
                rep = r.drive({"7": r.tk(BROKEN, stamp="none")})
            self.assertEqual(r.items.b.d["7"][0]["ready_hash"], "old", repr(bad))
            self.assertEqual(len(r.sent), 1)

    def test_first_read_not_text_or_failing_sends_nothing(self):
        for bad in (None, 5, {"body": BROKEN}, b"bytes", RuntimeError("read failed")):
            r = Rig(BROKEN)
            self._reader(r, bad, "TEXT")
            self.assertIs(r.live.ad.write_body("7", self.NEW, expected_sha=live.body_sha(BROKEN)), False, repr(bad))
            self.assertEqual(r.dume.calls, [], repr(bad))
            r = Rig(BROKEN)
            self._reader(r, bad, "TEXT")
            with clean_env():
                rep = r.drive({"7": r.tk(BROKEN, stamp="none")})
            self.assertEqual((r.dume.calls, rep["fixes"][0]["state"], len(r.sent)), ([], "not_checked", 1), repr(bad))

    def test_fresh_body_returning_the_whole_reply_is_not_checked(self):
        r = Rig(BROKEN)
        r.live.ad.fresh_body = lambda t: {"_data": {"7": {"body": BROKEN, "body_sha": live.body_sha(BROKEN)}}}
        with clean_env():
            rep = r.drive({"7": r.tk(BROKEN, stamp="none")})
        self.assertEqual((r.dume.calls, rep["fixes"][0]["state"], len(r.sent)), ([], "not_checked", 1))


class Crlf(unittest.TestCase):
    def test_crlf_body_is_sent_as_lf_and_history_keeps_lf(self):
        crlf = BROKEN.replace("\n", "\r\n")
        r = Rig(crlf)
        with clean_env():
            r.drive({"7": r.tk(crlf, stamp="none")})
        self.assertEqual(len(r.dume.calls), 1)
        sent = r.dume.calls[0][1]["body"]
        self.assertNotIn("\r", sent)
        self.assertEqual(sent, GOOD)                       # the independent expected text: the LF template body
        self.assertEqual(r.hist.b.d["history.7.%s" % live.body_sha(BROKEN)][0]["body"], BROKEN)      # the LF form of the old body


class Resume(unittest.TestCase):
    def _after_failed_restamp(self):
        r = Rig(BROKEN)
        r.items.guard.refuse = lambda key, mode: True       # the body is written, the restamp is refused
        with clean_env():
            r.drive({"7": r.tk(BROKEN, stamp="none")})
        r.items.guard.refuse = None
        return r

    def test_same_body_is_restamped_only(self):
        r = self._after_failed_restamp()
        fixed = r.dume.live
        n_calls, n_sent = len(r.dume.calls), len(r.sent)
        with clean_env():
            rep = r.drive({"7": r.tk(fixed, stamp="stale")})
        self.assertEqual(len(r.dume.calls), n_calls)         # no second edit, no fixer
        self.assertEqual(r.items.b.d["7"][0]["ready_hash"], ready.five_items_hash(fixed))
        self.assertEqual((rep["fixes"][0]["outcome"], len(r.sent)), ("restamped", n_sent))

    def test_a_human_edit_after_the_fix_is_not_restamped(self):
        r = self._after_failed_restamp()
        edited = r.dume.live + "\nnote added by a person\n"
        n_sent = len(r.sent)
        with clean_env():
            rep = r.drive({"7": r.tk(edited, stamp="stale")})
        self.assertEqual(r.items.b.d["7"][0]["ready_hash"], "old")
        self.assertEqual(len(r.sent), n_sent + 1)             # the one job to the lead
        self.assertEqual(rep["fixes"][0]["outcome"], "job")

    def test_a_clean_body_never_fixed_here_is_not_restamped(self):
        r = Rig(GOOD)
        with clean_env():
            r.drive({"7": r.tk(GOOD, stamp="stale")})
        self.assertEqual((r.items.b.d["7"][0]["ready_hash"], len(r.sent), r.dume.calls), ("old", 1, []))


DAY = 1_800_000_000


class Outbox:
    """A temporary notifier outbox and a sender that can fail for chosen recipients; note(ticket, text) is what Live.notify takes."""

    def __init__(self):
        self.d = tempfile.TemporaryDirectory()
        self.con = notifier.open_outbox(os.path.join(self.d.name, "n.db"))
        self.sent, self.fail = [], set()

    def sender(self, to, text, key):
        if to in self.fail:
            raise RuntimeError("down")
        self.sent.append(to)

    def note(self, ticket, text):
        return notifier.escalate_ready_fix(self.con, ticket, text, DAY, self.sender)

    def close(self):
        self.con.close()
        self.d.cleanup()


def board_ticket(r, body, stamp="none"):
    t = r.tk(body, stamp=stamp)
    t["lint"]["pass"] = False
    return t


class Held(unittest.TestCase):
    def test_a_held_ticket_retries_the_note_and_the_restamp_with_no_second_job(self):
        ob = Outbox()
        self.addCleanup(ob.close)
        r = Rig(UNFIXABLE)
        r.live.notify = ob.note
        ob.fail.add("Wanda")
        with clean_env():
            r.drive({"7": r.tk(UNFIXABLE, stamp="none")})
        self.assertEqual((ob.sent, len(r.sent)), (["Jarvis"], 1))          # sweep 1: the second note failed, the one job went out
        ob.fail.clear()
        with clean_env():
            rep = r.drive({"7": r.tk(UNFIXABLE, stamp="none")}, open_jobs={"7"})
        self.assertEqual(ob.sent, ["Jarvis", "Wanda"])                      # the pending recipient got it, the first was not sent twice
        self.assertEqual((len(r.sent), rep["jobs"], rep["held"]), (1, [], ["7"]))
        r2 = Rig(BROKEN)
        r2.items.guard.refuse = lambda key, mode: True                      # the body is written, the restamp is refused
        with clean_env():
            r2.drive({"7": r2.tk(BROKEN, stamp="none")})
        r2.items.guard.refuse = None
        fixed, n_calls, n_sent = r2.dume.live, len(r2.dume.calls), len(r2.sent)
        with clean_env():
            rep = r2.drive({"7": r2.tk(fixed, stamp="stale")}, open_jobs={"7"})
        self.assertEqual(r2.items.b.d["7"][0]["ready_hash"], ready.five_items_hash(fixed))
        self.assertEqual((len(r2.dume.calls), len(r2.sent), rep["held"]), (n_calls, n_sent, ["7"]))
        for t in ({"lint": {"pass": False, "codes": [], "stamp": "current"}}, {"lead": None}):       # only BOARD_LINT, or no lead: the fixer is not called
            r3 = Rig(GOOD)
            tk = r3.tk(GOOD, stamp="current" if "lint" in t else "none", stored=ready.five_items_hash(GOOD))
            tk.update(t)
            calls = []
            r3.live.fix = lambda *a: calls.append(a)
            with clean_env():
                ready_driver.drive({"7": tk}, now=10, live=True, send=r3.sent.append, move=r3.moved.append, fix=r3.live.fix, open_jobs={"7"})
            self.assertEqual((calls, r3.sent), ([], []))
        r4 = Rig(BROKEN)
        r4.live.fix = lambda *a: calls.append(a)
        calls.clear()
        ready_driver.drive({"7": r4.tk(BROKEN, stamp="none")}, now=10, live=False, fix=r4.live.fix, open_jobs={"7"})
        self.assertEqual(calls, [])                                         # shadow: 0 fix calls


class Board(unittest.TestCase):
    def test_an_unfixable_board_lint_ticket_still_gets_its_lead_job(self):
        for with_note in (False, True):
            ob = Outbox()
            self.addCleanup(ob.close)
            r = Rig(UNFIXABLE)
            if with_note:
                r.live.notify = ob.note
            with clean_env():
                r.drive({"7": board_ticket(r, UNFIXABLE)})
            self.assertEqual(len(r.sent), 1, with_note)
            self.assertIn("BOARD_LINT", r.sent[0]["reasons"])
            self.assertEqual(ob.sent, ["Jarvis", "Wanda"] if with_note else [])
            with clean_env():
                r.drive({"7": board_ticket(r, UNFIXABLE)})                   # a later sweep, no open job: the job is kept
            self.assertEqual(len(r.sent), 2, with_note)
            with clean_env():
                r.drive({"7": board_ticket(r, UNFIXABLE)}, open_jobs={"7"})  # an open job: no second one
            self.assertEqual(len(r.sent), 2, with_note)
        r = Rig(BROKEN)
        with clean_env():
            rep = r.drive({"7": board_ticket(r, BROKEN)})
        self.assertEqual((rep["fixes"][0]["outcome"], r.sent), ("fixed", []))   # fixed or restamped removes the job as before


class Invented(unittest.TestCase):
    def _run(self, body, fake):
        r = Rig(body)
        notes = []
        r.live.notify = lambda tk, text: (notes.append(text), {"status": "sent", "sent": [], "pending": []})[1]
        with clean_env(), mock.patch.object(live.ready_fixer, "deterministic_fixer", fake):
            rep = r.drive({"7": r.tk(body, stamp="none")})
        self.assertEqual((r.dume.calls, r.items.b.d["7"][0]["ready_hash"], len(notes), rep["fixes"][0]["tries"]), ([], "old", 1, 3))

    def test_made_up_facts_and_outside_changes_are_never_written(self):
        from bifrost import ready_fixer
        no_size = GOOD.replace("Size: M\n", "")
        self._run(no_size, lambda t, b, reasons=None: b.replace("## Five items\n", "## Five items\nSize: M\n"))
        self._run(BROKEN, lambda t, b, reasons=None: ready_fixer.deterministic_fixer(t, b).replace("tests/test_x.py::test_case_1\n", "tests/test_x.py::test_other\n"))
        self._run(BROKEN, lambda t, b, reasons=None: ready_fixer.deterministic_fixer(t, b).replace("in: the box", "in: the whole world"))


class Imports(unittest.TestCase):
    def test_the_escalate_tests_import_without_pythonpath(self):
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        r = subprocess.run([sys.executable, "-W", "ignore", "-m", "unittest", "tests/test_ready_fix_escalate.py"], cwd=str(Path(__file__).resolve().parent.parent), env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-400:])


if __name__ == "__main__":
    unittest.main()
