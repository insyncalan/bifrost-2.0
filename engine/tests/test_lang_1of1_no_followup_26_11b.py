"""PART_FOLLOWUP_MISSING on a 1-of-1 sets no follow_up_missing; a 1-of-1 with follow_up_id "--" is accepted at the door. Co-build test, Lang, head ce7c6a2, 26-11. Author: not the builder.

RULING, quoted verbatim (Romanoff, PM, 26-11 12:07, relayed by Wanda WO-M23386):
"core.mjs:892-893 and :918 stay y>1; a 1-of-1 is whole, no follow-up required; ledger.py:310 y>=1 only checks a named one. Ask: one pin test that PART_FOLLOWUP_MISSING on a 1-of-1 sets no follow_up_missing."

Code pinned (ce7c6a2):
  xstate/core.mjs:892  PARTS_SET: `if (e.y > 1 && !e.follow_up_id) throw new Refused("a partial ticket needs a follow-up ticket id")`
  xstate/core.mjs:893  PARTS_SET: the SAYS rule for a string follow-up id, also only for y > 1
  xstate/core.mjs:918  PART_FOLLOWUP_MISSING: `if (line && s.parts && s.parts.y > 1) s.parts.follow_up_missing = line.blocked_by;`
  xstate/core.mjs:934  MERGED refuses `merge refused: <s.parts.follow_up_missing>`
  bifrost/ledger.py:310 _follow_up_p0: `parts["y"] >= 1 and parts.get("follow_up_id") is not None` (checked before MERGED)

What this file asserts:
  t1 1-of-1 (PARTS_SET x=1 y=1, naming a P0 follow-up F-1 / naming none) ready to merge, then CI PART_FOLLOWUP_MISSING (accepted):
     the stored row and the folded row have no parts.follow_up_missing; the brief's evidence.parts has none; MERGED is accepted, merged [3001].
     (AS BUILT, recorded not asserted: the void line itself is still applied: last_void PART_FOLLOWUP_MISSING and the brief's blocked_by read
     'follow-up ticket missing for part x of y' until the merge; MERGED is not refused by it.)
  t2 control: 1-of-2 naming F-1 (P0), ready, PART_FOLLOWUP_MISSING -> parts.follow_up_missing is the MERGE_ARGOS line; MERGED refused 'merge refused: <line>'.
  t3 control: 1-of-1 naming F-1 labelled ['bug'] (not P0), ready, PART_FOLLOWUP_MISSING -> no follow_up_missing, and MERGED is refused with the
     ledger.py _follow_up_p0 words ('REFUSED: follow-up row F-1 of P0 row R is not P0 (label priority:p0): ...'), not with the follow-up-missing line;
     nothing merged, no event written on R. The two rules do not collide.

RULING, quoted verbatim (Romanoff, PM, 26-11 12:29, relayed by Wanda WO-M23401):
"pin accepted; the :893-alone mutant is NOT equivalent; keep y>1 there: a 1-of-1 PARTS_SET whose follow_up_id has no letter or digit (e.g. '--') is ACCEPTED at the door. Add one case '1-of-1 with follow_up_id "--" is accepted at the door' (it kills that mutant)".

  t4 1-of-1 with follow_up_id "--" is accepted at the door: PARTS_SET x=1 y=1 follow_up_id "--" (no follow-up row exists) is not refused;
     the stored and the folded row hold parts {x: 1, y: 1, follow_up_id: "--", merged: []} with no follow_up_missing (as built).
     (b of test_lang_1of1_no_followup_26_11.py, md5 34ecee40; t1-t3 unchanged.)

The test never calls XE.close() (shared engine of tests/xhelpers.py).
Run: from <tree>/build/tests: python3 -m unittest -v test_lang_1of1_no_followup_26_11b   (BUILD = BIFROST_BUILD, else the folder above tests/)
"""
import os
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
BUILD = Path(os.environ.get("BIFROST_BUILD") or Path(__file__).resolve().parent.parent).resolve()   # default: the folder above tests/ (run_tests.py sets no BIFROST_BUILD)
sys.path[:0] = [str(BUILD / "tests"), str(BUILD)]
from xhelpers import XE  # noqa: E402
from bifrost import db, ledger, readapi  # noqa: E402
from bifrost.xengine import view  # noqa: E402

REQ = ("Tests passed", "bifrost-point-map", "bifrost-closes-guard", "bifrost-test-exists", "nocards")
LATE = "Scan"
POINTS = ["AP1", "AP2"]
T0 = 1_700_000_000
P0 = "priority:p0"
LINE = "follow-up ticket missing for part x of y"      # MERGE_ARGOS.json PART_FOLLOWUP_MISSING blocked_by, as the head renders it
RECORD = [f"BUILD {BUILD}"]


