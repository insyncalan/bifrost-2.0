"""Row 2091 (ReDoS, part A1b): the ready/fix/points regexes are replaced by linear-time equivalents that decide EXACTLY as the code before the row 2070 line cap (c767d395^) for a line of ANY length.
The literal hashes and section lists below were computed once from that old code; the differential compares with the original regexes written out here."""
import os
import random
import re
import subprocess
import sys
import unittest

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ENGINE)
from bifrost import linear_re, points_hash, ready, ready_fix, ready_fix_live, ready_fixer  # noqa: E402

BODY = "## Numbered points\n1. AP one | test: t\n\n## Words\nfoo\n\n%s\nmore text\n"
HEADING = re.compile(r"^(#{1,6}\s*|\*\*|__)?\s*(\d+[.)]\s*)?\**_*([A-Za-z][A-Za-z /-]{1,40}?)\**_*\s*[:?]?\**\s*(?:[:(].*)?$")
SOURCE = re.compile(r"^\s*\**\s*(source of truth|guarded[^:]*|scope in|scope out)\s*\**\s*:\s*\**\s*(.*)$", re.I)
ORIGINAL = {"CASE": (ready.CASE, r"^\s*\d+[.)]\s+(.*\S)\s*$"), "FIX": (ready_fixer.NUMBERED, r"^\s*(\d+[.)])\s+(.*\S)\s*$"), "RF": (ready_fix.NUMBERED, r"^\d+[.)]\s+(.*\S)\s*$"),
            "LIVE": (ready_fix_live.CASE_NUM, r"^(\d+)[.)]\s+(.*\S)$")}
TAIL = re.compile(r"\s*\|\s*test\s*:.*$", re.I)
# literal values computed from c767d395^ (the code before the cap)
PINS = [  # (name, the line, points_hash of BODY % line, sections)
    ("heading 2,001 chars", "## Definition of done" + " " * 1980 + "tbd", "358f6829ba1300b50e046b246aa7e55902978c69", ["points", "words"]),
    ("heading 5,000 chars", "## Definition of done" + " " * 4980 + "tbd", "67640765ae927582334dc0d3a49fb74feec44317", ["points", "words"]),
    ("heading with a long trailing run", "## Words" + " " * 5000, "fa6b43f5b85821c0109b6443302cbafb1f6ab215", ["points", "words"]),
    ("not a heading, run then x", "## Words" + " " * 3000 + "x", "177f8d45d69645d5ebca44ce936098b88751970d", ["points", "words"]),
    ("Source line over 2,000 chars", "Source of truth: " + "x" * 3000, "bb17033d0d930ede57bb2eaa5a420a54a8ad8b8b", ["points", "source", "words"]),
    ("guarded line over 2,000 chars", "guarded" + " " * 3000 + ":", "bb17033d0d930ede57bb2eaa5a420a54a8ad8b8b", ["guarded", "points", "words"]),
    ("scope line over 2,000 chars", "**Scope in**" + " " * 2500 + ":", "bb17033d0d930ede57bb2eaa5a420a54a8ad8b8b", ["points", "scope", "words"]),
]
AP_BODY = ("## Numbered points\nAP1" + " " * 12 + "| first  cell" + "\t" * 10 + "more |" + " " * 20 + "x\n*" + "\t" * 9 + "AP2 | b | c\n| AP3 |" + " " * 30 + "tail text" + " " * 15 + "\n\n## Words\nw\n")
NORM = "AP1 | first cell more | x\n* AP2 | b | c\nAP3 | tail text"
N = 100000
HOSTILE = ["' ' * N", "'a' * N", "'1.' + ' ' * N", "'1. ' + ' ' * N + 'x'", "'#' * N", "'|' * N", "'`' * N", "'*' * N", "'_' * N", "'size' + ' ' * N + 'x'", "'guarded' + ' ' * N",
           "'## Definition of done' + ' ' * N + 'tbd'", "'source of truth' + ' ' * N + ':'", "'a' + ' ' * (N // 2) + 'x' + ' ' * (N // 2) + ':'", "'| test' + ' ' * N", "'a |' * (N // 3)"]
ENTRY = {
    "heading_key": "points_hash.heading_key(x)", "split_sections": "points_hash.split_sections(b)", "split_cells": "points_hash.split_cells(x)",
    "is_table_header": "points_hash.is_table_header(x)", "norm_points": "points_hash.norm_points(b)", "points_hash": "points_hash.points_hash(b)",
    "dropped": "ready_fix.dropped(b, b)", "invented": "ready_fix.invented(b, b)", "_field_values": "ready_fix._field_values(b.split('\\n'), 'size')",
    "deterministic_fixer": "ready_fixer.deterministic_fixer('T', b)"}


