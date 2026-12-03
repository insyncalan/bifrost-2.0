"""hawkeye_known_lead.patch: the owner-branch regex (added line holding team-(?:cap) refuses a head_ref with a newline at the end (row 2078).
Reads the patch text only: no live ~/wo file, no network, no GitHub."""
import os, re, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
PATCH = os.path.join(HERE, "hawkeye_known_lead.patch")
def pattern():
    lines = [l for l in open(PATCH, encoding="utf-8").read().splitlines() if l.startswith("+") and "team-(?:cap" in l]
    assert len(lines) == 1, lines
    m = re.search(r're\.match\(r"([^"]+)"', lines[0]); assert m, lines[0]
    return m.group(1)
class Newline(unittest.TestCase):
    def test_owner_branch_refuses_trailing_newline(self):
        self.assertIsNone(re.match(pattern(), "team-cap-12\n"))
    def test_owner_branch_still_accepts_the_plain_value(self):
        m = re.match(pattern(), "team-cap-12"); self.assertIsNotNone(m); self.assertEqual(m.group(1), "12")
if __name__ == "__main__": unittest.main()
