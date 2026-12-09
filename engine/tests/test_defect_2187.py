"""Row 2187 (Bifrost 2.0 defect): ONE row whose Files or Depends on section is unreadable stalled every row behind it in a pickup tick (queue_order: not checked on all of them),
and a PR on a key with a leading zero (row-02182) was an anonymous `names no row` line.
Now: tools/pickup_path.py skips the unreadable row alone (_settled / _own_unread); tools/pickup_inputs.py names the leading-zero key in its note.
AP3: the count line is printed whenever a PR names no row, also below the cap (class Count); two asserts of test_defect_2163 moved 1->2 and 2->3 (R4 YES Romanoff 22:15).
Fixtures only: dicts, the real body readers (pickup_inputs.body_facts), no KV, no network."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import pickup_inputs as pi  # noqa: E402
import pickup_path  # noqa: E402
from tests.test_entry_facts_queue_rows import HEAD, data, kvrows  # noqa: E402

PICKUP = pickup_path.kv_pickup("go", now=0)
CLEAN = "## Five items\nFiles: `engine/clean.py`\nDepends on: none\n"
BODIES = {      # the four shapes of the tower audit (2151, 2154, 2175, 2179) and one clean row behind them
    "2151": "Files: Makefile\n",
    "2154": "Files: TBD\n",
    "2175": "Files:\n\n`engine/x.py`\n",
    "2179": "Files: `engine/y.py`\nDepends on:\n2100\n",
    "2183": CLEAN,
}
QUEUE = ["2151", "2154", "2175", "2179", "2183"]


def read_bodies(bodies):
    files, deps, notes = {}, {}, []
    for t, b in bodies.items():
        pi.body_facts(t, b, deps, files, notes, {})
    return files, deps, notes


def decide(bodies=BODIES, queue=QUEUE):
    files, deps, notes = read_bodies(bodies)
    d = data(queue, {t: ["x.py"] for t in queue})
    d["files"], d["deps"] = files, deps
    d["bodies"] = {t: d["bodies"][t] for t in queue}
    rows = pickup_path.kv_decide(kvrows({t: 1 for t in queue}), queue, HEAD, PICKUP, d)
    return {r["ticket"]: r for r in rows}, notes


class Stall(unittest.TestCase):
    def test_an_unreadable_row_does_not_stall_the_queue(self):      # AP1
        rows, notes = decide()
        for t in ("2151", "2154", "2175", "2179"):
            self.assertEqual(rows[t]["action"], "skip", t)
            self.assertTrue(any("NOT CHECKED" in n and "ticket %s" % t in n for n in notes), (t, notes))
        self.assertEqual(rows["2183"]["action"], "pick", rows["2183"].get("skipped"))
        self.assertNotIn("queue_order", rows["2183"].get("skipped", ""))

    def test_a_clean_row_still_picks_2187(self):      # AP5: no unreadable row: the same decisions as before (1 pick, the next row is not the top so it waits)
        rows, notes = decide({"2183": CLEAN, "2184": CLEAN.replace("clean", "other")}, ["2183", "2184"])
        self.assertEqual(notes, [])
        self.assertEqual((rows["2183"]["action"], rows["2184"]["action"]), ("pick", "pick"))

    def test_an_unread_gate_that_is_not_the_rows_own_facts_still_blocks_the_rows_behind(self):      # behaviour changed by row 2200: the unread row is skipped, the row behind it is picked on its own checks (2187 AP5 had the fail-safe)
        d = data(["1", "2"], {"1": ["a.py"], "2": ["b.py"]})
        del d["stamps"]["1"]      # row 1: files, deps and body are read; its stamp is unread
        rows = pickup_path.kv_decide(kvrows({"1": 1, "2": 1}), ["1", "2"], HEAD, PICKUP, d)
        self.assertEqual((rows[0]["action"], rows[1]["action"]), ("skip", "pick"))
        self.assertEqual([u["ticket"] for u in rows[1]["check"]["unread_skipped"]], ["1"])
        self.assertEqual(rows[1]["check"]["result"], "pass")


class Forms(unittest.TestCase):
    def test_next_line_forms_are_refused_per_row(self):      # AP2: the readers do not start to accept the blank-line Files form or the next-line Depends form
        files, deps, notes = read_bodies({"2175": BODIES["2175"], "2179": BODIES["2179"]})
        self.assertNotIn("2175", files)
        self.assertNotIn("2179", deps)
        self.assertEqual(len(notes), 2, notes)
        self.assertTrue("ticket 2175: files" in notes[0] and "ticket 2179: depends" in notes[1], notes)
        self.assertTrue(all(n.startswith("NOT CHECKED") for n in notes), notes)


def pr(n, title, ref, files=("engine/x.py",)):
    return {"number": n, "title": title, "head": {"ref": ref}, "files": list(files)}


class Src:
    def __init__(self, prs):
        self.prs = prs

    def pr_list(self, repo):
        return {"complete": True, "prs": self.prs if repo == pi.BIFROST_REPO else []}


class Key(unittest.TestCase):
    def test_a_leading_zero_key_is_refused_with_a_note(self):      # AP4: 1 key (unknown, never row 2182 or 02182), 1 note naming 02182, 0 orders for the clashing ticket
        notes = []
        out = pi.open_prs(Src([pr(88, "Row 02182: x", "row-02182")]), notes)
        self.assertEqual(len(out), 1)
        self.assertTrue(list(out)[0].startswith("unknown:"), out)
        self.assertEqual(len(notes), 2, notes)      # 1 per-PR note + the count line (AP3)
        self.assertTrue("02182" in notes[0] and "#88" in notes[0] and "leading zero" in notes[0], notes)
        d = data(["2182"], {"2182": ["engine/x.py"]})
        d["open_prs"] = out
        rows = pickup_path.kv_decide(kvrows({"2182": 1}), ["2182"], HEAD, PICKUP, d)
        self.assertEqual(rows[0]["action"], "skip")
        self.assertIn("file_clash", rows[0]["skipped"])

    def test_a_branch_or_title_without_a_leading_zero_keeps_the_old_note(self):
        notes = []
        pi.open_prs(Src([pr(5, "x", "a/b")]), notes)
        self.assertEqual(len(notes), 2)      # 1 per-PR note + the count line (AP3)
        self.assertIn("names no row (branch not row-N", notes[0])


class Count(unittest.TestCase):
    def test_the_count_line_is_printed_below_and_above_the_cap(self):      # AP3: cap 10 per-PR notes stays; the count line is always the last note
        for n in (0, 1, pi.MAX_NOTES, pi.MAX_NOTES + 3):
            notes = []
            pi.open_prs(Src([pr(i, "x", "a/b", files=("f%d.py" % i,)) for i in range(1, n + 1)]), notes)
            if n == 0:
                self.assertEqual(notes, [], n)
                continue
            self.assertEqual(len(notes), min(n, pi.MAX_NOTES) + 1, (n, notes))
            self.assertTrue(notes[-1].startswith("NOT CHECKED:") and ("%d open PR(s) name no row" % n) in notes[-1], (n, notes[-1]))
        self.assertIn("%d more" % 3, notes[-1])


if __name__ == "__main__":
    unittest.main()
