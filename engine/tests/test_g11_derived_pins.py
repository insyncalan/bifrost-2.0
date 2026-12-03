"""Row 2060 part 1: the helpers in derived_pins.py compute from the source what other tests pin as literals."""
import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import derived_pins as dp  # noqa: E402



def src(rel):
    with open(os.path.join(dp.ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def live(expr_module, expr):
    """The runtime value, by really importing the module in a SUBPROCESS."""
    code = "import sys; sys.path.insert(0, %r); import %s as m; print(%s)" % (os.path.join(dp.ROOT, "engine"), expr_module, expr)
    try:
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60, cwd=dp.ROOT)
    except subprocess.TimeoutExpired:
        raise AssertionError("importing %s hung" % expr_module)
    assert out.returncode == 0, out.stderr[-300:]
    return out.stdout.strip()


class Jobs(unittest.TestCase):
    def test_jobs_count_follows_the_code(self):
        self.assertEqual(dp.jobs_count(), len(dp.jobs_keys()))
        self.assertGreater(dp.jobs_count(), 0)
        self.assertEqual(dp.jobs_count(), int(live("bifrost.heartbeat", "len(m.JOBS)")))      # the runtime value, no literal

    def test_adding_a_key_moves_the_count_by_one(self):
        text = src("engine/bifrost/heartbeat.py")
        fake = text.replace("JOBS = {\n", 'JOBS = {\n    "zz_fake_job": dict(interval=60, at=None, tz="UTC", schedule="x"),\n', 1)
        self.assertNotEqual(fake, text)
        self.assertEqual(dp.jobs_count(fake), dp.jobs_count() + 1)
        self.assertIn("zz_fake_job", dp.jobs_keys(fake))
        before = dp.jobs_count()
        old_pin = lambda n: n == before          # the old literal-style pin: a number written down before the add
        self.assertTrue(old_pin(before))
        self.assertFalse(old_pin(dp.jobs_count(fake)))   # the trap: the literal breaks, the helper follows

    def test_jobs_helper_errors_clearly(self):
        for bad in ("X = 1\n", "JOBS = foo()\n", "JOBS = {k: 1}\n", "JOBS = {**a}\n", "JOBS = {\n", "\x00 = 1\n"):
            with self.assertRaises(dp.PinSourceError, msg=bad):
                dp.jobs_count(bad)
        with self.assertRaises(dp.PinSourceError):
            dp.jobs_count("/no/such/file.py")

    def test_the_heartbeat_keys_are_all_string_literals(self):
        self.assertEqual(len(dp._literal_keys(None, "engine/bifrost/heartbeat.py", "JOBS")), dp.jobs_count())      # no duplicate key


class Writers(unittest.TestCase):
    def test_writer_count_follows_the_code(self):
        self.assertGreater(dp.engine_writer_count(), 0)
        self.assertEqual(dp.engine_writer_count(), int(live("bifrost.feed", "len(m.ENGINE_WRITERS)")))      # the runtime value, no literal

    def test_writer_count_moves_with_a_copy_and_errors_clearly(self):
        text = src("engine/bifrost/feed.py")
        fake = text.replace("ENGINE_WRITERS = {\n", 'ENGINE_WRITERS = {\n    "ZZ_FAKE": "x.py",\n', 1)
        self.assertNotEqual(fake, text)
        self.assertEqual(dp.engine_writer_count(fake), dp.engine_writer_count() + 1)
        with self.assertRaises(dp.PinSourceError):
            dp.engine_writer_count("Y = 1\n")
        with self.assertRaises(dp.PinSourceError):
            dp.engine_writer_count("/no/such/file.py")


class Source(unittest.TestCase):
    def test_derived_pins_imports_only_the_stdlib(self):
        tree = ast.parse(src("engine/tests/derived_pins.py"))
        mods = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                mods |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                mods.add((n.module or "").split(".")[0])
        self.assertEqual(sorted(mods), ["ast", "hashlib", "json", "os"])
        self.assertTrue(mods <= set(sys.stdlib_module_names))

    def test_helper_equals_the_runtime_value(self):
        self.assertEqual(dp.jobs_count(), int(live("bifrost.heartbeat", "len(m.JOBS)")))
        self.assertEqual(sorted(dp.jobs_keys()), json.loads(live("bifrost.heartbeat", "__import__('json').dumps(sorted(m.JOBS))")))
        self.assertEqual(dp.engine_writer_count(), int(live("bifrost.feed", "len(m.ENGINE_WRITERS)")))

    def test_bad_input_is_one_error_fast(self):
        with tempfile.TemporaryDirectory() as d:
            big = os.path.join(d, "big.py")
            with open(big, "wb") as fh:
                fh.truncate(70 * 1024 * 1024)
            with self.assertRaises(dp.PinSourceError):
                dp.jobs_count(big)
        with self.assertRaises(dp.PinSourceError):
            dp.jobs_count("JOBS = " + "[" * 200000 + "\n")


class Shas(unittest.TestCase):
    def test_frozen_sha_reads_one_file(self):
        self.assertEqual(dp.frozen_sha("engine/bifrost/pickup.py"), "5259348cebca9cd67622f9e16d052a7d10310fcd2481b11ac718cf4e2443ff83")
        self.assertTrue(all(len(v) == 64 for v in dp.frozen_shas().values()))
        self.assertGreater(len(dp.frozen_shas()), 0)

    def test_every_entry_matches_the_file(self):
        bad = [rel for rel, sha in dp.frozen_shas().items() if dp.file_sha256(os.path.join(dp.ROOT, rel)) != sha]
        self.assertEqual(bad, [])

    def test_missing_file_or_pin_is_a_clear_error(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(dp.PinSourceError):
                dp.file_sha256(os.path.join(d, "nope.py"))
            with self.assertRaises(dp.PinSourceError):
                dp.frozen_sha("x.py", os.path.join(d, "nope.json"))
            bad = os.path.join(d, "bad.json")
            with open(bad, "w") as fh:
                fh.write("[1,")
            with self.assertRaises(dp.PinSourceError):
                dp.frozen_shas(bad)
        with self.assertRaises(dp.PinSourceError):
            dp.frozen_sha("no/such/file.py")

    def test_a_changed_copy_changes_the_sha(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.py")
            with open(p, "w") as fh:
                fh.write("x = 1\n")
            one = dp.file_sha256(p)
            with open(p, "w") as fh:
                fh.write("x = 2\n")
            self.assertNotEqual(dp.file_sha256(p), one)


if __name__ == "__main__":
    unittest.main()
