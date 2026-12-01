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

WITH_LINE = BROKEN + "\n## Review\nREVIEW APPROVE some-person v12345678\n"
NAMES = re.compile(r"REVIEW APPROVE\s+(\S+)\s+v([0-9a-fA-F]{6,40})")


def edits(r):
    return [c for c in r.dume.calls if c[0] == "issue.body.edit"]


class Stamp(unittest.TestCase):
    def test_restamp_writes_review_approve_ready_fix_with_the_points_hash(self):
        r = Rig(WITH_LINE)
        with clean_env():
            r.run(["--kv", "--apply", "--state", r.state_file()])
            final = r.dume.live
            self.assertEqual(len(edits(r)), 2)                                # the body fix, then the guarded stamp edit
            self.assertEqual(NAMES.findall(final), [("ready-fix", ph.points_hash(final))])
            self.assertTrue(ready.ready_lint(final)[0])
            sha_new = review_stamp.live.body_sha(final)
            self.assertIn("wrote.7.%s" % sha_new, r.hist.b.d)                 # the marker of the stamp edit
            self.assertEqual(r.items.b.d["7"][0]["ready_hash"], ready.five_items_hash(final))      # the KV field stays the engine's own record
            self.assertEqual(r.sent, [])
            n = (len(r.kv_writes()), len(edits(r)))
            r.run(["--kv", "--apply", "--state", r.state_file()])
            self.assertEqual((len(r.kv_writes()), len(edits(r))), n)                                # once only: a second sweep writes nothing

    def test_no_existing_review_approve_means_escalate_not_stamp(self):
        r = Rig(BROKEN)
        with clean_env():
            r.run(["--kv", "--apply", "--state", r.state_file()])
            self.assertEqual(len(edits(r)), 1)                                # the fix only
            self.assertEqual(NAMES.findall(r.dume.live), [])                  # nothing stamped
            notes = [to for to, _k in r.sent if to in notifier.ESCALATE_TO]
            self.assertEqual(sorted(notes), sorted(notifier.ESCALATE_TO))      # one note to each recipient
            total = len(r.sent)
            self.assertEqual(r.items.b.d["7"][0]["ready_hash"], "old")
            r.run(["--kv", "--apply", "--state", r.state_file()])
            self.assertEqual(len(r.sent), total)                              # once per body sha: nothing more goes out
            self.assertEqual(len(edits(r)), 1)

    def test_the_stamp_name_is_never_a_person(self):
        self.assertEqual(review_stamp.NAME, "ready-fix")
        r = Rig(WITH_LINE)
        with clean_env():
            r.run(["--kv", "--apply", "--state", r.state_file()])
        self.assertEqual({n for n, _h in NAMES.findall(r.dume.live)}, {"ready-fix"})
        new, why = review_stamp.stamped("## Review\nREVIEW APPROVE any-name v1234567890\n")
        self.assertEqual(NAMES.findall(new)[0][0], "ready-fix")
        self.assertEqual(review_stamp.stamped("no stamp here"), (None, "no REVIEW APPROVE line in the body"))


class Hash(unittest.TestCase):
    def test_points_hash_matches_the_tower_function(self):
        for k, (body, want) in VECTORS.items():
            self.assertEqual(ph.points_hash(body), want, k)
        path = os.environ.get("BIFROST_WO", os.path.expanduser("~/wo")) + "/gates/ticket_lint.py"
        if os.path.isfile(path):
            spec = importlib.util.spec_from_file_location("tower_ticket_lint", path)
            tl = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(tl)
            for k, (body, want) in list(VECTORS.items()) + [("five", (WITH_LINE, None))]:
                self.assertEqual(ph.points_hash(body), tl.points_hash(tl.split_sections(body)[0]), k)


if __name__ == "__main__":
    unittest.main()
