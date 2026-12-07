"""Row 2169 (Bifrost 2.0 defect): the pickup has no default repo. A repo is told only by a known rule (the Bifrost title prefix, the Bifrost 2.0 label, an explicit repos field); otherwise the row is NOT CHECKED: no repos.json entry, no ref, no builder order."""
import datetime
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
    def test_an_unknown_repo_is_not_checked_and_nothing_is_ordered(self):
        docs = {"1": doc(title=""), "2": doc(), "3": doc(title="Fix the thing"), "4": doc(title=None)}      # empty, missing, no prefix, null
        files, notes = build(docs)
        self.assertEqual(files["repos"], {})      # no repo, so pickup_path orders no git.ref.create for any of them
        for t in docs:
            self.assertEqual(sum(1 for n in notes if n.startswith("NOT CHECKED: ticket %s: no known rule tells the repo" % t)), 1, (t, notes))
            self.assertNotIn(t, files["merged-prs"])
            self.assertNotIn(t, files["adds"])
        self.assertEqual(files["heads"], {})

    def test_repos_json_holds_only_allowed_repos_from_a_rule(self):
        docs = {"1": doc(title="Bifrost Defect: x"), "2": doc(title="Row 2", repos="code"), "3": doc(title="Row 3", repos="insyncalan/other"),
                "4": doc(title="Row 4", labels=[{"name": "Bifrost 2.0"}]), "5": doc(title="Row 5", labels=["Bifrost 2.0"])}
        files, notes = build(docs)
        self.assertEqual(files["repos"], {"1": pi.BIFROST_REPO, "2": "code", "4": pi.BIFROST_REPO, "5": pi.BIFROST_REPO})
        self.assertEqual(set(files["repos"].values()), {pi.BIFROST_REPO, "code"})      # the 2 allowed names written
        self.assertNotIn("3", files["repos"])      # the unknown name is refused
        self.assertTrue(any(n.startswith("NOT CHECKED: ticket 3:") and "insyncalan/other" in n for n in notes), notes)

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

    def test_the_fix_touches_only_the_named_tools_2169(self):
        self.assertEqual(pi.NAMES, ("claims", "deps", "files", "bodies", "stamps", "adds", "on-main", "open-prs", "repos", "heads", "merged-prs"))      # no new output file, no cron script
        self.assertEqual(pi.ALLOWED_REPOS, (pi.BIFROST_REPO, "code"))
        import pickup_tick_run
        self.assertEqual(pickup_tick_run.ORDER_REPO_NAMES, {"code": "insyncalan/clark", "insyncalan/bifrost-2.0": "insyncalan/bifrost-2.0"})


if __name__ == "__main__":
    unittest.main()
