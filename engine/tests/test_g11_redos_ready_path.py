"""Row 2070, part A1 (ReDoS, audit sites 1-6): a text over 2,000 characters is no match for the ready/fix/points regexes (bifrost/safe_line.py).
Each hostile 100 KB input runs in a SUBPROCESS with a 5 s timeout, so a regression fails fast. The literal cases below were computed once from the code before the cap."""
import os
import subprocess
import sys
import unittest

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ENGINE)
from bifrost import points_hash, ready, ready_fix, ready_fixer, safe_line  # noqa: E402

# literal expectations, computed once from the code of origin/main (before the cap); each line is under the cap, so the cap changes nothing
SITE1 = [
    ('Size: M', ('Size: M', ('Size', ': ', 'M'))),
    ('- **Size** - L', ('- **Size** - L', ('Size', '- ', 'L'))),
    ('* __Risk__ = none', ('* __Risk__ = none', ('Risk', '= ', 'none'))),
    ('Split : two parts', ('Split : two parts', ('Split', ': ', 'two parts'))),
    ('  size\tS', ('  size\tS', ('size', None, 'S'))),
    ('Risk — data', ('Risk — data', ('Risk', '— ', 'data'))),
    ('**Split**: a | b', ('**Split**: a | b', ('Split', ': ', 'a | b'))),
    ('Size:', ('Size:', ('Size', ':', ''))),
    ('Sizeable: M', None),
    ('- • Size: M', None),
    ('RISK: visible UI', ('RISK: visible UI', ('RISK', ': ', 'visible UI'))),
    ('split - ', ('split - ', ('split', '- ', ''))),
    ('Size: **M**', ('Size: **M**', ('Size', ': ', 'M**'))),
    ('random text', None),
    ('', None),
    ('1. Size: M', None),
    ('\xa0Size: M', ('\xa0Size: M', ('Size', ': ', 'M'))),
    ('Risk: security.', ('Risk: security.', ('Risk', ': ', 'security.'))),
    ('+ split: x y', ('+ split: x y', ('split', ': ', 'x y'))),
    ('size M extra words', ('size M extra words', ('size', None, 'M extra words'))),
]
SITE2 = [
    ('Test cases', ('Test cases', ())),
    ('## Test cases:', ('## Test cases:', ())),
    ('**Test cases**', ('**Test cases**', ())),
    ('- test_cases', ('- test_cases', ())),
    ('Test case :', ('Test case :', ())),
    ('  __test-cases__  ', ('  __test-cases__  ', ())),
    ('Tests', None),
    ('test cases here', None),
    ('- ## Test cases', ('- ## Test cases', ())),
    ('TEST CASES', ('TEST CASES', ())),
    ('Test cases:**', ('Test cases:**', ())),
    ('', None),
    ('# test  cases ', ('# test  cases ', ())),
    ('* **Test cases:**', ('* **Test cases:**', ())),
    ('Test_cases', ('Test_cases', ())),
    ('Test cases:\t', ('Test cases:\t', ())),
    ('x Test cases', None),
    ('Test case', ('Test case', ())),
    ('**__Test cases__**', None),
    ('testcases', ('testcases', ())),
]
SITE3 = [
    ('a/b.py::test_x', (('a/b.py::test_x', ()), ['a/b.py::test_x'])),
    ('tests/test_a.py::Cls::test_b', (('tests/test_a.py::Cls::test_b', ()), ['tests/test_a.py::Cls::test_b'])),
    ('see x.py::test_y now', (('x.py::test_y', ()), ['x.py::test_y'])),
    ('no token here', (None, [])),
    ('a.py::test_', (None, [])),
    ('a.py::Cls::Inner::test_z1', (('a.py::Cls::Inner::test_z1', ()), ['a.py::Cls::Inner::test_z1'])),
    ('path/to/file.py::test_a | test: q', (('path/to/file.py::test_a', ()), ['path/to/file.py::test_a'])),
    ('-.py::test_x', (('-.py::test_x', ()), ['-.py::test_x'])),
    ('a.py:test_x', (None, [])),
    ('A.py::TEST_x', (None, [])),
    ('./a.py::test_x,', (('./a.py::test_x', ()), ['./a.py::test_x'])),
    ('a.py::test_x a.py::test_y', (('a.py::test_x', ()), ['a.py::test_x', 'a.py::test_y'])),
    ('é.py::test_é', (('é.py::test_é', ()), ['é.py::test_é'])),
    ('a.py::::test_x', (None, [])),
    ('x.py::Cls::helper', (None, [])),
    ('', (None, [])),
    ('test_foo', (None, [])),
    ('a/b-c.d.py::test_x_y_2', (('a/b-c.d.py::test_x_y_2', ()), ['a/b-c.d.py::test_x_y_2'])),
    ('(a.py::test_x)', (('a.py::test_x', ()), ['a.py::test_x'])),
    ('a.py::test_x::test_y', (('a.py::test_x::test_y', ()), ['a.py::test_x::test_y'])),
]
SITE4 = [
    ('Source of truth: file', [('source', 'Source of truth: file')]),
    ('**Source of truth**: a', [('source', '**Source of truth**: a')]),
    ('  * source of truth :  b', [('source', '  * source of truth :  b')]),
    ('Guarded by: x y', [('guarded', 'Guarded by: x y')]),
    ('guarded: z', [('guarded', 'guarded: z')]),
    ('Scope in: s', [('scope', 'Scope in: s')]),
    ('scope out: t', [('scope', 'scope out: t')]),
    ('Scope: u', []),
    ('source of truth', []),
    ('Sources of truth: n', []),
    ('## Source of truth', [('source', '## Source of truth')]),
    ('**Guarded files**:', [('guarded', '**Guarded files**:')]),
    ('- Source of truth: v', []),
    ('SOURCE OF TRUTH:x', [('source', 'SOURCE OF TRUTH:x')]),
    ('Scope in :', [('scope', 'Scope in :')]),
    ('\tScope out:\tq', [('scope', '\tScope out:\tq')]),
    ('Guarded', []),
    ('text', []),
    ('***Scope in***: w', [('scope', '***Scope in***: w')]),
    (': Source of truth', []),
]
SITE5 = [
    ('1. one', (('1. one', ('one',)), ('1. one', ('one',)))),
    ('2) two', (('2) two', ('two',)), ('2) two', ('two',)))),
    ('  3. three', (('  3. three', ('three',)), None)),
    ('10.  ten', (('10.  ten', ('ten',)), ('10.  ten', ('ten',)))),
    ('1.', (None, None)),
    ('1. ', (None, None)),
    ('1.x', (None, None)),
    ('a. b', (None, None)),
    ('1) text | test: t', (('1) text | test: t', ('text | test: t',)), ('1) text | test: t', ('text | test: t',)))),
    ('١. x', (('١. x', ('x',)), ('١. x', ('x',)))),
    ('1.\tx', (('1.\tx', ('x',)), ('1.\tx', ('x',)))),
    ('12. a  b ', (('12. a  b ', ('a  b',)), ('12. a  b ', ('a  b',)))),
    ('  4) ', (None, None)),
    ('0. zero', (('0. zero', ('zero',)), ('0. zero', ('zero',)))),
    ('1 . x', (None, None)),
    ('1. x\t', (('1. x\t', ('x',)), ('1. x\t', ('x',)))),
    ('(1) x', (None, None)),
    ('1.. x', (None, None)),
    ('99) tail', (('99) tail', ('tail',)), ('99) tail', ('tail',)))),
    ('1. \xa0 x \u2003', (('1. \xa0 x \u2003', ('x',)), ('1. \xa0 x \u2003', ('x',)))),
]
SITE6 = [
    ('a | test: b', 'a'),
    ('text  |  TEST : x.py::test_y', 'text'),
    ('|test:', ''),
    ('no tail', 'no tail'),
    ('a | test', 'a | test'),
    ('a|test:b|test:c', 'a'),
    ('  | test: only', ''),
    ('x \t| test:\tq', 'x'),
    ('a | tests: b', 'a | tests: b'),
    ('', ''),
    ('1. stmt | test: a', '1. stmt'),
    ('a | Test: b | c', 'a'),
    ('a | test:', 'a'),
    ('x| test : y ', 'x'),
    ('| test:', ''),
    ('word | test :tail', 'word'),
    ('a || test: b', 'a |'),
    ('a | test: é', 'a'),
    ('a |\xa0test: b', 'a'),
    ('a | test:\nb', 'a | test:\nb'),
]

