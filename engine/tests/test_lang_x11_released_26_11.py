"""26-11, Lang: the X.11 gap test (Wanda approved 26-11 07:24, WO-M22686-lang). Route walk level (xstate/routes.mjs); scratch only, writes
nothing into the tree (the probe module goes to a temp folder).

Gap (leads/Lang-tick-X.11-6b2bbf9-26-11.md :41; leads/Lang-tick-skeptic-6b2bbf9-26-11.md X.11 F2): routes.mjs:42 keys each state on
`!!c.tag`, not on tag.verified. A Released row with its label withheld (stage 7, tag.verified null) and the same row after a passed TAG_CHECK
(stage 7, tag.verified true, blocked_by null) get ONE key, so the walk keeps the first (withheld) and never visits the second. The dead-end
test (test_routes_diagram_x6_x9.py:29) is then blind at a fully Released row.

Box (docs/bifrost-2.0-build-plan-24-11.md:188, X.11): "route tests: every stage id 0 to 7 reachable, no dead ends, id 8 absent"; X.6 (:181):
"every stage reachable, no dead ends".

How: the test runs routes.mjs ITSELF (its own menu, key and walk), from a copy in a temp folder whose two imports are pointed back at the tree,
with a probe appended that reads the walk's `paths` and the walk's `key`.
R1: the walk reaches a Released row with its label withheld (stage 7, blocked_by "label withheld ...").
R2: the walk reaches a Released row with its label shown (stage 7, tag.verified true, not wrong, blocked_by null).
R3: from a withheld Released row in the walk, the menu's own TAG_CHECK (passed) gives a row with its label shown, and the walk's key tells the
    two apart.
Expected on b4a66b6: R1 green, R2 and R3 RED (the finding). Under a fixed key (routes.mjs:42 with `c.tag && c.tag.verified` beside `!!c.tag`):
all green. Reverting that fix is the mutant this file kills.

QUESTION FOR THE HEAD (does not change this test): the box words "no dead ends" do not say the walk must tell the two Released rows apart.
If the Head rules that a state key on `!!c.tag` is enough for X.6/X.11, R2 and R3 are a wish, not a box failure."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
XS = ROOT / "xstate"

PROBE = r"""
;{
  const c7 = paths.map((p) => p.state.context).filter((c) => c.stage === 7);
  const shownRow = (c) => !!c.tag && c.tag.verified === true && !c.tag.wrong && c.blocked_by === null;
  const withheld = paths.filter((p) => p.state.context.stage === 7 && !shownRow(p.state.context));
  let pair = null;
  for (const p of withheld) {
    const e = menu(p.state).find((x) => x.kind === "TAG_CHECK");
    let r;
    try { r = built.decide(p.state.context, e._by, e, e._ts); } catch { continue; }
    if (!r || !r.ctx || r.refusal) continue;
    if (r.ctx.stage === 7 && shownRow(r.ctx)) {
      pair = { before_blocked: p.state.context.blocked_by, after_blocked: r.ctx.blocked_by, key_withheld: key(p.state), key_shown: key({ context: r.ctx }) };
      break;
    }
  }
  console.log(JSON.stringify({
    probe: true,
    stage7: c7.length,
    shown: c7.filter(shownRow).length,
    withheld: c7.filter((c) => typeof c.blocked_by === "string" && c.blocked_by.startsWith("label withheld")).length,
    pair,
  }));
}
"""


def walk():
    src = (XS / "routes.mjs").read_text()
    res = subprocess.run(["node", "--input-type=module", "-e", "console.log(import.meta.resolve('xstate/graph'))"], cwd=XS, capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr[-800:]
    graph = res.stdout.strip()
    for old in ('"xstate/graph"', '"./machine.mjs"'):
        assert src.count(old) == 1, f"routes.mjs import {old} not found once"
    src = src.replace('"xstate/graph"', json.dumps(graph)).replace('"./machine.mjs"', json.dumps((XS / "machine.mjs").as_uri()))
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "routes_probe.mjs"
        f.write_text(src + PROBE)
        p = subprocess.run(["node", str(f)], cwd=XS, capture_output=True, text=True, timeout=600)
    assert p.returncode == 0, p.stderr[-800:]
    lines = [json.loads(x) for x in p.stdout.splitlines() if x.startswith("{")]
    routes, probe = lines[0], lines[-1]
    assert probe.get("probe") is True, p.stdout[-800:]
    return routes, probe


class ReleasedLabel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.routes, cls.p = walk()

    def test_r0_the_walk_is_the_routes_walk(self):
        self.assertEqual(self.routes["stages_reached"], [0, 1, 2, 3, 4, 5, 6, 7])

    def test_r1_the_walk_reaches_a_released_row_with_its_label_withheld(self):
        self.assertGreater(self.p["withheld"], 0, self.p)

    def test_r2_the_walk_reaches_a_released_row_with_its_label_shown(self):
        self.assertGreater(self.p["shown"], 0, f"no stage 7 state in the walk has tag.verified true and blocked_by null: {self.p}")

    def test_r3_the_walk_key_tells_a_shown_released_row_from_a_withheld_one(self):
        pair = self.p["pair"]
        self.assertIsNotNone(pair, f"no withheld Released row in the walk takes the menu's TAG_CHECK to a shown one: {self.p}")
        self.assertTrue(pair["before_blocked"].startswith("label withheld"), pair)
        self.assertIsNone(pair["after_blocked"], pair)
        self.assertNotEqual(pair["key_withheld"], pair["key_shown"], f"routes.mjs key gives one state for both: {pair['key_shown']}")


if __name__ == "__main__":
    unittest.main()
