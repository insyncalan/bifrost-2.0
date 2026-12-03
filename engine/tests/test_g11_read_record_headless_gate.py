"""Row 2049 (Bifrost SA): a read_record with no full head is an old-shape record.
AP1 live_gates._read does not count a head-less APPROVE (matching sha8) as a read on this head; a head-less CHANGES still blocks; a record that carries its head behaves as before.
AP2 read_record_patch never completes a head-less stored record with a read posted by a DIFFERENT commenter; the same commenter (or an old record with no commenter) still completes it. Offline, no skips."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from bifrost import live_gates, read_record  # noqa: E402

H = "a1b2c3d4" + "0" * 32
AT = 1700000000
NOW = AT + 1000


def row(**rr):
    r = {"sha8": H[:8], "head": H, "verdict": "APPROVE", "by": "reader-b", "commenter": "reader-b", "at": AT}
    r.update(rr)
    for k in [k for k, v in rr.items() if v is None]:
        r.pop(k)
    return dict(pr=12, owner="Owner-x", gh_state=dict(head_sha=H), read_record=r)


FACTS = dict(pr_author="Builder", reads=[])


def gate(rw):
    return live_gates._read(rw, FACTS, H, 4, NOW)


def rd(**kw):
    return dict(dict(pr=12, sha8=H[:8], head=H, verdict="APPROVE", by="reader-b", commenter="reader-b", at=AT, pr_author="Builder"), **kw)


class HeadlessGate(unittest.TestCase):
    def test_a_headless_approve_is_not_a_read_on_this_head(self):
        v, why = gate(row(head=None))
        self.assertNotEqual(v, "pass", why)
        self.assertEqual(v, "fail")
        self.assertIn("stale", why)

    def test_a_headless_changes_still_blocks(self):
        v, why = gate(row(head=None, verdict="CHANGES"))
        self.assertEqual(v, "fail", why)
        self.assertIn("READ CHANGES", why)

    def test_a_record_with_its_head_is_unchanged(self):
        self.assertEqual(gate(row())[0], "pass")
        self.assertEqual(gate(row(verdict="CHANGES"))[0], "fail")
        self.assertEqual(gate(row(head="a1b2c3d4" + "f" * 32))[0], "fail")      # another head with the same sha8
        self.assertEqual(gate(row(sha8="deadbeef", head=None))[0], "fail")

    def test_a_headless_record_does_not_hide_a_comment_approve_on_the_head(self):
        facts = dict(FACTS, reads=[{"body": "READ 12 %s APPROVE (reader-c, ok)" % H[:8], "user": {"login": "reader-c"}, "created_at": "2023-11-14T22:30:00Z"}])
        self.assertEqual(live_gates._read(row(head=None), facts, H, 4, NOW)[0], "pass")


class MalformedHeadChanges(unittest.TestCase):
    """AP3 a read_record CHANGES on this sha8 blocks whatever its head key says, unless the head is a valid full head of ANOTHER commit; an APPROVE needs the exact full head."""
    OTHER = "a1b2c3d4" + "f" * 32

    def test_a_changes_with_a_malformed_head_still_blocks(self):
        for bad in (None, "", H[:8], H + "0", H.upper(), H + "\n", 5, ["x"], "z" * 40):
            v, why = gate(row(verdict="CHANGES", head=bad))
            self.assertEqual(v, "fail", repr(bad))
            self.assertIn("READ CHANGES", why, repr(bad))

    def test_a_changes_on_the_exact_head_blocks(self):
        self.assertIn("READ CHANGES", gate(row(verdict="CHANGES"))[1])

    def test_a_changes_naming_another_full_head_does_not_block_this_head(self):
        for other in (self.OTHER, "b" * 40):
            v, why = gate(row(verdict="CHANGES", head=other))
            self.assertEqual(v, "fail", other)
            self.assertIn("stale", why, other)      # it is a read of another head: only 'stale', not a CHANGES on this head

    def test_an_approve_with_a_malformed_head_never_counts(self):
        for bad in (None, "", H[:8], H + "0", H.upper(), 5, self.OTHER):
            self.assertNotEqual(gate(row(head=bad))[0], "pass", repr(bad))

    def test_a_malformed_head_changes_beats_an_older_approve_comment(self):
        facts = dict(FACTS, reads=[{"body": "READ 12 %s APPROVE (reader-c, ok)" % H[:8], "user": {"login": "reader-c"}, "created_at": "2023-11-14T22:00:00Z"}])
        v, why = live_gates._read(row(verdict="CHANGES", head="junk"), facts, H, 4, NOW)
        self.assertEqual(v, "fail", why)
        self.assertIn("READ CHANGES", why)


class HeadlessCompletes(unittest.TestCase):
    def test_a_different_commenter_does_not_complete_a_headless_record(self):
        old = row(head=None)
        new, notes = read_record.read_record_patch(old, rd(commenter="other-c"), now=NOW)
        self.assertIsNone(new, new)
        self.assertEqual(len(notes), 1)
        self.assertNotIn("REFUSED", notes[0])

    def test_the_same_commenter_still_completes_a_headless_record(self):
        new, notes = read_record.read_record_patch(row(head=None), rd(), now=NOW)
        self.assertEqual((new or {}).get("head"), H, notes)

    def test_an_old_record_with_no_commenter_is_still_completed(self):
        new, notes = read_record.read_record_patch(row(head=None, commenter=None), rd(commenter="other-c"), now=NOW)
        self.assertEqual((new or {}).get("head"), H, notes)

    def test_a_record_with_head_and_another_commenter_is_not_replaced_at_equal_at(self):
        new, _ = read_record.read_record_patch(row(), rd(commenter="other-c"), now=NOW)
        self.assertIsNone(new)


if __name__ == "__main__":
    unittest.main()