HOSTILE = ["' ' * 100000", "'a' * 100000", "'1.' + ' ' * 100000", "'\"' + '\\\\\"' * 50000"]
# site -> python expression taking `s` (the hostile text); a text over the cap must give the value after `==`
SNIPPETS = {
    1: ("ready_fixer.FIELD_LOOSE.match(s)", "None"),
    2: ("ready_fixer.TEST_HEAD_LOOSE.match(s)", "None"),
    3: ("ready_fixer.PATH_TOKEN.search(s)", "None"),
    4: ("points_hash.split_sections(s)", "{}"),
    5: ("[ready.CASE.match(s), ready_fix.NUMBERED.match(s), live.CASE_NUM.match(s)]", "[None, None, None]"),
    6: ("ready_fix.TEST_TAIL.sub('', s) == s", "True"),
}


def g(m):
    return None if m is None else (m.group(0), m.groups())


def vec(site, line):
    if site == 1:
        return g(ready_fixer.FIELD_LOOSE.match(line))
    if site == 2:
        return g(ready_fixer.TEST_HEAD_LOOSE.match(line))
    if site == 3:
        return (g(ready_fixer.PATH_TOKEN.search(line)), ready_fixer.PATH_TOKEN.findall(line))
    if site == 4:
        return sorted(points_hash.split_sections(line).items())
    if site == 5:
        return (g(ready.CASE.match(line)), g(ready_fix.NUMBERED.match(line)))
    return ready_fix.TEST_TAIL.sub("", line)


