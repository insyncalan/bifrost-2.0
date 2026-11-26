"""25-11 13:02, Jarvis (M21055 (4)); Cap's finding F2 of 25-11: diagrams/stages-xstate.mmd was a copy of the voided_by lines of the files (four wrong edges, real ones missing). It is drawn from runs of the machine: for every stage and
every event that voids, where the row really lands. The rows and the events here are this file's own, sent through the Python adapter; what an event fires is written out by hand and counted against the row's own count of voids.
READINGS: a landing is an accepted event that fired a voided_by line of its gate (also when the row stays), or a void event that moved the row by its own rule ("no line": a part's revert of a PARTIAL row); an event of a gate the
row has not reached fires nothing and is not drawn. One row per stage, the straight one; another row only where it lands otherwise. The old ruleset picture (stages.mmd, bifrost/diagram.py) stays the picture of the files.
LIMIT: a row on hold, a closed row (what lands at a REOPEN is an event of its own) and a row imported from the old ledger with no evidence of its own are not drawn; a move that is no void (a stamp given again, an amendment) neither."""
import json
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import diagram, rulesets  # noqa: E402
from bifrost.common import GATE_ORDER, Rejected  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import H1, H2, H3, POINTS, REQ, XE, XT  # noqa: E402

FILE = ROOT / "diagrams" / "stages-xstate.mmd"
RS = rulesets.load_all()
VOIDS = {(v["event"], g) for g, r in RS.items() for v in r["voided_by"]}
NAMES = {e for e, _ in VOIDS}
NEXT, H = "d" * 40, 3600
EDGE = re.compile(r"    S(\d) --> S(\d): void by (\w+) \[([A-Z_/]+|no line)\](?: from ([A-Z_]+(?: \([^()]+\))?))?(?: on a row (.+))?")


def generate(*args):
    return subprocess.run(["node", "diagram.mjs", *args], cwd=ROOT / "xstate", capture_output=True, timeout=120)


def edges(text):
    """Every void line of the picture: {(from, to, event, the event sent): (gates, row or None)}."""
    out = {}
    for line in text.splitlines():
        if " void by " not in line:
            continue
        m = EDGE.fullmatch(line)
        assert m, f"not read: {line}"
        key = (int(m[1]), int(m[2]), m[3], m[5] or m[3])
        assert key not in out, f"drawn twice: {line}"
        out[key] = (m[4].split("/"), m[6])
    return out


TEXT = FILE.read_text(encoding="utf-8")


# ---- the rows ----
def ev(kind, **over):
    return {"kind": kind, **over}


def part(t, pr, head, upto):
    t.do("CI", ev("PR_OPENED", pr=pr, head=head, size=100))
    if upto >= 3:
        t.do("FDE", ev("MAP_DRAFTED", points={p: "Covered" for p in POINTS}))
        t.do("CI", ev("CI_SCAN_GREEN", head=head))
    if upto >= 4:
        t.green(head)
    if upto >= 5:
        t.do("FDE", ev("READ_APPROVE", head=head, actor="reader-1", points=list(POINTS)))
        t.green(head, ["Scan"])
        t.do("CI", ev("MERGE_STATE", state="clean"))
    return t


def then(t, *events):
    for by, e in events:
        t.do(by, e)
    return t


EDIT, RELEASE, RED = ("FDE", ev("BODY_EDITED", hash="v2")), ("Head", ev("BUILDER_RELEASED")), ("CI", ev("REQUIRED_CHECK_RED"))
OTHER, REVERT = ("FDE", ev("MAP_DRAFTED", points={"AP1": "Covered", "AP2": "Deferred"})), ("Head", ev("PR_REVERTED"))
PUSH = ("CI", ev("NEW_COMMIT", head=H2))
MERGE2 = ("Head", ev("MERGED", head=H2, merge_sha="n" * 40))
STEP = {0: 0, 1: 1, 2: 2, 3: 3, 4: 4, 5: 6, 6: 7, 7: 8}                                        # the helper's steps are the old ids


