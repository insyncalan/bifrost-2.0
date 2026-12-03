"""Row 2091 (ReDoS, part A1b): the ready/fix/points regexes are replaced by linear-time equivalents that decide EXACTLY as the code before the row 2070 line cap (c767d395^) for a line of ANY length.
The literal hashes and section lists below were computed once from that old code; the differential compares with the original regexes written out here."""
import os
import random
import re
import signal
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
LONG_KINDS = [  # the line of a given length, and the sections the code before the cap found
    ("heading with a trailing run", lambda L: "## Words" + " " * (L - 8), ["points", "words"]), ("heading then x", lambda L: "## Definition of done" + "x" * (L - 21), ["points", "words"]),
    ("Source line", lambda L: "Source of truth: " + "x" * (L - 17), ["points", "source", "words"]), ("guarded line", lambda L: "guarded by " + "x" * (L - 12) + ":", ["guarded", "points", "words"]),
    ("scope out line", lambda L: "scope out:" + " " * (L - 10) + "x", ["points", "scope", "words"])]
LONG_HASH = {"heading with a trailing run": "fa6b43f5b85821c0109b6443302cbafb1f6ab215", "Source line": "bb17033d0d930ede57bb2eaa5a420a54a8ad8b8b", "guarded line": "bb17033d0d930ede57bb2eaa5a420a54a8ad8b8b",
             "scope out line": "bb17033d0d930ede57bb2eaa5a420a54a8ad8b8b"}
LONG_X = {2001: "a2ec04b754c8b74bdfa5b18ab53c729ddb72966d", 5000: "d9d345966bd25d5faa9c1767347548a6822a7604", 100000: "9ec7ea6c2aa23f862d75997e1e5d9f262e6de62a"}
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


def old_heading_key(line):
    """heading_key as it was before the cap: the original heading regex."""
    st = line.strip()
    m = HEADING.match(st)
    if not m or (m.group(2) and not m.group(1)) or not (m.group(1) or m.group(2) or re.match(r"^[A-Z /-]{3,40}[:?]?$", st)):
        return None
    title = m.group(3).strip().lower()
    return next((key for key, names in points_hash.SECTION_KEYS for n in names if title.startswith(n)), None)


def old_sections(body):
    """split_sections as it was before the cap."""
    order, cur, buf = [], None, []
    for ln in body.replace("\r\n", "\n").split("\n"):
        k = old_heading_key(ln)
        if k is None:
            m = SOURCE.match(ln)
            if m:
                name = m.group(1).lower()
                k = "source" if name.startswith("source") else "guarded" if name.startswith("guarded") else "scope"
        if k is not None:
            if cur is not None:
                order.append((cur, "\n".join(buf)))
            cur, buf = k, [ln]
        else:
            buf.append(ln)
    if cur is not None:
        order.append((cur, "\n".join(buf)))
    secs = {}
    for k, t in order:
        secs[k] = secs.get(k, "") + ("\n" if k in secs else "") + t
    return secs


def old_norm_points(text):
    """norm_points as it was before the cap (no squeeze)."""
    out, lines_ = [], text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if lines_ and old_heading_key(lines_[0]) == "points":
        lines_ = lines_[1:]
    for ln in lines_:
        s = ln.strip()
        if not s or points_hash.is_table_header(s):
            continue
        m = points_hash.AP_ROW.match(s)
        if m:
            cells = points_hash.split_cells(s)
            first, rest = cells[0], cells[1:]
            if first.upper().lstrip("*`_ ").startswith("AP") and not re.fullmatch(r"[*`_]*AP\s*\d+[*`_]*", first):
                rest = [re.sub(r"^[*`_]*AP\s*\d+[*`_]*\s*:\s*", "", first)] + rest
            out.append("AP%d | %s" % (int(m.group(1)), " | ".join(points_hash.collapse(c).replace("|", "\\|") for c in rest)))
        else:
            out.append(points_hash.collapse(s))
    return "\n".join(out)


def gr(m):
    return None if m is None else (m.group(0), m.groups())


