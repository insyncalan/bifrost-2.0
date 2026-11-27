"""P10 gap 2 (ruling of 27-11-2026 14:35): the entry check's event names the claim's one owner on a pass, so the panel has a source for "who builds this".
Body key `owner`: the claim's one owner as the claim spells it, outer spaces stripped, case kept. On a fail there is no owner key.
Fixtures only. Run: cd engine && python3 -m unittest tests.test_p10_entry_owner"""
import contextlib
import io
import json
import os
import tempfile
import unittest

from bifrost import build, dume
from tests.test_p5_build import BASE, T0, entry_facts


class TheOwnerOfAPass(unittest.TestCase):
    def test_a_pass_names_the_claims_one_owner_as_typed_in_the_event(self):
        for typed, want in ((["a-Lead"], "a-Lead"), (["  a-Lead "], "a-Lead"), (["a-Lead", " a-Lead", ""], "a-Lead"), (["LEAD two"], "LEAD two")):
            check = build.entry_check(entry_facts(owners=typed))
            self.assertEqual((check["result"], check["owner"]), ("pass", want), typed)
            envs = build.entry_envelopes("1712", check, main_sha=BASE, ts=T0)
            self.assertEqual((envs[0]["event"]["kind"], envs[0]["event"]["owner"]), ("BUILD_ENTRY_CHECKED", want))
            self.assertNotIn("owner", envs[1]["event"])                                  # the branch order names no owner
            self.assertEqual(dume.problems(envs[0], numbered=False), [])

    def test_a_fail_has_no_owner_key_whatever_failed(self):
        for change in ({"owners": ["a-lead", "b-lead"]}, {"owners": []}, {"owners": None}, {"merged": []}, {"queue": None}, {"hash": "other"}):
            check = build.entry_check(entry_facts(**change))
            self.assertEqual(check["result"], "fail", change)
            self.assertNotIn("owner", check, change)
            envs = build.entry_envelopes("1712", check, main_sha=BASE, ts=T0)
            self.assertEqual(len(envs), 1)
            self.assertNotIn("owner", envs[0]["event"], change)

    def test_owners_that_are_not_a_list_of_names_fail_the_one_owner_check_and_never_stop_the_run(self):
        for odd in (["a\ud800b"], ["a\x00b"], [None], [["a-lead"]], [{"a": 1}], [1], [True], [b"x"], {"a-lead": 1}, "a-lead", "C", 123, True, ["x" * (build.MAX_OWNER + 1)], ["a-lead", None]):
            check = build.entry_check(entry_facts(owners=odd))
            self.assertEqual((check["result"], [x["check"] for x in check["failing"]], "owner" in check), ("fail", ["one_owner"], False), repr(odd))
            self.assertEqual(dume.problems(build.entry_envelopes("1712", check, main_sha=BASE, ts=T0)[0], numbered=False), [], repr(odd))
        self.assertEqual(build.entry_check(entry_facts(owners=["x" * build.MAX_OWNER]))["owner"], "x" * build.MAX_OWNER)
        for two in (["a-lead", "A-lead"], ["a-lead", "a -lead"]):                        # case and inner spaces are kept: two names
            self.assertEqual(build.entry_check(entry_facts(owners=two))["result"], "fail", two)

    def test_a_fail_that_carries_an_owner_by_hand_still_gives_no_owner_key(self):
        envs = build.entry_envelopes("1712", {"result": "fail", "reason": "blocked", "failing": [{"check": "one_owner", "why": "x"}], "owner": "a-lead"}, main_sha=BASE, ts=T0)
        self.assertEqual((len(envs), "owner" in envs[0]["event"]), (1, False))

    def test_a_check_made_before_this_change_still_gives_its_envelopes(self):
        envs = build.entry_envelopes("1712", {"result": "pass", "reason": None, "failing": []}, main_sha=BASE, ts=T0)
        self.assertEqual([("owner" in e["event"]) for e in envs], [False, False])

    def test_the_command_writes_the_owner_into_the_ledger(self):
        with tempfile.TemporaryDirectory() as d:
            path, facts = os.path.join(d, "ledger.db"), os.path.join(d, "facts.json")
            dume.Gateway(path, now=lambda: T0).close()
            with open(facts, "w", encoding="utf-8") as fh:
                json.dump(dict(entry_facts(owners=["a-Lead"]), main_sha=BASE), fh)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = build.main([path, "entry", facts, "--now", str(T0), "--queue"])
            self.assertEqual(code, 0, out.getvalue())
            gw = dume.Gateway(path, now=lambda: T0 + 60)
            try:
                gw.replay()
                bodies = [json.loads(r[0]) for r in gw.con.execute("SELECT body FROM event_log WHERE ticket = '1712' AND kind = 'BUILD_ENTRY_CHECKED'")]
            finally:
                gw.close()
            self.assertEqual([(b["result"], b["owner"]) for b in bodies], [("pass", "a-Lead")])


if __name__ == "__main__":
    unittest.main()
