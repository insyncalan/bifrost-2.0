"""25-11 14:18, the Head (M21145 (b); Cap's gap test): a key of a gate file that nothing reads (a typo: required_check) is refused by validate() and by the machine, it was accepted and ignored. READING: also inside loop, voided_by, not_voided_by, entry_refusals and size_band; the three notes of BUILDER.json are keys of their own.
LIMIT: a key that is known but stands in a file where nothing reads it (timers in READ.json) is not refused."""
import copy
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import rulesets  # noqa: E402
from bifrost.xengine import XEngine  # noqa: E402

FILES = rulesets.load_all()
PLACES = ("loop", "voided_by", "not_voided_by", "entry_refusals", "size_band")


def put(body, place, key):
    body = copy.deepcopy(body)
    target = body if place is None else body[place] if isinstance(body[place], dict) else body[place][-1]
    target[key] = ["x"]
    return body


class Unknown(unittest.TestCase):
    def machine(self, body):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d)
        for f in rulesets.RULESETS.glob("*.json"):
            shutil.copy(f, d / f.name)
        (d / f"{body['gate']}.json").write_text(json.dumps(body))
        try:
            e = XEngine(d)
        except RuntimeError as x:
            return str(x)
        self.addCleanup(e.close)
        return ""

    def test_a_typo_is_refused_in_every_file(self):
        for gate, body in FILES.items():
            for key in ("required_check", "Loop", "loop ", "", "comment", "signed_by"):
                self.assertIn(f"unknown key {key!r}: no rule reads it", rulesets.validate(put(body, None, key)), (gate, key))

    def test_inside_the_blocks(self):
        n = 0
        for gate, body in FILES.items():
            for place in PLACES:
                if body.get(place):
                    n += 1
                    self.assertTrue(any("unknown key 'notifys': no rule reads it" in p and p.startswith(place) for p in rulesets.validate(put(body, place, "notifys"))), (gate, place))
        self.assertGreaterEqual(n, 4 * len(PLACES))

    def test_the_machine_does_not_build_on_it(self):
        for gate, place in (("PT_MAP_CI", None), ("READ", "loop"), ("CI_SCAN", "voided_by"), ("TAG", "not_voided_by"), ("DONE", "entry_refusals"), ("PT_MAP_CI", "size_band")):
            self.assertIn(f"{gate}: {(place + ': ') if place else ''}unknown key \"required_check\": no rule reads it", self.machine(put(FILES[gate], place, "required_check")), (gate, place))

    def test_the_shipped_files_are_clean(self):
        for gate, body in FILES.items():
            self.assertEqual(rulesets.validate(body), [], gate)
        self.assertEqual(self.machine(FILES["READ"]), "")

    def test_the_keys_are_the_same_at_both_doors(self):
        text = (rulesets.ROOT / "xstate" / "generate.mjs").read_text(encoding="utf-8")
        start = text.index("export const KEYS = ") + len("export const KEYS = ")
        self.assertEqual({k: sorted(v) for k, v in json.loads(text[start:text.index(";", start)]).items()}, {k: sorted(v) for k, v in rulesets.KEYS.items()})


if __name__ == "__main__":
    unittest.main()
