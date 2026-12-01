"""Row 1884: the board REVIEW stamp the fixer writes (PM ruling 01-12): `REVIEW APPROVE ready-fix v<points_hash>`, only where a REVIEW APPROVE line already exists in the body, else one escalation. Fakes only."""
import importlib.util
import os
import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "tools"))
from bifrost import notifier, points_hash as ph, ready, review_stamp  # noqa: E402
from test_g11_ready_fix_tick import Rig, clean_env  # noqa: E402
from test_ready_fix_live import BROKEN  # noqa: E402

# bodies and hashes copied from running ~/wo/gates/ticket_lint.py points_hash on 01-12 (the tower function itself is compared too when the file is on the box)
VECTORS = {
    'table': ('# T\n\n## Numbered points\n\n| # | What must be true | Exact value | Widths | Themes | Source | Test |\n|---|---|---|---|---|---|---|\n| AP1 | a  thing | 5 | no layout | no layout | x | t::a |\n| AP2 | b \\| c | 6 | | | y | t::b |\n\n## Words\n\nnone   here\n\n## Definition of done\n\nDoD-1 | AP1 | t::a\n\n## Five items\nSize: S\n', 'd59690f5c9f4665ac8467d870a3834045547492a'),
    'line': ('## Numbered points\nAP1 | what | value | widths | themes | source\nAP2: free text | v\n\n## Words\n\nw1\n\n## Review\nREVIEW APPROVE x v12345678\n', 'ab88276dc12355738c8a6a4ced65ba841d38cd42'),
    'nodod': ('## Acceptance points\nAP1 | a | b\n\n## WORDS\nz\n', 'bc31123933a69b79b04e1d39339f4f7187db6017'),
    'empty': ('plain body\n', '331531af712f321f8f9585b6c4c96cb8ed44cd7d'),
    'crlf': ('# T\r\n\r\n## Numbered points\r\n\r\n| # | What must be true | Exact value | Widths | Themes | Source | Test |\r\n|---|---|---|---|---|---|---|\r\n| AP1 | a  thing | 5 | no layout | no layout | x | t::a |\r\n| AP2 | b \\| c | 6 | | | y | t::b |\r\n\r\n## Words\r\n\r\nnone   here\r\n\r\n## Definition of done\r\n\r\nDoD-1 | AP1 | t::a\r\n\r\n## Five items\r\nSize: S\r\n', 'd59690f5c9f4665ac8467d870a3834045547492a'),
}

BASE = BROKEN.replace("**Five items**", "## Numbered points\n| AP1 | a | b |\n\n**Five items**")      # the five-item block sits under the points section: repairing it moves the tower points hash
H0 = ph.points_hash(BASE)
NAMES = re.compile(r"REVIEW APPROVE\s+(\S+)\s+v([0-9a-fA-F]{6,40})")


def with_stamp(name, hexa, base=BASE):
    return base + "\n## Review\nREVIEW APPROVE %s v%s\n" % (name, hexa)


HUMAN = with_stamp("some-person", H0)


def edits(r):
    return [c for c in r.dume.calls if c[0] == "issue.body.edit"]


def run(body):
    r = Rig(body)
    with clean_env():
        r.run(["--kv", "--apply", "--state", r.state_file()])
    return r


