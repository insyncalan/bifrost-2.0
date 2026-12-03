"""Row 2070 part A3 (ReDoS, AP5 and AP6): the ci_scan address, password-in-address and secret-file-name patterns and the cut_run shard pattern are linear.
Each hostile input runs in a SUBPROCESS with timeout=5 so a regression fails fast. Real secrets must still be found, exactly as before."""
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.abspath(os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, TOOLS)
import ci_scan  # noqa: E402
import cut_run  # noqa: E402


def timed(code, site):
    """run python code in a subprocess; print its output or fail naming the site when it takes over 5 s"""
    try:
        p = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r)\nimport ci_scan, cut_run\n%s" % (TOOLS, code)], capture_output=True, timeout=5, text=True)
    except subprocess.TimeoutExpired:
        raise AssertionError("%s: over 5 s on a long input (ReDoS)" % site)
    if p.returncode:
        raise AssertionError("%s: %s" % (site, p.stderr[-300:]))
    return p.stdout.strip()


URL = ci_scan.SECRETS[10][1]
SEP = b":" + b"//"  # built, so this file holds no password-in-address text for the scanner


class Ap5(unittest.TestCase):
    def test_ap5_email_long_line_returns_fast(self):
        self.assertEqual(timed("print(len(ci_scan.email_addresses('a' * 100000)), len(ci_scan.email_addresses('a@' * 50000 + '.' * 50000)))", "ci_scan EMAIL"), "0 0")

    def test_ap5_url_long_line_returns_fast(self):
        self.assertEqual(timed("print(ci_scan.SECRETS[10][1].search(b'a' * 100000), ci_scan.SECRETS[10][1].search(b'a://b:' + b':' * 100000))", "ci_scan password-in-address"), "None None")

    def test_ap5_secret_names_long_path_returns_fast(self):
        self.assertEqual(timed("print(ci_scan.secret_name('a/' * 50000), ci_scan.secret_name('/.env.a' * 30000 + chr(10) + 'z'))", "ci_scan SECRET_NAMES"), "False False")

    def test_ap5_real_secret_still_found_email(self):
        self.assertEqual(ci_scan.email_addresses("mail me: jane.doe+x@example.co.uk, or bob@corp.io."), ["jane.doe+x@example.co.uk", "bob@corp.io"])
        self.assertEqual(ci_scan.email_addresses("x.y@github.com_-a@github.com"), ["x.y@github.com", "_-a@github.com"])
        self.assertEqual(ci_scan.email_addresses("a" * 100000 + "@example.com"), ["a" * 100000 + "@example.com"])

    def test_ap5_real_secret_still_found_url(self):
        self.assertTrue(URL.search(b"git clone https" + SEP + b"user:pass@host/repo.git"))
        self.assertTrue(URL.search(b"1http" + SEP + b"user:pass@host/x"))
        self.assertTrue(URL.search(b"ssh+git" + SEP + b"u:p@h:22/x"))
        self.assertFalse(URL.search(b"https" + SEP + b"host/path:x@y"))
        self.assertFalse(URL.search(b"1234" + SEP + b"user:pass@host/x"))

    def test_ap5_real_secret_still_found_secret_file_names(self):
        for name in ("server.pem", "id_rsa.key", "a/b/server.pem", ".env", "x/.env.local", "id_rsa", "dir/id_ed25519.pub", ".netrc", "home/.pgpass", "k.keystore", "c.p12", "d.pfx", "x/.env.d/y"):
            self.assertTrue(ci_scan.secret_name(name), name)
        for name in ("src/main.py", "pem", "x.pem.txt", "a/.environment", "env", "x/.netrc.d", "a\n.pem", "keystore"):
            self.assertFalse(ci_scan.secret_name(name), name)

    def test_ap5_noreply_sample_unchanged(self):
        # the old and new results on a literal sample of the 20,000-line differential (old regexes run from origin/main)
        self.assertEqual(ci_scan.email_addresses("1@users.noreply.github.com noreply@anthropic.com z@a.bc"), ["1@users.noreply.github.com", "noreply@anthropic.com", "z@a.bc"])
        self.assertTrue(all(ci_scan.NOREPLY.match(x) for x in ci_scan.email_addresses("a-b@users.noreply.github.com")))


class Ap6(unittest.TestCase):
    def test_ap6_long_job_name_returns_fast(self):
        self.assertEqual(timed("print(cut_run.shards_missing([{'name': 'ubuntu ' + '1' * 100000}, {'name': 'ubuntu ' + '1/' * 50000}]))", "cut_run shard pattern"), "False")

    def test_ap6_shard_name_still_parsed_plain(self):
        jobs = [{"name": "ubuntu shard 1/2"}, {"name": "ubuntu shard 2/2"}]
        self.assertFalse(cut_run.shards_missing(jobs))
        self.assertTrue(cut_run.shards_missing(jobs[:1]))

    def test_ap6_shard_name_still_parsed_matrix_groups(self):
        jobs = [{"name": "ubuntu-latest (py 3.11) 1/2"}, {"name": "ubuntu-latest (py 3.11) 2/2"}, {"name": "ubuntu-latest (py 3.12) 1/2"}]
        self.assertTrue(cut_run.shards_missing(jobs))
        self.assertFalse(cut_run.shards_missing(jobs[:2]))
        self.assertFalse(cut_run.shards_missing([{"name": "ubuntu test"}, {"name": "macos 1/2"}]))

    def test_ap6_shard_pattern_groups(self):
        for text, want in (("ubuntu shard 12/34 x", ("12", "34")), ("a1/2/3", ("1", "2")), ("(3/5)", ("3", "5")), ("x 7/8", ("7", "8"))):
            self.assertEqual(cut_run.SHARD.search(text).groups(), want, text)
        self.assertIsNone(cut_run.SHARD.search("ubuntu shard"))


if __name__ == "__main__":
    unittest.main()