def lines(seed, n):
    rnd = random.Random(seed)
    ws = [" ", "\t", " ", " ", "\r", "\x0b", "\x1c", " "]
    parts = ["Size", "source of truth", "ſource of truth", "guarded by", "scope in", "scope out", "Numbered points", "Definition of done", "Words", "WORDS", "**", "__", "*", "_", "#", "######", "#######", ":", "?", "(",
             "|", "| test:", "| TEST :", "1.", "2)", "١.", "12.", "AP1", "M", "text", "é", "/", "-"]
    for _ in range(n):
        s = "".join(rnd.choice(parts) + "".join(rnd.choice(ws) for _ in range(rnd.choice([0, 0, 1, 2, 5, 9, 12, 40, 41, 45]))) for _ in range(rnd.randint(0, 9)))
        yield s if rnd.random() < .85 else " " * rnd.choice([1, 3, 9]) + s


def gr(m):
    return None if m is None else (m.group(0), m.groups())


class Heading(unittest.TestCase):
    def test_a_long_heading_or_section_line_decides_as_the_code_before_the_cap(self):
        for name, line, want_hash, want_sections in PINS:
            body = BODY % line
            self.assertEqual(sorted(points_hash.split_sections(body)), want_sections, name)
            self.assertEqual(points_hash.points_hash(body), want_hash, name)
        self.assertEqual(points_hash.heading_key("## Words" + " " * 5000), "words")
        self.assertIsNone(points_hash.heading_key("## Definition of done" + " " * 100000 + "tbd"))
        self.assertEqual(points_hash.heading_key("## Definition of done" + " " * 100000), "dod")

    def test_the_linear_heading_and_source_match_equals_the_original_regex(self):
        for ln in lines(2091, 6000):
            s = ln.strip()
            m = HEADING.match(s)
            self.assertEqual(linear_re.heading_parse(s), (bool(m.group(1)), bool(m.group(2)), m.group(3)) if m else None, repr(ln))
            m = SOURCE.match(ln)
            self.assertEqual(linear_re.source_name(ln), m.group(1).lower() if m else None, repr(ln))

    def test_the_numbered_and_test_tail_matches_equal_the_original_regexes(self):
        for ln in lines(875, 6000):
            for name, (fast, pattern) in ORIGINAL.items():
                self.assertEqual(gr(fast.match(ln)), gr(re.compile(pattern).match(ln)), "%s %r" % (name, ln))
            self.assertEqual(ready_fix.TEST_TAIL.sub("", ln), TAIL.sub("", ln), repr(ln))
        self.assertEqual(gr(ready_fixer.NUMBERED.match("1." + " " * 3000 + "x" + " " * 3000)), ("1." + " " * 3000 + "x" + " " * 3000, ("1.", "x")))


class Norm(unittest.TestCase):
    def test_ap_lines_with_long_runs_normalise_as_before(self):
        self.assertEqual(points_hash.norm_points(AP_BODY.split("\n\n")[0].split("\n", 1)[1]), NORM)
        self.assertEqual(points_hash.points_hash(AP_BODY), "6ff07b1f5c76b6db3811e22bfae661435b395fbf")


class Hostile(unittest.TestCase):
    def test_every_entry_function_returns_under_20_s_on_a_100kb_line(self):
        for name, call in ENTRY.items():
            code = ("import sys\nsys.path.insert(0, %r)\nfrom bifrost import points_hash, ready, ready_fix, ready_fixer\nN = %d\n"
                    "for x in (%s):\n    for pre in ('', '## Five items\\nSize: M\\nTest cases:\\n', '## Numbered points\\n'):\n        b = pre + x + '\\n1. x | test: test_a\\n'\n        %s\nprint('done')\n"
                    % (ENGINE, N, ", ".join(HOSTILE), call))
            try:
                r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=20, cwd=ENGINE)
            except subprocess.TimeoutExpired:
                self.fail("%s took over 20 s on a 100 KB line (ReDoS)" % name)
            self.assertEqual((r.returncode, r.stdout.strip()), (0, "done"), "%s: %s" % (name, r.stderr[-300:]))


if __name__ == "__main__":
    unittest.main()
