"""P11 step B1 pre-flight (docs/p11-cutover/b1-preflight.md): text checks on the doc only; nothing is read from a box and no command in it is run.
The doc lists 14 numbered checks, each naming the step of docs/p11-cutover/steps.md it belongs to, and a LIMIT section.
Words: no person name (listed here as SHA-256 digests of the lower-case word, so no name is in this file) and never 'unchanged' or 'no change'
(the wording of tests.test_facts_9_5_26_11: a check that did not run is 'not checked', never 'no change').
Run: cd engine && python3 -m unittest tests.test_p11_b1_preflight_doc"""
import hashlib
import re
import unittest
from pathlib import Path

DOC = Path(__file__).resolve().parents[2] / "docs" / "p11-cutover" / "b1-preflight.md"
NAME_DIGESTS = {"db42328112177c2d6f2f6ca7f33c8e81084b8ff3e14202254137e22673bce2c8", "60386cf403ca121ea3cba22c04b1258b971da61e9de5f24790005a4324c25be4",
                "6715f96c16060eff54d7dc8e13c3c652547f88e31a06003600220424c468b601", "dda820158d142a0b73380cd3efa9ff7d9fa11336e9ba4b3693098964537d61a3",
                "7e7d8c699ee576ce17f16a12a4eae22b8b01a4e64ce15128c796e0a96c9cb704", "20e09e434912381a1c6b13d77536d6786742fc5a11639eba8faae8fada86bfd7",
                "1a79668eac4051a9128b81c116007d1b41ce17828d7722afc9746699f4e817b8"}
WORDING = re.compile(r"(?i)no changes?\b|unchanged|nothing (?:has )?changed|not changed|nothing to change")     # WORDING of test_facts_9_5_26_11
STEP_IDS = r"(?:A[1-4]|B[1-7])"


def text():
    return DOC.read_text(encoding="utf-8")


def checks():
    part = text().split("## Checks", 1)[1].split("\n## ", 1)[0]
    return [l for l in part.splitlines() if re.match(r"\d+\. ", l)]


class B1Preflight(unittest.TestCase):
    def test_the_doc_exists(self):
        self.assertTrue(DOC.is_file(), f"{DOC} is not there")

    def test_the_checks_are_numbered_1_to_14_in_order(self):
        self.assertEqual([int(l.split(".", 1)[0]) for l in checks()], list(range(1, 15)))

    def test_every_check_names_the_step_it_belongs_to(self):
        for l in checks():
            self.assertRegex(l, rf"^\d+\. \({STEP_IDS}\) ", l[:80])

    def test_the_limit_section_says_a2_is_not_run_and_the_rebuild_flag_is_inferred(self):
        limit = text().split("## LIMIT", 1)[1]
        self.assertRegex(limit, r"A2[^\n]*NOT RUN")
        self.assertIn("INFERRED", limit)
        self.assertIn("cutover.py", limit)

    def test_the_live_marker_is_kept(self):
        self.assertIn("LIVE", text())

    def test_no_person_name(self):
        words = set(re.findall(r"[A-Za-z]+", text().lower()))
        found = [w for w in words if hashlib.sha256(w.encode()).hexdigest() in NAME_DIGESTS]
        self.assertEqual(found, [])

    def test_never_unchanged_or_no_change(self):
        self.assertEqual(WORDING.findall(text()), [])


if __name__ == "__main__":
    unittest.main()
