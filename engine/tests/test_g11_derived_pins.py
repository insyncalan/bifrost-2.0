"""Row 2060 part 1: the helpers in derived_pins.py compute from the source what other tests pin as literals."""
import copy
import os
import sys
import tempfile
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import derived_pins as dp  # noqa: E402
from bifrost import feed, heartbeat  # noqa: E402

# SNAPSHOT of the literals on main when this row was built: a snapshot test, not a rule. The value moves with the code (that is the point).
SNAPSHOT_JOBS = 32
SNAPSHOT_ENGINE_WRITERS = 14


class Jobs(unittest.TestCase):
    def test_jobs_count_follows_the_code(self):
        self.assertEqual(dp.jobs_count(), len(heartbeat.JOBS))
        self.assertEqual(dp.jobs_keys(), set(heartbeat.JOBS))
        self.assertGreater(dp.jobs_count(), 0)
        self.assertEqual(dp.jobs_count(), SNAPSHOT_JOBS)      # snapshot: re-base this number when a PR adds a job

    def test_adding_a_key_moves_the_count_by_one(self):
        fake = types.SimpleNamespace(JOBS=copy.deepcopy(heartbeat.JOBS))
        before = dp.jobs_count(fake)
        fake.JOBS["zz_fake_job"] = {"interval": 60, "at": None, "tz": None, "schedule": "x"}
        self.assertEqual(dp.jobs_count(fake), before + 1)
        self.assertIn("zz_fake_job", dp.jobs_keys(fake))
        old_pin = lambda mod: len(mod.JOBS) == SNAPSHOT_JOBS          # the old literal-style pin
        self.assertTrue(old_pin(types.SimpleNamespace(JOBS=heartbeat.JOBS)))
        self.assertFalse(old_pin(fake))                                # the trap: the literal breaks, the helper follows

    def test_jobs_helper_errors_clearly(self):
        with self.assertRaises(dp.PinSourceError):
            dp.jobs_count(types.SimpleNamespace())
        with self.assertRaises(dp.PinSourceError):
            dp.jobs_count(types.SimpleNamespace(JOBS=[1]))


class Writers(unittest.TestCase):
    def test_writer_count_follows_the_code(self):
        self.assertEqual(dp.engine_writer_count(), len(feed.ENGINE_WRITERS))
        self.assertEqual(dp.engine_writer_count(), SNAPSHOT_ENGINE_WRITERS)      # snapshot

    def test_writer_count_moves_with_a_copy_and_errors_clearly(self):
        fake = types.SimpleNamespace(ENGINE_WRITERS=dict(feed.ENGINE_WRITERS, ZZ_FAKE="x.py"))
        self.assertEqual(dp.engine_writer_count(fake), SNAPSHOT_ENGINE_WRITERS + 1)
        with self.assertRaises(dp.PinSourceError):
            dp.engine_writer_count(types.SimpleNamespace())


class Shas(unittest.TestCase):
    def test_frozen_sha_reads_one_file(self):
        self.assertEqual(dp.frozen_sha("engine/bifrost/pickup.py"), "5259348cebca9cd67622f9e16d052a7d10310fcd2481b11ac718cf4e2443ff83")
        self.assertEqual(len(dp.frozen_shas()), 6)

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