def told(kind):
    return ("CI", ev("MERGE_STATE", state="dirty", head=NEXT)) if kind == "dirty state" else ("CI", ev(kind, name=REQ[0], head=NEXT))


def partial():
    return XT(7, parts=(1, 2))


def logs():
    t = XT(2)
    for hours in (2, 5):
        t.ts = t.s["stage_since"] + hours * H - 60
        t.do("CI", ev("BUILD_LOG", branch_exists=False, commits_since_last=0, lines_added=0, lines_removed=0, pr_number=None, tests_run=0))
    t.ts = t.s["stage_since"] + 6 * H - 60
    return t


def both():
    return then(part(partial(), 2, H2, 5), MERGE2)


def released():
    # moved with 2.8 door rule (Wanda 26-11 07:37): was DONE_CHECK with no acceptance_verified_sha
    return then(both(), ("Product Manager", ev("DONE_CHECK", head8=H2[:8], acceptance_verified_sha=H2)), ("CI", ev("TAG_OBSERVED", name="v1.3.9")), ("Head", ev("TAG_CHECK", passed=True)))


def closed_issue():
    t = XT(8)
    return then(t, ("CI", ev("ISSUE_OBSERVED", state="closed", seen_ts=t.ts)))


def rows():
    """(stage, the words on the picture or None, the row)"""
    out = [(n, None, XT(s)) for n, s in STEP.items()]
    out += [(2, "with a PR open", then(XT(2), ("CI", ev("PR_OPENED", pr=2100, head=H1, size=100)), ("FDE", ev("MAP_DRAFTED", points={p: "Covered" for p in POINTS})))), (2, "with two build logs of no activity", logs()),
            (4, "that waits for the scan and the checks of a new head", then(XT(4), PUSH))]
    out += [(n, f"with a {w} told of the next head", then(XT(STEP[n]), told(k))) for n in (3, 4, 5) for w, k in (("red", "CHECK_RED"), ("skip", "CHECK_SKIPPED"))]
    out += [(5, f"with a {w} Scan told of the next head", then(XT(6), ("CI", ev(k, name="Scan", head=NEXT)))) for w, k in (("red", "CHECK_RED"), ("skipped", "CHECK_SKIPPED"))]
    out += [(5, "with a dirty state told of the next head", then(XT(6), ("CI", ev("MERGE_STATE", state="dirty", head=NEXT)))), (5, "of parts, none merged", XT(6, parts=(1, 2))), (5, "PARTIAL, no PR open", partial()),
            (5, "PARTIAL, the next part with no map", part(partial(), 2, H2, 2)), (5, "PARTIAL, the next part scanned", part(partial(), 2, H2, 3)), (5, "PARTIAL, the next part in reads", part(partial(), 2, H2, 4)),
            (5, "PARTIAL, the next part ready", part(partial(), 2, H2, 5)), (5, "PARTIAL, edited", then(partial(), EDIT)), (5, "PARTIAL, its builder released", then(partial(), RELEASE)),
            (5, "PARTIAL, the next part ready, edited", then(part(partial(), 2, H2, 5), EDIT)), (5, "PARTIAL, the next part ready, its builder released", then(part(partial(), 2, H2, 5), RELEASE))]
    early = (("red", "CHECK_RED"), ("skip", "CHECK_SKIPPED"), ("dirty state", "dirty state"))
    out += [(5, f"PARTIAL, the next part ready, a {w} told of the next head", then(part(partial(), 2, H2, 5), told(k))) for w, k in early]
    out += [(5, f"PARTIAL, no PR open, a {w} told of the next head", then(XT(6, parts=(1, 2)), told(k), ("Head", ev("MERGED", head=H1, merge_sha="m" * 40)))) for w, k in early]
    out += [(n, w, then(XT(STEP[n]), e)) for n in (6, 7) for w, e in (("edited after the merge", EDIT), ("with its builder released after the merge", RELEASE), ("with its map changed after the merge", OTHER), ("with a red told after the merge", RED))]
    out += [(6, "of parts, all merged", both()), (7, "of parts, all merged", released()), (7, "with its issue seen closed", closed_issue())]
    out += [(n, "with its merge reverted", then(XT(7), *e, REVERT)) for n, e in ((0, (EDIT,)), (1, (RELEASE,)), (2, (OTHER,)), (3, (RED,)), (4, ()))]
    out += [(5, "with its merge reverted", then(XT(7), REVERT, ("FDE", ev("READ_APPROVE", head=H1, actor="reader-1", points=list(POINTS))), ("CI", ev("MERGE_STATE", state="clean"))))]
    # X.13 (Wanda 26-11 06:22, WO-M22564 item 8): the rows diagram.mjs gained for the landings the probe of agents-25-11/r4-diag found undrawn
    opened = then(XT(2), ("CI", ev("PR_OPENED", pr=1, head=H1, size=100)), ("FDE", ev("MAP_DRAFTED", points={p: "Covered" for p in POINTS})), ("CI", ev("CI_SCAN_GREEN", head=NEXT)))
    out += [(2, "with the scan of the next head told", opened)]
    checked = then(XT(2), ("CI", ev("PR_OPENED", pr=1, head=H1, size=100)), ("FDE", ev("MAP_DRAFTED", points={p: "Covered" for p in POINTS})), ("CI", ev("CI_SCAN_GREEN", head=NEXT)))
    checked.green(NEXT)
    out += [(2, "with the scan and the checks of the next head told", checked)]
    over = then(XT(2), ("CI", ev("PR_OPENED", pr=1, head=H1, size=801)), ("FDE", ev("MAP_DRAFTED", points={p: "Covered" for p in POINTS})), ("CI", ev("CI_SCAN_GREEN", head=H1)))
    over.green(H1)
    out += [(3, "with a PR over the size band", over)]
    return out