def sha(n):
    return f"{n:08x}" * 5


def tearDownModule():
    for line in RECORD:
        print("RECORD", line)
    # XE is not closed: it is the shared engine of tests/xhelpers.py (a later module of the same run uses it).


class Db:
    def __init__(self):
        self.con, self.n = db.migrate(db.connect()), 0

    def submit(self, t, by, event):
        self.n += 1
        return ledger.submit(self.con, {"ticket": t, "event": event, "signed_by": by, "order_ref": f"o{self.n}", "ts": T0 + 60 * self.n}, XE)

    def send(self, t, by, kind, **kw):
        r = self.submit(t, by, dict(kind=kind, **kw))
        return None if r["status"] == "accepted" else r.get("reason", r["status"])

    def events(self, t):
        return self.con.execute("SELECT COUNT(*) FROM events WHERE ticket = ?", (t,)).fetchone()[0]

    def follow(self, t="F-1", labels=(P0,), release="1.3"):
        """The follow-up ticket: created (stage 0), release 1.3, looked at with `labels`."""
        assert self.send(t, "Head", "CREATED", hash="f1", points=["AP2"], author_actor="pm-1") is None
        assert self.send(t, "Head", "RELEASE_SET", release=release) is None
        assert self.send(t, "CI", "ISSUE_OBSERVED", state="open", seen_ts=T0 + 60 * self.n, labels=list(labels)) is None
        return t


class Row:
    """Row R: created, reviewed, ready, builder assigned, PARTS_SET x of y naming `follow`; ready() opens PR 3001 and gives all merge evidence."""

    def __init__(self, d, y, x=1, follow="F-1", t="R"):
        self.d, self.t, self.pr, self.head = d, t, 3001, sha(1)
        for by, k, kw in (("Head", "CREATED", dict(hash="v1", points=list(POINTS), author_actor="pm-1")), ("FDE", "REVIEW_APPROVE", dict(hash="v1", actor="fde-2", lint_ok=True)),
                          ("Product Manager", "READY_SIGNED", dict(hash="v1")), ("Head", "BUILDER_ASSIGNED", dict(builder="fde-9", points_hash="v1"))):
            assert self.send(by, k, **kw) is None, k
        self.set_reason = self.send("Head", "PARTS_SET", x=x, y=y, follow_up_id=follow)

    def send(self, by, kind, **kw):
        return self.d.send(self.t, by, kind, **kw)

    def ready(self):
        h, k = self.head, dict(pr=self.pr)
        for by, kind, kw in (("CI", "PR_OPENED", dict(pr=self.pr, head=h, size=40)),
                             ("FDE", "MAP_DRAFTED", dict(points={a: "Covered" for a in POINTS}, pr=self.pr, head=h)), ("CI", "CI_SCAN_GREEN", dict(head=h, **k)),
                             *(("CI", "CHECK_GREEN", dict(name=n, head=h, **k)) for n in REQ),
                             ("FDE", "READ_APPROVE", dict(head=h, actor="reader-1", points=list(POINTS), **k)), ("CI", "CHECK_GREEN", dict(name=LATE, head=h, **k)),
                             ("CI", "MERGE_STATE", dict(state="clean", pr=self.pr, head=h))):
            r = self.send(by, kind, **kw)
            assert r is None, (kind, r)
        return self

    def missing(self):
        return self.send("CI", "PART_FOLLOWUP_MISSING")

    def merge(self):
        return self.d.submit(self.t, "Head", dict(kind="MERGED", head=self.head, merge_sha="m" * 40, pr=self.pr))

    def stored(self):
        return view(ledger.load_state(self.d.con, self.t))

    def folded(self):
        return view(ledger.fold_ticket(self.d.con, self.t, XE))

    def brief(self):
        return readapi.ticket(self.d.con, self.t) or {}

    def merged(self):
        p = (self.brief().get("evidence") or {}).get("parts")
        return None if p is None else [m["pr"] for m in p.get("merged", [])]


def row(y, follow="F-1", labels=(P0,)):
    d = Db()
    if follow is not None:
        d.follow(t=follow, labels=labels)
    r = Row(d, y=y, follow=follow)
    assert r.set_reason is None, (f"PARTS_SET 1 of {y} (follow-up {follow!r}) was refused", r.set_reason)
    r.ready()
    assert r.missing() is None, "PART_FOLLOWUP_MISSING was refused"
    return d, r