class Same(unittest.TestCase):
    def _pins(self, names):
        for name, line, want_hash, want_sections in PINS:
            if name in names:
                body = BODY % line
                self.assertEqual(sorted(points_hash.split_sections(body)), want_sections, name)
                self.assertEqual(points_hash.points_hash(body), want_hash, name)

    def test_long_heading_same_sections_and_hash(self):
        self._pins(("heading 2,001 chars", "heading 5,000 chars", "heading with a long trailing run", "not a heading, run then x"))
        self.assertEqual(points_hash.heading_key("## Words" + " " * 5000), "words")
        self.assertIsNone(points_hash.heading_key("## Definition of done" + " " * 100000 + "tbd"))
        self.assertEqual(points_hash.heading_key("## Definition of done" + " " * 100000), "dod")

    def test_long_source_guarded_scope_same(self):
        self._pins(("Source line over 2,000 chars", "guarded line over 2,000 chars", "scope line over 2,000 chars"))

    def test_whitespace_runs_same_decisions(self):
        for run in (" " * 8, " " * 9, " " * 39, " " * 40, " " * 41, " " * 300, "\t" * 45, "\u00a0" * 41, "\u2003" * 12, " \t" * 30):
            for line in ("## Definition of done" + run + "tbd", "Definition of done" + run + "tbd", "## Numbered" + run + "points", "**Words**" + run + ":", "1." + run + "Words",
                         "Source of truth" + run + ":x", "guarded" + run + "by :", "scope" + run + "in:"):
                self.assertEqual(points_hash.split_sections(line), old_sections(line), repr(line))
                self.assertEqual(points_hash.heading_key(line), old_heading_key(line), repr(line))

    def test_norm_points_matches_the_original_code(self):
        rnd, gen = random.Random(2092), lines(2092, 300000)
        for _ in range(20000):
            body = "\n".join(next(gen) for _ in range(rnd.randint(1, 12)))
            self.assertEqual(points_hash.norm_points(body), old_norm_points(body), repr(body[:200]))
        self.assertEqual(points_hash.norm_points(AP_BODY.split("\n\n")[0].split("\n", 1)[1]), NORM)
        self.assertEqual(points_hash.points_hash(AP_BODY), "6ff07b1f5c76b6db3811e22bfae661435b395fbf")


class Differential(unittest.TestCase):
    def test_100000_lines_match_old_code(self):
        for ln in lines(2091, 100000):
            s = ln.strip()
            m = HEADING.match(s)
            self.assertEqual(linear_re.heading_parse(s), (bool(m.group(1)), bool(m.group(2)), m.group(3)) if m else None, repr(ln))
            m = SOURCE.match(ln)
            self.assertEqual(linear_re.source_name(ln), m.group(1).lower() if m else None, repr(ln))
            for name, (fast, pattern) in ORIGINAL.items():
                self.assertEqual(gr(fast.match(ln)), gr(re.compile(pattern).match(ln)), "%s %r" % (name, ln))
            self.assertEqual(ready_fix.TEST_TAIL.sub("", ln), TAIL.sub("", ln), repr(ln))
        self.assertEqual(gr(ready_fixer.NUMBERED.match("1." + " " * 3000 + "x" + " " * 3000)), ("1." + " " * 3000 + "x" + " " * 3000, ("1.", "x")))

    def test_3000_random_bodies_split_into_the_sections_of_the_original_code(self):
        rnd, gen = random.Random(913), lines(913, 80000)
        for _ in range(3000):
            body = "\n".join(next(gen) for _ in range(rnd.randint(3, 25)))
            self.assertEqual(points_hash.split_sections(body), old_sections(body), repr(body[:200]))

    def test_long_lines_and_wide_runs_match_the_original(self):
        """The original regexes are cubic on a wide run: each is given 0.1 s and, when it is too slow, the set-based reference decides (shown equal to the original on 2,000 shorter cases first)."""
        for ln in (c for c in wide_cases(7, 2000, (9, 10, 40, 41, 60)) if len(c) < 3000):
            s = ln.strip()
            m = HEADING.match(s)
            self.assertEqual(ref_heading(s), (bool(m.group(1)), bool(m.group(2)), m.group(3)) if m else None, repr(ln))
            m = SOURCE.match(ln)
            self.assertEqual(ref_source(ln), m.group(1).lower() if m else None, repr(ln))
        done = {"heading": 0, "source": 0, "numbered": 0, "tail": 0}
        for ln in wide_cases(2091, 5400, (9, 10, 40, 41, 60, 100, 100, 100, 300) * 12 + (1000, 3000)):
            s = ln.strip()
            try:
                m = within(.1, HEADING.match, s)
                want = (bool(m.group(1)), bool(m.group(2)), m.group(3)) if m else None
            except Budget:
                want = ref_heading(s)
            self.assertEqual(linear_re.heading_parse(s), want, repr(ln[:120]))
            try:
                m = within(.1, SOURCE.match, ln)
                want = m.group(1).lower() if m else None
            except Budget:
                want = ref_source(ln)
            self.assertEqual(linear_re.source_name(ln), want, repr(ln[:120]))
            done["heading"] += 1
            done["source"] += 1
            try:
                for name, (fast, pattern) in ORIGINAL.items():
                    self.assertEqual(gr(fast.match(ln)), gr(within(.1, re.compile(pattern).match, ln)), "%s %r" % (name, ln[:120]))
                done["numbered"] += 1
                self.assertEqual(ready_fix.TEST_TAIL.sub("", ln), within(.1, TAIL.sub, "", ln), repr(ln[:120]))
                done["tail"] += 1
            except Budget:
                pass
        self.assertGreaterEqual(min(done.values()), 5000)

    def test_long_lines_same_sections_and_hash_pins(self):
        for kind, make, sections in LONG_KINDS:
            for L in (2001, 5000, 100000):
                body = BODY % make(L)
                self.assertEqual(sorted(points_hash.split_sections(body)), sections, (kind, L))
                self.assertEqual(points_hash.points_hash(body), LONG_HASH[kind] if kind != "heading then x" else LONG_X[L], (kind, L))


