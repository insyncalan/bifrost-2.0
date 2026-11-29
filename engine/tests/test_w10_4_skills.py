"""W10-4: the four skills live in one root (docs/skills), each folder holds a SKILL.md with exactly name (= folder) and a one-line description, no numbered step is empty, a missing or unreadable folder fails, the merge skill quotes the READ line and the exact-sha pin, the courier skill holds the FULL-bundle and md5 steps (functional, regression)."""
import os
import re
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ROOT = REPO / "docs" / "skills"
NAMES = ["bundle-courier-push", "merge-one-pr-exact-head", "read-a-pr-delta", "nudge-round"]


def problems(root, names=NAMES):
    """Every failure found in ROOT; an unreadable or missing folder or file is a failure, never a pass."""
    out = []
    for n in names:
        f = Path(root) / n / "SKILL.md"
        try:
            lines = f.read_text(encoding="utf-8").splitlines()
        except OSError as e:
            out.append("skill %s: unreadable (%s)" % (n, type(e).__name__))
            continue
        if len(lines) < 4 or lines[0] != "---" or lines[3] != "---":
            out.append("skill %s: front matter is not lines 1-4 between ---" % n)
            continue
        if lines[1] != "name: " + n:
            out.append("skill %s: name is not the folder name" % n)
        if not re.match(r"description: \S", lines[2]):
            out.append("skill %s: description missing or empty" % n)
        for i, ln in enumerate(lines[4:], 5):
            if re.match(r"^\d+\.\s*$", ln):
                out.append("skill %s: empty step on line %d" % (n, i))
    return out


def text(n):
    return (ROOT / n / "SKILL.md").read_text(encoding="utf-8")


class Skills(unittest.TestCase):
    def test_the_four_folders_each_hold_a_skill_md(self):
        for n in NAMES:
            self.assertTrue((ROOT / n / "SKILL.md").is_file(), n)

    def test_the_real_skills_have_good_front_matter_and_no_empty_step(self):
        self.assertEqual(problems(ROOT), [])

    def test_a_bad_front_matter_or_empty_step_is_a_failure_naming_the_skill(self):
        with tempfile.TemporaryDirectory() as d:
            for n in NAMES:
                os.makedirs(os.path.join(d, n))
                Path(d, n, "SKILL.md").write_text("---\nname: %s\ndescription: x\n---\n1. a\n" % n, encoding="utf-8")
            self.assertEqual(problems(d), [])
            Path(d, NAMES[0], "SKILL.md").write_text("---\nname: other\ndescription: x\n---\n", encoding="utf-8")
            Path(d, NAMES[1], "SKILL.md").write_text("---\nname: %s\ndescription:\n---\n" % NAMES[1], encoding="utf-8")
            Path(d, NAMES[2], "SKILL.md").write_text("---\nname: %s\ndescription: x\n---\n1.\n" % NAMES[2], encoding="utf-8")
            Path(d, NAMES[3], "SKILL.md").write_text("---\nname: %s\ndescription: x\n" % NAMES[3], encoding="utf-8")
            p = problems(d)
            self.assertEqual(len(p), 4, p)
            for n in NAMES:
                self.assertTrue(any(n in x for x in p), n)

    def test_a_missing_or_unreadable_folder_is_a_failure_not_a_pass(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(len(problems(d)), 4)
            os.makedirs(os.path.join(d, NAMES[0], "SKILL.md"))  # a directory where the file should be
            self.assertTrue(any("unreadable" in x for x in problems(d, NAMES[:1])))

    def test_only_one_skills_root(self):
        self.assertFalse((REPO / "skills").exists(), "skills/ must not exist next to docs/skills/")

    def test_the_merge_skill_quotes_the_read_line_and_the_exact_sha_pin(self):
        t = text("merge-one-pr-exact-head")
        self.assertIn("READ <PR> <sha8> APPROVE", t)
        self.assertIn("--match-head-commit <FULL40SHA>", t)
        self.assertIn("--sha <FULL40SHA>", t)

    def test_the_read_skill_quotes_the_read_line(self):
        self.assertIn("READ <PR> <sha8> APPROVE|CHANGES", text("read-a-pr-delta"))

    def test_the_courier_skill_holds_the_full_bundle_and_md5_steps(self):
        steps = [ln for ln in text("bundle-courier-push").splitlines() if re.match(r"^\d+\. ", ln)]
        full = [s for s in steps if "FULL bundle" in s and "^origin/main" in s]
        md5 = [s for s in steps if "md5" in s and "Wanda 29-11" in s]
        self.assertEqual(len(full), 1, full)
        self.assertIn("Wanda 29-11", full[0])
        self.assertEqual(len(md5), 1, md5)


if __name__ == "__main__":
    unittest.main()
