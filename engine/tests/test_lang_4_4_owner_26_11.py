"""Lang 26-11, head 6b2bbf9, plan box 4.4 (docs/bifrost-2.0-build-plan-24-11.md:107): "Pins become a state flag with owner, reason and expiry,
shown on every report." Two findings of Lang-tick-4.4-6b2bbf9-26-11.md (kept by Lang-tick-skeptic-6b2bbf9-26-11.md):

F2 (minor) RefusalNamesTheOwner: a pinned row's refusals name the optional `by`, not the pin's owner (the role that signed it,
core.mjs:990 `owner: by`). A Head pin with no `by` refuses with "(by ?)" in the machine (core.mjs:1019) and "(by None)" in the
CLI (cli.py:97 `correct`, cli.py:139 `setpr`). QUESTION FOR THE HEAD: box 4.4 says a pin has an owner and is shown on every
report, but no plan line or ruling says a REFUSAL must name the owner. These tests assume it must; they are RED on 6b2bbf9.
If the Head rules that the refusal words need not name the owner, drop this class. Not ALAN: Q4 (lang-open-rulings:6) is RULED.
The control test (the refusal happens at all) is GREEN on 6b2bbf9.

F4 (minor) TheCliRefusesOnItsOwn: `correct --pin` without `--expires` is refused by the CLI itself (cli.py:103-104), before the
engine is asked. On 6b2bbf9 the engine refuses too (core.mjs:988, Q4 RULED), so mutant M18 (cli.py:103-104 removed) survived the
suite: only the words changed. Here the engine is a stand-in that accepts every event, so the CLI's own check is the only one.
GREEN on 6b2bbf9; M18 is RED. Whether the CLI must keep its own check is not in the plan: QUESTION FOR THE HEAD (4.1 keeps the
CLI's commands and arguments; it does not say which layer refuses). Scratch databases only."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import cli, db, ledger  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

WHEN = 2_000_000_000


def load(con, ticket, t):
    for n, (by, ev, ts) in enumerate(t.log):
        r = ledger.submit(con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
        assert r["status"] == "accepted", r


def pinned(role, by=None):
    t = XT(3)
    ev = {"kind": "PIN", "reason": "freeze", "expires": WHEN}
    if by is not None:
        ev["by"] = by
    t.do(role, ev)
    return t


def run_cli(t, argv):
    con = db.migrate(db.connect())
    load(con, "1500", t)
    out = []
    code = cli.main(argv, con=con, engine=XE, out=out.append, now=1_700_100_000)
    return code, " ".join(out)


CASES = (("Head", None), ("Human", "w"))           # a Head pin with no `by`; a Human pin whose `by` is a person, not the owner


class RefusalNamesTheOwner(unittest.TestCase):
    """F2. QUESTION FOR THE HEAD (see module docstring). RED on 6b2bbf9 in the three owner tests; the control is GREEN."""

    def test_control_a_pinned_row_is_refused(self):
        for role, by in CASES:
            t = pinned(role, by)
            self.assertIsNotNone(t.refused("Head", {"kind": "PR_SET", "pr": 7}))
            self.assertEqual(run_cli(pinned(role, by), ["setpr", "1500", "7", "--reason", "r", "--by", "w"])[0], 1)
            self.assertEqual(run_cli(pinned(role, by), ["correct", "1500", "3", "--reason", "r", "--by", "w"])[0], 1)

    def test_machine_pr_set_refusal_names_the_owner(self):          # core.mjs:1019
        for role, by in CASES:
            msg = pinned(role, by).refused("Head", {"kind": "PR_SET", "pr": 7})
            self.assertIn(role, msg, (role, by, msg))
            self.assertNotIn("(by ?)", msg)

    def test_cli_setpr_refusal_names_the_owner(self):               # cli.py:139
        for role, by in CASES:
            code, msg = run_cli(pinned(role, by), ["setpr", "1500", "7", "--reason", "r", "--by", "w"])
            self.assertEqual(code, 1, msg)
            self.assertIn(role, msg, (role, by, msg))
            self.assertNotIn("(by None)", msg)

    def test_cli_correct_refusal_names_the_owner(self):             # cli.py:97
        for role, by in CASES:
            code, msg = run_cli(pinned(role, by), ["correct", "1500", "3", "--reason", "r", "--by", "w"])
            self.assertEqual(code, 1, msg)
            self.assertIn(role, msg, (role, by, msg))
            self.assertNotIn("(by None)", msg)


class AcceptAll:
    """A stand-in engine: XE in every way, except that it accepts a PIN with no expiry (as if core.mjs:988 were gone). It counts the PINs it is asked."""

    def __init__(self):
        self.asked = []

    def __getattr__(self, name):
        return getattr(XE, name)

    def decide(self, stored, role, ev, now, *a, **k):
        if ev.get("kind") == "PIN":
            self.asked.append(ev)
            if ev.get("expires") is None:
                ev = dict(ev, expires=WHEN)
        return XE.decide(stored, role, ev, now, *a, **k)


class TheCliRefusesOnItsOwn(unittest.TestCase):
    """F4 (kills M18, cli.py:103-104 removed). GREEN on 6b2bbf9."""

    def test_plan_refuses_a_pin_without_an_expiry(self):
        t = XT(3)
        con = db.migrate(db.connect())
        load(con, "1500", t)
        from bifrost.xengine import view
        ctx = view(ledger.current(con, "1500", XE))
        o = dict(apply=False, pin=True, clear=False, reason="keep", by="w")
        with self.assertRaises(cli.Refused) as e:
            cli.plan("correct", "1500", ["correct", "1500", "3"], o, ctx)
        self.assertIn("--expires", str(e.exception))

    def test_main_refuses_before_the_engine_is_asked(self):
        for apply in (False, True):
            con = db.migrate(db.connect())
            load(con, "1500", XT(3))
            eng, out = AcceptAll(), []
            argv = ["correct", "1500", "3", "--reason", "keep", "--by", "w", "--pin"] + (["--apply"] if apply else [])
            code = cli.main(argv, con=con, engine=eng, out=out.append, now=1_700_100_000)
            self.assertEqual(code, 1, (apply, out))
            self.assertIn("--expires", " ".join(out), (apply, out))
            self.assertEqual(eng.asked, [], (apply, out))


if __name__ == "__main__":
    unittest.main()
