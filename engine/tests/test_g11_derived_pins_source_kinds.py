"""Row 2105 (2102 part A): derived_pins._read_source refuses a non-regular path (FIFO, folder, link to a FIFO) before any open."""
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import derived_pins as dp  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = (
    "import sys; sys.path.insert(0, %r); import derived_pins as dp\n"
    "fn = getattr(dp, sys.argv[1])\n"
    "try:\n    fn(source=sys.argv[2])\n"
    "except dp.PinSourceError as e:\n    print('PinSourceError ' + str(e))\n" % HERE
)
HELPERS = ("jobs_count", "engine_writer_count")


def run_one(helper, path):
    try:
        return subprocess.run(["timeout", "5", sys.executable, "-c", CODE, helper, path], capture_output=True, text=True, timeout=10, cwd=dp.ROOT)
    except subprocess.TimeoutExpired:
        raise AssertionError("%s hung on %s" % (helper, path))


class Kinds(unittest.TestCase):
    def check_refused(self, path):
        for helper in HELPERS:
            out = run_one(helper, path)
            self.assertEqual((out.returncode, out.stdout.strip()), (0, "PinSourceError cannot read %s: not a regular file" % path), "%s %s" % (helper, out.stderr[-200:]))

    def test_a_fifo_source_is_refused_without_a_hang(self):
        with tempfile.TemporaryDirectory() as d:
            fifo = os.path.join(d, "f.py")
            os.mkfifo(fifo)
            self.check_refused(fifo)

    def test_a_folder_or_a_fifo_link_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            self.check_refused(d)
            with self.assertRaises(dp.PinSourceError) as cm:
                dp.jobs_count(d)
            self.assertEqual(str(cm.exception), "cannot read %s: not a regular file" % d)
            fifo = os.path.join(d, "f.py")
            os.mkfifo(fifo)
            link = os.path.join(d, "link_to_fifo.py")
            os.symlink(fifo, link)
            self.check_refused(link)

    def test_a_regular_file_and_a_text_source_still_read(self):
        hb = os.path.join(dp.ROOT, "engine", "bifrost", "heartbeat.py")
        base = dp.jobs_count()
        self.assertGreater(base, 0)
        self.assertEqual(dp.jobs_count(hb), base)
        with tempfile.TemporaryDirectory() as d:
            link = os.path.join(d, "link.py")
            os.symlink(hb, link)
            self.assertEqual(dp.jobs_count(link), base)      # a link to a regular file is a regular file
            plain = os.path.join(d, "plain.py")
            with open(plain, "w", encoding="utf-8") as fh:
                fh.write("JOBS = {'a': 1, 'b': 2}\n")
            self.assertEqual(dp.jobs_count(plain), 2)
            dangling = os.path.join(d, "dangling.py")
            os.symlink(os.path.join(d, "nope"), dangling)
            with self.assertRaises(dp.PinSourceError):
                dp.jobs_count(dangling)
        self.assertEqual(dp.jobs_count("JOBS = {'x': 1}\n"), 1)


if __name__ == "__main__":
    unittest.main()
