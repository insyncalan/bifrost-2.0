"""Row 2070 (ReDoS audit, part A2, AP4): tools/keeper_off.py redact() (the secret NAME=value redaction of tool output and log text)
returns fast on a hostile long line and still redacts what the PR #809 tests pin. Each timing case runs in its own process with timeout=5."""
import subprocess
import sys
import unittest
from pathlib import Path

TOOLS = str(Path(__file__).resolve().parents[2] / "tools")
ENGINE = str(Path(__file__).resolve().parents[1])
CHILD = (
    "import sys, time\n"
    "sys.path.insert(0, ENGINE_DIR); sys.path.insert(0, TOOLS_DIR)\n"
    "import keeper_off as k\n"
    "text = eval(sys.argv[1])\n"
    "t = time.monotonic(); out = k.redact(text); d = time.monotonic() - t\n"
    "print(repr(out)); print(d)\n"
).replace("ENGINE_DIR", repr(ENGINE)).replace("TOOLS_DIR", repr(TOOLS))


def run(expr):
    """redact(eval(expr)) in a fresh process: (output text, seconds spent in redact). A hang is a TimeoutExpired failure after 5 s."""
    p = subprocess.run([sys.executable, "-I", "-c", CHILD, expr], capture_output=True, text=True, timeout=5)
    assert p.returncode == 0, p.stderr
    out, secs = p.stdout.rstrip("\n").rsplit("\n", 1)
    return eval(out), float(secs)


class Ap4Fast(unittest.TestCase):
    def fast(self, expr):
        out, secs = run(expr)
        self.assertLess(secs, 2.0)
        return out

    def test_ap4_secret_assign_long_line_returns_fast(self):
        self.assertEqual(self.fast("'a' * 100000"), "a" * 100000)

    def test_ap4_secret_assign_long_line_returns_fast_spaces(self):
        self.assertEqual(self.fast("' ' * 100000"), " " * 100000)

    def test_ap4_secret_assign_long_line_returns_fast_a_equals(self):
        self.assertEqual(self.fast("'a=' * 50000"), "a=" * 50000)

    def test_ap4_secret_assign_long_line_returns_fast_escaped_quotes(self):
        text = '"' + '\\"' * 50000
        self.assertEqual(self.fast("'\"' + '\\\\\"' * 50000"), text)

    def test_ap4_secret_assign_long_line_returns_fast_token_repeat(self):
        self.assertEqual(self.fast("'TOKEN=' * 20000"), "TOKEN=<redacted>")

    def test_ap4_secret_assign_long_line_returns_fast_unclosed_quotes(self):
        out = self.fast("'KEY=\"' * 20000")
        self.assertEqual(out, "KEY=<redacted>" * 10000)

    def test_ap4_secret_still_redacted_after_long_prefix(self):
        for n in (1999, 2000, 2001, 3999, 4000, 4001, 100000):
            out = self.fast("'a' * %d + ' --api-key=zzz TOKEN=\"q r\" end'" % n)
            self.assertEqual(out, "a" * n + " --api-key=<redacted> TOKEN=<redacted> end", n)

    def test_ap4_secret_still_redacted_keyword_inside_long_name(self):
        self.assertEqual(self.fast("'a' * 50000 + 'key' + 'b' * 50000 + '=v w'"), "a" * 50000 + "key" + "b" * 50000 + "=<redacted> w")

    def test_ap4_secret_still_redacted_kept_cases(self):
        for text in ("A='b c'", "--ts=2026", "/opt/a=b", "--token", "https://user" + ":pass" + "@host", "-p hunter2", "Authorization:Bearer_abc"):
            self.assertEqual(run(repr(text))[0], text)

    def test_ap4_secret_still_redacted_cases(self):
        self.assertEqual(run(repr("--api-key=zzz"))[0], "--api-key=<redacted>")
        self.assertEqual(run(repr("export X=1; TOKEN=zz"))[0], "export X=1; TOKEN=<redacted>")
        self.assertEqual(run(repr("monkey=1"))[0], "monkey=<redacted>")
        self.assertEqual(run(repr("Password='a b' x"))[0], "Password=<redacted> x")

    def test_ap4_secret_still_redacted_same_as_old_code(self):
        """Results computed once with the regex that was on main before this change."""
        pairs = [
        ('--api-key=zzz', '--api-key=<redacted>'),
        ("A='b c'", "A='b c'"),
        ('--ts=2026', '--ts=2026'),
        ('/opt/a=b', '/opt/a=b'),
        ('--token', '--token'),
        ('export X=1; TOKEN=zz', 'export X=1; TOKEN=<redacted>'),
        ('monkey=1 KEYS=2', 'monkey=<redacted> KEYS=<redacted>'),
        ("https://user" + ":pass" + "@host/x",) * 2,
        ('-p hunter2', '-p hunter2'),
        ('Authorization:Bearer_abc', 'Authorization:Bearer_abc'),
        ('PASSWORD="a b" y', 'PASSWORD=<redacted> y'),
        ('GITHUB_SECRET_X=v A=b', 'GITHUB_SECRET_X=<redacted> A=b'),
        ('TOKEN=', 'TOKEN='),
        ("KEY=''", 'KEY=<redacted>'),
        ('my_token=a=b c', 'my_token=<redacted> c'),
        ('k="open', 'k="open'),
        ("T='x'KEY=2", "T='x'KEY=<redacted>"),
        ('a\tSecret=1\tb', 'a\tSecret=<redacted>\tb'),
        ('KEY=a"b', 'KEY=<redacted>"b'),
        ('x=KEY=b', 'x=KEY=<redacted>'),
        ('K℮y=1 end', 'K℮y=1 end'),
        ('tok=1 key==2', 'tok=1 key=<redacted>'),
        ("  token=abc\nnext secret='q\nr' z", '  token=<redacted>\nnext secret=<redacted> z'),
        ]
        for text, want in pairs:
            self.assertEqual(run(repr(text))[0], want, text)


if __name__ == "__main__":
    unittest.main()