class Stamp(unittest.TestCase):
    def test_restamp_writes_review_approve_ready_fix_with_the_points_hash(self):
        r = run(HUMAN)
        final = r.dume.live
        self.assertEqual(len(edits(r)), 2)                                # the body fix, then the guarded carry-over edit
        self.assertEqual(NAMES.findall(final), [("ready-fix", ph.points_hash(final))])
        self.assertTrue(ready.ready_lint(final)[0])
        self.assertIn("wrote.7.%s" % review_stamp.live.body_sha(final), r.hist.b.d)
        self.assertEqual(r.items.b.d["7"][0]["ready_hash"], ready.five_items_hash(final))      # the KV field stays the engine's own record
        self.assertEqual(r.sent, [])
        n = (len(r.kv_writes()), len(edits(r)))
        with clean_env():
            r.run(["--kv", "--apply", "--state", r.state_file()])
        self.assertEqual((len(r.kv_writes()), len(edits(r))), n)           # once only

    def test_no_existing_review_approve_means_escalate_not_stamp(self):
        self.assertEqual(self.escalated(BASE).dume.live.count("REVIEW APPROVE"), 0)

    def test_a_first_approval_is_never_written(self):
        r = self.escalated(BASE)
        self.assertEqual(len(edits(r)), 1)
        self.assertEqual(NAMES.findall(r.dume.live), [])

    def test_a_stamp_by_ready_fix_is_never_chained(self):
        body = with_stamp("ready-fix", H0)
        r = self.escalated(body)
        self.assertEqual(NAMES.findall(r.dume.live), [("ready-fix", H0)])      # the line is untouched
        self.assertEqual(len(edits(r)), 1)

    def test_a_stale_human_stamp_is_not_carried_over(self):
        r = self.escalated(with_stamp("some-person", "1234abcd5678"))
        self.assertEqual(NAMES.findall(r.dume.live), [("some-person", "1234abcd5678")])
        self.assertEqual(len(edits(r)), 1)

    def test_a_fix_that_changes_the_points_hash_restamps_after_the_relint(self):
        fixed = run(BASE).dume.live
        self.assertNotEqual(ph.points_hash(fixed), H0)                    # in this body the five-item repair moves the hash
        r = run(HUMAN)
        final = r.dume.live
        self.assertEqual(NAMES.findall(final), [("ready-fix", ph.points_hash(final))])      # restamped on the fixed body
        self.assertTrue(ready.ready_lint(final)[0])                       # after the re-lint passed
        pre = HUMAN
        post = fixed + "\n## Review\nREVIEW APPROVE some-person v%s\n" % H0
        how, new, why = review_stamp.decide(pre, post)
        self.assertEqual(how, "write")
        self.assertEqual(review_stamp.decide(None, post)[0], "escalate")           # the pre-fix body must be known
        self.assertEqual(review_stamp.decide(with_stamp("some-person", "1234abcd5678"), post.replace(H0, "1234abcd5678"))[0], "escalate")

    def test_an_unchanged_points_hash_needs_no_restamp(self):
        how, new, why = review_stamp.decide(HUMAN, HUMAN)
        self.assertEqual((how, new, why), ("keep", None, "stamp still valid, no write"))
        body = "## Numbered points\n| AP1 | a | b |\n\n## Five items\nSize: M\n"
        h = ph.points_hash(body)
        stamped_ = body + "\n## Review\nREVIEW APPROVE some-person v%s\n" % h
        self.assertEqual(review_stamp.decide(stamped_, stamped_)[0], "keep")

    def test_the_stamp_name_is_never_a_person(self):
        self.assertEqual(review_stamp.NAME, "ready-fix")
        self.assertEqual({n for n, _h in NAMES.findall(run(HUMAN).dume.live)}, {"ready-fix"})

    def escalated(self, body):
        r = run(body)
        notes = [to for to, _k in r.sent if to in notifier.ESCALATE_TO]
        self.assertEqual(sorted(notes), sorted(notifier.ESCALATE_TO))      # one note to each recipient
        total = len(r.sent)
        self.assertEqual(r.items.b.d["7"][0]["ready_hash"], "old")
        with clean_env():
            r.run(["--kv", "--apply", "--state", r.state_file()])
        self.assertEqual(len(r.sent), total)                              # once per body sha: nothing more goes out
        return r


class Hash(unittest.TestCase):
    def test_points_hash_matches_the_tower_function(self):
        for k, (body, want) in VECTORS.items():
            self.assertEqual(ph.points_hash(body), want, k)
        path = os.environ.get("BIFROST_WO", os.path.expanduser("~/wo")) + "/gates/ticket_lint.py"
        if os.path.isfile(path):
            spec = importlib.util.spec_from_file_location("tower_ticket_lint", path)
            tl = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(tl)
            for k, (body, want) in list(VECTORS.items()) + [("five", (HUMAN, None))]:
                self.assertEqual(ph.points_hash(body), tl.points_hash(tl.split_sections(body)[0]), k)


if __name__ == "__main__":
    unittest.main()
