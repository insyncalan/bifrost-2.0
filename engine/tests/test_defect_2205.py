"""Row 2205: file_clash counts only when two rows edit the same lines, key or section of a file. Plain dicts and strings only: no git, no ledger, no live call."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost.entry_check import entry_check  # noqa: E402
from bifrost import entry_facts  # noqa: E402

DOC = "docs/design-v2.0.md"
SWEEP = "engine/rules/sweep.json"
TRANS = "rules/transitions.json"


def facts(files, busy=None, **kw):
    f = {"ticket": "2129", "files": files, "busy": busy if busy is not None else []}
    f.update(kw)
    return f


def other(ticket, files):
    return {"ticket": ticket, "stage": 3, "files": files}


def clash(f):
    r = entry_check(f)
    return [x for x in r["failing"] if x["check"] == "file_clash"], r


class Defect2205(unittest.TestCase):
    def test_disjoint_lines_do_not_clash(self):
        bad, r = clash(facts([DOC + ":10-20"], [other("2128", [DOC + ":30-40"])]))
        self.assertEqual(bad, [])
        bad, _ = clash(facts([DOC + ":10-20"], open_pr_files={"2128": {"pr": 5, "files": [DOC + ":21"]}}))
        self.assertEqual(bad, [])
        bad, _ = clash(facts([SWEEP + "::alpha"], [other("2128", [SWEEP + "::beta"])]))
        self.assertEqual(bad, [])
        mine, _w = entry_facts.files_scoped("Files: `%s:10-20`\n" % DOC)      # from the row bodies, the way pickup gathers them
        busy = entry_facts.busy_facts([("2128", 3)], {"2128": "Files: `%s:30-40`\n" % DOC}, "2129")
        bad, _ = clash(facts(mine, busy))
        self.assertEqual(bad, [])

    def test_overlapping_lines_clash_and_the_line_names_them(self):
        bad, r = clash(facts([DOC + ":10-20"], [other("2128", [DOC + ":15-30"])]))
        self.assertEqual(len(bad), 1)
        for s in ("2128", DOC, "15-20"):
            self.assertIn(s, bad[0]["why"])
        self.assertEqual(r["reason"], "clash")
        bad, _ = clash(facts([SWEEP + "::alpha"], [other("2128", [SWEEP + "::alpha"])]))
        self.assertEqual(len(bad), 1)
        self.assertIn("alpha", bad[0]["why"])
        bad, _ = clash(facts([SWEEP + "::alpha.x"], [other("2128", [SWEEP + "::alpha"])]))      # a dotted key inside the other row's key
        self.assertEqual(len(bad), 1)
        bad, _ = clash(facts([DOC + ":5"], [other("2128", [DOC + ":1-5"])]))      # the shared line is the last one
        self.assertEqual(len(bad), 1)

    def test_unreadable_lines_are_a_clash_not_checked(self):
        for mine, theirs in (([DOC + ":"], [DOC + ":1-5"]),                  # no line list after the colon
                             ([DOC + ":1-5"], [DOC + ":9-3"]),              # a bad range on the other row
                             ([DOC + ":1-5"], [DOC + "::"])):               # an empty key
            bad, r = clash(facts(mine, [other("2128", theirs)]))
            self.assertEqual(len(bad), 1, (mine, theirs))
            self.assertIn("not checked", bad[0]["why"].lower())
            self.assertEqual(r["reason"], "clash")
        bad, r = clash(facts([DOC + ":1-5"], [other("2128", [DOC + "::k"])], files_unreadable={DOC: "the file is not at the base"}))
        self.assertEqual(len(bad), 1)
        self.assertIn("not at the base", bad[0]["why"])
        self.assertIn("not checked", bad[0]["why"].lower())
        bad, _ = clash(facts([DOC + ":1-5"], [other("2128", [DOC + ":1-5"])]))      # overlap in a plain case is a plain clash, not an NC
        self.assertNotIn("not checked", bad[0]["why"].lower())

    def test_a_whole_file_row_clashes_with_every_row_on_it(self):
        busy = [other("2128", [DOC + ":1-5"]), other("2130", [DOC + "::k"]), other("2131", [SWEEP])]
        bad, r = clash(facts([DOC], busy))
        self.assertEqual(len(bad), 1)
        self.assertIn("2128", bad[0]["why"])
        self.assertIn("2130", bad[0]["why"])
        self.assertNotIn("2131", bad[0]["why"])
        bad, _ = clash(facts([DOC + ":1-5"], [other("2128", [DOC]), other("2130", [DOC])]))      # and the other way round
        self.assertIn("2128", bad[0]["why"])
        self.assertIn("2130", bad[0]["why"])

    def test_hostile_line_inputs_are_a_clash_never_a_pass(self):
        hostile = ["", None, DOC + ":9-3", DOC + ":-5", DOC + ":99999999999999999999-999999999999999999999", DOC + ":abc", DOC + ":1-5\r\n", DOC + ":1-5\r", 7,
                   DOC + ":1-5:1-5", DOC + ":0-3", DOC + ":" + "9" * 5000, DOC + ":\x00\x1b[31m1-5"]
        for h in hostile:
            for side in (0, 1):
                mine, theirs = ([DOC + ":10-20"], [h]) if side else ([h], [DOC + ":10-20"])
                try:
                    bad, r = clash(facts(mine, [other("2128", theirs)]))
                except Exception as e:      # noqa: BLE001
                    self.fail("crash on %r: %r" % (h, e))
                self.assertEqual(len(bad), 1, h)
                self.assertEqual(r["result"], "fail", h)
                self.assertIn("not checked", bad[0]["why"].lower(), h)
                self.assertNotIn("\x1b", bad[0]["why"])
                self.assertNotIn("\x00", bad[0]["why"])
                self.assertNotIn("\r", bad[0]["why"])
                self.assertLess(len(bad[0]["why"]), 600, h)
        bad, _ = clash(facts([DOC + ":10-20", DOC + ":10-20"], [other("2128", [DOC + ":30-31", DOC + ":30-31"])]))      # duplicate ranges are fine
        self.assertEqual(bad, [])

    def test_the_0643_case_disjoint_keys_do_not_clash(self):
        mine = [DOC + "::stage-1", SWEEP + "::alpha", TRANS + "::T05"]
        theirs = [DOC + "::stage-2", SWEEP + "::beta", TRANS + "::T06"]
        bad, r = clash(facts(mine, [other("2128", theirs)]))
        self.assertEqual(bad, [])
        body = lambda keys: "Files:\n" + "".join("- `%s`\n" % k for k in keys)      # noqa: E731
        busy = entry_facts.busy_facts([("2128", 3)], {"2128": body(theirs)}, "2129")
        bad, r = clash(facts(entry_facts.files_scoped(body(mine))[0], busy))      # the 06:43 shape from the bodies
        self.assertEqual(bad, [])
        bad, r = clash(facts(mine, [other("2128", list(mine))]))
        self.assertEqual(len(bad), 1)
        for p in (DOC, SWEEP, TRANS):
            self.assertIn(p, bad[0]["why"])
        self.assertEqual(r["reason"], "clash")

    def test_the_files_line_ranges_reach_the_facts(self):
        body = "Files: `%s:10-20`, `%s::alpha`, `engine/x.py`\n" % (DOC, SWEEP)
        specs, why = entry_facts.files_scoped(body)
        self.assertIsNone(why)
        self.assertEqual(specs, sorted([DOC + ":10-20", SWEEP + "::alpha", "engine/x.py"]))
        self.assertEqual(entry_facts.files_scoped("Edits `a/b.py` here")[0], ["a/b.py"])      # no scope: the whole file
        busy = entry_facts.busy_facts([("2128", 3)], {"2128": body}, "2129")
        self.assertEqual(busy[0]["files"], sorted([DOC + ":10-20", SWEEP + "::alpha", "engine/x.py"]))


if __name__ == "__main__":
    unittest.main()
