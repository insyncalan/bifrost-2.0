"""Row 2079: newer_rows (ledger_guard_newer_merged.patch) must not be quadratic on a PR body of blank lines (ReDoS), and must give the rows the unpatched regex gave on normal bodies.
The patch is applied to a temp copy of fixtures/ledger_guard.live-01-12-41a07ef8.py; newer_rows runs in a child process with a 10 s limit, so a hang fails and never blocks. OLD is the unpatched regex line, the reference oracle."""
import importlib.util, json, os, re, shutil, subprocess, sys, tempfile, time, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures", "ledger_guard.live-01-12-41a07ef8.py"); PATCH = os.path.join(HERE, "ledger_guard_newer_merged.patch")
OLD = r"(?im)^\s*rows?\s*:\s*([#\d ,;and&-]+)"
CHILD = """import importlib.util, json, sys, time
sp = importlib.util.spec_from_file_location("lg_redos", sys.argv[1]); m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
out = []
for x in json.load(sys.stdin):
    t = time.perf_counter(); r = sorted(m.newer_rows(x)); out.append([r, time.perf_counter() - t])
print(json.dumps(out))
"""
def old_rows(x):
    t = x.get("title") or ""; m = re.search(OLD, x.get("body") or "")
    out = {int(n) for n in re.findall(r"\d{1,4}", m.group(1))} if m else {int(g) for u in re.findall(r"(?i)(?:\brows?|\bitems?)\s*#?(\d{1,4})|#(\d{3,4})\b|^(\d{3,4})\b", t) for g in u if g}
    for m in re.finditer(r"(?i)\brows?\s*#?(\d{1,4}(?:\s*(?:,|and|&)\s*#?\d{1,4})*)", t): out |= {int(n) for n in re.findall(r"\d{1,4}", m.group(1))}
    return out
class Base(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.f = os.path.join(c.tmp, "ledger_guard.py"); shutil.copy(FIX, c.f)
        subprocess.run(["patch", "-s", "-p1"], cwd=c.tmp, stdin=open(PATCH), check=True)
        c.child = os.path.join(c.tmp, "child.py"); open(c.child, "w").write(CHILD)
    @classmethod
    def tearDownClass(c): shutil.rmtree(c.tmp, True)
    def run_child(self, items):
        r = subprocess.run([sys.executable, "-B", self.child, self.f], input=json.dumps(items), capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr[-500:]); return json.loads(r.stdout)
class Hostile(Base):
    def test_a_100000_character_body_returns_in_under_2_seconds(self):
        for body in ("\n" * 100000, "\n" * 50000 + "\n " * 25000):
            self.assertGreaterEqual(len(body), 100000)
            try: res = self.run_child([{"title": "Row 3", "body": body}])
            except subprocess.TimeoutExpired: self.fail("newer_rows did not return in 10 s on a %d character body" % len(body))
            self.assertLess(res[0][1], 2.0); self.assertEqual(res[0][0], [3])
    def test_a_row_line_after_a_long_blank_run_still_counts(self):
        res = self.run_child([{"title": "x", "body": "\n " * 50000 + "Row: 8, 9\n"}]); self.assertEqual(res[0][0], [8, 9])
class Same(Base):
    def test_normal_bodies_give_the_same_rows_as_the_old_regex(self):
        xs = [{"title": "t", "body": "Row: 5"}, {"title": "t", "body": "\n\n  rows: #12, 7 and 9\n"}, {"title": "Row 3", "body": "text\nmore text\n\nno row line"},
              {"title": "t", "body": "intro\r\n\r\n  Rows : 4; 6 & 8\r\nend"}, {"title": "t", "body": "a\n\t\n \n Row:\n 5"},
              {"title": "Row 3", "body": "Row:\n x"}]
        got = self.run_child(xs); self.assertEqual(len(xs), len(got))
        for x, g in zip(xs, got): self.assertEqual(g[0], sorted(old_rows(x)), x)
    def test_row_newline_then_text_keeps_the_title_fallback(self):
        xs = [{"title": "Row 3", "body": "Row:\n x"}, {"title": "Item 7", "body": "Row:\n x"}]; got = self.run_child(xs); self.assertEqual(len(xs), len(got))
        self.assertEqual(old_rows(xs[0]), {3}); self.assertEqual(old_rows(xs[1]), set())   # the space after the newline lets the old regex match an empty list, so the Item 7 title fallback stays off
        for x, g in zip(xs, got): self.assertEqual(g[0], sorted(old_rows(x)), x)
    def test_odd_white_space_runs_without_a_newline_do_not_join_lists(self):
        xs = [{"title": "t", "body": b} for b in ("Row: 1,\t2", "Row: 1\t\t2", "Row: 1\r 456456,", "\r\tRow:,\t1", "Row: 1\x0b2", "Row: 1\xa02", "Row: 1\u20032")]
        got = self.run_child(xs); self.assertEqual(len(xs), len(got))
        for x, g in zip(xs, got): self.assertEqual(g[0], sorted(old_rows(x)), x)
    def fuzz(self, n, seed):
        import random
        rnd = random.Random(seed); al = ["Row:", "1", "23", "456", ",", " ", "\n", "\r", "\t", "and", "#", "\x0b", "\x0c", "\x85", "\xa0", "\u2003", "\u2028"]
        xs = [{"title": "t", "body": "".join(rnd.choice(al) for _ in range(rnd.randint(1, 25)))} for _ in range(n)]
        got = self.run_child(xs); self.assertEqual(len(xs), len(got))
        bad = [x["body"] for x, g in zip(xs, got) if g[0] != sorted(old_rows(x))]
        self.assertEqual(bad, [], "%d of %d bodies differ from the old regex, first %r" % (len(bad), n, bad[:5]))
    def test_fuzz_3000_bodies_give_the_same_rows_as_the_old_regex(self): self.fuzz(3000, 2079)
    def test_fuzz_20000_bodies_give_the_same_rows_as_the_old_regex(self): self.fuzz(20000, 7)
class Fast(Base):
    def test_other_hostile_shapes_return_in_under_2_seconds(self):
        for body in ("\t" * 100000, " " * 100000, "Row:" * 20000, "Row:\n" * 20000, "\r\n" * 50000, "\r" * 100000):
            try: res = self.run_child([{"title": "Row 3", "body": body}])
            except subprocess.TimeoutExpired: self.fail("no return in 10 s on %r..." % body[:6])
            self.assertLess(res[0][1], 2.0, repr(body[:6]))
if __name__ == "__main__": unittest.main()