# ---- the events that void, and what each of them fires ----
NO_DATA = sorted(NAMES - {"BODY_EDITED", "SCOPE_CHANGE", "POINT_MARKED_PROPOSAL", "BUILDER_RELEASED", "PR_CLOSED_UNMERGED", "NAMED_TEST_FLAKY", "NEW_COMMIT", "TEST_RENAMED_OR_REMOVED", "READ_CHANGES", "PART_COUNT_CHANGED", "PART_FOLLOWUP_MISSING",
                          "PR_REVERTED", "DRIFT_DETECTED", "WRONG_TAG"})


def sends(t):
    s = t.s
    pr = s["pr"]
    head = pr["head"] if pr else H1
    new = NEXT if head != NEXT else H2
    out = [(n, "CI", ev(n)) for n in NO_DATA]
    out += [("BODY_EDITED", "FDE", ev("BODY_EDITED", hash="v3")), ("SCOPE_CHANGE", "Head", ev("SCOPE_CHANGE")), ("POINT_MARKED_PROPOSAL", "FDE", ev("POINT_MARKED_PROPOSAL")), ("BUILDER_RELEASED", *RELEASE),
            ("STAGE_RETURN", "Scheduler", ev("STAGE_RETURN", reason="r")), ("MAP_DRAFTED (another map)", "FDE", ev("MAP_DRAFTED", points={"AP1": "Covered", "AP2": "Partial"})), ("TEST_RENAMED_OR_REMOVED", "CI", ev("TEST_RENAMED_OR_REMOVED", test="t")),
            ("NAMED_TEST_FLAKY", "CI", ev("NAMED_TEST_FLAKY", test="t")), ("NEW_COMMIT", "CI", ev("NEW_COMMIT", head=new)), ("NEW_COMMIT (a reader's fix)", "CI", ev("NEW_COMMIT", head=new, fixed_by="reader-1")),
            ("NEW_COMMIT (a pure merge of main)", "CI", ev("NEW_COMMIT", head=new, pure_merge_of_main=True)),
            ("NEW_COMMIT (over the size band)", "CI", ev("NEW_COMMIT", head=new, size=801)), ("NEW_COMMIT (the same head, over the size band)", "CI", ev("NEW_COMMIT", head=head, size=801)), ("PR_OPENED", "CI", ev("PR_OPENED", pr=3, head=new, size=100)), ("PR_CLOSED_UNMERGED", "CI", ev("PR_CLOSED_UNMERGED")), ("PR_REVERTED", *REVERT),
            ("DRIFT_DETECTED", "CI", ev("DRIFT_DETECTED")), ("MERGE_STATE (dirty)", "CI", ev("MERGE_STATE", state="dirty")), ("READ_CHANGES", "FDE", ev("READ_CHANGES", head=head, actor="r2", points=["AP1"])),
            ("PARTS_SET (another count)", "Head", ev("PARTS_SET", x=1, y=(s["parts"] or {"y": 1})["y"] + 1, follow_up_id="T-n")), ("PART_COUNT_CHANGED", "Head", ev("PART_COUNT_CHANGED")), ("PART_FOLLOWUP_MISSING", "Head", ev("PART_FOLLOWUP_MISSING")),
            ("TAG_CHECK (a miss)", "Head", ev("TAG_CHECK", passed=False, missed=["AP1"])), ("WRONG_TAG", "Head", ev("WRONG_TAG")), ("ISSUE_OBSERVED (open)", "CI", ev("ISSUE_OBSERVED", state="open", seen_ts=t.ts)),
            ("NEW_COMMIT (the same head, in the size band)", "CI", ev("NEW_COMMIT", head=head, size=100)), ("NEW_COMMIT (the same head, its reader's fix)", "CI", ev("NEW_COMMIT", head=head, fixed_by="reader-1"))]      # X.13
    out += [(f"{k} ({n})", "CI", ev(k, name=n, head=head)) for n in (REQ[0], "Scan") for k in ("CHECK_RED", "CHECK_SKIPPED")]
    if s["parts"]:
        out += [("PARTS_SET (as many as are merged)", "Head", ev("PARTS_SET", x=1, y=len(s["parts"]["merged"]) or 1, follow_up_id="T-n"))]
    if (s["parts"] or {}).get("merged"):
        out += [(f"{k} (of a part)", "CI", ev(k, pr=s["parts"]["merged"][0]["pr"])) for k in ("PR_REVERTED", "DRIFT_DETECTED")]
    return out


