"""Row 2083: tools/keeper_off.py redact() also redacts three secret shapes the old pattern missed: `token: abc` (colon), `password = "x y"` (spaces
around the `=`, quoted value), `Authorization: Bearer abc123` (header; Basic too). Same marker as before, same key-name list, linear time.
Rules: a colon needs a secret word right before it and a space or tab after it ("token count: 5" stays: the word before the colon is "count");
the `=` may have spaces or tabs on both sides; the header value is redacted whole up to a space or a quote."""
import subprocess
import sys
import unittest
from pathlib import Path

TOOLS = str(Path(__file__).resolve().parents[2] / "tools")
ENGINE = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, ENGINE)
sys.path.insert(0, TOOLS)
import keeper_off as k  # noqa: E402

CHILD = (
    "import sys, time\n"
    "sys.path.insert(0, ENGINE_DIR); sys.path.insert(0, TOOLS_DIR)\n"
    "import keeper_off as k\n"
    "text = eval(sys.argv[1])\n"
    "t = time.monotonic(); out = k.redact(text); d = time.monotonic() - t\n"
    "print(len(out)); print(d)\n"
).replace("ENGINE_DIR", repr(ENGINE)).replace("TOOLS_DIR", repr(TOOLS))


def timed(expr):
    """Seconds spent in redact(eval(expr)) in a fresh process; a hang fails after 20 s."""
    try:
        p = subprocess.run([sys.executable, "-I", "-c", CHILD, expr], capture_output=True, text=True, timeout=20)
    except subprocess.TimeoutExpired:
        raise AssertionError(f"redact() did not return in 20 s on {expr}")
    assert p.returncode == 0, p.stderr
    return float(p.stdout.rstrip("\n").rsplit("\n", 1)[1])


class RedactShapes(unittest.TestCase):
    def test_colon_shape(self):
        self.assertEqual(k.redact("token: abc"), "token: <redacted>")
        self.assertEqual(k.redact("db_password:\tp4ss rest"), "db_password:\t<redacted> rest")
        self.assertEqual(k.redact("x SECRET:   s3 y"), "x SECRET:   <redacted> y")

    def test_spaced_equals_and_quoted_value_with_spaces(self):
        self.assertEqual(k.redact('password = "x y"'), "password = <redacted>")
        self.assertEqual(k.redact("API_KEY\t=\t'a b c' done"), "API_KEY\t=\t<redacted> done")
        self.assertEqual(k.redact("key= v1 and key =v2"), "key= <redacted> and key =<redacted>")
        self.assertEqual(k.redact('token: "x y" z'), "token: <redacted> z")

    def test_authorization_header_bearer_and_basic(self):
        self.assertEqual(k.redact("Authorization: Bearer abc123"), "Authorization: Bearer <redacted>")
        self.assertEqual(k.redact("curl -H 'authorization:  bearer a.b-c_' url"), "curl -H 'authorization:  bearer <redacted>' url")
        self.assertEqual(k.redact("Proxy-Authorization: Basic dXNl= end"), "Proxy-Authorization: Basic <redacted> end")

    def test_multiple_secrets_per_line(self):
        line = "token: a password = 'b c' Authorization: Bearer d TOKEN=e x"
        self.assertEqual(k.redact(line), "token: <redacted> password = <redacted> Authorization: Bearer <redacted> TOKEN=<redacted> x")

    def test_case_insensitive(self):
        self.assertEqual(k.redact("ToKeN: a PASSWORD = b AUTHORIZATION: BEARER c"), "ToKeN: <redacted> PASSWORD = <redacted> AUTHORIZATION: BEARER <redacted>")

    def test_secret_at_line_end_and_per_line(self):
        self.assertEqual(k.redact("a\ntoken: abc"), "a\ntoken: <redacted>")
        self.assertEqual(k.redact("secret = z\nnext: ok\nAuthorization: Bearer q"), "secret = <redacted>\nnext: ok\nAuthorization: Bearer <redacted>")
        self.assertEqual(k.redact("token:"), "token:")
        self.assertEqual(k.redact("token: \nabc"), "token: \nabc")
        self.assertEqual(k.redact("Authorization: Bearer "), "Authorization: Bearer ")

    def test_no_false_positive_and_old_shapes_unchanged(self):
        for text in ("token count: 5", "Authorization:Bearer_abc", "Authorization: none", "note: key", "token:abc", "a: b = c",
                     "'key': 1", "TOKEN=", "A='b c'", "-p hunter2", "plain text, no sec: here"):
            self.assertEqual(k.redact(text), text, text)
        for text, want in (("TOKEN=zz x", "TOKEN=<redacted> x"), ("tok=1 key==2", "tok=1 key=<redacted>"), ("x=KEY=b", "x=KEY=<redacted>"),
                           ("PASSWORD=\"a b\" y", "PASSWORD=<redacted> y"), ("monkey=1 KEYS=2", "monkey=<redacted> KEYS=<redacted>")):
            self.assertEqual(k.redact(text), want, text)

    def test_differential_sample_lines_without_secrets_identical(self):
        # Results of the code on main (before this change), computed once: lines the old pattern left or redacted.
        pairs = (("", ""), ("a b c\td\n", "a b c\td\n"), ("count: 5 = 6", "count: 5 = 6"), ("KKY=1", "KKY=1"),
                 ("Token= x", "Token= x"), ("a key=1", "a key=<redacted>"), ("ſecret=7 z", "ſecret=<redacted> z"),
                 ("k='x'\tTOKEN=y", "k='x'\tTOKEN=<redacted>"), ("a=b==c", "a=b==c"), ("Password='a b' x", "Password=<redacted> x"))
        for text, want in pairs:
            self.assertEqual(k.redact(text), want, repr(text))

    def test_hostile_100kb_inputs_are_fast(self):
        for expr in ("'token:' + ' ' * 100000", "'key ' * 25000", "'token = ' * 12500", "'Authorization: Bearer ' * 5000",
                     "'Authorization:' + ' ' * 100000 + 'Bearer'", "'token: ' * 14000", "'a:' * 50000 + 'key' + '\\t' * 50000 + '='",
                     "'password = \"' * 10000"):
            self.assertLess(timed(expr), 2.0, expr)

    def test_hostile_inputs_still_redact_the_tail(self):
        self.assertEqual(k.redact(" " * 100000 + "token: abc"), " " * 100000 + "token: <redacted>")
        self.assertEqual(k.redact("a:" * 50000 + " key = v"), "a:" * 50000 + " key = <redacted>")


if __name__ == "__main__":
    unittest.main()
