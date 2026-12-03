"""Row 2090 (ReDoS part A4): three quadratic regexes made linear: entry_facts DEPS, review_stamp FIVE, backfill_gates _SIGNED.
Hostile: each hostile input runs through the real entry in a subprocess with a timeout and must finish in under 2 s.
Same: the old pattern (copied below) and the new one give the same groups on random lines; AP2 pins `same line only` for Depends-on."""
import os
import random
import re
import subprocess
import sys
import time
import unittest

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(os.path.dirname(ENGINE), "tools")
N = 100000

OLD_DEPS = re.compile(r"(?im)^\s*depends on:?\s*(.+)$")
OLD_FIVE = re.compile(r"^\s*(?:#{1,6}\s*|\*\*|__)?\s*five items\b", re.I)
OLD_SIGNED = re.compile(r"^\s*Signed(?:\s+by)?\s*:?\s+([A-Za-z][\w'-]*)", re.M | re.I)

DEPS_RUN = """
import sys
sys.path.insert(0, %r)
from bifrost import entry_facts as ef
body = %s
f = getattr(ef, "depends_lines", None) or ef.DEPS.findall
print(len(f(body)))
"""
FIVE_RUN = """
import sys
sys.path.insert(0, %r)
from bifrost import review_stamp as rs
print(rs.outside_five_items(%s) is None)
"""
SIGNED_RUN = """
import sys
sys.path.insert(0, %r)
sys.path.insert(0, %r)
import backfill_gates as bg
body = %s
p = {"merged": True, "number": 5, "head": {"sha": "a" * 40, "ref": "x-1"}, "merge_commit_sha": "b" * 40, "ticket": "9", "owner": "x",
     "merged_at": "2026-01-01T00:00:00Z", "merged_by": {"login": "m"}, "user": {"login": "u"},
     "comments": [{"user": {"login": "c"}, "created_at": "2026-01-01T00:00:00Z", "id": 1, "body": body}]}
print(len(bg.facts_of(p)["reads"]))
"""


def run(code, site):
    t = time.time()
    try:
        r = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=20)
    except subprocess.TimeoutExpired:
        raise AssertionError("%s: no answer in 20 s (quadratic regex)" % site)
    dt = time.time() - t
    if r.returncode != 0:
        raise AssertionError("%s: %s" % (site, r.stderr[-300:]))
    if dt >= 2:
        raise AssertionError("%s: took %.1f s" % (site, dt))
    return r.stdout.strip()