def fires(s, e, row=None):
    """The names of the voids this event is, on this row."""
    k = e["kind"]
    if s["closed"] and k != "ISSUE_OBSERVED":                                                  # a closed row: an alarm at most
        return []
    early = {"red": ["REQUIRED_CHECK_RED"], "skip": ["REQUIRED_CHECK_SKIPPED"], "dirty": ["MERGEABLE_NOT_CLEAN"]}
    if k == "BODY_EDITED":
        return [k, "POINTS_EDITED", "POINTS_VERSION_CHANGED"]
    if k == "NEW_COMMIT" and e["head"] == s["pr"]["head"]:
        return []
    if k in ("NEW_COMMIT", "PR_OPENED"):
        m = re.search(r"a (red|skip|dirty)(?:ped)?\b.* told of the next head", row or "")
        own = [] if k == "PR_OPENED" or e.get("pure_merge_of_main") else [k, "HEAD_MOVED", *(["READER_FIX_PUSHED"] if e.get("fixed_by") else [])]
        return [*own, *(early[m[1]] if m else [])]
    if k == "PR_CLOSED_UNMERGED":
        return [k, *(["PART_PR_CLOSED_UNMERGED"] if s["parts"] else [])]
    if k in ("CHECK_RED", "CHECK_SKIPPED"):
        return ["REQUIRED_" + k] if e["head"] == s["pr"]["head"] else []
    if k == "MERGE_STATE":
        return ["MERGEABLE_NOT_CLEAN"] if e["state"] == "dirty" and e.get("head") in (None, s["pr"]["head"]) else []
    if k == "MAP_DRAFTED":
        return ["POINT_MAP_CHANGED"] if s["map"] and s["map"]["points"] != e["points"] else []
    if k == "PARTS_SET":
        return ["PART_COUNT_CHANGED"] if s["parts"] and s["parts"]["y"] != e["y"] and s["flags"].get("disagree") != "told" else []      # told before: it is named again, nothing is voided
    if k == "TAG_CHECK":
        return [] if e["passed"] else ["TAG_CHECK_MISS"]
    if k == "ISSUE_OBSERVED":
        return ["ISSUE_REOPENED"] if e["state"] == "open" and s["gh"] and s["gh"]["state"] == "closed" else []
    if k == "STAGE_RETURN":
        return ["BUILDER_RELEASED"]
    return [k] if k in NAMES and k != "NAMED_TEST_FLAKY" else []                                # ruling 12: a flaky test blocks its point, nothing is voided


