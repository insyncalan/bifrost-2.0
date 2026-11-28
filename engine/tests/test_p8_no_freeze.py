"""P8-03 'no freeze', 28-11. Plan text: docs/implementation-plan.md P8-03 is "no freeze." There is no Done criterion on the row, so the meaning pinned here
is a reading of that text: a cut never pauses or locks merges, and merges that arrive after the tagged sha do not change the plan.
The design says it at docs/Bifrost 2.0 Framework Design.md:232: "**No freeze.** No Tests run on every push to main (Alan 26-11). The cut picks the newest main sha that went green in a
**Mergify combined run** (Mergify merges exactly the sha it tested). That run is the release run: no cut branch, no second run, no candidate tags." (Design:232)
  1. cut_plan.make_plan: the plan's key set is exact (no freeze/lock/hold-merges key or step), and merges or newer main shas that arrive after the
     tagged sha leave the plan as it was (the only difference is that a late merge row is listed in stays_5, as the plan already does for it).
  2. cut_live.live_cut sends only operations of an explicit allow list (a recording stub sees every call); none is a merge-pause or freeze operation.
  3. no file under engine/release contains the word freeze, frozen or lock (word boundary; block, blocked, blocks, frozenset are not matches).
test_8 is a WORDING GUARD: it greps the release source for the words freeze, frozen and lock, so it pins wording, not behaviour; the behaviour is pinned by tests 1, 5 and 6.
LIMIT: this is my reading of the plan text; unit tests on plain-data snapshots and a recording stub request; not a live cut. cut_plan and cut_live have no
hook for pausing merges, so nothing here calls one: the tests only prove nothing in the cut sends or names such an operation.
Run: cd engine && python3 -m unittest tests.test_p8_no_freeze"""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "release"))
sys.path.insert(0, str(ROOT / "tower"))
import cut_live  # noqa: E402
import cut_plan  # noqa: E402

NOON = "2026-11-27T12:00:00+04:00"
LEADS = ("lead-a", "lead-b")
TAGGED = "s1"
PLAN_KEYS_CUT = ["already_released", "cut", "dubai_time", "held", "mac_ticket", "mode", "ready_gate", "reason", "released", "sha", "stays_5", "steps", "tag", "user_visible"]
PLAN_KEYS_NO_CUT = [k for k in PLAN_KEYS_CUT if k != "ready_gate"]
ALLOWED_OPS = ["commit.get", "git.ref.create", "run.list", "run.artifact.download", "release.create_draft", "release.asset_upload", "release.publish"]
FORBIDDEN = re.compile(r"\b(freeze|freezes|freezing|frozen|lock|locks|locked|locking|unlock)\b", re.IGNORECASE)


def merge(n, sha=None):
    return {"row": "r%d" % n, "pr": n, "merge_sha": sha or "m%d" % n, "files": ["src/clark/app.py"]}


def snapshot(n=5, late=0, newer_main=()):
    main = list(newer_main) + [{"sha": TAGGED, "mergify": "success"}]
    merges = [merge(i) for i in range(n)] + [merge(100 + i, "late%d" % i) for i in range(late)]
    return {"last_release": {"tag": "v1.0.0", "sha": "old"}, "next_tag": "v1.0.1", "merges": merges, "main": main,
            "mac": {"runner": "on", "build": "ok"},
            "ready": [{"lead": l, "sha": c["sha"], "evidence": "ran the suite on the sha", "ready": True} for c in main for l in LEADS], "epics": []}


def ancestor(a, b):
    """m* shas and the tagged sha are on main and at or before the tag; late* shas are not on main before the tag; newer* shas are on main (b is the main ref) but after the tag."""
    if a.startswith("late"):
        return False
    return not (a.startswith("newer") and b == TAGGED)


def plan_of(snap, cut_now=False):
    return cut_plan.make_plan(snap, NOON, cut_now, ancestor)


