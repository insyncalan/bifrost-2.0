"""Row 1796 follow-up: no person's name in a comment of the files of the red marker (the rule: no names in code, comments, tests or docs). The words are spelled from pieces so this file holds none of them.
Only comments are read (tokenize); a name inside a string is data and is out of scope here."""
import io
import re
import tokenize
import unittest
from pathlib import Path

BIFROST = Path(__file__).resolve().parents[1] / "bifrost"
FILES = ("panel.py", "board_writer.py", "red_marker.py", "build_progress.py", "board_queue.py")
NAMES = ["".join(p) for p in (("Par", "ker"), ("Wan", "da"), ("Roma", "noff"), ("Hawk", "eye"), ("Nata", "sha"), ("Ban", "ner"), ("Fri", "day"), ("Sta", "rk"))]
PATTERN = re.compile(r"\b(%s)\b" % "|".join(NAMES))


def comments(path):
    out = []
    for t in tokenize.generate_tokens(io.StringIO(path.read_text()).readline):
        if t.type == tokenize.COMMENT:
            out.append((t.start[0], t.string))
    return out


class Names(unittest.TestCase):
    def test_no_comment_of_the_red_marker_files_names_a_person(self):
        bad = []
        for f in FILES:
            self.assertTrue((BIFROST / f).is_file(), f)
            bad += ["%s:%d" % (f, n) for n, text in comments(BIFROST / f) if PATTERN.search(text)]
        self.assertEqual(bad, [])

    def test_the_scanner_finds_a_name_in_a_comment_and_not_in_a_string(self):
        src = 'x = 1  # decided by %s\ny = "%s"\n' % (NAMES[0], NAMES[0])
        found = [t.string for t in tokenize.generate_tokens(io.StringIO(src).readline) if t.type == tokenize.COMMENT and PATTERN.search(t.string)]
        self.assertEqual(len(found), 1)


if __name__ == "__main__":
    unittest.main()
