"""Box 9.2 (docs/bifrost-2.0-build-plan-24-11.md:164): "Hostile tests on the guarded gates (MERGE, DONE, TAG)." One class per gate, at the machine (XState through xhelpers.XT, the one
shared XEngine): a wrong signer, missing and wrong-typed fields, text guards, a replay of an old event, a stage the gate cannot be entered from, and each gate's own traps
(MERGE: a head that is not the read head, a red required check, a refused merge state; DONE: a DONE_CHECK by a non-PM, a point missing; TAG: a tag of another release).
Every refusal is asserted by its exact words; XT.refused also asserts that a refused event leaves the stored state as it was. Each class has a control: the same event, right, is taken.
Cases that existed before (cited, not moved): test_merge_evidence_25_11 (pack A), test_doors_25_11.py:197-209, test_xstate_x5.py:229-257 (entry refusals),
test_tag_release_25_11.py:28-60, test_closed_again_25_11.py:414-415, test_item_1_12_26_11.py:169-177 (a signer sweep of other kinds).
LIMIT: the machine only (no ledger, no envelope, no CLI). Open ruling 2.8: nothing here asserts acceptance_verified_sha, either way (2.8 door rule, Wanda 26-11 07:37: the done-checks here now carry it; its refusals are in test_2_8_26_11). "A point missing" is read as: a point that the
map or the read does not cover never reaches the DONE gate; a DONE_CHECK that names fewer points (the event has no points field of its own) and a point added after the merge are
not ruled (2.8; test_scope_after_merge_25_11.py:2 "POINTS_EDITED ... on a merged row are not ruled here") and are not asserted. A tag told WRONG and observed again by the same
name is not ruled here; the tickets-row flag label_withheld (ledger.row_for) is not the machine and is not asserted."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import H1, H2, POINTS, REQ, XT  # noqa: E402

ROLES = ["FDE", "Product Manager", "Head", "Human", "CI", "Scheduler", "wanda"]
NOT_ROLES = ["head", " Head", "Dum-E", "Romanoff", "product manager", "ci"]
M1 = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}
# moved with 2.8 door rule (Wanda 26-11 07:37): was DONE_CHECK with no acceptance_verified_sha
DONE1 = {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": H1}
TAG = {"kind": "TAG_OBSERVED", "name": "v1.3.9"}
CHECK = {"kind": "TAG_CHECK", "passed": True}
WAIT = "merge needs stage 5 (Ready to merge) with nothing left to wait for; the ticket is at "
OTHER_HEAD = "done-check names another head [entry refusal DONE/DONE_CHECK_NAMES_OTHER_HEAD]"


def regate(t, head):
    """Everything the merge gate asks for, on `head`, after a NEW_COMMIT to it (no read)."""
    t.do("CI", {"kind": "CI_SCAN_GREEN", "head": head})
    t.green(head)
    t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": head})
    t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})


def released_row(release="1.3.9"):
    """Merged (stage 6), the release set, the done-check given: what TAG asks of a row before its tag."""
    t = XT(7)
    t.do("Head", {"kind": "RELEASE_SET", "release": release})
    t.do("Product Manager", dict(DONE1))
    return t


class MergeGate(unittest.TestCase):
    def test_control_the_head_merges_the_exact_head(self):
        t = XT(6)
        self.assertEqual((t.stage, t.s["blocked_by"]), (5, None))
        self.assertIsNone(t.refused("Head", dict(M1)))
        self.assertEqual((t.stage, t.s["merged"], t.s["pr"]["state"]), (6, {"head": H1, "merge_sha": "m" * 40, "pr": 2100}, "merged"))

    def test_wrong_signer(self):
        for by in ROLES:
            if by != "Head":
                t = XT(6)
                self.assertEqual(t.refused(by, dict(M1)), f'MERGED may be signed by ["Head"], not {by}', by)
                self.assertEqual((t.stage, t.s["merged"]), (5, None), by)
        for by in NOT_ROLES:
            self.assertEqual(XT(6).refused(by, dict(M1)), f"signed_by '{by}' is not a role", by)

    def test_missing_and_wrong_typed_fields(self):
        cases = [({"kind": "MERGED"}, "MERGED is missing head, merge_sha"),
                 ({"kind": "MERGED", "head": H1}, "MERGED is missing merge_sha"),
                 ({"kind": "MERGED", "merge_sha": "m" * 40}, "MERGED is missing head"),
                 ({"kind": "MERGED", "head": None, "merge_sha": "m" * 40}, "MERGED is missing head"),
                 ({"kind": "MERGED", "head": 1, "merge_sha": "m" * 40}, "MERGED: head must be text"),
                 ({"kind": "MERGED", "head": [H1], "merge_sha": "m" * 40}, "MERGED: head must be text"),
                 ({"kind": "MERGED", "head": {"sha": H1}, "merge_sha": "m" * 40}, "MERGED: head must be text"),
                 ({"kind": "MERGED", "head": H1, "merge_sha": 5}, "MERGED: merge_sha must be text"),
                 ({"kind": "MERGED", "head": H1, "merge_sha": True}, "MERGED: merge_sha must be text")]
        for ev, why in cases:
            t = XT(6)
            self.assertEqual(t.refused("Head", ev), why, ev)
            self.assertEqual((t.stage, t.s["merged"]), (5, None), ev)

    def test_text_guards(self):
        for head, shown in (("  ", None), ("", None), (H1[:8], "aaaaaaaa"), (H1.upper(), "AAAAAAAA"), (H1 + " ", "aaaaaaaa"), (" " + H1, " aaaaaaa"),
                            ("​" + H1, "​aaaaaaa"), ("ａ" * 40, "ａ" * 8)):
            t = XT(6)
            why = t.refused("Head", {"kind": "MERGED", "head": head, "merge_sha": "m" * 40})
            self.assertEqual(why, "MERGED: head must be text" if shown is None else f"merge of {shown} but the PR head is aaaaaaaa (merge with the exact head)", repr(head))
            self.assertEqual(t.s["merged"], None, repr(head))
        # the read that the merge rests on is by somebody other than the builder (fde-9) and the author (pm-1), in any written form (R11, N5)
        for actor, why in (("​fde-9", "the builder cannot read their own work"), ("(fde-9)", "the builder cannot read their own work"),
                           ("ｆｄｅ-9", "the builder cannot read their own work"), ("[pm-1]", "the author cannot read their own ticket"),
                           ("---", "READ_APPROVE: actor has no letter or digit: it names nobody"),
                           # moved with N4 Q2 (Jarvis 26-11 08:48): was READ_APPROVE: actor must be text
                           ("  ", "read has no reader name")):
            t = XT(4)
            self.assertEqual(t.refused("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": actor, "points": list(POINTS)}), why, repr(actor))
            t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})
            t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
            self.assertEqual(t.refused("Head", dict(M1)), WAIT + "4: no read yet", repr(actor))
        t = XT(6)
        self.assertEqual(t.refused("Head", dict(M1, extra={"xstate$$type": 1})), "MERGED: a value the state machine would take for one of its own (xstate$$type, or sessionId with send)")

    def test_replay_of_an_old_event(self):
        t = XT(7)
        self.assertEqual(t.refused("Head", dict(M1)), "there is no open PR")                            # the same merge told again
        self.assertEqual((t.stage, t.s["merged"]["merge_sha"]), (6, "m" * 40))
        self.assertEqual(t.refused("Head", dict(M1, merge_sha="n" * 40)), "there is no open PR")
        self.assertEqual(t.s["merged"]["merge_sha"], "m" * 40)
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9})
        regate(t, H2)
        self.assertEqual(t.refused("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "reader-1", "points": list(POINTS)}), "read for aaaaaaaa but the PR head is bbbbbbbb")
        self.assertEqual((t.stage, t.s["blocked_by"]), (4, "no read yet"))
        t.do("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "reader-1", "points": list(POINTS)})
        self.assertEqual(t.stage, 5)
        self.assertEqual(t.refused("Head", dict(M1)), "merge of aaaaaaaa but the PR head is bbbbbbbb (merge with the exact head)")      # the merge of the old head, told again
        self.assertIsNone(t.refused("Head", dict(M1, head=H2)))

    def test_a_stage_the_gate_cannot_be_entered_from(self):
        for step, why in ((0, "there is no open PR"), (1, "there is no open PR"), (2, "there is no open PR"), (3, WAIT + "3: Tests passed is missing"),
                          (4, WAIT + "4: no read yet"), (5, WAIT + "5: Scan is missing")):
            t = XT(step)
            self.assertEqual(t.refused("Head", dict(M1)), why, step)
            self.assertEqual(t.s["merged"], None, step)

    def test_head_not_the_read_head(self):
        t = XT(6)
        self.assertEqual(t.refused("Head", dict(M1, head=H2)), "merge of bbbbbbbb but the PR head is aaaaaaaa (merge with the exact head)")
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9})
        self.assertEqual((t.stage, t.s["blocked_by"], t.s["read"]), (4, "scan and checks missing on the new head: ci_scan, Tests passed, bifrost-point-map, bifrost-closes-guard, bifrost-test-exists, nocards", None))      # moved with 6.8 (Wanda 26-11 11:58, the hold names each missing piece): was "scan and checks missing on the new head"
        regate(t, H2)
        for head in (H1, H2):                                                                             # the read was on H1; the PR is at H2
            self.assertEqual(t.refused("Head", dict(M1, head=head)), WAIT + "4: no read yet", head)

    def test_a_red_or_skipped_required_check(self):
        for kind, name, stage, word in (("CHECK_RED", "Tests passed", 3, "red"), ("CHECK_RED", "nocards", 3, "red"), ("CHECK_RED", "Scan", 4, "red"),
                                        ("CHECK_SKIPPED", "bifrost-point-map", 3, "skipped"), ("CHECK_SKIPPED", "Scan", 4, "skipped")):
            t = XT(6)
            t.do("CI", {"kind": kind, "name": name, "head": H1})
            blocked = f"required check {word}: {name}"
            self.assertEqual((t.stage, t.s["blocked_by"]), (stage, blocked), (kind, name))
            self.assertEqual(t.refused("Head", dict(M1)), f"{WAIT}{stage}: {blocked}", (kind, name))
        for name in REQ:
            t = XT(6)
            t.do("CI", {"kind": "CHECK_RED", "name": name, "head": H2})                                   # a red of another head is no red of this one
            self.assertIsNone(t.refused("Head", dict(M1)), name)

    def test_a_refused_merge_state(self):
        t = XT(6)
        t.do("CI", {"kind": "MERGE_STATE", "state": "dirty"})
        self.assertEqual((t.stage, t.s["blocked_by"]), (4, "merge state not clean"))
        self.assertEqual(t.refused("Head", dict(M1)), WAIT + "4: merge state not clean")
        for state in ("blocked", "behind", "unstable", "unknown", "draft", "has_hooks", "CLEAN", "clean "):
            t = XT(6)
            t.do("CI", {"kind": "MERGE_STATE", "state": state})
            self.assertEqual((t.stage, t.s["blocked_by"]), (5, f"merge state is {state}, not clean"), state)
            self.assertEqual(t.refused("Head", dict(M1)), f"{WAIT}5: merge state is {state}, not clean", state)
        for bad, why in (({"kind": "MERGE_STATE"}, "MERGE_STATE is missing state"), ({"kind": "MERGE_STATE", "state": 1}, "MERGE_STATE: state must be text")):
            t = XT(6)
            self.assertEqual(t.refused("CI", bad), why)
            self.assertEqual(t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"}, ), None)
            self.assertEqual(t.refused("FDE", {"kind": "MERGE_STATE", "state": "clean"}), 'MERGE_STATE may be signed by ["CI"], not FDE')


class DoneGate(unittest.TestCase):
    def test_control_the_product_manager_checks_the_merged_head(self):
        t = XT(7)
        self.assertEqual((t.stage, t.s["blocked_by"]), (6, "waiting for the done-check on the merged head"))
        self.assertIsNone(t.refused("Product Manager", dict(DONE1)))
        self.assertEqual((t.stage, t.s["done"]["head8"], t.s["blocked_by"]), (6, H1[:8], "waiting for an exact release tag"))

    def test_done_check_by_a_non_pm(self):
        for by in ROLES:
            if by != "Product Manager":
                t = XT(7)
                self.assertEqual(t.refused(by, dict(DONE1)), f'DONE_CHECK may be signed by ["Product Manager"], not {by}', by)
                self.assertEqual((t.stage, t.s["done"]), (6, None), by)
        for by in NOT_ROLES:
            self.assertEqual(XT(7).refused(by, dict(DONE1)), f"signed_by '{by}' is not a role", by)

    def test_missing_and_wrong_typed_fields(self):
        for ev, why in (({"kind": "DONE_CHECK"}, "DONE_CHECK is missing head8"), ({"kind": "DONE_CHECK", "head8": None}, OTHER_HEAD),
                        ({"kind": "DONE_CHECK", "head8": 12345678}, OTHER_HEAD), ({"kind": "DONE_CHECK", "head8": [H1[:8]]}, OTHER_HEAD),
                        (dict(DONE1, points="AP1"), "DONE_CHECK: points must be a list of point names"), (dict(DONE1, points=["AP1", 2]), "DONE_CHECK: points must be a list of point names"),
                        (dict(DONE1, actor=7), "DONE_CHECK: actor must be text")):
            t = XT(7)
            self.assertEqual(t.refused("Product Manager", ev), why, ev)
            self.assertEqual((t.stage, t.s["done"]), (6, None), ev)

    def test_text_guards(self):
        for head8 in ("", " aaaaaaa", "aaaaaaa", "AAAAAAAA", H1, "aaaaaaaa ", "​aaaaaaa", "ａ" * 8, H2[:8]):
            t = XT(7)
            self.assertEqual(t.refused("Product Manager", {"kind": "DONE_CHECK", "head8": head8}), OTHER_HEAD, repr(head8))
            self.assertEqual(t.s["done"], None, repr(head8))

    def test_replay_of_an_old_event(self):
        t = XT(7)
        t.do("Product Manager", dict(DONE1))
        t.do("CI", {"kind": "PR_REVERTED"})
        self.assertEqual((t.stage, t.s["done"], t.s["merged"]), (4, None, None))
        self.assertEqual(t.refused("Product Manager", dict(DONE1)), "nothing is merged yet")              # the done-check of the merge that was taken back
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9})
        regate(t, H2)
        t.do("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "reader-1", "points": list(POINTS)})
        t.do("Head", dict(M1, head=H2, merge_sha="n" * 40))
        self.assertEqual((t.stage, t.s["done"]), (6, None))
        self.assertEqual(t.refused("Product Manager", dict(DONE1)), OTHER_HEAD)                             # told again after the re-land: it names the old head
        self.assertEqual((t.stage, t.s["done"]), (6, None))
        # moved with 2.8 door rule (Wanda 26-11 07:37): was DONE_CHECK with no acceptance_verified_sha
        self.assertIsNone(t.refused("Product Manager", {"kind": "DONE_CHECK", "head8": H2[:8], "acceptance_verified_sha": H2}))

    def test_a_stage_the_gate_cannot_be_entered_from(self):
        for step in range(0, 7):
            t = XT(step)
            self.assertEqual(t.refused("Product Manager", dict(DONE1)), "nothing is merged yet", step)
            self.assertEqual(t.s["done"], None, step)
        t = XT(7, parts=(1, 2))                                                                            # part 1 of 2 merged: a PARTIAL row is never raised
        self.assertEqual((t.stage, t.s["blocked_by"]), (5, "PARTIAL 1 of 2: waiting for the other parts (the open part is at stage 5)"))
        self.assertEqual(t.refused("Product Manager", dict(DONE1)), "partial row: not every part merged [entry refusal DONE/PARTIAL_ROW_RAISED]")

    def test_a_point_missing_never_reaches_the_done_gate(self):
        t = XT(4)
        t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "reader-1", "points": ["AP1"]})
        t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertEqual((t.stage, t.s["blocked_by"]), (4, "read covers 1 of 2 points"))
        self.assertEqual(t.refused("Head", dict(M1)), WAIT + "4: read covers 1 of 2 points")
        self.assertEqual(t.refused("Product Manager", dict(DONE1)), "nothing is merged yet")
        t = XT(2)
        t.do("CI", {"kind": "PR_OPENED", "pr": 2100, "head": H1, "size": 100})
        self.assertEqual(t.refused("FDE", {"kind": "MAP_DRAFTED", "points": {"AP1": "Covered"}}), 'the map lists ["AP1"], the ticket has ["AP1","AP2"]')
        self.assertEqual(t.s["map"], None)


class TagGate(unittest.TestCase):
    def test_control_ci_observes_the_release_s_tag_and_the_head_checks_it(self):
        t = released_row()
        self.assertEqual((t.stage, t.s["blocked_by"]), (6, "waiting for an exact release tag"))
        self.assertIsNone(t.refused("CI", dict(TAG)))
        self.assertEqual((t.stage, t.s["blocked_by"]), (7, "label withheld: the tag check has not passed"))
        self.assertIsNone(t.refused("Product Manager", dict(CHECK)))
        self.assertEqual((t.stage, t.s["blocked_by"], t.s["tag"]["verified"]), (7, None, True))

    def test_wrong_signer(self):
        for by in ROLES:
            if by not in ("CI", "Head"):
                t = released_row()
                self.assertEqual(t.refused(by, dict(TAG)), f'TAG_OBSERVED may be signed by ["CI","Head"], not {by}', by)
                self.assertEqual(t.s["tag"], None, by)
            if by not in ("Head", "Product Manager"):
                t = released_row()
                t.do("CI", dict(TAG))
                self.assertEqual(t.refused(by, dict(CHECK)), f'TAG_CHECK may be signed by ["Head","Product Manager"], not {by}', by)
                self.assertEqual((t.stage, t.s["tag"]["verified"]), (7, None), by)
        for by in NOT_ROLES:
            self.assertEqual(released_row().refused(by, dict(TAG)), f"signed_by '{by}' is not a role", by)

    def test_missing_and_wrong_typed_fields(self):
        for ev, why in (({"kind": "TAG_OBSERVED"}, "TAG_OBSERVED is missing name"), ({"kind": "TAG_OBSERVED", "name": 139}, "TAG_OBSERVED: name must be text"),
                        ({"kind": "TAG_OBSERVED", "name": ["v1.3.9"]}, "TAG_OBSERVED: name must be text"), ({"kind": "TAG_OBSERVED", "name": "  "}, "TAG_OBSERVED: name must be text")):
            t = released_row()
            self.assertEqual(t.refused("CI", ev), why, ev)
            self.assertEqual(t.s["tag"], None, ev)
        for ev, why in (({"kind": "TAG_CHECK"}, "TAG_CHECK is missing passed"), ({"kind": "TAG_CHECK", "passed": "yes"}, 'TAG_CHECK: passed must be true or false, not "yes"'),
                        ({"kind": "TAG_CHECK", "passed": 1}, "TAG_CHECK: passed must be true or false, not 1"),
                        ({"kind": "TAG_CHECK", "passed": "false"}, 'TAG_CHECK: passed must be true or false, not "false"'),
                        ({"kind": "TAG_CHECK", "passed": False, "missed": "AP1"}, "TAG_CHECK: missed must be a list of point names")):
            t = released_row()
            t.do("CI", dict(TAG))
            self.assertEqual(t.refused("Head", ev), why, ev)
            self.assertEqual((t.stage, t.s["tag"]["verified"], t.s["blocked_by"]), (7, None, "label withheld: the tag check has not passed"), ev)

    def test_text_guards(self):
        for name in ("v1.3.9 ", " v1.3.9", "​v1.3.9", "ｖ1.3.9", "V1.3.9", "v1.3.9\n", "v01.3.9", "1.3.9", "v1.3.9-rc1"):
            t = released_row()
            self.assertEqual(t.refused("CI", {"kind": "TAG_OBSERVED", "name": name}), f"the tag {name} is not of this row's release 1.3.9", repr(name))
            self.assertEqual((t.stage, t.s["tag"]), (6, None), repr(name))

    def test_a_tag_of_another_release(self):
        for name in ("v1.4.0", "v1.3.8", "v1.3.90", "v9.9.9"):
            t = released_row()
            self.assertEqual(t.refused("CI", {"kind": "TAG_OBSERVED", "name": name}), f"the tag {name} is not of this row's release 1.3.9", name)
            self.assertEqual(t.refused("Head", {"kind": "TAG_OBSERVED", "name": name}), f"the tag {name} is not of this row's release 1.3.9", name)
            self.assertEqual((t.stage, t.s["tag"]), (6, None), name)
        t = released_row()
        t.do("CI", dict(TAG))
        t.do("Head", dict(CHECK))
        self.assertEqual(t.refused("CI", {"kind": "TAG_OBSERVED", "name": "v1.4.0"}), "the tag v1.4.0 is not of this row's release 1.3.9")      # a later tag of another release
        self.assertEqual((t.stage, t.s["blocked_by"], t.s["tag"]["name"]), (7, None, "v1.3.9"))

    def test_replay_of_an_old_event(self):
        t = released_row()
        t.do("CI", dict(TAG))
        t.do("Head", dict(CHECK))
        t.do("Head", {"kind": "WRONG_TAG"})
        self.assertEqual((t.stage, t.s["blocked_by"], t.s["tag"]["wrong"]), (7, "tag does not match the release version", True))
        self.assertIsNone(t.refused("Head", dict(CHECK)))                                                  # the old check told again: the tag stays wrong, the label withheld
        self.assertEqual((t.stage, t.s["blocked_by"], t.s["tag"]["wrong"]), (7, "tag does not match the release version", True))
        t = released_row()
        t.do("CI", dict(TAG))
        t.do("CI", {"kind": "PR_REVERTED"})
        self.assertEqual((t.stage, t.s["merged"]), (4, None))
        self.assertEqual(t.refused("CI", dict(TAG)), "a tag cannot carry a ticket that is not merged")      # the tag of the merge that was taken back, told again

    def test_a_stage_the_gate_cannot_be_entered_from(self):
        for step in range(0, 7):
            t = XT(step)
            self.assertEqual(t.refused("CI", dict(TAG)), "a tag cannot carry a ticket that is not merged", step)
            self.assertEqual(t.refused("Head", dict(CHECK)), "no tag observed", step)
            self.assertEqual(t.s["tag"], None, step)
        self.assertEqual(released_row().refused("Head", dict(CHECK)), "no tag observed")                   # merged and checked, no tag yet
        t = XT(7, parts=(1, 2))
        self.assertEqual(t.refused("CI", dict(TAG)), "a tag cannot carry a ticket whose parts are not all merged")
        self.assertEqual(t.refused("Head", dict(CHECK)), "no tag observed")


if __name__ == "__main__":
    unittest.main()