class Hostile(unittest.TestCase):
    def deps(self, expr):
        return run(DEPS_RUN % (ENGINE, expr), "entry_facts DEPS")

    def five(self, expr):
        return run(FIVE_RUN % (ENGINE, expr), "review_stamp FIVE")

    def signed(self, expr):
        return run(SIGNED_RUN % (ENGINE, TOOLS, expr), "backfill_gates _SIGNED")

    def test_deps_newlines(self):
        self.assertEqual(self.deps("'\\n' * %d" % N), "0")

    def test_deps_blank_and_space_lines(self):
        self.assertEqual(self.deps("' \\n' * %d" % (N // 2)), "0")

    def test_deps_words_then_newlines(self):
        self.assertEqual(self.deps("'depends on:' + '\\n' * %d" % N), "1")

    def test_five_spaces_then_x(self):
        self.assertEqual(self.five("' ' * %d + 'x'" % N), "True")

    def test_five_tabs_then_x(self):
        self.assertEqual(self.five("'\\t' * %d + 'x'" % N), "True")

    def test_five_hash_then_spaces(self):
        self.assertEqual(self.five("'#' + ' ' * %d + 'x'" % N), "True")

    def test_five_head_trailing_spaces_under_the_cap(self):
        # the heading regex FIVE_HEAD was cubic on trailing spaces UNDER the 2000 cap (1,990 chars ~400 s): the heading check is linear now
        self.assertEqual(self.five("'## Five items' + ' ' * 1980 + 'x'"), "True")
        self.assertEqual(self.five("'## Five items' + ' ' * 1980"), "False")                  # a real heading (trailing spaces only): one heading: a hash

    def test_five_head_star_runs_under_the_cap(self):
        self.assertEqual(self.five("'**Five items' + '*_ ' * 650 + 'x'"), "True")
        self.assertEqual(self.five("'**Five items' + ' * ' * 650"), "True")

    def test_signed_newlines(self):
        self.assertEqual(self.signed("'\\n' * %d" % N), "0")

    def test_signed_then_spaces(self):
        self.assertEqual(self.signed("'Signed' + ' ' * %d + '!'" % N), "0")

    def test_signed_by_then_mixed_spaces(self):
        self.assertEqual(self.signed("'Signed by' + ' \\t' * %d + '!'" % (N // 2)), "0")


def rand_lines(rng, pieces, n):
    return ["".join(rng.choice(pieces) for _ in range(rng.randint(0, 9))) for _ in range(n)]


class Same(unittest.TestCase):
    def test_deps_same_groups_on_one_line(self):
        sys.path.insert(0, ENGINE)
        from bifrost import entry_facts as ef
        rng = random.Random(2090)
        pieces = ["depends on", "Depends On", ":", " ", "\t", "#", "7", "12", "x", "  ", "dep", "on", "-"]
        for ln in rand_lines(rng, pieces, 30000):
            old = OLD_DEPS.findall(ln)
            new = ef.depends_lines(ln)
            self.assertEqual([re.findall(r"[0-9]+", g) for g in old], [re.findall(r"[0-9]+", g) for g in new], repr(ln))
            self.assertEqual(old, new, repr(ln))

    def test_five_same_matches(self):
        sys.path.insert(0, ENGINE)
        from bifrost import review_stamp as rs
        rng = random.Random(2091)
        pieces = ["five items", "Five Items", "FIVE", "items", "#", "##", "######", "#######", "**", "__", "*", "_", " ", "\t", " ", " ", "x", ":", "five", "s"]
        for ln in rand_lines(rng, pieces, 50000):
            o, n = OLD_FIVE.match(ln), rs.FIVE.match(ln)
            self.assertEqual(o is None, n is None, repr(ln))
            if o:
                self.assertEqual(o.group(0), n.group(0), repr(ln))
        self.assertEqual(rs.MAX_LINE, 2000)
        self.assertIsNotNone(rs.outside_five_items("## Five items\n" + " " * 5 + "x"))
        long_head = "## Five items" + " " * 3000
        self.assertIsNone(rs.outside_five_items(long_head))                      # a line over 2000 characters is no heading: zero headings, so unknown

    def test_five_head_same_as_the_old_regex(self):
        sys.path.insert(0, ENGINE)
        from bifrost import review_stamp as rs
        old = re.compile(r"^\s*(?:#{1,6}\s*|\*\*\s*|__\s*)five items\s*[*_]*\s*:?\s*[*_]*\s*$", re.I)
        rng = random.Random(2090)
        alpha = [" ", "\t", "*", "_", ":", "x", "\u00a0", "\u2003", "**", " ", "#"]
        pre = ["## Five items", "**Five items", "__five ITEMS", "# Five items", " ### five items", "Five items", "## Five itemsx"]
        for _ in range(100000):
            s = rng.choice(pre) + "".join(rng.choice(alpha) for _ in range(rng.randint(0, 9)))
            self.assertEqual(bool(old.match(s)), rs._five_head(s), repr(s))

    def test_signed_same_name_on_one_line(self):
        sys.path.insert(0, TOOLS)
        sys.path.insert(0, ENGINE)
        import backfill_gates as bg
        rng = random.Random(2092)
        pieces = ["Signed", "signed", " by", " By", ":", " ", "\t", "reader-a", "reader-b", "x", "-", "'", "1", "!", "  "]
        for ln in rand_lines(rng, pieces, 30000):
            o, n = OLD_SIGNED.search(ln), bg._signed(ln)
            self.assertEqual(o is None, n is None, repr(ln))
            if o:
                self.assertEqual(o.group(1), n.group(1), repr(ln))
        self.assertEqual(bg._signed("hi\nSigned by: reader-a\nSigned q").group(1), "reader-a")

    def test_ap2_depends_on_same_line_only(self):
        sys.path.insert(0, ENGINE)
        from bifrost import entry_facts as ef
        self.assertEqual(re.findall(r"[0-9]+", " ".join(ef.depends_lines("depends on:\n#5"))), [])      # the number on the NEXT line is no dependency
        self.assertEqual(re.findall(r"[0-9]+", " ".join(ef.depends_lines("depends on:\n\n#5"))), [])
        self.assertEqual(ef.depends_lines("depends on: #5"), ["#5"])
        self.assertEqual(ef.depends_lines("a\n  Depends On  #5 and #6\nb"), ["#5 and #6"])


if __name__ == "__main__":
    unittest.main()
