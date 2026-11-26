"""Helpers for the XState machine tests: ONE shared XEngine (one Node process), and a ticket driver like helpers_engine.T but always on XState."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost.common import Rejected  # noqa: E402
from bifrost.xengine import XEngine, view  # noqa: E402

XE = XEngine()
REQ = list(XE.config["required_checks"])
POINTS = ["AP1", "AP2"]
H1, H2, H3 = "a" * 40, "b" * 40, "c" * 40


class XT:
    """A ticket under test on the XState machine. `do` applies an accepted event; `refused` returns the reason (state untouched) or None."""

    def __init__(self, stage=None, engine=None, **kw):
        self.E = engine or XE
        self._st, self.ts, self.log = None, 1_700_000_000, []
        self.do("Head", {"kind": "CREATED", "hash": "v1", "points": list(POINTS), "author_actor": "pm-1"})
        if stage is not None:
            self.reach(stage, **kw)

    def do(self, by, ev):
        self.ts += 60
        self._st = self.E.decide(self._st, by, ev, self.ts)
        self.log.append((by, ev, self.ts))
        return self.s

    def refused(self, by, ev):
        before, ts0 = json.dumps(self._st, sort_keys=True), self.ts
        try:
            self.do(by, ev)
        except Rejected as r:
            assert json.dumps(self._st, sort_keys=True) == before, "a refused event changed the stored state"
            self.ts = ts0
            return r.reason
        return None

    @property
    def s(self):
        return view(self._st)

    @property
    def stage(self):
        return self.s["stage"]

    @property
    def regions(self):
        return self._st["value"]

    def green(self, head, names=None):
        for n in names or REQ:
            self.do("CI", {"kind": "CHECK_GREEN", "name": n, "head": head})

    def reach(self, stage, parts=None, size=100, head=H1):
        if stage >= 1:
            self.do("FDE", {"kind": "REVIEW_APPROVE", "hash": self.s["body_hash"], "actor": "fde-2", "lint_ok": True})
            self.do("Product Manager", {"kind": "READY_SIGNED", "hash": self.s["body_hash"]})
        if stage >= 2:
            self.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": self.s["body_hash"]})
        if stage >= 3:
            if parts:
                self.do("Head", {"kind": "PARTS_SET", "x": parts[0], "y": parts[1], "follow_up_id": "T-next"})
            self.do("CI", {"kind": "PR_OPENED", "pr": 2100, "head": head, "size": size})
            self.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
            self.do("CI", {"kind": "CI_SCAN_GREEN", "head": head})
        if stage >= 4:
            self.green(head)
        if stage >= 5:
            self.do("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "reader-1", "points": list(POINTS)})
        if stage >= 6:
            self.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": head})
            self.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        if stage >= 7:
            self.do("Head", {"kind": "MERGED", "head": head, "merge_sha": "m" * 40})
        if stage >= 8:
            self.do("Product Manager", {"kind": "DONE_CHECK", "head8": head[:8], "acceptance_verified_sha": "m" * 40})
            self.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"})
            self.do("Head", {"kind": "TAG_CHECK", "passed": True})
        return self