def _closure(s, P, pred, mx=None):
    R = set(P)
    for p in P:
        q = p
        while q < len(s) and pred(s[q]) and (mx is None or q - p < mx):
            q += 1
            R.add(q)
    return R


def _after_number(s, P):
    out = set()
    for p in P:
        j = p
        while j < len(s) and s[j].isdecimal():
            j += 1
        out |= {d + 1 for d in range(p + 1, j + 1) if d < len(s) and s[d] in ".)"}
    return out


def ref_heading(s):
    """Reference for the heading regex: every parse is enumerated with sets of positions, the engine's priority order (# ** __ none, then a number, then the shortest title) picks the answer. Slow but straightforward."""
    n, ws, star = len(s), str.isspace, "*".__eq__
    for alt in ("#", "**", "__", None):
        P = {p for p in _closure(s, {0}, "#".__eq__, 6) if p >= 1} if alt == "#" else {0} if alt is None else {2} if s.startswith(alt) else set()
        P = _closure(s, _closure(s, P, ws), ws)
        for g2 in (True, False):
            Q = _closure(s, _after_number(s, P), ws) if g2 else P
            for st in sorted(_closure(s, _closure(s, Q, star), "_".__eq__)):
                for e in range(st + 2, min(n, st + 41) + 1) if st < n and s[st].isascii() and s[st].isalpha() else ():
                    if not re.fullmatch(r"[A-Za-z /-]*", s[st + 1:e]):
                        break
                    R = _closure(s, _closure(s, _closure(s, {e}, star), "_".__eq__), ws)
                    R = _closure(s, _closure(s, R | {p + 1 for p in R if p < n and s[p] in ":?"}, star), ws)
                    if any(p == n or s[p] in ":(" for p in R):
                        return alt is not None, g2, s[st:e]


def ref_source(ln):
    """Reference for the Source/guarded/scope line regex (the name it matched, lower case)."""
    n, ws, star = len(ln), str.isspace, "*".__eq__
    for p in sorted(_closure(ln, _closure(ln, _closure(ln, {0}, ws), star), ws)):
        for kw in ("source of truth", "guarded", "scope in", "scope out"):
            if re.match(kw, ln[p:p + len(kw)], re.I):
                if kw == "guarded":
                    c = ln.find(":", p + 7)
                    if c != -1:
                        return ln[p:c].lower()
                elif any(q < n and ln[q] == ":" for q in _closure(ln, _closure(ln, _closure(ln, {p + len(kw)}, ws), star), ws)):
                    return ln[p:p + len(kw)].lower()


