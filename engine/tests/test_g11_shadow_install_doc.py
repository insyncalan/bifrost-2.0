"""Row 2066 follow-up (G11): docs/shadow-report-install.md counts and lists the same profiles tools/shadow_report.py has."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import shadow_report  # noqa: E402

DOC = ROOT / "docs" / "shadow-report-install.md"
WORDS = (r"each of the (\d+) live jobs", r"## The (\d+) profiles", r"none of the (\d+) jobs")


def text():
    return DOC.read_text(encoding="utf-8")


class Doc(unittest.TestCase):
    def test_count_words_equal_the_code_profile_count(self):
        n = len(shadow_report.PROFILES)
        self.assertGreater(n, 0)
        t = text()
        for pat in WORDS:
            found = re.findall(pat, t)
            self.assertEqual(found, [str(n)], pat)

    def test_every_profile_key_is_listed(self):
        t = text()
        for name in shadow_report.NAMES:
            self.assertIn("- `%s`: log `%s" % (name, [p[1] for p in shadow_report.PROFILES if p[0] == name][0]), t, name)

    def test_no_old_count_where_the_doc_speaks_of_jobs_or_profiles(self):
        n = len(shadow_report.PROFILES)
        for m in re.finditer(r"\b(\d+)\s+(?:live\s+)?(?:jobs|profiles)\b", text()):
            self.assertEqual(m.group(1), str(n), m.group(0))
        self.assertNotRegex(text(), r"\b14\b")


if __name__ == "__main__":
    unittest.main()
