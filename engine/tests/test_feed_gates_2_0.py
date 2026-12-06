"""Row 2120: the ticket page gates of tower-ref/bifrost_feed.py are the 15 Bifrost 2.0 gates (stages 1 to 6, no Argos), the state of each comes from the ledger row's live_gates
and is pass, fail or not checked (an unread gate is never pass). Labels as approved in ticket comment 06-12 20:08. The feed is a script (it runs on import), so only its GATES table and the
pure gate functions are cut out of the source and run; no KV, no GitHub, no tower file is touched."""
import ast
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
SRC = os.path.join(ROOT, "tower-ref", "bifrost_feed.py")
NC = "not checked"
LABELS = {
    1: ["Ticket passes the ready lint", "Review stamp is current", "No file clash with open work"],
    2: ["Branch row-N exists", "PR names the row and who built it", "Scan passed"],
    3: ["Engine job passed", "Closes guard passed", "Point map passed", "Test-exists check passed", "Release label check passed"],
    4: ["READ APPROVE on this exact head", "Merge state is clean"],
    5: ["Done-check approved by Romanoff"],
    6: ["Release tag is on it"],
}
OLD_NAMES = ("Ticket review", "Not started", "Building", "PR open", "In reads", "Reads passed", "Merge ready", "Argos", "ticket-lint + dev lead", "ci_scan before PR", "report-only")


def load():
    src = open(SRC).read()
    want_fn = {"gate_state", "row_live_gates", "gates_shown"}
    want_as = {"GATES", "GATE_WORDS", "OLD_TO_20"}
    parts = []
    for n in ast.parse(src).body:
        if isinstance(n, ast.FunctionDef) and n.name in want_fn:
            parts.append(ast.get_source_segment(src, n))
        elif isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in want_as for t in n.targets):
            parts.append(ast.get_source_segment(src, n))
    ns = {"NC": NC}
    exec("\n".join(parts), ns)
    return ns


class FeedGates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ns = load()
        cls.G = cls.ns["GATES"]

    def test_the_feed_lists_exactly_the_bifrost_2_0_gates_and_no_argos(self):
        want = [(st, lab) for st in sorted(LABELS) for lab in LABELS[st]]
        self.assertEqual(len(self.G), 15)
        self.assertEqual([(g[2], g[1]) for g in self.G], want)
        self.assertEqual(len({g[0] for g in self.G}), 15)
        self.assertEqual([g for g in self.G if "argos" in (g[0] + g[1]).lower()], [])
        self.assertNotIn("argos", open(SRC).read().split("GATES = [")[1].split("]\n")[0].lower())

    def test_each_gate_sits_on_its_own_2_0_stage(self):
        for gid, label, st in self.G:
            self.assertIn(st, (1, 2, 3, 4, 5, 6), gid)
        counts = {s: sum(1 for g in self.G if g[2] == s) for s in range(0, 9)}
        self.assertEqual(counts, {0: 0, 1: 3, 2: 3, 3: 5, 4: 2, 5: 1, 6: 1, 7: 0, 8: 0})

    def test_a_row_at_stage_3_shows_the_gates_of_stages_1_to_3(self):
        row = {"live_gates": {"at": 1765000000, "gates": {"ci_scan": "pass", "ci": "fail", "pointmap": "pass", "lint": "pass"}}}
        states, at = self.ns["row_live_gates"](row)
        shown = self.ns["gates_shown"](3, states, at)
        self.assertEqual(len(shown), 11)
        self.assertEqual({s["stage"] for s in shown}, {1, 2, 3})
        for s in shown:
            self.assertIn(s["word"], ("Pass", "Fail", "Not checked"))
            self.assertIn("at", s)
            if s["state"] != NC:
                self.assertEqual(s["at"], 1765000000)     # the engine's time
        by = {s["id"]: s for s in shown}
        self.assertEqual((by["ci_scan"]["word"], by["ci"]["word"], by["lint"]["word"]), ("Pass", "Fail", "Pass"))
        self.assertEqual(len(self.ns["gates_shown"](4, states, at)), 13)
        self.assertEqual(self.ns["gates_shown"](0, states, at), [])

    def test_an_unread_gate_says_not_checked(self):
        row = {"live_gates": {"at": 1765000000, "gates": {"ci": "pass", "read": "wait", "merge": "legacy", "pointmap": True, "ci_scan": None}}}
        states, at = self.ns["row_live_gates"](row)
        self.assertEqual(states["ci"], "pass")
        for gid in ("read", "merge", "pointmap", "ci_scan", "lint", "closes"):
            self.assertEqual(states[gid], NC, gid)
        self.assertEqual([k for k, v in states.items() if v == "pass"], ["ci"])
        for bad in (None, {}, {"live_gates": None}, {"live_gates": "x"}, {"live_gates": {"gates": "x"}}):
            st, a = self.ns["row_live_gates"](bad)
            self.assertEqual(set(st.values()), {NC}, bad)
            self.assertEqual(len(st), 15)
            self.assertIsNone(a)
        for s in self.ns["gates_shown"](6, states, at):
            if s["id"] != "ci":
                self.assertEqual((s["word"], s["at"]), ("Not checked", None), s["id"])

    def test_the_page_shows_no_old_stage_number(self):
        text = " | ".join(g[1] for g in self.G)
        for old in OLD_NAMES:
            self.assertNotIn(old.lower(), text.lower(), old)
        self.assertEqual([g for g in self.G if g[2] in (0, 7, 8)], [])
        self.assertEqual(self.ns["OLD_TO_20"], {0: 0, 1: 1, 2: 2, 3: 3, 4: 3, 5: 3, 6: 4, 7: 5, 8: 6})
        self.assertEqual(sorted(self.ns["GATE_WORDS"].values()), ["Fail", "Not checked", "Pass"])
        self.assertIsNone(re.search(r"stage [78]\b", text.lower()))

    def test_a_stage_outside_the_old_map_shows_no_gates(self):
        old = self.ns["OLD_TO_20"]
        for bad in (-1, 9, 99, None, "3"):
            self.assertEqual(self.ns["gates_shown"](old.get(bad, -1), {}, None), [], bad)
        self.assertIn("OLD_TO_20.get(stage, -1)", open(SRC).read())
        self.assertNotIn("OLD_TO_20[", open(SRC).read())


if __name__ == "__main__":
    unittest.main()