class RedosA1(unittest.TestCase):
    def _hostile(self, site):
        expr, want = SNIPPETS[site]
        for text in HOSTILE:
            code = ("import sys\nsys.path.insert(0, %r)\nfrom bifrost import points_hash, ready, ready_fix, ready_fix_live as live, ready_fixer\n"
                    "s = %s\nprint(repr(%s))\n" % (ENGINE, text, expr))
            try:
                r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=5, cwd=ENGINE)
            except subprocess.TimeoutExpired:
                self.fail("site %d: input %s took over 5 s (ReDoS)" % (site, text))
            self.assertEqual(r.returncode, 0, r.stderr[-300:])
            self.assertEqual(r.stdout.strip(), want, "site %d input %s" % (site, text))

    def _kept(self, site, cases):
        self.assertEqual(len(cases), 20)
        for line, want in cases:
            self.assertEqual(vec(site, line), want, "site %d line %r" % (site, line))

    def _entry(self, expr):
        """An entry path with ONE hostile line (6 kinds) in a plain body, a Five items body and a points body: all return under 5 s together."""
        code = ("import sys\nsys.path.insert(0, %r)\nfrom bifrost import points_hash, ready, ready_fixer\n"
                "for x in ('size' + ' ' * 100000 + 'x', 'guarded' + ' ' * 1990, 'a' + ' ' * 1999 + 'x' + ' ' * 1999 + ':', '#' * 100000, '|' * 100000, '`' * 100000):\n"
                "    for pre in ('', '## Five items\\nSize: M\\nTest cases:\\n', '## Numbered points\\n'):\n"
                "        b = pre + x + '\\n1. x | test: test_a\\n'\n"
                "        %s\nprint('done')\n" % (ENGINE, expr))
        try:
            r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=5, cwd=ENGINE)
        except subprocess.TimeoutExpired:
            self.fail("entry path %s took over 5 s (ReDoS)" % expr)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "done"), r.stderr[-300:])

    def test_ap1_field_loose_long_line_returns_fast(self):
        self._hostile(1)

    def test_ap1_test_head_loose_long_line_returns_fast(self):
        self._hostile(2)

    def test_ap1_path_token_long_line_returns_fast(self):
        self._hostile(3)

    def test_ap2_source_line_long_line_returns_fast(self):
        self._hostile(4)

    def test_ap3_case_numbered_long_line_returns_fast(self):
        self._hostile(5)

    def test_ap3_test_tail_long_line_returns_fast(self):
        self._hostile(6)

    def test_ap1_field_loose_behaviour_kept(self):
        self._kept(1, SITE1)
        self.assertIsNotNone(ready_fixer.FIELD_LOOSE.match("Size: " + "x" * 1994))
        self.assertIsNone(ready_fixer.FIELD_LOOSE.match("Size: " + "x" * 1995))

    def test_ap1_test_head_loose_behaviour_kept(self):
        self._kept(2, SITE2)
        self.assertIsNotNone(ready_fixer.TEST_HEAD_LOOSE.match("Test cases" + " " * 1990))
        self.assertIsNone(ready_fixer.TEST_HEAD_LOOSE.match("Test cases" + " " * 1991))

    def test_ap1_path_token_behaviour_kept(self):
        self._kept(3, SITE3)
        self.assertIsNotNone(ready_fixer.PATH_TOKEN.search("a/b.py::test_" + "x" * 1987))
        self.assertIsNone(ready_fixer.PATH_TOKEN.search("a/b.py::test_" + "x" * 1988))

    def test_ap2_source_line_behaviour_kept(self):
        self._kept(4, SITE4)
        self.assertIn("source", points_hash.split_sections("Source of truth: " + "x" * 1983))
        self.assertIn("source", points_hash.split_sections("Source of truth: " + "x" * 1984))   # row 2091: a long line decides as before the cap

    def test_ap3_case_numbered_behaviour_kept(self):
        self._kept(5, SITE5)
        for rx in (ready.CASE, ready_fix.NUMBERED):
            self.assertIsNotNone(rx.match("1. " + "x" * 1997))
            self.assertIsNotNone(rx.match("1. " + "x" * 1998))

    def test_ap3_test_tail_behaviour_kept(self):
        self._kept(6, SITE6)
        ok, over = "x" * 1990 + " | test: a", "x" * 1991 + " | test: a"
        self.assertEqual(ready_fix.TEST_TAIL.sub("", ok), "x" * 1990)
        self.assertEqual(ready_fix.TEST_TAIL.sub("", over), "x" * 1991)

    def test_ap1_entry_deterministic_fixer_long_line_returns_fast(self):
        self._entry("ready_fixer.deterministic_fixer('T', b)")

    def test_ap2_entry_points_hash_long_line_returns_fast(self):
        self._entry("points_hash.points_hash(b)")

    def test_ap2_entry_split_sections_and_heading_key_long_line_returns_fast(self):
        self._entry("points_hash.split_sections(b); points_hash.heading_key(x); points_hash.norm_points(b)")

    def test_ap2_source_line_1990_spaces_and_collapsed_line_behaviour(self):
        self.assertEqual(sorted(points_hash.split_sections("guarded" + " " * 1990 + ":\nx")), ["guarded"])
        self.assertEqual(list(points_hash.split_sections("Source of truth" + " " * 50 + ":x")), ["source"])
        self.assertEqual(points_hash.heading_key("## Words" + " " * 5000), "words")       # a run of 9+ is one space: the result of the collapsed line
        self.assertEqual(points_hash.heading_key("## Numbered   points"), None)            # a run of 8 or fewer is untouched
        self.assertEqual(points_hash.heading_key("## Numbered points"), "points")
        self.assertIsNone(points_hash.heading_key("a" * 2001))

    def test_ap3_capped_proxies_over_cap_are_no_match(self):
        rx = safe_line.Capped(r"a")
        ok, over = "a" * 5, "a" * 2001
        self.assertEqual((len(rx.findall(ok)), len(list(rx.finditer(ok))), rx.split(ok), rx.sub("b", ok), rx.subn("b", ok)), (5, 5, ["", "", "", "", "", ""], "b" * 5, ("b" * 5, 5)))
        self.assertEqual((rx.match(over), rx.search(over), rx.fullmatch(over), rx.findall(over), list(rx.finditer(over)), rx.split(over), rx.sub("b", over), rx.subn("b", over)),
                         (None, None, None, [], [], [over], over, (over, 0)))
        self.assertEqual(safe_line.squeeze("a" + " " * 9 + "b" + " " * 8 + "c"), "a b" + " " * 8 + "c")

    def test_ap3_entry_ready_lint_long_line_returns_fast(self):
        self._entry("ready.ready_lint(b)")


if __name__ == "__main__":
    unittest.main()
