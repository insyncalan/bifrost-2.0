"""Row 1884, piece c: the live wiring of the ready fixer (ready_fix_live) with a fake Dum-E client and a fake guarded KV (create-once, compare-and-set on the revision)."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import ready, ready_driver, ready_fix_live as live  # noqa: E402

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
    """A fake Dum-E: keeps the live GitHub body; issue.edit_body compares the sha first."""

    def __init__(self, events, body, mode="ok"):
        self.events, self.live, self.mode, self.calls = events, body, mode, []

    def __call__(self, op, repo, target, payload, requester, key, reason="", wait=90):
        self.calls.append((op, payload))
        self.events.append(("dume", op))
        if self.mode == "denied":
            return {"status": "error", "detail": {"error": "op not allowed"}}
        if live.body_sha(self.live) != payload["expected_body_sha"]:
            return {"status": "failed", "detail": {"refused": "STALE", "live_body_sha": live.body_sha(self.live)}}
        self.live = payload["new_body"]
        return {"status": "done", "result": {"ok": True, "new_body_sha": live.body_sha(self.live)}}


class Rig:
    def __init__(self, body, stage=1, dume_mode="ok", row_stage=None):
        self.events = []
        self.hist = Handle(self.events, "hist")
        self.items = Handle(self.events, "items", {"7": ({"stage": stage if row_stage is None else row_stage, "ready_hash": "old"}, 1)})
        self.dume = Dume(self.events, body, dume_mode)
        self.live = live.Live(self.dume, self.hist, self.items, "sweep", lambda: 1000)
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
        i_edit = r.events.index(("dume", "issue.edit_body"))
        self.assertLess(i_hist, i_edit)                                                   # the history key comes before the edit
        self.assertEqual(r.dume.calls[0][1]["expected_body_sha"], old)                    # the edit carries the old sha
        new = r.dume.live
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

    def test_stale_cas_not_written_and_escalated(self):
        r = Rig(BROKEN)
        r.dume.live = BROKEN + "\nedited by hand\n"            # the GitHub body moved after the sweep read it
        with clean_env():
            rep = r.drive({"7": r.tk(BROKEN, stamp="none")})
        self.assertEqual(r.dume.live, BROKEN + "\nedited by hand\n")
        self.assertEqual(r.items.b.d["7"][0]["ready_hash"], "old")
        self.assertEqual(len(r.sent), 1)
        self.assertEqual(rep["fixes"][0]["state"], "refused")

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
            self.assertIs(got, not (ret is None or ret is False), ret)       # None / False = failed; 0 and the others = written, but always a bool
        r = Rig(BROKEN)
        r.hist.guard.refuse = lambda k, m: True
        self.assertIs(r.live.ad.keep("7", BROKEN, live.body_sha(BROKEN)), False)
        self.assertIs(r.live.ad.keep("7", BROKEN, "0" * 64), False)           # a sha that is not the body's

    def test_write_body_and_restamp_are_strict(self):
        r = Rig(BROKEN)
        sha = live.body_sha(BROKEN)
        new = BROKEN.replace("Size : m", "Size: M")
        self.assertIs(r.live.ad.write_body("7", new, expected_sha="1" * 64), False)      # stale
        self.assertIs(r.live.ad.write_body("7", new, expected_sha=None), False)
        self.assertIs(r.live.ad.write_body("7", new, expected_sha=sha), True)
        for mode in ("denied",):
            r2 = Rig(BROKEN, dume_mode=mode)
            self.assertIs(r2.live.ad.write_body("7", new, expected_sha=sha), False)
        r.dume.__class__.__call__, orig = (lambda self, *a, **k: "queued"), r.dume.__class__.__call__
        try:
            self.assertIs(Rig(BROKEN).live.ad.write_body("7", new, expected_sha=sha), False)       # a non-dict reply
        finally:
            r.dume.__class__.__call__ = orig
        r3 = Rig(BROKEN)
        r3.items.guard.ret = None
        self.assertIs(r3.live.ad.restamp("7", "h" * 64), False)
        self.assertIs(Rig(BROKEN).live.ad.restamp("7", "h" * 64), True)


class Switch(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
