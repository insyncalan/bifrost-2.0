"""clark-plan #2118: entry_facts.touched_files (the files a ticket says it touches, used by the pickup entry check and the file-clash input) does not count a path
that is named on a line STARTING `Not edited` / `Not touched` / `Not changed` (path level); no other line is skipped, Guarded lines included; a path the ticket edits is still counted and
still clashes with an open PR on the same file. The 1415 lines are shortened copies of the stored body (06-12), not the whole ticket.
LIMIT: a path named on such a line is dropped even if another line edits it."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import entry_facts as ef  # noqa: E402
from bifrost.entry_check import entry_check  # noqa: E402

BODY_1415 = """Edits `src/clark/ask_files.py` and `src/clark/page/src/edit/AskSettings.jsx`.
Guarded: no. `.github/CODEOWNERS` does not list ask_files.py, app_settings.py, store.py. Per file this row would touch: `src/clark/ask_files.py` no; `src/clark/app_settings.py` no; `src/clark/store.py` no (a column would be a data-layout change).
Not edited (named only as read or as not guarded): `src/clark/app_settings.py` and `src/clark/store.py` are not edited by this row (rows 1419 and 1628 edit them; the flag is read through the store API only). `FilesSettings.jsx` is named for its words.
| AP1 | x | test: `tests/test_ask_safety_1294.py` |
"""


class NotEdited(unittest.TestCase):
    def test_a_path_named_in_a_not_edited_line_is_not_counted(self):
        body = "Not edited: `src/clark/store.py`.\nEdits `src/clark/a.py`.\n"
        self.assertEqual(ef.touched_files(body), ["src/clark/a.py"])
        self.assertEqual(ef.touched_files("Not edited: `src/x/b.py`.\n`src/x/c.py` is changed here.\n"), ["src/x/c.py"])
        self.assertEqual(ef.touched_files("Not touched: `src/x/d.py`\nNot changed: `src/x/e.py`\n"), [])

    def test_a_path_the_ticket_edits_is_still_counted(self):
        self.assertEqual(ef.touched_files("This row edits `src/clark/store.py` and `src/clark/app_settings.py`.\n"), ["src/clark/app_settings.py", "src/clark/store.py"])
        self.assertEqual(ef.FILE.findall("`src/clark/store.py`"), ["src/clark/store.py"])      # the raw pattern is unchanged

    def test_ticket_1415_body_gives_no_store_py(self):
        got = ef.touched_files(BODY_1415)
        self.assertNotIn("src/clark/store.py", got)
        self.assertNotIn("src/clark/app_settings.py", got)
        self.assertEqual(got, ["src/clark/ask_files.py", "src/clark/page/src/edit/AskSettings.jsx", "tests/test_ask_safety_1294.py"])

    def test_a_guarded_no_line_is_skipped_but_guarded_yes_and_other_guarded_lines_count(self):
        # Hawkeye read (Jarvis 06-12 20:24): NO Guarded line is skipped now; a Guarded line names files the row edits.
        self.assertEqual(ef.touched_files("Guarded: no. CODEOWNERS does not list `src/clark/store.py`.\n"), ["src/clark/store.py"])
        self.assertEqual(ef.touched_files("GUARDED: NO - `src/clark/store.py` is not on the list.\n"), ["src/clark/store.py"])
        self.assertEqual(ef.touched_files("Guarded: yes: `src/clark/store.py`.\n"), ["src/clark/store.py"])
        self.assertEqual(ef.touched_files("Guarded: one file, `src/clark/store.py`.\n"), ["src/clark/store.py"])
        # the path is dropped only by a line that STARTS with Not edited / touched / changed
        self.assertEqual(ef.touched_files("Guarded: no. `src/clark/store.py`.\nNot edited: `src/clark/store.py`.\n"), [])

    def test_a_1233_style_guarded_line_keeps_its_six_paths(self):
        body = ("Edits the gallery.\nGuarded: no. Files this row edits: `src/clark/page/templates.js`, `src/clark/server.py`, `tests/test_tpl_gallery_view.py`, "
                "`src/clark/page/gallery.js`, `src/clark/page/gallery.css`, `tests/test_tpl_gallery_css.py`.\n")
        got = ef.touched_files(body)
        self.assertEqual(len(got), 6)
        for f in ("src/clark/page/templates.js", "src/clark/server.py", "tests/test_tpl_gallery_view.py"):
            self.assertIn(f, got)

    def test_a_mixed_line_keeps_both_paths(self):
        self.assertEqual(ef.touched_files("Edits `src/clark/store.py`; `src/clark/x.py` is not edited.\n"), ["src/clark/store.py", "src/clark/x.py"])

    def test_a_real_store_py_edit_still_clashes_with_an_open_pr(self):
        pr = {"1299": {"pr": 2713, "files": ["src/clark/store.py"]}}

        def clash_of(body):
            f = {"ticket": "1415", "files": ef.touched_files(body), "busy": [], "open_pr_files": pr}
            return [x for x in entry_check(f)["failing"] if x["check"] == "file_clash"]
        self.assertEqual(clash_of(BODY_1415), [])      # 1415 says it does not edit store.py: no clash with #2713
        bad = clash_of("This row edits `src/clark/store.py`.\n")
        self.assertEqual(len(bad), 1)
        self.assertIn("#2713", bad[0]["why"])


if __name__ == "__main__":
    unittest.main()