def gates(s, name, e):
    """The gates whose line for this void holds at the row's stage (a check: those that ask for it)."""
    asked = {"PT_MAP_CI": REQ, "MERGE_ARGOS": [*REQ, "Scan"]}
    only = e.get("name") if e["kind"] in ("CHECK_RED", "CHECK_SKIPPED") else None
    return [g for g in GATE_ORDER if (name, g) in VOIDS and s["stage"] >= RS[g]["stage_from"] and (only is None or only in asked[g])]


def landings(t, by, e, row=None):
    """[(from, to, event, gates)] of one event on one row, or None when it is refused. The row's own count of voids is the proof that those lines fired."""
    try:
        after = view(XE.decide(t._st, by, dict(e), t.ts + 60))
    except Rejected:
        return None
    s = t.s
    scan_only = re.search(r"a (?:red|skipped) Scan told", row or "") and e["kind"] == "NEW_COMMIT"
    hit = {n: gates(s, n, {"kind": "CHECK_RED", "name": "Scan"} if scan_only and n.startswith("REQUIRED_") else e) for n in fires(s, e, row)}
    count = after["flags"].get("voids", 0) - s["flags"].get("voids", 0)
    if e["kind"] == "DRIFT_DETECTED" and not s["merged"] and s["pr"]["state"] == "open":              # its merge was reverted before it: the line is named by the void, not counted
        assert count == 0 and (after["last_void"]["gate"], after["last_void"]["event"]) == ("DONE", "DRIFT_DETECTED")
        hit = {"DRIFT_DETECTED": ["DONE"]}
    elif e["kind"] == "READ_CHANGES" and count == 0 and s["parts"]:                           # C3 (M20994): the open part of a PARTIAL row is below In reads; its read ends, no line fires
        assert (after["stage"], after["read"]) == (s["stage"], None)
        hit = {}
    else:
        assert count == sum(map(len, hit.values())), (s["stage"], row, e, count, hit)
    if not any(hit.values()) and e["kind"] in NAMES and after["stage"] != s["stage"]:
        hit = {e["kind"]: ["no line"]}
    return [(s["stage"], after["stage"], n, g) for n, g in hit.items() if g]


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.drawn = edges(TEXT)
        cls.runs = {}                                                                          # (from, to, event, sent) -> {row: gates}
        cls.per_row = {}
        for stage, row, t in rows():
            assert t.stage == stage, (stage, row, t.stage)
            for words, by, e in sends(t):
                for a, b, n, g in landings(t, by, e, row) or []:
                    cls.runs.setdefault((a, b, n, words), {}).setdefault(row, g)
                    cls.per_row[stage, row, words, n] = (b, g)


