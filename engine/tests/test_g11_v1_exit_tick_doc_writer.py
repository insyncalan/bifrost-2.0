"""Row 1993 (G11, N16b): docs/exit-tick-install.md and tools/exit_tick.py agree about the BUILD_EXIT_CHECKED writer. Reads files only: no tool run, no KV, no GitHub, no clock."""
import os
import re
import stat
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "exit-tick-install.md"
TOOL = ROOT / "tools" / "exit_tick.py"
MAX_BYTES = 8 * 1024 * 1024
OLD_SENTENCES = (r"no\s+BUILD_EXIT_CHECKED\s+writer\s+is\s+named\s+yet", r"a\s+later\s+row\s+names\s+the\s+writer")


def read_checked(path, limit=MAX_BYTES):
    """The text of a regular file, or an AssertionError with ONE 'NOT CHECKED: ...' line. Never a traceback from here."""
    path = Path(path)
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode):
            raise AssertionError("NOT CHECKED: %s is not a regular file" % path.name)
        if st.st_size > limit:
            raise AssertionError("NOT CHECKED: %s is over %d bytes" % (path.name, limit))
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise AssertionError("NOT CHECKED: %s is not a regular file" % path.name)
            data = os.read(fd, limit + 1)
        finally:
            os.close(fd)
        if len(data) > limit:
            raise AssertionError("NOT CHECKED: %s is over %d bytes" % (path.name, limit))
        return data.decode("utf-8")
    except AssertionError:
        raise
    except UnicodeDecodeError:
        raise AssertionError("NOT CHECKED: %s is not UTF-8" % path.name) from None
    except OSError as e:
        raise AssertionError("NOT CHECKED: %s cannot be read (%s)" % (path.name, e.strerror)) from None


def old_hits(doc):
    return [p for p in OLD_SENTENCES if re.search(p, doc, re.I)]


def tool_has_writer(tool):
    return bool(re.search(r"^def ledger_writer\(", tool, re.M)) and '"--db"' in tool


def refused_constant(tool):
    m = re.search(r'^REFUSED_APPLY = "([^"]+)"', tool, re.M)
    if not m:
        raise AssertionError("NOT CHECKED: REFUSED_APPLY not found in exit_tick.py")
    return m.group(1)


class Doc(unittest.TestCase):
    def setUp(self):
        self.doc = read_checked(DOC)
        self.tool = read_checked(TOOL)

    def test_doc_names_the_writer_and_the_wrapper_limit(self):
        self.assertTrue(tool_has_writer(self.tool))
        self.assertIn("`tools/exit_tick.py --runlog FEED_RUN_LOG --db LEDGER`", self.doc)
        self.assertNotIn("`tools/exit_tick.py --db LEDGER`", self.doc)      # --db alone is a usage error
        self.assertIn("An `--apply` run that names it", self.doc)      # the writer line prints only with --apply
        self.assertIn("a dry run prints only the summary line", self.doc)
        self.assertIn("ledger_writer", self.doc)
        self.assertIn("1968", self.doc)
        self.assertRegex(self.doc, r"(?i)wrapper[^\n]*?passes no `--db`")
        self.assertRegex(self.doc, r"(?is)wrapper[^\n]*`--apply`[^\n]*REFUSED")

    def test_doc_does_not_contradict_the_writer(self):
        self.assertTrue(tool_has_writer(self.tool), "the tool lost its writer: the old sentences may be true again")
        self.assertEqual(old_hits(self.doc), [])

    def test_quoted_refused_words_equal_the_tool_constant(self):
        const = refused_constant(self.tool)
        quoted = re.findall(r"`(REFUSED: --apply writes nothing yet[^`]*)`", self.doc)
        self.assertTrue(quoted, "the doc quotes no REFUSED words")
        for q in quoted:
            self.assertEqual(q, const)

    def test_old_sentences_are_detected_by_the_check(self):
        old = ("No BUILD_EXIT_CHECKED writer is named yet. `--apply` writes nothing.\n"
               "A later row\n names  the writer (a guarded KV event write).")
        self.assertEqual(len(old_hits(old)), 2)
        self.assertEqual(old_hits("The writer is named: `tools/exit_tick.py --db LEDGER`."), [])


class Helper(unittest.TestCase):
    def test_unreadable_file_is_not_checked(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "real.txt").write_text("ok")
            (d / "link.txt").symlink_to(d / "real.txt")
            (d / "dir").mkdir()
            (d / "bad.txt").write_bytes(b"\xff\xfe\x00bad")
            (d / "big.txt").write_bytes(b"x" * 33)
            self.assertEqual(read_checked(d / "real.txt"), "ok")
            for name in ("missing.txt", "link.txt", "dir", "bad.txt"):
                with self.assertRaises(AssertionError) as cm:
                    read_checked(d / name)
                msg = str(cm.exception)
                self.assertTrue(msg.startswith("NOT CHECKED: "), msg)
                self.assertEqual(msg.count("\n"), 0, msg)
            with self.assertRaises(AssertionError) as cm:
                read_checked(d / "big.txt", limit=32)
            self.assertTrue(str(cm.exception).startswith("NOT CHECKED: "))


if __name__ == "__main__":
    unittest.main()
