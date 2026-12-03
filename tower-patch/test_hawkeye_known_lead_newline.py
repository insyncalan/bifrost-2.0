"""hawkeye_known_lead.patch: the owner-branch regex (the added line holding team-(?:cap) and has_owner built from it refuse a head_ref with a newline at the end (row 2078).
Reads the patch text only: no live ~/wo file, no network, no GitHub."""
import os, re, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
PATCH = os.path.join(HERE, "hawkeye_known_lead.patch")
LEADS = ("cap", "banner", "stark", "hawkeye")
def pattern():
    lines = [l for l in open(PATCH, encoding="utf-8").read().splitlines() if l.startswith("+") and "team-(?:cap" in l]
    assert len(lines) == 1, lines
    m = re.search(r're\.match\(r"([^"]+)"', lines[0]); assert m, lines[0]
    return m.group(1)
def has_owner():
    """Build has_owner from the patched side of the hunk (context and added lines), with G reading the dict itself."""
    out, on = [], False
    for l in open(PATCH, encoding="utf-8").read().splitlines():
        if l[1:].startswith("def has_owner"): on = True
        elif on and l[1:].startswith("def "): break
        if on and not l.startswith("-"): out.append(l[1:])
    ns = {"re": re, "G": lambda d: d}
    exec("\n".join(out), ns)
    return ns["has_owner"]
class Newline(unittest.TestCase):
    def test_owner_branch_refuses_trailing_newline(self):
        for lead in LEADS:
            self.assertIsNone(re.match(pattern(), "team-%s-12\n" % lead), lead)
    def test_has_owner_refuses_trailing_newline(self):
        f = has_owner()
        for lead in LEADS:
            self.assertFalse(f(12, {"head_ref": "team-%s-12\n" % lead}, {}), lead)
            self.assertFalse(f(12, {"head_ref": "team-%s-3-12\n" % lead}, {}), lead)
    def test_has_owner_still_accepts_the_plain_value(self):
        f = has_owner()
        for lead in LEADS:
            self.assertTrue(f(12, {"head_ref": "team-%s-12" % lead}, {}), lead)
            self.assertTrue(f(12, {"head_ref": "team-%s-12-fix" % lead}, {}), lead)
    def test_owner_branch_still_accepts_the_plain_value(self):
        m = re.match(pattern(), "team-cap-12"); self.assertIsNotNone(m); self.assertEqual(m.group(1), "12")
if __name__ == "__main__": unittest.main()