class TheEdges(Base):
    def test_each_edge_drawn_is_reached_by_a_run_on_the_row_it_names(self):
        self.assertGreater(len(self.drawn), 250)
        for (a, b, n, words), (g, row) in self.drawn.items():
            self.assertEqual(self.per_row.get((a, row, words, n)), (b, g), (a, b, n, words, row))

    def test_each_landing_a_run_reaches_is_drawn(self):
        self.assertEqual(set(self.runs) - set(self.drawn), set())
        self.assertEqual(set(self.drawn) - set(self.runs), set())

    def test_another_row_is_named_only_where_the_straight_row_lands_otherwise(self):
        for key, by_row in self.runs.items():
            g, row = self.drawn[key]
            self.assertEqual(row, next(iter(by_row)), key)                                    # the rows in their order, the straight one first

    def test_every_line_of_every_file_is_drawn_but_the_one_no_event_fires(self):
        fired = {(n, g) for (_, _, n, _), (gs, _) in self.drawn.items() for g in gs if g != "no line"}
        self.assertEqual(len(VOIDS), 47)                                                     # moved with A19 (Wanda 26-11 06:22): 44 -> 43 (NAMED_TEST_FLAKY of CI_SCAN is a not_voided_by line now); moved with 2.10 (Jarvis 26-11 08:38, WO-M22793): 43 -> 47 (+4 "stays" lines of DONE and TAG)
        self.assertEqual(VOIDS - fired, set())                                                # moved with A19 (Wanda 26-11 06:22): was {("NAMED_TEST_FLAKY", "CI_SCAN")}
        self.assertEqual(fired - VOIDS, set())
        self.assertEqual([x for x in TEXT.splitlines() if "no run fires" in x], [])            # moved with A19 (Wanda 26-11 06:22): was ["    %% no run fires: NAMED_TEST_FLAKY [CI_SCAN]"]

    def test_the_findings_of_F2(self):
        to = lambda stage, name, row=None: {b for (a, b, n, w), (_, r) in self.drawn.items() if (a, n, w, r) == (stage, name, name, row)}  # noqa: E731
        self.assertEqual((to(4, "NEW_COMMIT"), to(3, "NEW_COMMIT")), ({4}, {3}))              # R5a (ALAN 25-11 12:47): it was drawn 4 to 3 and 3 to 2; the 2 of the finding is of the head before R5a
        self.assertEqual(to(5, "POINT_MAP_CHANGED"), {2})                                     # R5b; it was drawn 5 to 4
        for n in ("REQUIRED_CHECK_RED", "REQUIRED_CHECK_SKIPPED", "MERGEABLE_NOT_CLEAN", "PART_PR_CLOSED_UNMERGED", "PART_COUNT_CHANGED", "PART_FOLLOWUP_MISSING"):
            self.assertEqual(to(6, n), {6}, n)                                                # drawn 6 to 4 and 6 to 5
        for n in ("NEW_COMMIT", "PR_CLOSED_UNMERGED"):
            self.assertEqual(to(6, n), set(), n)                                              # refused: no open PR; drawn 6 to 4 and 6 to 2
        self.assertEqual((to(6, "DRIFT_DETECTED"), to(6, "PR_REVERTED")), ({2}, {4}))         # not drawn at all
        for stage in (2, 3, 4, 5):
            self.assertEqual(to(stage, "BUILDER_RELEASED"), {1}, stage)
            for n in ("BODY_EDITED", "SCOPE_CHANGE", "POINTS_EDITED", "POINT_MARKED_PROPOSAL", "NEWER_STAMP_OTHER_HASH", "READY_CHECK_WITHDRAWN"):
                self.assertEqual(to(stage, n), {0}, (stage, n))

    def test_the_lines_are_sorted_and_the_head_says_what_they_are(self):
        lines = TEXT.splitlines()
        void = [x for x in lines if "-->" in x and "void by" in x]
        self.assertEqual(void, sorted(void))
        self.assertEqual([x for x in void if re.search(r"void by (\w+) \[[^]]+\] from \1(?: on |$)", x)], [])      # the event sent is said when it is another
        self.assertEqual(lines[0], "stateDiagram-v2")
        self.assertTrue(lines[16].startswith("    %% voids: dashed in the picture, each landing of a run of the machine"))      # behind the eight states and the seven gates
        self.assertEqual(lines[:16], diagram.mermaid().splitlines()[:16])                     # the states and the gates: as the ruleset picture has them
        self.assertEqual(lines[19:], void)                                                    # moved with X.13 (Wanda 26-11 06:22, WO-M22564 item 8): line 18 is the one LIMIT line; moved with A19 (Wanda 26-11 06:22): was [*void, "    %% no run fires: NAMED_TEST_FLAKY [CI_SCAN]"]


