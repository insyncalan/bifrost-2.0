"""Box 4 (25-11): random streams of open rows (parts, reverts, drifts, pushes told, fixes, new builders).
Fixed seeds, printed on failure. For every stream: (1) the live `tickets` rows equal what ledger.rebuild makes of the events;
(2) no MERGED is accepted when the reader of the head (the last accepted READ_APPROVE) built, fixed or pushed that change.
The oracle for (2) is written here from the ACCEPTED events alone (never from the machine's state): READ.json:132, the Head 25-11 07:17 (a reader who fixed or
pushed an earlier PR of the row that did not merge reads neither it nor a later one), ruling d (M20417): a push told on the row is of the one who pushed, or the builder in place.
A hit is a FINDING, not a thing to pin: the failure text carries the seed and the whole stream.
Added when it was taken in (25-11 13:04, Jarvis M21060): the streams also send a MERGED with a wrong head (never accepted, the row stays as it was); class Directed pins what Cap's streams did not reach (six mutants of box 4 that survived them)."""
import json
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger  # noqa: E402
import test_drop_old_log_25_11 as old_drop  # noqa: E402
from test_f18_25_11 import L  # noqa: E402
from xhelpers import H1, H2, H3, XE, REQ, POINTS  # noqa: E402

SEEDS = list(range(4000, 4036))                  # fixed
STEPS = 70
READERS = ["reader-1", "Reader-2 ", "reader-3", "pm-1", "fde-9", "fde-4", "fde-3"]
BUILDERS = ["fde-9", "fde-3", "fde-4"]
FIXERS = ["reader-1", "fde-4", "FDE-9", "reader-3", None]
SIGNER = {"CREATED": "Head", "REVIEW_APPROVE": "FDE", "READY_SIGNED": "Product Manager", "READ_APPROVE": "FDE", "PARTS_SET": "Head", "PART_COUNT_CHANGED": "Head", "PR_REVERTED": "Head", "DRIFT_DETECTED": "CI", "MERGED": "Head",
          "BUILDER_ASSIGNED": "Head", "MAP_DRAFTED": "FDE", "ACTIVITY": "Head"}


def norm(x):
    return str(x or "").strip().lower()


class Oracle:
    """What the accepted events say, kept by hand."""

    def __init__(self):
        self.author, self.builder, self.prs, self.cur, self.head = None, None, {}, None, None
        self.pending, self.reader, self.found = set(), None, []

    def pr(self, n):
        return self.prs.setdefault(n, {"people": set(), "merged": False})

    def add(self, who, n=None):
        if who and (n or self.cur):
            self.pr(n or self.cur)["people"].add(norm(who))

    def forbidden(self, n):
        out = set(self.pr(n)["people"]) | {norm(self.author), norm(self.builder)}
        for m, p in self.prs.items():                                  # an earlier PR of the row that did not stand merged: who pushed or fixed it (builders alone are not named)
            if m != n and not p["merged"]:
                out |= p.get("pushed", set())
        return out - {""}

    def accepted(self, ev, i):
        k = ev["kind"]
        if k == "CREATED":
            self.author = ev.get("author_actor")
        elif k == "BUILDER_ASSIGNED":
            if self.cur:
                self.add(self.builder)
                self.add(ev["builder"])
            self.builder = ev["builder"]
        elif k == "PR_OPENED":
            n = ev["pr"]
            self.pr(n)["people"] |= {norm(self.builder)} | self.pending
            self.pr(n).setdefault("pushed", set()).update(self.pending | set())
            self.pending, self.cur, self.head = set(), n, ev["head"]
        elif k == "NEW_COMMIT":
            if self.cur is None:
                return
            if ev["head"] != self.head and not ev.get("pure_merge_of_main"):
                self.add(self.builder)
                self.pr(self.cur).setdefault("pushed", set()).add(norm(self.builder))
            if ev.get("fixed_by"):
                self.add(ev["fixed_by"])
                self.pr(self.cur).setdefault("pushed", set()).add(norm(ev["fixed_by"]))
            self.head = ev["head"]
        elif k == "ACTIVITY" and "push" in ev["what"]:
            who = ev.get("actor") or self.builder
            if who:
                if self.cur is not None and not self.prs[self.cur]["merged"]:
                    self.add(who)
                    self.pr(self.cur).setdefault("pushed", set()).add(norm(who))
                elif self.cur is not None and self.prs[self.cur]["merged"]:
                    self.pending.add(norm(who))                          # a push told after the merge: of the next PR's change (taken by PR_OPENED)
        elif k == "READ_APPROVE":
            self.reader = ev["actor"]
        elif k == "MERGED":
            bad = norm(self.reader) in self.forbidden(self.cur)
            if bad:
                self.found.append((i, self.reader, sorted(self.forbidden(self.cur))))
            self.pr(self.cur)["merged"] = True
        elif k in ("PR_REVERTED", "DRIFT_DETECTED"):
            n = ev.get("pr")
            if n is None:
                n = max((m for m, p in self.prs.items() if p["merged"]), default=None)
            if n in self.prs:
                self.prs[n]["merged"] = False


