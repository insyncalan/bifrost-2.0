"""X.6: route test over the machine with xstate/graph (every stage reachable, no dead ends). X.9: the diagram is generated from the same machine, its voids from runs of it."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import diagram, rulesets  # noqa: E402
from test_diagram_landings_25_11 import landings, rows, sends  # noqa: E402


def node(script, timeout=300):
    p = subprocess.run(["node", script], cwd=ROOT / "xstate", capture_output=True, text=True, timeout=timeout)
    assert p.returncode == 0, p.stderr[-800:]
    return p.stdout


class Routes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = json.loads(node("routes.mjs"))

    def test_every_stage_is_reachable(self):
        self.assertEqual(self.r["stages_reached"], [0, 1, 2, 3, 4, 5, 6, 7])      # eight stages, no hole (24-11: old 5 and 6 folded, then renumbered)

    def test_no_state_is_a_dead_end(self):
        self.assertEqual(self.r["dead_ends"], [])

    def test_the_shortest_route_to_released_goes_through_every_gate_in_order(self):
        steps = [s for s in self.r["shortest"]["7"] if s != "undefined"]
        order = ["CREATED", "REVIEW_APPROVE", "READY_SIGNED", "BUILDER_ASSIGNED", "PR_OPENED", "CI_SCAN_GREEN", "READ_APPROVE", "MERGED", "DONE_CHECK"]
        at = [steps.index(k) for k in order]
        self.assertEqual(at, sorted(at), steps)

    def test_the_graph_is_big_enough_to_mean_something(self):
        self.assertGreater(self.r["states"], 1000)


class Diagram(unittest.TestCase):
    def test_the_machine_diagram_has_the_states_and_gates_of_the_ruleset_diagram_and_its_own_voids(self):
        # Jarvis 25-11 13:02 (M21055 (4), Cap's F2): the voids are the machine's landings; each of them by a run: test_diagram_landings_25_11.py
        head = lambda text: [x for x in text.splitlines() if "void" not in x and "%%" not in x]  # noqa: E731
        drawn = node("diagram.mjs")
        self.assertEqual(sorted(head(drawn)), sorted(head(diagram.mermaid())))
        self.assertEqual(len(head(drawn)), 16)
        straight = [x for x in drawn.splitlines() if " void by " in x and " on a row " not in x]
        self.assertEqual(sorted(straight), sorted(f"    S{a} --> S{b}: void by {n} [{'/'.join(g)}]{'' if words == n else ' from ' + words}" for stage, row, t in rows() if row is None for words, by, e in sends(t) for a, b, n, g in landings(t, by, e) or []))

    def test_every_void_line_of_every_file_is_drawn_from_the_machine(self):
        drawn = node("diagram.mjs")
        n, never = 0, []
        for g, rs in rulesets.load_all().items():
            for v in rs["voided_by"]:
                if f"    %% no run fires: {v['event']} [{g}]\n" in drawn:
                    never.append((v["event"], g))
                else:
                    self.assertRegex(drawn, rf"(?m)^    S\d --> S\d: void by {v['event']} \[(?:[A-Z_]+/)*{g}(?:/[A-Z_]+)*\]")
                n += 1
        self.assertEqual(n, 47)                                                               # moved with A19 (Wanda 26-11 06:22): 44 -> 43; moved with 2.10 (Jarvis 26-11 08:38, WO-M22793): 43 -> 47 (+4 "stays" lines of DONE and TAG)
        self.assertEqual(never, [])                                                           # moved with A19 (Wanda 26-11 06:22): was [("NAMED_TEST_FLAKY", "CI_SCAN")] (ruling 12: it blocks its point, nothing is voided; the file says so now)


if __name__ == "__main__":
    unittest.main()