class AnyRow(Base):
    """Streams of events from fixed seeds: whatever row a stream makes, what its events void lands where an edge is drawn (the rows above are not the only ones looked at)."""

    def forward(self, t, rnd):
        s = t.s
        head, n = (s["pr"]["head"], s["pr"]["number"]) if s["pr"] else (H1, 1)
        return [("FDE", ev("REVIEW_APPROVE", hash=s["body_hash"], actor="fde-2", lint_ok=True)), ("Product Manager", ev("READY_SIGNED", hash=s["body_hash"])), ("Head", ev("BUILDER_ASSIGNED", builder="fde-9", points_hash=s["body_hash"])),
                ("CI", ev("PR_OPENED", pr=n + 1, head=rnd.choice([H1, H2, H3, NEXT]), size=100)), ("FDE", ev("MAP_DRAFTED", points={p: "Covered" for p in POINTS})), ("CI", ev("CI_SCAN_GREEN", head=head)),
                *[("CI", ev("CHECK_GREEN", name=x, head=head)) for x in (*REQ, "Scan")], ("CI", ev("MERGE_STATE", state="clean")), ("FDE", ev("READ_APPROVE", head=head, actor="reader-9", points=list(POINTS))),
                # moved with 2.8 door rule (Wanda 26-11 07:37): was DONE_CHECK with no acceptance_verified_sha
                ("Head", ev("MERGED", head=head, merge_sha="m" * 40)), ("Product Manager", ev("DONE_CHECK", head8=((s["merged"] or {}).get("head") or "x")[:8], acceptance_verified_sha=(s["merged"] or {}).get("head") or "x")), ("CI", ev("TAG_OBSERVED", name="v1.3.9")), ("Head", ev("TAG_CHECK", passed=True))]

    def test_no_stream_lands_where_nothing_is_drawn(self):
        drawn = {(a, b, n, w.split(" ")[0]) for a, b, n, w in self.drawn}
        seen, stages = {}, set()
        for seed in range(21055, 21073):
            rnd = random.Random(seed)
            t = XT(seed % 9, parts=rnd.choice([None, None, (1, 2)]) if seed % 9 < 8 else None)
            for _ in range(6):
                for words, by, e in sends(t):
                    if e["kind"] in ("ISSUE_OBSERVED", "PR_OPENED"):
                        continue
                    for a, b, n, _g in landings(t, by, e) or []:
                        seen.setdefault((a, b, n, e["kind"]), (seed, [x[1] for x in t.log]))
                        stages.add(a)
                void = [x for x in sends(t) if x[2]["kind"] not in ("ISSUE_OBSERVED", "CHECK_RED", "CHECK_SKIPPED")]
                for by, e in [rnd.choice(void)[1:], *(self.forward(t, rnd)[rnd.randrange(3) :] if rnd.random() < 0.6 else [])]:
                    if e["kind"] == "MAP_DRAFTED" and t.s["map"] and by == "FDE" and "Partial" not in e["points"].values():
                        continue
                    t.refused(by, e)
        self.assertEqual(stages, set(range(8)))
        self.assertGreater(len(seen), 120)
        self.assertEqual({k: v for k, v in seen.items() if k not in drawn}, {})