class PlanNoFreeze(unittest.TestCase):
    def test_1_plan_key_set_is_exact_for_a_cut_and_for_no_cut(self):
        cut, no_cut = plan_of(snapshot(5)), plan_of(snapshot(2))
        self.assertEqual((cut["cut"], no_cut["cut"]), (True, False))
        self.assertEqual(sorted(cut), PLAN_KEYS_CUT)
        self.assertEqual(sorted(no_cut), PLAN_KEYS_NO_CUT)
        self.assertEqual(sorted(cut["steps"]), ["publish"])

    def test_2_merges_after_the_tagged_sha_change_nothing_but_their_own_stays_5_listing(self):
        base = plan_of(snapshot(5))
        late = plan_of(snapshot(5, late=3))
        self.assertEqual(base["stays_5"], [])
        self.assertEqual(late["stays_5"], ["r100", "r101", "r102"])
        for k in PLAN_KEYS_CUT:
            if k != "stays_5":
                self.assertEqual(late[k], base[k], k)
        self.assertEqual((late["sha"], late["released"], late["user_visible"], late["cut"]), (TAGGED, ["r0", "r1", "r2", "r3", "r4"], 5, True))

    def test_3_late_merges_cannot_turn_a_no_cut_into_a_cut_or_move_the_sha(self):
        four = plan_of(snapshot(4, late=10))
        self.assertEqual((four["cut"], four["user_visible"], four["sha"], four["stays_5"]), (False, 4, None, []))
        self.assertEqual(sorted(four), PLAN_KEYS_NO_CUT)

    def test_4_newer_main_shas_without_a_green_run_leave_the_plan_exactly_as_it_was(self):
        base = plan_of(snapshot(5))
        for value in ("pending", "failure", None):
            newer = [{"sha": "newer1", "mergify": value}, {"sha": "newer2", "mergify": value}]
            snap = snapshot(5, newer_main=newer)
            snap["ready"] = snapshot(5)["ready"]
            self.assertEqual(plan_of(snap), base, value)


class Recording:
    """a request(op, payload, target) that records every op and answers like the consumer; an unknown op also answers done, so a forbidden op would run and be seen."""
    def __init__(self, assets):
        self.ops, self.assets = [], assets

    def __call__(self, op, payload, target=""):
        self.ops.append(op)
        if op == "commit.get":
            return {"status": "failed", "detail": {"error": "HTTP 404 Not Found", "kind": "not_found"}}
        if op == "run.list":
            return {"status": "done", "detail": {"runs": [{"id": 11, "name": "Release build", "head_branch": "v1.0.1", "status": "completed", "conclusion": "success"}]}}
        if op == "run.artifact.download":
            Path(payload["dest_dir"], "clark-1.0.1-mac.zip").write_bytes(b"PK-zip")
            return {"status": "done", "detail": {"files": [{"name": "clark-1.0.1-mac.zip"}], "run_id": payload["run_id"]}}
        if op == "release.create_draft":
            return {"status": "done", "detail": {"release_id": 7, "tag": payload["tag"], "draft": True, "prerelease": False, "url": "u"}}
        if op == "release.asset_upload":
            return {"status": "done", "detail": {"asset_id": 1, "name": payload["name"], "size": 6, "sha256": "0" * 64}}
        return {"status": "done", "detail": {}}


def live(publish, snap):
    with tempfile.TemporaryDirectory() as d:
        notes = os.path.join(d, "notes.md")
        Path(notes).write_text("notes\n")
        rec = Recording(d)
        res = cut_live.live_cut(rec, snap, d, NOON, publish=publish, assets_dir=d, notes_file=notes, by="t", check=lambda tag: (0, "ok"), is_ancestor=ancestor)
    return rec.ops, res


class LiveNoFreeze(unittest.TestCase):
    def test_5_a_full_cut_sends_exactly_the_allowed_operations_in_order(self):
        ops, res = live(True, snapshot(5, late=2))
        self.assertTrue(res["published"])
        self.assertEqual(ops, ALLOWED_OPS)
        self.assertEqual(len(ALLOWED_OPS), 7)

    def test_6_a_cut_that_stops_before_publish_and_a_no_cut_send_only_allowed_operations(self):
        ops, res = live(False, snapshot(5))
        self.assertEqual(ops, ALLOWED_OPS[:-1])
        none_ops, none_res = live(True, snapshot(2))
        self.assertEqual((none_ops, none_res["plan"]["cut"]), ([], False))
        self.assertTrue(set(ops + none_ops) <= set(ALLOWED_OPS))


class SourceNoFreeze(unittest.TestCase):
    def test_7_the_word_pattern_hits_freeze_and_lock_and_misses_block_clock_frozenset(self):
        for hit in ("freeze", "Freeze the merges", "a lock on main", "frozen", "unlock", "locked"):
            self.assertTrue(FORBIDDEN.search(hit), hit)
        for miss in ("block", "blocked", "blocks", "clock", "frozenset", "unblock", "deadlock"):
            self.assertIsNone(FORBIDDEN.search(miss), miss)

    def test_8_no_file_under_engine_release_has_the_word_freeze_frozen_or_lock(self):
        """A wording guard: pins the words in the release source, not what the code does."""
        files = sorted(p for p in (ROOT / "release").rglob("*") if p.is_file() and "__pycache__" not in p.parts)
        self.assertEqual(sorted(p.name for p in files), ["check_release_assets.py", "cut_dry_run.py", "cut_live.py", "cut_plan.py", "cut_ready.py", "cut_run.py",
                                                         "cut_scheduled.py", "cut_snapshot.py", "dume_steps.py", "nightly_handover.py", "test_release_assets.py"])
        hits = [(p.name, n, m.group(0)) for p in files for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) for m in FORBIDDEN.finditer(line)]
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
