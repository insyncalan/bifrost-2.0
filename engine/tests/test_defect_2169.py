"""Row 2169 (Bifrost 2.0 defect): the pickup has no default repo. Romanoff's rule (07-12 07:04): the Bifrost title prefix or the Bifrost 2.0 label gives bifrost-2.0; a body line exactly `Repo: clark` or `Repo: bifrost-2.0` (once) is the only way to clark; the rules disagreeing, two Repo lines or an unknown value is NOT CHECKED; otherwise the row is NOT CHECKED: no repos.json entry, no ref, no builder order."""
import datetime
import hashlib
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, HERE)

import pickup_inputs as pi  # noqa: E402
from test_pickup_builder_signal import Base, MAIN2, HEAD, Sender, moved_row  # noqa: E402

MAIN_SHA = "d" * 40
BODY = "Touches `engine/bifrost/z.py`."


class Src:
    def __init__(self, docs):
        self.docs = docs

    def rows(self):
        return {t: {"stage": 1, "stage_numbering": 2} for t in self.docs}

    def doc(self, t):
        return self.docs.get(t)

    def main_sha(self, checkout):
        return MAIN_SHA

    def main_file(self, checkout, path):
        return ("absent", None)

    def pr_list(self, repo):
        return {"complete": True, "prs": []}

    def pr_diff(self, repo, n):
        return None


def build(docs):
    return pi.build(sorted(docs), {}, Src(docs), {"bifrost": "/x", "clark": "/x"})


def doc(**kw):
    return dict({"body": BODY, "comments": []}, **kw)


