"""P3 sweep, follow-up to tests/test_p3_sweep_seeded_checks.py (cases the reviewer found on PR 98). Tests only, no production code.
(a) the `"checks" not in state` half of sweep._blocking_checks: a seeded ticket whose state HOLDS a checks key (a {} / None / []) goes back to being judged.
(b) a seeded ticket with only the SEEDED event and nothing after stays "not checked" at +1h, +2h, +4h.
(c) known_limit: the exemption has no end. After a real BRANCH_CREATED / QA_FAILED / BUILD_EXIT_CHECKED cycle through the real Gateway with seed.decide, the ticket is
    still exempt today, because nothing clears the state key `seed` and nothing folds a checks key from the events of this base.
(d) `seed: {}` / `seed: None` counts as seeded (the code asks `in`, not truthiness).
Tests marked PIN pin TODAY's behaviour; they are not a decision that it is right. A later change that makes one fail is a conscious decision, to be made in the open.
The seed's own decide (bifrost.seed.decide) writes the `seed` key here; a stand-in decide sets state keys from an event, as tests/test_p3_sweep_seeded_checks.py does.
Run: cd engine && python3 -m unittest tests.test_p3_sweep_seeded_followup"""
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import dume, seed, sweep  # noqa: E402
from tests.test_p3_sweep_seeded_checks import BAD, H, T0, Seeded  # noqa: E402


def keys_decide(state, env):
    st = seed.decide(state, env)
    if env["event"]["kind"] == "SET_KEYS":
        st.update(env["event"]["keys"])
    return st


class Followup(Seeded):
    def push(self, db, events, decide):
        """events: (kind, stage or None, ts, extra event fields), appended in order through the real Gateway."""
        gw = dume.Gateway(db, now=lambda: T0 + 20, decide=decide, backup=False, catch_up=False)
        try:
            for kind, stage, ts, extra in events:
                n = gw.last_seq("1900") + 1
                env = {"ticket": "1900", "seq": n, "source": "engine", "source_id": f"1900-f{n}", "event": dict({"kind": kind}, **extra), "actor": "dume-bot", "role": "Engine", "ts": ts}
                if stage is not None:
                    env["stage"] = stage
                got = gw.append(env)
                self.assertEqual(got["status"], "accepted", got)
        finally:
            gw.close()

    def seeded_with_keys(self, name, **keys):
        """A ledger from the real seed, then the given state keys (checks and/or seed) set through a stand-in decide."""
        db = self.seeded(name)
        self.push(db, [("SET_KEYS", None, T0 + 20, {"keys": keys})], keys_decide)
        return db

    def judged(self, db, hours=4):
        out = self.at(db, hours)
        return [k for k in self.kinds(out) if k in BAD], {e["result"] for e in out if e["event"].get("verify") == "blocking_checks_have_result"}


class ChecksKeyHalf(Followup):
    """(a) PIN of today's behaviour: the key `checks` in the state, whatever it holds, takes a seeded ticket out of the exemption."""

    def test_a1_pin_seeded_with_an_empty_checks_dict_none_or_list_is_judged_again(self):
        for name, value in (("dict", {}), ("none", None), ("list", [])):
            db = self.seeded_with_keys(name, checks=value)
            st = self.state(db)
            self.assertEqual(("seed" in st, "checks" in st, st["checks"]), (True, True, value), name)
            kinds, results = self.judged(db)
            self.assertEqual(kinds, ["QA_CHECK_START_DUE", "QA_CHECK_RERUN_DUE", "ESCALATED"], name)
            self.assertIn("fail", results, name)
            self.assertNotIn("not checked", results, name)

    def test_a2_pin_the_rule_itself_per_state(self):
        rule = sweep._blocking_checks
        self.assertIsNone(rule({"state": {"seed": {"title": "t"}}})[0])                              # exempt: no checks key
        for value in ({}, None, []):
            self.assertIs(rule({"state": {"seed": {"title": "t"}, "checks": value}})[0], False, value)   # the dropped half would make these None
        self.assertIs(rule({"state": {}})[0], False)                                                  # not seeded, no checks: judged


class NoEventAfterSeed(Followup):
    def test_b_only_the_seeded_event_and_nothing_after_stays_not_checked_at_1_2_and_4_hours(self):
        db = self.seeded("b")
        con = sqlite3.connect(db)
        try:
            self.assertEqual([r[0] for r in con.execute("SELECT kind FROM event_log WHERE ticket = '1900' ORDER BY id")], ["SEEDED_FROM_OLD_LEDGER"])
        finally:
            con.close()
        for hours in (1, 2, 4):
            kinds, results = self.judged(db, hours)
            self.assertEqual(kinds, [], hours)
            self.assertEqual(results, {"not checked"}, hours)


class NoEnd(Followup):
    def test_c_known_limit_the_exemption_has_no_end_after_a_real_branch_qa_failed_build_exit_cycle(self):
        db = self.seeded("c")
        t = T0 + 300
        self.push(db, [("BRANCH_CREATED", 2, T0 + 100, {}), ("QA_FAILED", 2, T0 + 200, {}), ("BUILD_EXIT_CHECKED", 3, t, {})], seed.decide)
        st = self.state(db)
        self.assertEqual((st["stage"], st["since"], "seed" in st, "checks" in st), (3, t, True, False))          # KNOWN LIMIT: the seed key is still there
        for hours in (1, 2, 4):
            out = sweep.sweep(db, t + hours * H + 60)                    # the clock is the new BUILD_EXIT_CHECKED
            self.assertEqual([k for k in self.kinds(out) if k in BAD], [], hours)
            ticks = [e for e in out if e["event"].get("verify") == "blocking_checks_have_result"]
            self.assertTrue(ticks, hours)
            self.assertEqual({e["result"] for e in ticks}, {"not checked"}, hours)


class SeedKeyEmpty(Followup):
    def test_d_pin_seed_empty_dict_or_none_still_counts_as_seeded(self):
        for name, value in (("dict", {}), ("none", None)):
            db = self.seeded_with_keys(name, seed=value)
            st = self.state(db)
            self.assertEqual(("seed" in st, st["seed"], "checks" in st), (True, value, False), name)
            kinds, results = self.judged(db)
            self.assertEqual(kinds, [], name)
            self.assertEqual(results, {"not checked"}, name)
        self.assertIsNone(sweep._blocking_checks({"state": {"seed": None}})[0])


if __name__ == "__main__":
    unittest.main()
