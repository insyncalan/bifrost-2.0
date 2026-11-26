"""X.4 spike (Romanoff): persisted snapshots of a PARALLEL machine. Random event walks on 300 tickets; after EVERY event the stored snapshot is
JSON text, reloaded and used for the next event (what the database does). Checked each step: the snapshot survives a JSON round trip unchanged,
the nine regions agree with the derived stage, a refused event leaves the stored bytes identical, and a walk replayed from event 0 reaches the same bytes."""
import json
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost.common import Rejected  # noqa: E402
from xhelpers import XE, REQ, POINTS, H1, H2, H3  # noqa: E402

REACHED = {"LINT": 1, "BUILDER": 2, "CI_SCAN": 3, "PT_MAP_CI": 4, "READ": 5, "DERIVED_5": 6, "MERGE_ARGOS": 7, "DONE": 8, "TAG": 8}


def pick(rng, st):
    c = st["context"] if st else {}
    head = (c.get("pr") or {}).get("head", H1)
    h = rng.choice([head, head, H2, H3])
    menu = [("Head", {"kind": "CREATED", "hash": "v1", "points": list(POINTS), "author_actor": "pm"}),
            ("FDE", {"kind": "REVIEW_APPROVE", "hash": c.get("body_hash", "v1"), "actor": rng.choice(["a", "b"]), "lint_ok": True}),
            ("Product Manager", {"kind": "READY_SIGNED", "hash": c.get("body_hash", "v1")}),
            ("Head", {"kind": "BUILDER_ASSIGNED", "builder": "x", "points_hash": c.get("body_hash", "v1")}),
            ("CI", {"kind": "PR_OPENED", "pr": 1, "head": h, "size": 100}),
            ("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}}),
            ("CI", {"kind": "CI_SCAN_GREEN", "head": h}),
            ("CI", {"kind": "CHECK_GREEN", "name": rng.choice(REQ), "head": h}),
            ("CI", {"kind": "CHECK_RED", "name": rng.choice(REQ), "head": h}),
            ("FDE", {"kind": "READ_APPROVE", "head": h, "actor": rng.choice(["r1", "r2"]), "points": list(POINTS)}),
            ("CI", {"kind": "NEW_COMMIT", "head": h, "pure_merge_of_main": rng.random() < .3}),
            ("CI", {"kind": "MERGE_STATE", "state": rng.choice(["clean", "dirty"])}),
            ("Head", {"kind": "MERGED", "head": h, "merge_sha": "m" * 40}),
            ("Product Manager", {"kind": "DONE_CHECK", "head8": h[:8], "acceptance_verified_sha": "m" * 40}),
            ("Head", {"kind": "PR_REVERTED"}), ("CI", {"kind": "PR_CLOSED_UNMERGED"}),
            ("FDE", {"kind": "BODY_EDITED", "hash": "v%d" % rng.randint(2, 9), "points": list(POINTS)}),
            ("FDE", {"kind": "SCOPE_CHANGE"}), ("Human", {"kind": "SCOPE_CHANGE"})]
    return rng.choice(menu)


class Spike(unittest.TestCase):
    def test_random_walks_survive_json_storage_and_replay(self):
        accepted = refused = 0
        for seed in range(300):
            rng = random.Random(seed)
            st, ts, log = None, 1_700_000_000, []
            for _ in range(40):
                by, ev = pick(rng, st) if st else ("Head", {"kind": "CREATED", "hash": "v1", "points": list(POINTS), "author_actor": "pm"})
                ts += 60
                before = json.dumps(st, sort_keys=True)
                try:
                    new = XE.decide(st, by, ev, ts)
                except Rejected:
                    refused += 1
                    self.assertEqual(json.dumps(st, sort_keys=True), before)
                    continue
                accepted += 1
                stored = json.dumps(new, sort_keys=True)
                st = json.loads(stored)                                              # the database round trip
                self.assertEqual(json.dumps(st, sort_keys=True), stored)
                stage = st["context"]["stage"]
                approved = sorted(g for g, v in st["value"].items() if v == "approved")
                self.assertEqual(approved, sorted(g for g, n in REACHED.items() if stage >= n), f"seed {seed}: regions vs stage {stage}")
                self.assertEqual(XE.derive(st)[0], stage)
                log.append((by, ev, ts))
            r = None
            for by, ev, t in log:
                r = XE.decide(json.loads(json.dumps(r)) if r else None, by, ev, t)
            self.assertEqual(json.dumps(r, sort_keys=True), json.dumps(st, sort_keys=True), f"seed {seed}: replay differs")
        self.assertGreater(accepted, 1500)
        self.assertGreater(refused, 500)


if __name__ == "__main__":
    unittest.main()