class Stream:
    def __init__(self, seed):
        self.seed, self.r, self.n, self.pr_no, self.log = seed, random.Random(seed), 0, 2000 + seed * 10, []
        self.con = db.migrate(db.connect())
        self.r2, self.wrong = random.Random(seed + 100_000), []           # for the wrong heads: the streams of `r` stay as they were
        self.o = Oracle()
        self.ts = 1_700_000_000
        self.t = "9100"
        self.h = 0

    def head(self):
        self.h += 1
        return f"{self.seed:04x}{self.h:04x}".ljust(40, "e")

    def send(self, ev, by=None):
        self.ts += 60
        self.n += 1
        by = by or SIGNER.get(ev["kind"], "CI")
        env = {"ticket": self.t, "event": ev, "signed_by": by, "order_ref": f"s{self.seed}-{self.n}", "ts": self.ts}
        res = ledger.submit(self.con, env, XE, now=self.ts)
        ok = res["status"] == "accepted"
        self.log.append((self.n, by, ev, "ok" if ok else "refused: " + str(res.get("reason"))[:60]))
        if ok:
            self.o.accepted(ev, self.n)
        return ok

    def state(self):
        st = ledger.load_state(self.con, self.t)
        return st and __import__("bifrost.xengine", fromlist=["view"]).view(st)

    def open_head(self):
        s = self.state()
        return s["pr"]["head"] if s and s.get("pr") and s["pr"]["state"] == "open" else None

    def drive(self):
        """checks, scan, a read by a random reader, a clean merge state and the merge itself, whatever is refused on the way"""
        h = self.open_head()
        if not h:
            return
        s = self.state()
        if not s.get("map"):
            self.send({"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        self.send({"kind": "CI_SCAN_GREEN", "head": h})
        for c in REQ:
            self.send({"kind": "CHECK_GREEN", "name": c, "head": h})
        if self.r.random() < 0.9:
            self.send({"kind": "READ_APPROVE", "head": h, "actor": self.r.choice(READERS), "points": list(POINTS)})
        self.send({"kind": "CHECK_GREEN", "name": "Scan", "head": h})
        self.send({"kind": "MERGE_STATE", "state": "clean"})
        self.wrong_head(h)
        if self.r.random() < 0.9:
            self.send({"kind": "MERGED", "head": h, "merge_sha": "m" * 40})

    def wrong_head(self, h):
        """A MERGED of another head than the one the PR is at: an older one of the row, one not seen, the right one cut short, in capitals or with more behind it."""
        if self.r2.random() < 0.5:
            return
        older = [ev["head"] for _, _, ev, res in self.log if ev["kind"] in ("PR_OPENED", "NEW_COMMIT") and res == "ok" and ev["head"] != h]
        w = self.r2.choice([*older[-2:], "f" * 40, h[:8], h[:39], h.upper(), h + "e"])
        if w == h:
            return
        ready = (self.state() or {}).get("blocked_by") is None
        was = [tuple(x) for x in self.con.execute("SELECT * FROM tickets")]
        ok = self.send({"kind": "MERGED", "head": w, "merge_sha": "m" * 40})
        self.wrong.append((self.n, w, h, ready, ok, was == [tuple(x) for x in self.con.execute("SELECT * FROM tickets")]))

    def step(self):
        r, k = self.r, self.r.choice
        pick = r.random()
        if pick < 0.20:
            self.drive()
        elif pick < 0.30:
            h = self.open_head()
            if h:
                ev = {"kind": "NEW_COMMIT", "head": h if r.random() < 0.2 else self.head()}
                f = k(FIXERS)
                if f:
                    ev["fixed_by"] = f
                if r.random() < 0.2:
                    ev["pure_merge_of_main"] = True
                if r.random() < 0.7:
                    ev["size"] = 100
                self.send(ev)
        elif pick < 0.38:
            y = r.randint(1, 3)
            self.send({"kind": "PARTS_SET", "x": r.randint(1, y), "y": y, "follow_up_id": "T-next"})
        elif pick < 0.43:
            self.send({"kind": "PART_COUNT_CHANGED"})
        elif pick < 0.52:
            ev = {"kind": "PR_REVERTED"}
            s = self.state()
            if r.random() < 0.6 and s and s.get("parts") and s["parts"]["merged"]:
                ev["pr"] = k(s["parts"]["merged"])["pr"]
            self.send(ev, k(["Head", "CI", "Product Manager"]))
        elif pick < 0.60:
            ev = {"kind": "DRIFT_DETECTED"}
            s = self.state()
            if r.random() < 0.6 and s and s.get("parts") and s["parts"]["merged"]:
                ev["pr"] = k(s["parts"]["merged"])["pr"]
            self.send(ev, k(["CI", "Product Manager"]))
        elif pick < 0.68:
            self.send({"kind": "ACTIVITY", "what": k(["pushed a fix", "build line", "pushes to the branch"]), **({"actor": k(FIXERS)} if r.random() < 0.6 and k(FIXERS) else {})})
        elif pick < 0.76:
            s = self.state()
            self.send({"kind": "BUILDER_ASSIGNED", "builder": k(BUILDERS), "points_hash": s["body_hash"]})
        elif pick < 0.84:
            self.pr_no += 1
            self.send({"kind": "PR_OPENED", "pr": self.pr_no, "head": self.head(), "size": 100})
        elif pick < 0.88:
            self.send({"kind": "PR_CLOSED_UNMERGED"})
        elif pick < 0.94:
            h = self.open_head()
            if h:
                self.send({"kind": "READ_APPROVE", "head": h, "actor": k(READERS), "points": list(POINTS)})
        else:
            h = self.open_head()
            if h:
                self.send({"kind": "CHECK_RED", "name": k(REQ), "head": h})

    def run(self):
        self.send({"kind": "CREATED", "hash": "v1", "points": list(POINTS), "author_actor": "pm-1"})
        s = self.state()
        self.send({"kind": "REVIEW_APPROVE", "hash": s["body_hash"], "actor": "fde-2", "lint_ok": True}, "FDE")
        self.send({"kind": "READY_SIGNED", "hash": s["body_hash"]}, "Product Manager")
        self.send({"kind": "BUILDER_ASSIGNED", "builder": self.r.choice(BUILDERS), "points_hash": s["body_hash"]})
        if self.r.random() < 0.5:
            self.send({"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T-next"})
        self.pr_no += 1
        self.send({"kind": "PR_OPENED", "pr": self.pr_no, "head": self.head(), "size": 100})
        for _ in range(STEPS):
            self.step()
        return self

    def dump(self):
        return "\n".join(f"  {n} {by} {json.dumps(ev, sort_keys=True)} -> {res}" for n, by, ev, res in self.log)


class RandomStreams(unittest.TestCase):
    def test_live_equals_rebuild_and_no_merge_by_a_reader_who_built_fixed_or_pushed(self):
        merged, wrong, ready = 0, 0, 0
        for seed in SEEDS:
            st = Stream(seed).run()
            merged += sum(1 for _, _, ev, res in st.log if ev["kind"] == "MERGED" and res == "ok")
            wrong += len(st.wrong)
            ready += sum(1 for x in st.wrong if x[3])
            with self.subTest(seed=seed):
                self.assertEqual([x for x in st.wrong if x[4] or not x[5]], [], f"SEED {seed}: a MERGED with a wrong head was accepted, or moved the row (event no, sent, the PR's, ready, accepted, row as it was)\n{st.dump()}")
                live, again = ledger.rebuild(st.con, XE)
                self.assertEqual(live, again, f"SEED {seed}: the live rows are not what ledger.rebuild makes of the events\n{st.dump()}")
                self.assertEqual(st.o.found, [], f"SEED {seed}: MERGED accepted from a reader who built, fixed or pushed (event no, reader, forbidden)\n{st.dump()}")
        self.assertGreaterEqual(merged, 20, "the streams must reach MERGED often enough to mean something")
        self.assertGreaterEqual(wrong, 50)
        self.assertGreaterEqual(ready, 20, "the wrong heads must be sent on rows that would merge with the right one")


def opened(t, pr, head):
    t.do("CI", {"kind": "PR_OPENED", "pr": pr, "head": head, "size": 9})


def evidence(t, head):
    t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
    t.do("CI", {"kind": "CI_SCAN_GREEN", "head": head})
    for n in (*REQ, "Scan"):
        t.do("CI", {"kind": "CHECK_GREEN", "name": n, "head": head})


def reads(t, actor, head):
    return t.do("FDE", {"kind": "READ_APPROVE", "head": head, "actor": actor, "points": list(POINTS)})


def merge(t, head):
    t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
    return t.do("Head", {"kind": "MERGED", "head": head, "merge_sha": "n" * 40})


def builder(t, actor):
    assert t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": actor, "points_hash": t.s["body_hash"]}) is None, actor


class Directed(unittest.TestCase):
    """The six mutants that survived Cap's streams, each by a row made for it."""

    def test_a_part_taken_back_is_no_merged_part(self):
        t = L(2)
        t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 3, "follow_up_id": "T9"})
        opened(t, 2100, H1)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "fixed_by": "reader-1"})
        evidence(t, H2)
        reads(t, "r9", H2)
        self.assertIsNone(merge(t, H2))
        opened(t, 2200, H3)
        evidence(t, H3)
        self.assertIsNone(t.do("Head", {"kind": "PR_REVERTED", "pr": 2100}))                           # named: it goes, the open part keeps its evidence
        self.assertEqual([p["pr"] for p in t.s["parts"]["merged"]], [])
        self.assertIn("cannot read it", reads(t, "reader-1", H3) or "")                                # (ruling e, M20417, PROVISIONAL: it is no merged part, its fixer reads no other PR of the row)
        self.assertIsNone(reads(t, "r9", H3))
        self.assertTrue(t.rebuilt_equal())

    def test_and_while_it_is_merged_its_fixer_reads_the_next_part(self):
        t = L(2)
        t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 3, "follow_up_id": "T9"})
        opened(t, 2100, H1)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "fixed_by": "reader-1"})
        evidence(t, H2)
        reads(t, "r9", H2)
        self.assertIsNone(merge(t, H2))
        opened(t, 2200, H3)
        evidence(t, H3)
        self.assertIsNone(reads(t, "reader-1", H3))

    def test_who_pushed_as_builder_to_a_pr_that_did_not_merge_does_not_read_the_next(self):
        for pushed in (True, False):
            t = L(2)
            opened(t, 2100, H1)
            builder(t, "fde-3")                                                                        # in place after the PR was opened: a builder of it, with or without a push of theirs
            if pushed:
                self.assertIsNone(t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9}))
            t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
            builder(t, "fde-4")
            opened(t, 2200, H3)
            evidence(t, H3)
            if pushed:
                self.assertIn("cannot read it", reads(t, "fde-3", H3) or "")
            else:
                self.assertIsNone(reads(t, "fde-3", H3))                                               # (07:18, M20044 (6): a builder with no push on the row is not barred)

    def test_a_push_told_before_a_pr_is_of_that_pr_and_of_no_later_one(self):
        t = L(2)
        t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T9"})
        self.assertIsNone(t.do("FDE", {"kind": "ACTIVITY", "what": "pushed the branch", "actor": "reader-1"}))
        opened(t, 2100, H1)
        evidence(t, H1)
        self.assertIn("cannot read it", reads(t, "reader-1", H1) or "")
        reads(t, "r9", H1)
        self.assertIsNone(merge(t, H1))
        opened(t, 2200, H2)
        evidence(t, H2)
        self.assertIsNone(reads(t, "reader-1", H2))                                                    # 2100 stays merged: they read the next part
        self.assertIsNone(merge(t, H2))
        self.assertTrue(t.rebuilt_equal())

    def test_the_builder_before_this_one_does_not_read(self):
        for drop in (False, True):                                                                     # True: the PR as older code stored it, with no list of builders
            t = L(3)
            if drop:
                st = ledger.load_state(t.con, "T")
                for k in ("builders", "pushed"):
                    st["context"]["pr"].pop(k, None)
                t.con.execute("UPDATE tickets SET snapshot = ?", (json.dumps(st),))
            builder(t, "fde-3")
            evidence(t, H1)
            for who in ("fde-9", "fde-3"):
                self.assertIn("the builder", reads(t, who, H1).replace("a builder", "the builder"), (drop, who))
            self.assertIsNone(reads(t, "r9", H1))

    def test_a_reverted_or_drifted_part_is_not_merged_any_more(self):
        for kind in ("PR_REVERTED", "DRIFT_DETECTED"):
            for pr in (2100, 2200, None):
                t = L(2)
                t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 3, "follow_up_id": "T9"})
                for n, h in ((2100, H1), (2200, H2)):
                    opened(t, n, h)
                    evidence(t, h)
                    reads(t, "r9", h)
                    self.assertIsNone(merge(t, h))
                self.assertIsNone(t.do("Product Manager", {"kind": kind, **({"pr": pr} if pr else {})}))
                self.assertEqual([p["pr"] for p in t.s["parts"]["merged"]], [2200] if pr == 2100 else [2100], (kind, pr))
                self.assertIn("PARTIAL 1 of 3", t.s["blocked_by"])
                self.assertTrue(t.rebuilt_equal())

    def test_a_rebuild_asks_no_door(self):
        """An event of an old log that today's door refuses (a flaky mark whose test is no text): the rebuild folds it."""
        t = L(6)
        odd = {"kind": "NAMED_TEST_FLAKY", "test": {"a": 1}}
        self.assertIsNotNone(t.do("CI", dict(odd)))                                                    # at the door: no
        st = XE.decide(ledger.load_state(t.con, "T"), "CI", odd, t.ts, fold=True)
        ledger._write(t.con, "T", "CI", odd, "old", t.ts, XE, ledger.load_state(t.con, "T"), st)
        self.assertTrue(t.rebuilt_equal())
        self.assertEqual(len(t.s["blocked_points"]), 1)
        con = old_drop.old()                                                                           # a log that the door would take, and take another way (ruling g is for what was told since)
        ledger.rebuild(con, XE)
        self.assertEqual(con.execute("SELECT stage FROM tickets").fetchone()[0], 6)


if __name__ == "__main__":
    unittest.main()
