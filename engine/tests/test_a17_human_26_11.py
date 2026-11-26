"""Ruling A17 and the Human, Jarvis 26-11 08:11 (WO-M22766): "NO, A17 does not refuse the Human. Alan is above Jarvis; the Human may always clear
a wait. 'Only Jarvis' means only Jarvis among the agents. If core.mjs:992 refuses the Human, that is a bug: fix with a test (Human clears = OK, any
other agent refused)." Probe at e123dee: a nameless CLEAR_WAITING_ON signed Human was refused ('a clear names no person: only the Head clears a
wait (FDE, fde-2 set it and asks the Head)'), waiting_on kept.
Same message, A21 (DECISIONS 57, 9.6): "an expired pin (and the 72 h hold) STAYS in force ... So yes: an expired pin still blocks PR_SET, setpr and
correct." Pinned here at the three doors: core.mjs PR_SET, cli setpr, cli correct. Scratch state only."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import cli, db, ledger, roles  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

END = {"kind": "CLEAR_WAITING_ON", "reason": "#1602 merged"}
SETTERS = {"Head": "Head", "Human": "Human", "Product Manager": "pm-1", "FDE": "fde-2"}       # every role that may sign a SET_WAITING_ON, and a name each types
# FIXED (ruling A17 with Jarvis 26-11 08:11), not computed from the code
CLEARS = ("Head", "Human")
AGENTS_A17 = ("FDE", "Product Manager")                       # may sign a CLEAR_WAITING_ON (core.mjs signer list), refused by A17 itself
AGENTS_SIGNER = ("CI", "Scheduler", "wanda")                  # may not sign a CLEAR_WAITING_ON at all: refused earlier, by the signer check


def a17(setter):
    """NEW WORDS (core.mjs CLEAR_WAITING_ON), for a wait set by `setter`."""
    return f"a clear names no person: only the Head or the Human clears a wait ({setter}, {SETTERS[setter]} set it and asks the Head)"


def waiting(setter):
    t = XT(2)
    assert t.refused(setter, {"kind": "SET_WAITING_ON", "target": "first", "since": 1, "set_by": SETTERS[setter]}) is None, setter
    return t


class TheHumanClearsANamelessWait(unittest.TestCase):
    def test_the_fixed_lists_are_every_role(self):
        self.assertEqual(sorted(CLEARS + AGENTS_A17 + AGENTS_SIGNER), sorted(roles.ROLES))

    def test_the_human_and_the_head_clear_a_wait_of_every_setter(self):
        for setter in SETTERS:
            for by in CLEARS:
                with self.subTest(setter=setter, by=by):
                    t = waiting(setter)
                    self.assertIsNone(t.refused(by, dict(END)))
                    self.assertIsNone(t.s["waiting_on"])
                    self.assertEqual(t.s["wait_cleared"]["ts"], t.ts)        # stage 2: the clear of a wait starts the logs again (G13)

    def test_every_other_role_is_refused_with_the_a17_words(self):
        for setter in SETTERS:
            for by in AGENTS_A17:
                with self.subTest(setter=setter, by=by):
                    t = waiting(setter)
                    self.assertEqual(t.refused(by, dict(END)), a17(setter))
                    self.assertEqual(t.s["waiting_on"]["target"], "first")

    def test_a_role_that_may_not_sign_a_clear_is_refused_by_the_signer_check(self):
        for setter in SETTERS:
            for by in AGENTS_SIGNER:
                with self.subTest(setter=setter, by=by):
                    t = waiting(setter)
                    got = t.refused(by, dict(END)) or "ACCEPTED"
                    self.assertIn("CLEAR_WAITING_ON may be signed by", got)
                    self.assertIn(f"not {by}", got)
                    self.assertEqual(t.s["waiting_on"]["target"], "first")

    def test_the_setter_agent_of_the_same_role_and_name_is_refused_too(self):
        for setter in AGENTS_A17:
            t = waiting(setter)
            self.assertEqual(t.refused(setter, dict(END)), a17(setter))


H = 3600


class AnExpiredPinStillBlocks(unittest.TestCase):
    """A21 (Jarvis 26-11 08:11): a pin past its expiry stays in force: PR_SET (core.mjs), setpr and correct (cli) are refused."""

    def test_pr_set_at_the_engine(self):
        for by in ("Head", "Human"):
            with self.subTest(by=by):
                t = XT(3)
                t.do("Head", {"kind": "PIN", "reason": "freeze", "by": "w", "expires": t.ts + 120})
                t.ts += 10 * 24 * H                                                   # ten days past the expiry
                self.assertGreater(t.ts, t.s["pinned"]["expires"])
                self.assertEqual(t.refused(by, {"kind": "PR_SET", "pr": 4242, "reason": "r", "by": "w"}), "the ticket is pinned (owner Head, by w): unpin it first")      # moved with 4.4 (Wanda 26-11 07:37): was "(by w)"
                t.do("Head", {"kind": "UNPIN", "reason": "r", "by": "w"})            # control: unpinned, the same PR_SET is taken
                self.assertIsNone(t.refused(by, {"kind": "PR_SET", "pr": 4242, "reason": "r", "by": "w"}))

    def setUp(self):
        self.con = db.migrate(db.connect())
        ev = {"kind": "CREATED", "hash": "v1", "points": ["AP1"], "author_actor": "pm"}
        assert ledger.submit(self.con, {"ticket": "1500", "event": ev, "signed_by": "Head", "order_ref": "o1", "ts": 100}, XE)["status"] == "accepted"
        self.tmp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(self.tmp.cleanup)

    def run_(self, *argv, now):
        lines = []
        rc = cli.main(list(argv), con=self.con, engine=XE, out=lines.append, now=now)
        return rc, "\n".join(lines)

    def events(self):
        return self.con.execute("SELECT count(*) FROM events").fetchone()[0]

    def pinned_then_expired(self):
        self.assertEqual(self.run_("correct", "1500", "0", "--reason", "keep", "--by", "w", "--pin", "--expires", "2000", "--apply", now=1000)[0], 0)
        late = 2000 + 10 * 24 * H
        pin = view(ledger.load_state(self.con, "1500"))["pinned"]
        self.assertEqual((pin["expires"], pin["by"]), (2000, "w"))
        self.assertGreater(late, pin["expires"])
        return late

    def keeper(self):
        k = Path(self.tmp.name) / "keeper.json"
        k.write_text(json.dumps({"open_prs": {"1600": {"title": "Row 1500: the fix", "body": ""}}, "closed_prs": {}}))
        return str(k)

    def test_setpr_at_the_cli(self):
        late, n = self.pinned_then_expired(), self.events()
        rc, out = self.run_("setpr", "1500", "1600", "--reason", "t", "--by", "x", "--keeper", self.keeper(), "--apply", now=late)
        self.assertEqual((rc, out), (1, "REFUSED: row 1500: row 1500 is pinned (owner Head, by w): unpin it first"))      # moved with 4.4 (Wanda 26-11 07:37): was "(by w)"
        self.assertEqual(self.events(), n)
        self.assertEqual(self.run_("unpin", "1500", "--reason", "r", "--by", "w", "--apply", now=late + 60)[0], 0)      # control
        self.assertEqual(self.run_("setpr", "1500", "1600", "--reason", "t", "--by", "x", "--keeper", self.keeper(), "--apply", now=late + 120)[0], 0)

    def test_correct_at_the_cli(self):
        late, n = self.pinned_then_expired(), self.events()
        for st in ("0", "3"):
            with self.subTest(stage=st):
                rc, out = self.run_("correct", "1500", st, "--reason", "other", "--by", "x", "--apply", now=late)
                self.assertEqual((rc, out), (1, "REFUSED: row 1500: row 1500 is pinned (owner Head, by w): give --pin to re-pin, or unpin it first"))      # moved with 4.4 (Wanda 26-11 07:37): was "(by w)"
                self.assertEqual(self.events(), n)


if __name__ == "__main__":
    unittest.main()
