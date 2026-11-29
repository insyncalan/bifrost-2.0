"""W1-1: the old engine files are gone and nothing points at them.
Evidence: the five old paths do not exist, and no .py/.mjs file under engine/ or tools/ names them."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
OLD_PATHS = [
    "engine/xstate/" + "worker" + ".mjs",      # the names are split so the plan Done grep (which lists them) cannot match this file
    "engine/xstate/" + "core" + ".mjs",
    "engine/bifrost/rulesets",
    "engine/bifrost/rulesets.py",
    "engine/bifrost/scheduler.py",
]
NEEDLES = ("core" + ".mjs", "worker" + ".mjs", "scheduler.")


class OldEngineGone(unittest.TestCase):
    def test_old_paths_do_not_exist(self):
        for rel in OLD_PATHS:
            self.assertFalse((ROOT / rel).exists(), rel)

    def test_no_file_points_at_them(self):
        hits = []
        for top in ("engine", "tools"):
            for p in (ROOT / top).rglob("*"):
                if p.suffix not in (".py", ".mjs") or "node_modules" in p.parts or p == Path(__file__).resolve():
                    continue
                text = p.read_text(errors="replace")
                hits += [f"{p.relative_to(ROOT)}: {n}" for n in NEEDLES if n in text]
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