class Defect2169(unittest.TestCase):
    def one(self, d):
        """-> (repos.json, notes) for the one row 1 built from doc d."""
        files, notes = build({"1": d})
        return files["repos"], notes

    def assertNotChecked(self, d, word):
        repos, notes = self.one(d)
        self.assertEqual(repos, {})      # no repos entry, so pickup_path orders no git.ref.create
        self.assertEqual(sum(1 for n in notes if n.startswith("NOT CHECKED: ticket 1: no known rule tells the repo")), 1, notes)
        self.assertTrue(word in "".join(notes), notes)
        files, _n = build({"1": d})
        self.assertNotIn("1", files["merged-prs"])
        self.assertNotIn("1", files["adds"])
        self.assertEqual(files["heads"], {})

    def test_repo_line_inside_a_fence_does_not_count(self):
        self.assertNotChecked(doc(title="Row 1", body=BODY + "\n```\nRepo: clark\n```\n"), "no known rule")

    def test_a_non_text_label_is_ignored_and_does_not_crash(self):
        for labels in ([["a"]], [{"name": ["Bifrost 2.0"]}], [5, None]):
            self.assertNotChecked(doc(title="Row 1", body=BODY, labels=labels), "no known rule")

    def test_repo_line_inside_html_markup_does_not_count(self):
        for blk in ("<!--\nRepo: clark\n-->", "<pre>\nRepo: clark\n</pre>", "<code>\nRepo: clark\n</code>", "<details>\nRepo: clark\n</details>"):
            self.assertNotChecked(doc(title="Row 1", body=BODY + "\n" + blk + "\n"), "no known rule")

    def test_repo_line_needs_exactly_one_space_after_the_colon(self):
        for line in ("Repo:clark", "Repo:\tclark", "Repo:  clark"):
            self.assertNotChecked(doc(title="Row 1", body=line + "\n" + BODY), "no known rule")

    def test_fenced_repo_line_plus_a_real_one_after_it_is_not_checked(self):
        self.assertNotChecked(doc(title="Row 1", body=BODY + "\n```\nRepo: bifrost-2.0\n```\nRepo: clark\n"), "no known rule")

    def test_an_unclosed_fence_holds_the_rest(self):
        self.assertNotChecked(doc(title="Row 1", body=BODY + "\n```\nRepo: clark\n"), "no known rule")
        d = doc(title="Row 1", body="Repo: clark\n" + BODY + "\n```\nRepo: clark\n")
        self.assertEqual(self.one(d)[0], {"1": pi.CLARK_REPO})      # the real line before the fence counts once

    def test_tilde_fence_alone_is_not_checked(self):
        self.assertNotChecked(doc(title="Row 1", body=BODY + "\n~~~\nRepo: clark\n~~~\n"), "no known rule")

    def test_four_backtick_block_holding_a_three_backtick_line(self):
        self.assertNotChecked(doc(title="Row 1", body=BODY + "\n````\n```\nRepo: clark\n````\n"), "no known rule")
        self.assertNotChecked(doc(title="Row 1", body=BODY + "\n````\n```\n````\nRepo: clark\n"), "no known rule")

    def test_indented_fence_marker_counts(self):
        self.assertNotChecked(doc(title="Row 1", body=BODY + "\n    ```\nRepo: clark\n    ```\n"), "no known rule")
        self.assertNotChecked(doc(title="Row 1", body=BODY + "\n  ~~~\nRepo: clark\n"), "no known rule")

    def test_tab_and_info_string_fence_marker_counts(self):
        self.assertNotChecked(doc(title="Row 1", body=BODY + "\n\t```python\nRepo: clark\n```\n"), "no known rule")
        self.assertNotChecked(doc(title="Row 1", body=BODY + "\n~~~ text\nRepo: clark\n~~~\n"), "no known rule")

    def test_repo_line_before_a_fence_gives_the_repo(self):
        d = doc(title="Row 1", body="Repo: clark\n" + BODY + "\n```\ncode\n```\n")
        self.assertEqual(self.one(d)[0], {"1": pi.CLARK_REPO})

    def test_repo_line_after_a_closed_fence_is_not_checked(self):
        self.assertNotChecked(doc(title="Row 1", body=BODY + "\n```\ncode\n```\nRepo: clark\n"), "no known rule")

    def test_two_repo_lines_before_a_fence_is_not_checked(self):
        self.assertNotChecked(doc(title="Row 1", body="Repo: clark\nRepo: clark\n" + BODY + "\n```\ncode\n```\n"), "2 Repo lines")

    def test_build_refuses_a_repo_not_allowed_at_the_write_to_repos(self):
        old = pi.repo_of
        pi.repo_of = lambda d: ("someone/else", None)
        try:
            files, notes = build({"1": doc(title="Row 1")})
        finally:
            pi.repo_of = old
        self.assertEqual(files["repos"], {})
        self.assertTrue(any(n.startswith("NOT CHECKED: ticket 1: repo 'someone/else' is not an allowed repo") for n in notes), notes)

    def test_title_alone_is_bifrost(self):
        self.assertEqual(self.one(doc(title="Bifrost Defect: x"))[0], {"1": pi.BIFROST_REPO})

    def test_label_alone_is_bifrost(self):
        self.assertEqual(self.one(doc(title="Row 1", labels=[{"name": "Bifrost 2.0"}]))[0], {"1": pi.BIFROST_REPO})
        self.assertEqual(self.one(doc(title="Row 1", labels=["Bifrost 2.0"]))[0], {"1": pi.BIFROST_REPO})

    def test_repo_clark_alone_is_clark(self):
        self.assertEqual(self.one(doc(title="Row 1", body=BODY + "\nRepo: clark\n"))[0], {"1": "code"})

    def test_repo_bifrost_alone_is_bifrost(self):
        self.assertEqual(self.one(doc(title="Row 1", body="Repo: bifrost-2.0\n" + BODY))[0], {"1": pi.BIFROST_REPO})

    def test_title_and_repo_line_agree(self):
        self.assertEqual(self.one(doc(title="Bifrost Defect: x", body=BODY + "\nRepo: bifrost-2.0"))[0], {"1": pi.BIFROST_REPO})

    def test_title_and_repo_line_disagree_is_not_checked(self):
        self.assertNotChecked(doc(title="Bifrost Defect: x", body=BODY + "\nRepo: clark\n"), "disagree")
        self.assertNotChecked(doc(title="Row 1", labels=["Bifrost 2.0"], body=BODY + "\nRepo: clark\n"), "disagree")

    def test_two_repo_lines_is_not_checked(self):
        self.assertNotChecked(doc(title="Row 1", body="Repo: clark\n" + BODY + "\nRepo: clark\n"), "2 Repo lines")
        self.assertNotChecked(doc(title="Row 1", body="Repo: clark\nRepo: bifrost-2.0\n"), "2 Repo lines")

    def test_unknown_repo_value_is_not_checked(self):
        self.assertNotChecked(doc(title="Row 1", body="Repo: insyncalan/other\n" + BODY), "insyncalan/other")
        self.assertNotChecked(doc(title="Row 1", body="Repo: Clark\n"), "Clark")
        self.assertNotChecked(doc(title="Row 1", body="Repo: code\n"), "code")

    def test_repo_line_is_exact_ascii_per_line(self):
        self.assertEqual(self.one(doc(title="Row 1", body="x\r\nRepo: clark  \r\ny"))[0], {"1": "code"})      # CR and trailing spaces are handled
        self.assertEqual(self.one(doc(title="Row 1", body="Repo: clark\t"))[0], {"1": "code"})
        for body in ("see Repo: clark here", "  Repo: clark", "repo: clark", "Repo:clark x", "Rеpo: clark", "Repo: сlark"):      # prose, indent, case, Cyrillic lookalikes
            repos, notes = self.one(doc(title="Row 1", body=body))
            self.assertEqual(repos, {}, body)

    def test_no_rule_is_not_checked(self):
        self.assertNotChecked(doc(title="Fix the thing"), "no Repo line")

    def test_empty_or_missing_title_without_repo_line_is_not_checked(self):
        for t in ("", "  ", None):
            self.assertNotChecked(doc(title=t), "title")
        self.assertNotChecked({"body": BODY, "comments": []}, "title")      # key absent
        self.assertEqual(self.one(doc(title="", body="Repo: clark"))[0], {"1": "code"})      # the Repo line still tells

    def test_non_str_body_is_not_checked(self):
        for b in (None, 5, ["Repo: clark"]):
            files, notes = build({"1": {"title": "Bifrost Defect: x", "body": b, "comments": []}})
            self.assertEqual(files["repos"], {}, b)
            self.assertTrue(any(n.startswith("NOT CHECKED") for n in notes), b)
        import pickup_inputs
        self.assertEqual(pickup_inputs.repo_of({"title": "Bifrost Defect: x", "body": 5})[0], None)      # repo_of itself refuses it

    def test_the_order_text_names_the_repo_and_the_title(self):
        b = Base("setUp")
        b.setUp()
        self.addCleanup(b._t.cleanup)
        b.repos = b.write("repos.json", {"2123": "insyncalan/bifrost-2.0", "2124": "code"})
        b.queue = b.write("queue.json", ["2123", "2124", "2125", "2126"])
        b.claims = b.write("claims.json", {"2123": ["Parker"], "2124": ["Wanda"], "2125": ["Wanda"], "2126": ["Wanda"]})
        b.titles = b.write("titles.json", {"2123": "Bifrost Defect: x", "2124": "Other row"})
        b.run_tool([moved_row("2123"), moved_row("2124"), moved_row("2125"), moved_row("2126")])
        lines = b.orders()
        self.assertIn("Branch row-2124 in insyncalan/clark exists at " + HEAD[:8], lines[1])      # code is named owner/name, never "in code" alone
        self.assertNotIn(" in code ", lines[1])
        self.assertIn("'Other row'", lines[1])
        self.assertIn("in insyncalan/bifrost-2.0 exists at " + MAIN2[:8], lines[0])
        self.assertEqual(lines[2], "NOT CHECKED: builder order not sent for row 2125 (no repo in the repos input)")      # no repos entry: no default
        self.assertEqual(lines[3], "NOT CHECKED: builder order not sent for row 2126 (no repo in the repos input)")

    def test_a_row_without_a_real_title_gets_no_order(self):
        b = Base("setUp")
        b.setUp()
        self.addCleanup(b._t.cleanup)
        b.titles = b.write("titles.json", {"2123": "  "})
        b.run_tool([moved_row("2123")])
        self.assertEqual(b.orders(), ["NOT CHECKED: builder order not sent for row 2123 (no title in the inputs)"])

    def test_a_matching_title_still_goes_to_bifrost_2_0(self):
        files, notes = build({"1": doc(title="Bifrost Defect: x"), "2": doc(title="Bifrost 2.0, Pipeline: y")})
        self.assertEqual(files["repos"], {"1": pi.BIFROST_REPO, "2": pi.BIFROST_REPO})
        self.assertEqual(files["heads"], {pi.BIFROST_REPO: MAIN_SHA})


    def test_a_list_or_dict_repo_value_is_not_checked_never_a_crash(self):      # Hawkeye's reader 03:32: `repo in dict` raises TypeError on an unhashable value
        b = Base("setUp")
        b.setUp()
        self.addCleanup(b._t.cleanup)
        b.repos = b.write("repos.json", {"2123": ["code"], "2124": {"a": 1}, "2125": 5, "2126": None})
        b.queue = b.write("queue.json", ["2123", "2124", "2125", "2126"])
        b.claims = b.write("claims.json", {t: ["Wanda"] for t in ("2123", "2124", "2125", "2126")})
        b.titles = b.write("titles.json", {t: "Row x" for t in ("2123", "2124", "2125", "2126")})
        b.run_tool([moved_row("2123"), moved_row("2124"), moved_row("2125"), moved_row("2126")])
        self.assertEqual(b.orders(), ["NOT CHECKED: builder order not sent for row %s (no repo in the repos input)" % t for t in ("2123", "2124", "2125", "2126")])

    def test_the_fix_touches_only_the_named_tools_2169(self):      # AP5 (Romanoff 03:36, option b). LIMIT: pins ONE file, tools/pickup_cron.sh, by a sha256 constant (his hash of main 7e8de638); it is NOT a scope test, the other files are listed in the PR body
        with open(os.path.join(ROOT, "tools", "pickup_cron.sh"), "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), "b896d78d079ae61422e97325a9ca3afdc4ba163c55e0f48fdf92be43d8beecc7")

if __name__ == "__main__":
    unittest.main()
