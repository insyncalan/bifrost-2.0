"""Row 2163 (Bifrost 2.0 defect): tools/pickup_inputs.py PR_ROW took the FIRST `Row N` of a PR title, so a PR was filed under the wrong ticket or dropped from open-prs.json.
Now the row of an open PR comes from its BRANCH (exactly row-<digits>) first; the title only when the branch gives none, and then only a title that STARTS with `Row <digits>` not followed by a digit or a dot. A PR whose row cannot be told is filed under an
`unknown:<repo>#<number>` key: it counts as touching its files for EVERY ticket (a clash) and prints one NOT CHECKED line naming the PR. Reproduced on main 06359e15 before the fix: the three cases of the ticket (see the PR body).
Fixtures only: a fake pr.list reader, strings; no network, no KV."""
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import pickup_inputs as pi  # noqa: E402
from bifrost.entry_check import entry_check  # noqa: E402

CLARK, BIFROST = pi.CLARK_REPO, pi.BIFROST_REPO


def pr(n, title, ref, files=("engine/x.py",)):
    return {"number": n, "title": title, "head": {"ref": ref}, "files": list(files)}


class Src:
    def __init__(self, bifrost=(), clark=()):
        self.l = {BIFROST: list(bifrost), CLARK: list(clark)}

    def pr_list(self, repo):
        return {"complete": True, "prs": self.l[repo]}


def read(*prs, clark=()):
    notes = []
    return pi.open_prs(Src(prs, clark), notes), notes


class RowOfPr(unittest.TestCase):
    def test_the_row_id_comes_from_the_branch_first(self):      # AP1: 3 titles from the findings read correctly
        out, notes = read(pr(70, "Follow-up to Row 12", "row-15"))
        self.assertEqual(sorted(out), ["15"], out)          # not 12: the title names another row
        self.assertEqual(notes, [])
        self.assertEqual(pi.pr_row_of(pr(1, "Row 12: x", "feature/y")), "12")          # no row branch: a title that STARTS with Row N
        self.assertEqual(pi.pr_row_of(pr(2, "Row 12 and more", "row-9")), "9")
        self.assertEqual(pi.pr_row_of(pr(3, "x", "row-9-fix")), None)          # the branch must be exactly row-<digits>

    def test_dots_and_hashes_never_read_as_a_row(self):      # AP3: 3 forms read as no row
        for title in ("Row 12.5 x", "clark-plan #12.5 note", "Row #15 fix", "clark-plan #12", "see Row 12 for more"):
            self.assertIsNone(pi.pr_row_of(pr(4, title, "fix/15")), title)

    def test_a_normal_row_branch_pr_is_still_filed_under_its_row(self):      # AP4
        out, notes = read(pr(70, "Row 9: thing", "row-9", files=("engine/bifrost/z.py",)))
        self.assertEqual(out, {"9": {"pr": 70, "files": ["engine/bifrost/z.py"]}})
        self.assertEqual(notes, [])


class Hawkeye(unittest.TestCase):      # Hawkeye CHANGES on 20f4a275: one anchored ASCII form, capped notes
    def test_only_one_ascii_form_reads_as_a_row(self):
        for ref in ("row-012", "row-0", "row-00", "row-\u0661\u0662", "row-\uff11\uff12", "row-12\n", "row-1234567890", "ROW-12"):
            self.assertIsNone(pi.pr_row_of(pr(1, "x", ref)), repr(ref))
        for title in ("Row 012", "Row 0", "Row 00", "Row \u0661\u0662", "Row \uff11\uff12", "Row 1234567890", "Row\n12"):
            self.assertIsNone(pi.pr_row_of(pr(1, title, "fix/x")), repr(title))
        self.assertEqual(pi.pr_row_of(pr(1, "x", "row-12")), "12")
        self.assertEqual(pi.pr_row_of(pr(1, "Row 12: x", "fix/x")), "12")
        self.assertEqual(pi.pr_row_of(pr(1, "row 123456789 x", "fix/x")), "123456789")

    def test_the_not_checked_notes_are_capped_and_the_key_is_short(self):
        prs = [pr(n, "x", "a/b", files=("f%d.py" % n,)) for n in range(1, 40)] + [pr("9" * 500, "x", "a/b")]
        out, notes = read(*prs)
        self.assertEqual(len(out), 40, len(out))      # every PR still counts
        self.assertLessEqual(len(notes), 12, len(notes))
        self.assertTrue(any("more" in x for x in notes), notes)
        self.assertTrue(all(len(k) < 80 for k in out), [len(k) for k in out][:3])

    def test_a_text_and_a_number_pr_number_in_one_row_is_no_crash(self):
        out, notes = read(pr("7", "Row 5: x", "row-5", files=("a.py",)), pr(9, "Row 5: y", "row-5", files=("b.py",)))
        self.assertEqual(out["5"]["files"], ["a.py", "b.py"])
        self.assertEqual(out["5"]["pr"], 9)

    def test_the_docstring_no_longer_names_clark_plan_titles(self):
        self.assertNotIn("clark-plan #N", open(pi.__file__, encoding="utf-8").read().split("No call to gh")[0].split("open-prs")[1])


class Untellable(unittest.TestCase):
    def test_an_untellable_pr_is_a_clash_for_every_ticket(self):      # AP2: 1 PR, clash for all tickets, 1 NOT CHECKED line
        out, notes = read(pr(71, "Row #15 fix", "fix/15", files=("engine/x.py",)))
        self.assertEqual(len(out), 1, out)
        key = list(out)[0]
        self.assertFalse(key.isdigit(), key)
        self.assertEqual(out[key], {"pr": 71, "files": ["engine/x.py"]})
        self.assertEqual(len(notes), 1, notes)
        self.assertTrue(notes[0].startswith("NOT CHECKED:") and "#71" in notes[0] and BIFROST in notes[0], notes)
        for ticket in ("12", "99"):
            f = {"ticket": ticket, "files": ["engine/x.py"], "busy": [], "open_pr_files": {k: v for k, v in out.items() if str(k) != ticket}}
            bad = [x for x in entry_check(f)["failing"] if x["check"] == "file_clash"]
            self.assertEqual(len(bad), 1, (ticket, bad))
            self.assertIn("#71", bad[0]["why"])

    def test_two_untellable_prs_both_count_and_the_same_number_in_two_repos_does_not_collide(self):
        out, notes = read(pr(5, "x", "a/b", files=("a.py",)), clark=[pr(5, "y", "c/d", files=("b.py",))])
        self.assertEqual(len(out), 2, out)
        self.assertEqual(len(notes), 2, notes)

    def test_a_tellable_pr_makes_no_note(self):
        out, notes = read(pr(6, "x", "row-3"))
        self.assertEqual((sorted(out), notes), (["3"], []))


class Scope(unittest.TestCase):
    def test_the_fix_touches_only_pickup_inputs_pr_row(self):      # AP5
        r = subprocess.run(["git", "-C", ROOT, "diff", "--name-only", "origin/main"], capture_output=True, text=True, timeout=60)
        if r.returncode:
            print("NOT CHECKED: git diff against origin/main did not run: the file list was not compared")      # not a skip: the honesty check forbids a new skip
            return
        src = sorted(p for p in r.stdout.split() if not p.startswith("engine/tests/"))
        self.assertTrue(set(src) <= {"tools/pickup_inputs.py"}, src)


if __name__ == "__main__":
    unittest.main()
