"""Row 2239: the writer scan of tools/row_state_stores.py also finds a file that writes through os.open with a write flag and a file that names a target through os.replace or os.rename.
Temp folders and this repo's files only: no KV, no GitHub, no network."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))
sys.path.insert(0, str(ROOT / "engine" / "tests"))
import row_state_stores as rss  # noqa: E402
import test_g11_row_state_stores as g11  # noqa: E402


def writers(sources, extra=()):
    """-> (found names, NOT CHECKED lines) of the writer scan over a temp tools folder holding {name: text}"""
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "tools").mkdir()
        for n, t in sources.items():
            (Path(d) / "tools" / n).write_text(t)
        return rss.scan(d, extra, rss.WRITER, True)


def osopen(flag):
    return "import os\nimport json\nfd = os.open('state.json', %s)\nos.close(fd)\n" % flag


class OsOpenWriters(unittest.TestCase):
    def test_a_file_writing_only_through_os_open_is_found(self):
        self.assertEqual(writers({"w.py": osopen("os.O_WRONLY | os.O_CREAT, 0o600")}), (["tools/w.py"], []))

    def test_each_write_flag_is_found_and_o_rdonly_is_not(self):
        for f in ("O_WRONLY", "O_RDWR", "O_CREAT", "O_APPEND", "O_TRUNC"):
            self.assertEqual(writers({"w.py": osopen("os." + f)}), (["tools/w.py"], []), f)
        self.assertEqual(writers({"r.py": osopen("os.O_RDONLY")}), ([], []))

    def test_os_replace_and_os_rename_targets_are_found(self):
        for call in ("replace", "rename"):
            src = "import os\nimport json\nos.%s('a.tmp', 'state.json')\n" % call
            self.assertEqual(writers({"m.py": src}), (["tools/m.py"], []), call)

    def test_hostile_os_open_forms_do_not_hide_a_writer(self):
        split = "import os\nimport json\nfd = os.open(\n    'state.json',\n    os.O_WRONLY\n    | os.O_CREAT,\n)\n"
        named = "import os\nimport json\nF = os.O_WRONLY\nfd = os.open('s.json', F)\n"
        quiet = ("import os\nimport json\n# fd = os.open('s.json', os.O_WRONLY)\n"
                 "S = \"os.open('s.json', os.O_WRONLY); os.replace('a', 'b')\"\n"
                 "'''\nos.rename('a', 'b')\n'''\nx = os.open('s.json', os.O_RDONLY)\n")
        found, nc = writers({"split.py": split, "named.py": named, "quiet.py": quiet})
        self.assertEqual((found, nc), (["tools/named.py", "tools/split.py"], []))
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "tools").mkdir()
            bad = Path(d) / "folder.py"
            bad.mkdir()
            found, nc = rss.scan(d, (str(bad),), rss.WRITER, True)
            self.assertEqual(found, [])
            self.assertEqual(len(nc), 1)
            self.assertTrue(nc[0].startswith("NOT CHECKED"))
        # a file that does not parse is NOT CHECKED, never a pass
        found, nc = writers({"broken.py": "import json\nos.open('s.json', os.O_WRONLY\n"})
        self.assertEqual(found, [])
        self.assertEqual(len(nc), 1)
        self.assertTrue(nc[0].startswith("NOT CHECKED") and "broken.py" in nc[0])

    def test_the_old_writer_forms_are_still_found(self):
        forms = ["open('s.json', 'w')", "open('s.json', 'a')", "open('s.json', 'x')", "os.fdopen(3, 'w')", "p.write_text('{}')"]
        for i, f in enumerate(forms):
            self.assertEqual(writers({"o%d.py" % i: "import os\nimport json\n%s\n" % f}), (["tools/o%d.py" % i], []), f)
        self.assertEqual(writers({"s.py": "import sqlite3\n"}, ), ([], []))
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "tools").mkdir()
            (Path(d) / "tools" / "s.py").write_text("import sqlite3\n")
            self.assertEqual(rss.scan(d), (["tools/s.py"], []))

    def test_a_missing_writer_and_a_stale_entry_both_fail(self):
        # the same two assertions as g11 test_state_file_writers_are_exactly_the_allow_list, run on a temp tree
        def gate(sources, allow):
            with tempfile.TemporaryDirectory() as d:
                (Path(d) / "tools").mkdir()
                for n, t in sources.items():
                    (Path(d) / "tools" / n).write_text(t)
                found, nc = rss.scan(d, (), rss.WRITER, True)
            self.assertEqual(nc, [])
            self.assertEqual(sorted(set(found) - set(allow)), [], g11.MSG)
            self.assertEqual(sorted(set(allow) - set(found)), [], "stale entry: no file writes it any more")
        gate({"w.py": osopen("os.O_WRONLY")}, {"tools/w.py": "ok"})            # listed: passes
        with self.assertRaises(AssertionError) as m:
            gate({"w.py": osopen("os.O_WRONLY")}, {})                          # missing writer: fails, file named
        self.assertIn("tools/w.py", str(m.exception))
        with self.assertRaises(AssertionError) as m:
            gate({}, {"tools/gone.py": "stale"})                               # stale entry: fails, file named
        self.assertIn("tools/gone.py", str(m.exception))

    def test_a_flag_from_a_call_result_is_a_writer_and_a_named_o_rdonly_is_not(self):
        self.assertEqual(writers({"w.py": "import os\ndef flags():\n    return 0\nfd = os.open('s.json', flags())\n"}), (["tools/w.py"], []))
        self.assertEqual(writers({"r.py": "import os\nF = os.O_RDONLY\nfd = os.open('s.json', F)\n"}), ([], []))
        self.assertEqual(writers({"w.py": "import os\nF = os.O_WRONLY\nG = F\nfd = os.open('s.json', G)\n"}), (["tools/w.py"], []))

    def test_headless_watch_is_in_the_allow_list_and_nothing_else_changed(self):
        self.assertIn("tools/headless_watch.py", g11.STATE_WRITERS)
        found, nc = rss.scan(str(ROOT), (), rss.WRITER, True)
        self.assertEqual(nc, [])
        self.assertIn("tools/headless_watch.py", found)


if __name__ == "__main__":
    unittest.main()
