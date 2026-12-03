"""Row 1878 step 6b (B): the OLD-numbering reader that tools/stage_renumber.py keeps as _old_engine_view is the same reader kv_ledger.engine_view WAS before step 6b.
Below: the functions numbering_of, kv_stage_of and engine_view and the constants, copied VERBATIM from engine/bifrost/kv_ledger.py on main at 4df9e133 (git show 4df9e133:engine/bifrost/kv_ledger.py). The test compares the tool's copy with this real copy over every old-numbered row shape (stage -1..10 and non-int, stage_numbering absent or 1, every sub_state)."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, os.path.join(HERE, ".."))
import stage_renumber as sr  # noqa: E402


NEW_MAX = 6
OLD_MAX = 8


SUB_STATES = ("qa", "ready_to_merge", "rework")


def numbering_of(row):
    """PURE. The stage numbering a KV row is read by (row 1878 AP1): 1 = the OLD numbers (0..8; the field `stage_numbering` ABSENT or 1), 2 = the NEW numbers (stage = engine stage 0..6), None = NOT CHECKED (not a dict, or any other value: bool, 0, 3, a string, a null that is present).
    The number of `stage` is never trusted alone: old 5 'Reads passed' and new 5 'Merged' are told apart only by this field."""
    if not isinstance(row, dict):
        return None
    if "stage_numbering" not in row:
        return 1
    n = row["stage_numbering"]
    return n if isinstance(n, int) and not isinstance(n, bool) and n in (1, 2) else None


def kv_stage_of(row):
    """PURE. The KV `stage` int of a row when it is readable under the row's numbering (old 0..8, new 0..6), else None (also for an unknown numbering)."""
    n = numbering_of(row)
    s = row.get("stage") if isinstance(row, dict) else None
    if n is None or not isinstance(s, int) or isinstance(s, bool):
        return None
    return s if 0 <= s <= (OLD_MAX if n == 1 else NEW_MAX) else None


def engine_view(row):
    """(engine stage, provisional) of a KV row dict by the rules above (same rules as engine_view in the tower's ledger.py patch), decided by the row's `stage_numbering` (numbering_of):
    absent or 1 = the OLD numbers as above; 2 = the NEW numbers (0,1,2 same; 3 = QA with sub_state qa, provisional without; 4 = Ready to Merge with ready_to_merge or rework, provisional without; 5 = Merged, 6 = Released, no sub_state);
    (None, False) for a stage not in the numbering's range, a (stage, sub_state) pair outside the rules, or an unknown numbering (also 7 or 8 under numbering 2)."""
    n = numbering_of(row)
    if n is None:
        return None, False
    s = kv_stage_of(row)
    sub = row.get("sub_state")
    if s is None:
        return None, False
    if sub is not None and sub not in SUB_STATES:
        return None, False
    if n == 2:
        if s in (0, 1, 2, 5, 6):
            return (s, False) if sub is None else (None, False)
        if s == 3:
            return (3, sub is None) if sub in (None, "qa") else (None, False)
        return (4, sub is None) if sub in (None, "ready_to_merge", "rework") else (None, False)
    if s in (0, 1, 2, 7, 8):
        return ({0: 0, 1: 1, 2: 2, 7: 5, 8: 6}[s], False) if sub is None else (None, False)
    if sub == "qa":
        return (3, False) if s in (3, 4, 5) else (None, False)
    if sub in ("ready_to_merge", "rework"):
        return 4, False
    return (4 if s == 6 else 3), True



class OldReaderCopy(unittest.TestCase):
    def test_the_tools_old_reader_equals_the_real_old_kv_ledger_reader_on_every_old_row(self):
        stages = list(range(-1, 11)) + [None, "3", True, 2.0]
        n = 0
        for st in stages:
            for sub in (None, "qa", "ready_to_merge", "rework", "x"):
                for marker in ("absent", 1):
                    row = {"stage": st}
                    if sub is not None:
                        row["sub_state"] = sub
                    if marker == 1:
                        row["stage_numbering"] = 1
                    self.assertEqual(sr._old_engine_view(row), engine_view(row), row)
                    n += 1
        self.assertEqual(n, 160)
        self.assertEqual(sr._old_engine_view({}), engine_view({}))

    def test_the_one_shape_they_differ_on_is_a_non_dict_row_and_it_is_pinned_here(self):
        # a non-dict row: the old reader returned (None, False); the tool's copy raises AttributeError (it is only ever given dict rows, by plan_row). Pinned so a change on either side is seen.
        for bad in (None, "x", 3, [], ()):
            self.assertEqual(engine_view(bad), (None, False), bad)
            with self.assertRaises(AttributeError, msg=repr(bad)):
                sr._old_engine_view(bad)


if __name__ == "__main__":
    unittest.main()
