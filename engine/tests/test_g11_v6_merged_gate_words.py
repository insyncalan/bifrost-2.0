"""V6: the words `stage 7 gate` are renamed to `Merged gate (KV 7)` in the live places. The two printed messages are checked by calling the real functions with fake input; the rest is read from the source text (nothing runs the tower)."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, "..", "live_kv"))
sys.path.insert(0, os.path.join(HERE, ".."))
import check_read_record as c  # noqa: E402
from bifrost import gh_state_writer as w  # noqa: E402

NEW = "Merged gate (KV 7)"
HEAD = "a" * 40


def _line(path, n):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return f.read().split("\n")[n - 1]


class PrintedWords(unittest.TestCase):
    def test_check_read_record_message(self):
        row = dict(stage=6, owner="owner-a", gh_state=dict(head_sha=HEAD),
                   read_record=dict(sha8="a" * 8, verdict="CHANGES", by="Reader", commenter="Reader", at=None))
        why = c.report(row, now=1000)[3]
        self.assertEqual(why, "READ CHANGES by Reader has no readable time: blocks the Merged gate (KV 7)")
        self.assertNotIn("stage 7", why)

    def test_gh_state_writer_no_run_message(self):
        row = {"stage": 6, "pr": 7, "gh_state": {}}
        facts = {"pr": 7, "checks": [["Other", "success"]]}
        _, notes = w.gh_state_patch(row, facts)
        hit = [n for n in notes if "the Merged gate (KV 7) needs Tests passed and Scan" in n]
        self.assertTrue(hit, notes)
        for n in notes:
            self.assertNotIn("stage 7", n)

    def test_gh_state_writer_scan_note(self):
        row = {"stage": 6, "pr": 7, "gh_state": {}}
        facts = {"pr": 7, "repo": w.BIFROST_REPO, "checks": [[w.BIFROST_CHECK, "success"]]}
        _, notes = w.gh_state_patch(row, facts)
        self.assertTrue(any("(the Merged gate (KV 7) needs it)" in n for n in notes), notes)
        for n in notes:
            self.assertNotIn("stage 7", n)


class SourceLines(unittest.TestCase):
    LINES = [
        ("engine/bifrost/gh_state_writer.py", "fills the Merged gate (KV 7) inputs"),
        ("engine/bifrost/gh_state_writer.py", "(the Merged gate (KV 7) needs it)"),
        ("engine/bifrost/gh_state_writer.py", "the Merged gate (KV 7) needs Tests passed and Scan"),
        ("engine/live_kv/check_read_record.py", "blocks the Merged gate (KV 7)"),
        ("engine/bifrost/merge_event.py", "waits for the Merged gate (KV 7) piece"),
        ("engine/bifrost/read_record.py", "the READ APPROVE the Merged gate (KV 7) needs"),
        ("engine/bifrost/read_record.py", "(the Merged gate (KV 7), keeper CHANGES rule"),
        ("engine/bifrost/read_tick.py", "LIMIT: the Merged gate (KV 7) counts"),
        ("engine/live_kv/check_gh_state.py", "prints the Merged gate (KV 7) inputs"),
        ("tools/gh_state_write.py", "fill the Merged gate (KV 7) inputs"),
        ("docs/merge-tick-install.md", "(KV 7 = Merged, merge facts)"),
    ]

    def test_new_words_present_and_old_gone_on_those_lines(self):
        for path, words in self.LINES:
            with open(os.path.join(ROOT, path), encoding="utf-8") as f:
                hits = [l for l in f.read().split("\n") if words in l]
            self.assertTrue(hits, (path, words))
            for l in hits:
                for old in ("stage 7 gate", "stage-7 gate", "blocks stage 7", "(stage 7, merge facts)"):
                    self.assertNotIn(old, l, path)


if __name__ == "__main__":
    unittest.main()