class Budget(Exception):
    pass


def within(seconds, fn, *args):
    """fn(*args), or Budget when it takes longer than `seconds` (SIGALRM: the re module checks signals while it matches)."""
    def stop(*_):
        raise Budget()
    old = signal.signal(signal.SIGALRM, stop)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        return fn(*args)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)


def wide_cases(seed, n, widths):
    rnd = random.Random(seed)
    for _ in range(n):
        run = "".join(rnd.choice(rnd.choice([" ", "\t", "\u00a0", "\u2003", " \t"])) for _ in range(rnd.choice(widths)))
        text = rnd.choice(["x", "tbd", "Words", "a b", "| test: a"])
        line = rnd.choice(["## Five items" + run + "x", "## Definition of done" + run + text, "**Words**" + run + ":", "1." + run + "Words", "#" + run + "Scope", "Source of truth:" + run + text,
                           "guarded" + run + "by:", "scope in" + run + ":", "1." + run + text, "2)" + run + text + run, run + "3." + run + "x", text + run + "| test: a", "a" + run + "|" + run + "test" + run + ":"])
        yield line + "y" * max(0, rnd.choice([1999, 2000, 2001, 2002, 2500, 3000, 5000, 20000, 100000]) - len(line)) * rnd.choice([0, 1, 1, 1])


def timed(case, name, call, inputs, kill=20):
    """Run `call` (b = a body with the line x) on every hostile input in a subprocess; the slowest call is measured inside it (a loaded box or the start of Python do not count) and must be under 2 s."""
    code = ("import sys, time\nsys.path.insert(0, %r)\nfrom bifrost import points_hash, ready, ready_fix, ready_fix_live, ready_fixer\nN = %d\nworst = 0\n"
            "for x in (%s):\n    for pre in ('', '## Five items\\nSize: M\\nTest cases:\\n', '## Numbered points\\n'):\n        b = pre + x + '\\n1. x | test: test_a\\n'\n        t = time.perf_counter()\n        %s\n        worst = max(worst, time.perf_counter() - t)\nprint('done %%.3f' %% worst)\n"
            % (ENGINE, N, ", ".join(inputs), call))
    try:
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=kill, cwd=ENGINE)
    except subprocess.TimeoutExpired:
        case.fail("%s was killed at %d s on a 100 KB line (ReDoS)" % (name, kill))
    case.assertEqual(r.returncode, 0, "%s: %s" % (name, r.stderr[-300:]))
    case.assertLess(float(r.stdout.split()[-1]), 2.0, "%s: the slowest 100 KB line took over 2 s" % name)


class Hostile(unittest.TestCase):
    def test_numbered_line_spaces_under_2_s(self):
        numbered = ["'1.' + ' ' * N", "'1.' + ' ' * N + 'x'", "'1) ' + ' ' * N + 'x' + ' ' * N", "'2.' * (N // 2)"]
        for name, call in (("invented", "ready_fix.invented(b, b)"), ("dropped", "ready_fix.dropped(b, b)"), ("_field_values", "ready_fix._field_values(b.split('\\n'), 'size')"),
                           ("unnamed_cases", "ready_fix_live.unnamed_cases(b)"), ("deterministic_fixer", "ready_fixer.deterministic_fixer('T', b)"),
                           ("fix_ticket", "ready_fix.fix_ticket(1, b, stage=0, fixer=ready_fixer.deterministic_fixer, lint=ready.ready_lint, write_body=lambda *a, **k: True, keep=lambda *a: True, "
                                          "restamp=lambda *a: True, escalate=lambda *a: True, guard=ready_fix.invented)")):
            timed(self, name, call, numbered)

    def test_hostile_100kb_lines_all_entries_under_2_s(self):
        for name, call in ENTRY.items():
            timed(self, name, call, HOSTILE)


if __name__ == "__main__":
    unittest.main()
