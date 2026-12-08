"""W5-3: QA without RISK_RAISED and the Mac check. One functional test per box, plus the bad inputs."""
import unittest

from bifrost import qa

A, B = "a" * 40, "b" * 40
S_NONE = {"size": "S", "risk": "none"}


def res(check, result="pass", head=A, run=1, at=100):
    return {"check": check, "head": head, "result": result, "run_id": run, "finished_at": at}


def all_pass(head=A, **skip):
    return [res(c, head=head) for c in ("test_honesty", "scope", "ci", "read", "by_eye") if c not in skip]


class Entry(unittest.TestCase):
    def test_a_small_ticket_with_risk_none_needs_the_three_script_checks_only(self):
        need = qa.required(S_NONE, qa.computed(10, ["tools/x.py"]))
        self.assertEqual(need, {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False})

    def test_an_html_change_on_a_ticket_declared_none_requires_read_and_by_eye(self):
        need = qa.required(S_NONE, qa.computed(10, ["web/page.html"]))
        self.assertTrue(need["read"] and need["by_eye"])

    def test_a_jsx_path_is_visible_ui(self):
        for p in ("src/clark/page/src/edit/Toggle.jsx", "web/Toggle.JSX"):
            self.assertEqual(qa.computed(10, [p])["risk"], ["visible UI"], p)

    def test_a_jsx_change_on_a_ticket_declared_none_requires_read_and_by_eye(self):
        need = qa.required(S_NONE, qa.computed(10, ["src/clark/page/src/edit/Toggle.jsx"]))
        self.assertTrue(need["read"] and need["by_eye"])

    def test_only_jsx_is_added_to_the_ui_suffixes(self):
        self.assertEqual(qa.UI, {"html", "css", "js", "jsx", "tsx", "vue", "svelte", "htm", "scss"})
        for p in ("docs/jsx.md", "web/jsx", "web/tsx", "src/clark/setup_page.py"):
            self.assertEqual(qa.computed(1, [p])["risk"], [], p)
        for p in ("a.html", "a.css", "a.js", "web/a.tsx"):
            self.assertEqual(qa.computed(1, [p])["risk"], ["visible UI"], p)

    def test_the_design_line_names_every_ui_suffix(self):
        import os
        with open(os.path.join(os.path.dirname(__file__), "..", "..", "docs", "design-v2.0.md")) as f:
            line = [x for x in f if x.startswith("**Computed size and risk")]
        self.assertEqual(len(line), 1)
        self.assertIn("(html, css, js, jsx = visible UI;", line[0])

    def test_the_qa_feed_note_no_longer_says_jsx_is_not_ui(self):
        from bifrost import qa_feed
        self.assertNotIn("jsx", qa_feed.__doc__)

    def test_a_bigger_size_than_declared_requires_read_and_a_data_path_needs_no_by_eye(self):
        big = qa.required(S_NONE, qa.computed(401, ["a.py"]))
        self.assertEqual((big["read"], big["by_eye"]), (True, True))                 # a raised size requires both (qa.py: raised)
        need = qa.required({"size": "S", "risk": "data"}, qa.computed(10, ["engine/ledger.py"]))
        self.assertEqual((need["read"], need["by_eye"]), (True, False))

    def test_size_bands_and_path_words_are_whole_parts(self):
        self.assertEqual([qa.computed(n, [])["size"] for n in (399, 400, 800, 801)], ["S", "M", "M", "L"])
        self.assertEqual(qa.computed(1, ["feedback.py", "author.md"])["risk"], [])

    def test_there_is_no_mac_check_and_no_risk_event(self):
        self.assertNotIn("mac", qa.required(S_NONE, qa.computed(1, [])))
        self.assertFalse(hasattr(qa, "RISK_RAISED"))

    def test_bad_inputs_are_refused(self):
        for bad in ({"size": "XL", "risk": "none"}, {"size": "S", "risk": "mac"}, {}):
            with self.assertRaises(ValueError):
                qa.required(bad, qa.computed(1, []))
        for lines, paths in ((None, []), (-1, []), (True, []), (5, None)):
            with self.assertRaises(ValueError):
                qa.computed(lines, paths)


class Verdict(unittest.TestCase):
    # LIMIT: two lines of one check with the same finish time and run id are not told apart (the first one read stays).
    need = qa.required(S_NONE, qa.computed(10, ["web/page.html"]))

    def test_passes_only_when_every_required_check_passed_on_the_head(self):
        self.assertEqual(qa.verdict(self.need, qa.latest(all_pass()), A), "QA_PASSED")
        self.assertIsNone(qa.verdict(self.need, qa.latest(all_pass(by_eye=1)), A))

    def test_a_required_fail_fails_it_and_a_fail_of_a_check_not_required_does_not(self):
        got = all_pass(ci=1) + [res("ci", "fail")]
        self.assertEqual(qa.verdict(self.need, qa.latest(got), A), "QA_FAILED")
        small = qa.required(S_NONE, qa.computed(10, []))
        self.assertEqual(qa.verdict(small, qa.latest(all_pass(read=1, by_eye=1) + [res("read", "fail")]), A), "QA_PASSED")

    def test_results_belong_to_a_head(self):
        self.assertIsNone(qa.verdict(self.need, qa.latest(all_pass(head=B)), A))
        self.assertEqual(qa.verdict(self.need, qa.latest(all_pass(head=B) + all_pass(head=A)), A), "QA_PASSED")

    def test_the_newest_run_wins_so_a_rerun_clears_an_older_fail(self):
        got = all_pass(ci=1) + [res("ci", "fail", run=1, at=100), res("ci", "pass", run=2, at=200)]
        self.assertEqual(qa.verdict(self.need, qa.latest(got), A), "QA_PASSED")
        late = all_pass(ci=1) + [res("ci", "pass", run=2, at=200), res("ci", "fail", run=1, at=100)]      # an older run arriving late
        self.assertEqual(qa.verdict(self.need, qa.latest(late), A), "QA_PASSED")

    def test_a_head_that_is_not_a_full_sha_gets_no_verdict(self):
        for bad in ("", "short", "a" * 39, "g" * 40, None):
            full = {bad: {c: "pass" for c in ("test_honesty", "scope", "ci", "read", "by_eye")}}      # every check passed on it: only the sha check can refuse
            self.assertIsNone(qa.verdict(self.need, full, bad), repr(bad))


if __name__ == "__main__":
    unittest.main()