class TheGenerator(unittest.TestCase):
    def changed(self, gate, change):
        with tempfile.TemporaryDirectory() as d:
            shutil.copytree(ROOT / "rulesets", Path(d) / "r")
            p = Path(d) / "r" / f"{gate}.json"
            body = json.loads(p.read_text())
            change(body)
            p.write_text(json.dumps(body))
            return generate(str(Path(d) / "r"))

    def test_a_fresh_generation_gives_the_committed_bytes_each_time(self):
        a, b = generate(), generate(str(ROOT / "rulesets"))
        self.assertEqual((a.returncode, a.stderr), (0, b""))
        self.assertEqual(a.stdout, b.stdout)
        self.assertEqual(a.stdout, FILE.read_bytes(), "run: cd xstate && node diagram.mjs > ../diagrams/stages-xstate.mmd")

    def test_another_landing_in_a_file_is_drawn_where_the_machine_then_lands(self):
        def lower(r):
            next(v for v in r["voided_by"] if v["event"] == "REQUIRED_CHECK_RED")["to_stage"] = 2
        got = edges(self.changed("PT_MAP_CI", lower).stdout.decode())
        self.assertIn((5, 2, "REQUIRED_CHECK_RED", "REQUIRED_CHECK_RED"), got)
        self.assertNotIn((5, 3, "REQUIRED_CHECK_RED", "REQUIRED_CHECK_RED"), got)

        def higher(r):                                                                         # a line that another gate's lower one outdoes: the file says 5, the machine lands at 3 as before
            next(v for v in r["voided_by"] if v["event"] == "REQUIRED_CHECK_RED")["to_stage"] = 5
        got = edges(self.changed("MERGE_ARGOS", higher).stdout.decode())
        self.assertIn((5, 3, "REQUIRED_CHECK_RED", "REQUIRED_CHECK_RED"), got)

    def test_a_new_line_is_drawn_and_a_dropped_one_is_gone(self):
        got = edges(self.changed("READ", lambda r: r["voided_by"].append(dict(r["voided_by"][0], event="BRAND_NEW", to_stage=4))).stdout.decode())
        self.assertEqual(got[5, 4, "BRAND_NEW", "BRAND_NEW"], (["READ"], None))
        got = edges(self.changed("DONE", lambda r: r["voided_by"].pop(2)).stdout.decode())
        self.assertEqual([k for k in got if k[2] == "DONE_APPROVAL_WITHDRAWN"], [])

    def test_it_stops_rather_than_draw_less(self):
        p = self.changed("READ", lambda r: r["voided_by"].append(dict(r["voided_by"][0], event="CHECK_GREEN", to_stage=4)))      # a void event with data of its own that the generator does not send
        self.assertNotEqual((p.returncode, p.stdout), (0, b""))
        self.assertEqual(p.stdout, b"")
        self.assertIn(b"no run sends CHECK_GREEN", p.stderr)
        p = self.changed("PT_MAP_CI", lambda r: r.update(size_band={"normal_under": 10, "split_over": 50}))
        self.assertEqual(p.stdout, b"")
        self.assertIn(b"the straight row of stage 4 is at 3", p.stderr)
        p = self.changed("DONE", lambda r: r["voided_by"][0].update(to_stage=2))                # a reverted row is then at 2 and takes no read: the row of the picture cannot be made
        self.assertEqual(p.stdout, b"")
        self.assertIn(b"READ_APPROVE is refused", p.stderr)
        p = self.changed("PT_MAP_CI", lambda r: r["not_voided_by"].clear())                    # a keep is no void: the same picture
        self.assertEqual(p.stdout, FILE.read_bytes())


if __name__ == "__main__":
    unittest.main()