class OneOfOneNoFollowUpMissing(unittest.TestCase):
    def test_t1_1_of_1_part_followup_missing_sets_no_follow_up_missing(self):
        """RULING Romanoff 12:07: 'a 1-of-1 is whole, no follow-up required': PART_FOLLOWUP_MISSING on a 1-of-1 (naming a P0 follow-up, or none)
        sets no parts.follow_up_missing (stored, folded, brief); MERGED is accepted, merged [3001]."""
        for follow in ("F-1", None):
            with self.subTest(follow=follow):
                d, r = row(1, follow=follow)
                st, fo = r.stored(), r.folded()
                b = r.brief()
                RECORD.append(f"t1 follow {follow!r}: stored parts {st.get('parts')!r}; last_void {(st.get('last_void') or {}).get('event')!r}; brief stage {b.get('stage')!r} blocked_by {b.get('blocked_by')!r}")
                for name, s in (("stored", st), ("folded", fo)):
                    self.assertEqual((s["parts"]["x"], s["parts"]["y"]), (1, 1))
                    self.assertFalse(s["parts"].get("follow_up_missing"), f"{name}: a 1-of-1 got follow_up_missing: {s['parts']!r}")
                self.assertFalse(((b.get("evidence") or {}).get("parts") or {}).get("follow_up_missing"), "brief: a 1-of-1 got follow_up_missing")
                ans = r.merge()
                RECORD.append(f"t1 follow {follow!r}: MERGED answer {ans!r}")
                self.assertEqual((ans["status"], ans.get("reason")), ("accepted", None), f"the 1-of-1 was refused: {ans.get('reason')!r}")
                self.assertEqual(r.merged(), [3001])

    def test_t2_control_1_of_2_part_followup_missing_sets_it(self):
        """Control: 1-of-2 naming F-1 (P0): PART_FOLLOWUP_MISSING sets parts.follow_up_missing to the MERGE_ARGOS line; MERGED refused with it."""
        d, r = row(2)
        st, fo = r.stored(), r.folded()
        RECORD.append(f"t2: stored parts {st.get('parts')!r}")
        self.assertEqual(st["parts"].get("follow_up_missing"), LINE)
        self.assertEqual(fo["parts"].get("follow_up_missing"), LINE)
        before = d.events("R")
        ans = r.merge()
        RECORD.append(f"t2: MERGED answer {ans!r}")
        self.assertNotEqual(ans["status"], "accepted")
        self.assertEqual(ans.get("reason"), f"merge refused: {LINE}")
        self.assertEqual((r.merged(), d.events("R")), ([], before))

    def test_t3_control_1_of_1_named_non_p0_follow_up_still_checked(self):
        """Control: 1-of-1 naming F-1 labelled ['bug']: PART_FOLLOWUP_MISSING sets no follow_up_missing, and MERGED is still refused by
        ledger.py _follow_up_p0 (y >= 1, a named follow-up), with its words, not with the follow-up-missing line; nothing merged."""
        d, r = row(1, labels=["bug"])
        self.assertFalse(r.stored()["parts"].get("follow_up_missing"))
        before = d.events("R")
        ans = r.merge()
        why = ans.get("reason")
        RECORD.append(f"t3: MERGED answer {ans!r}")
        self.assertNotEqual(ans["status"], "accepted")
        self.assertRegex(why or "", r"^REFUSED: follow-up row F-1 of P0 row R is not P0 \(label priority:p0\): a 'Part of' merge needs its follow-up labelled priority:p0; its labels are \[\"bug\"\]$")
        self.assertNotIn(LINE, why)
        self.assertEqual((r.merged(), d.events("R")), ([], before))


    def test_t4_1_of_1_with_follow_up_id_dashes_is_accepted_at_the_door(self):
        """RULING Romanoff 12:29: '1-of-1 with follow_up_id "--" is accepted at the door' (core.mjs:893 stays y>1): no refusal; the row holds
        the parts as built (x 1, y 1, follow_up_id '--', merged [], no follow_up_missing), stored and folded."""
        d = Db()
        r = Row(d, y=1, follow="--")
        st, fo = r.stored(), r.folded()
        RECORD.append(f"t4: PARTS_SET 1 of 1 follow_up_id '--' answer {r.set_reason!r}; stored parts {st.get('parts')!r}; stage {st.get('stage')!r}")
        self.assertIsNone(r.set_reason, f"a 1-of-1 with follow_up_id '--' was refused at the door: {r.set_reason!r}")
        for name, s in (("stored", st), ("folded", fo)):
            p = s.get("parts") or {}
            self.assertEqual((p.get("x"), p.get("y"), p.get("follow_up_id"), p.get("merged")), (1, 1, "--", []), f"{name}: {p!r}")
            self.assertFalse(p.get("follow_up_missing"), f"{name}: {p!r}")

if __name__ == "__main__":
    unittest.main()
