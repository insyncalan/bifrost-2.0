"""Row 2406 (Bifrost Defect): tools/qa_facts_make.py refused the PASS line its own writer tools/qa_server/qa_run.sh emits (`QA <pr> <head8> PASS <free text>`), so no QA fact was made for rows 2389, 2391, 2393, 2394 and 1390.
A last line that starts with `QA <pr> <head8> PASS` followed by a space or the end of the line is accepted; the spacing of the first four words, the PASS-names-a-failing-check rule, the age rule and the PR and head match stay strict.
Fake run folders in temp dirs: no KV, no QA server, no clock."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import qa_facts_make as qfm  # noqa: E402
from test_g11_v1_qa_facts_make import GOOD, H, STAMP, make_run  # noqa: E402

PR, H8 = 7, H[:8]
WHAT = "honesty ok; tests: test_b ok; pre-CI NOT RUN; ci pass; scope/read/by-eye NOT RUN here"      # the writer's sample, engine/tests/test_w5_5e_qa_run_pr_path.py:95


class PassLine(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)

    def lines(self, verdict, stamp=STAMP, now=STAMP + 10):
        run = make_run(self.d.name, PR, H, verdict, honesty=GOOD, stamp=stamp)
        return qfm.lines_of(run, "1", PR, H, now=now)

    def refused(self, verdict, **kw):
        with self.assertRaises(qfm.NotChecked, msg=repr(verdict)):
            self.lines(verdict, **kw)

    def test_pass_with_free_text_after_it_is_accepted(self):      # AP1
        for v in ("QA %d %s PASS %s" % (PR, H8, WHAT), "QA %d %s PASS x" % (PR, H8), "QA %d %s PASS" % (PR, H8)):
            got, _ = self.lines(v)
            self.assertTrue(got, v)

    def test_odd_spacing_in_the_first_four_words_is_refused(self):      # AP2
        for v in ("QA  %d %s PASS %s" % (PR, H8, WHAT), " QA %d %s PASS %s" % (PR, H8, WHAT), "QA\t%d %s PASS %s" % (PR, H8, WHAT)):
            self.refused(v)

    def test_pass_that_names_a_failing_check_is_refused(self):      # AP3
        for v in ("QA %d %s PASS tests:test_b" % (PR, H8), "QA %d %s PASS npm_ci" % (PR, H8)):
            self.refused(v)

    def test_the_age_rule_is_kept(self):      # AP4
        ok = "QA %d %s PASS %s" % (PR, H8, WHAT)
        self.refused(ok, stamp=STAMP - 86400 - 120)
        self.refused(ok, stamp=STAMP + 3600, now=STAMP)

    def test_other_pr_other_head_or_a_longer_word_is_refused(self):      # AP5
        for v in ("QA %d %s PASS %s" % (PR + 1, H8, WHAT), "QA %d %s PASS %s" % (PR, "f" * 8, WHAT), "QA %d %s PASSED %s" % (PR, H8, WHAT), "QA %d %s PASS. %s" % (PR, H8, WHAT)):
            self.refused(v)


if __name__ == "__main__":
    unittest.main()
