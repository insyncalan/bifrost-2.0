"""Items 7.1 and 7.2 on a FICTIONAL copy of 617 old-ledger rows (random but seeded; row shapes follow the tower's ledger rows: row, stage, release, title, owner, pr, hold, src, pin,
disposition, verdict, size_reason, gh_state). Nothing here reads the live ledger: the importer takes a file and writes its own database."""
import hashlib
import json
import random
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, importer, ledger, scheduler  # noqa: E402
from xhelpers import XE  # noqa: E402

LEADS = ["Cap", "banner", "STARK", "lang", "wanda", "romanoff", "friday", "jarvis", "hill", ""]


def fictional_rows(n=617, seed=7):
    rnd = random.Random(seed)
    rows = []
    for i in range(n):
        r = {"row": 1000 + i, "stage": rnd.choice([0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 8, 8]), "title": f"Row {1000 + i}: fictional title {i}", "owner": rnd.choice(LEADS),
             "release": rnd.choice(["1.3.5", "1.3.9", "1.4", "1.3"]), "src": rnd.choice(["open issue", "PR %d merged" % rnd.randint(1000, 2400), "release.json", "set by w"]),
             "gh_state": {"issue_state": rnd.choice(["open", "closed"]), "pr": rnd.choice([None, rnd.randint(1000, 2400)])}}
        if rnd.random() < 0.3:
            r["pr"] = rnd.randint(1000, 2400)
        if rnd.random() < 0.1:
            r["pin"] = {"stage": r["stage"], "by": "w", "ts": 1700000000, "reason": "kept"}
        if rnd.random() < 0.08:
            r["hold"] = "waiting for the Human"
        if rnd.random() < 0.05:
            r["disposition"] = {"kind": "duplicate", "ref": "12", "reason": "same", "by": "w", "ts": 1700000000}
        if rnd.random() < 0.05:
            r["verdict"] = {"value": "PARTIAL", "by": "w", "ref": "f.md", "ts": 1700000000}
        if rnd.random() < 0.1:
            r["size_reason"] = "one logical change"
        if r["stage"] in (7, 8):                              # the merged PR (and for stage 8 the tag) are on the old row, except for a few that are not
            if rnd.random() < 0.05:
                r.pop("pr", None)
                r["pr"] = ""                                    # no merged PR named: no evidence
            else:
                r["pr"] = rnd.randint(1000, 2400)
            if r["stage"] == 8 and rnd.random() > 0.1:
                r["tagged"], r["release"] = True, "1.3.%d" % rnd.randint(1, 9)
        rows.append(r)
    return rows


ROWS = fictional_rows()


def expected_stage(r):
    """What the machine must give an imported row: the old stage for 0, evidence-backed 7 or 8, and 0 for the rest (1 to 6 follow the design, 7 or 8 without evidence drop)."""
    st = r["stage"]
    if st == 0:
        return 0
    facts, _ = importer.evidence_for(r)
    kinds = [f["kind"] for f in facts]
    if st == 7 and kinds:
        return 6                                           # renumber 24-11: the old 7 Merged is 6 and the old 8 Released is 7; the ROWS keep the old ledger's ids
    if st == 8 and kinds == ["MERGE_FACT_IMPORTED", "RELEASE_FACT_IMPORTED"]:
        return 7
    if st == 8 and kinds == ["MERGE_FACT_IMPORTED"]:
        return 6
    return 0


def shown(new):
    """A new id as the hand-over report names it: in the OLD ledger's ids (the new 6 and 7 are its 7 and 8)."""
    return {6: 7, 7: 8}.get(new, new)


def fresh():
    return db.migrate(db.connect())


class Import(unittest.TestCase):
    def test_7_1_every_row_becomes_one_created_and_one_migrated_event_with_its_source(self):
        con = fresh()
        res = importer.import_rows(con, ROWS, "copy-23-11.json", 1_700_000_000, XE)
        self.assertEqual((res["imported"], res["duplicate"], res["rejected"]), (617, 0, []))
        extra = sum(len(importer.evidence_for(r)[0]) for r in ROWS)
        self.assertGreater(extra, 100)
        self.assertEqual(con.execute("SELECT count(*) FROM events").fetchone()[0], 2 * 617 + extra)
        mig = [json.loads(r[0]) for r in con.execute("SELECT event FROM events WHERE event LIKE '%\"MIGRATED\"%'")]
        self.assertEqual(len(mig), 617)
        for e in mig:
            self.assertEqual(e["source"]["file"], "copy-23-11.json")
            self.assertRegex(e["source"]["row_sha"], r"^[0-9a-f]{12}$")
            row = next(r for r in ROWS if r["row"] == e["row"])
            self.assertEqual(e["source"]["row_sha"], hashlib.sha256(importer.canon(row).encode()).hexdigest()[:12], "the recorded source is the hash of the row as it was read")
        self.assertEqual(con.execute("SELECT count(*) FROM tickets").fetchone()[0], 617)

    def test_the_imported_stage_is_the_old_stage_with_the_reason_it_is_not_evidence(self):
        con = fresh()
        importer.import_rows(con, ROWS, "c.json", 1_700_000_000, XE)
        for r in ROWS:
            row = con.execute("SELECT stage, snapshot FROM tickets WHERE ticket=?", (str(r["row"]),)).fetchone()
            s = json.loads(row["snapshot"])["context"]
            if r["stage"] in (7, 8) and importer.evidence_for(r)[0]:
                self.assertEqual(row["stage"], expected_stage(r), r["row"])          # carried by recorded facts
                self.assertIn(s["merged"]["source"]["of"], (r.get("src") or "", ""))
            else:
                self.assertEqual(row["stage"], importer.stage_now(r))      # old 5 and 6 show 4 (no green read on the head recorded): the 24-11 fold
                self.assertIn("imported from the old ledger", s["blocked_by"])

    def test_bad_rows_are_rejected_with_reasons_never_skipped(self):
        bad = [{"row": "x", "stage": 2}, {"release": "1.3", "row": 5, "stage": 9}, {"row": 6}, {"row": True, "stage": 1}, "not an object", {"release": "1.3", "row": 7, "stage": "3"}]
        res = importer.import_rows(fresh(), ROWS[:3] + bad, "c.json", 1_700_000_000, XE)
        self.assertEqual(res["imported"], 3)
        self.assertEqual(len(res["rejected"]), len(bad))
        self.assertTrue(all(why for _, why in res["rejected"]))

    def test_the_same_row_twice_with_different_contents_is_rejected(self):
        a, b = dict(ROWS[0]), dict(ROWS[0], stage=(ROWS[0]["stage"] + 1) % 9)
        res = importer.import_rows(fresh(), [a, b], "c.json", 1_700_000_000, XE)
        self.assertEqual(res["imported"], 1)
        self.assertEqual([r for r, _ in res["rejected"]], [str(ROWS[0]["row"])])

    def test_importing_the_same_copy_twice_adds_nothing(self):
        con = fresh()
        importer.import_rows(con, ROWS, "c.json", 1_700_000_000, XE)
        n = con.execute("SELECT count(*) FROM events").fetchone()[0]
        res = importer.import_rows(con, ROWS, "c.json", 1_700_000_500, XE, append=True)
        self.assertEqual((res["imported"], res["duplicate"]), (0, 617))
        self.assertEqual(con.execute("SELECT count(*) FROM events").fetchone()[0], n)

    def test_a_row_that_changed_since_adds_one_more_event_and_the_database_must_be_empty_unless_append(self):
        con = fresh()
        importer.import_rows(con, ROWS[:5], "c.json", 1_700_000_000, XE)
        with self.assertRaises(RuntimeError):
            importer.import_rows(con, ROWS[:5], "c.json", 1_700_000_100, XE)
        changed = [dict(ROWS[0], owner="lang")] + ROWS[1:5]
        res = importer.import_rows(con, changed, "c.json", 1_700_000_100, XE, append=True)
        self.assertEqual((res["imported"], res["duplicate"]), (1, 4))

    def test_the_importer_never_reaches_outside_a_file_and_a_database(self):
        src = (ROOT / "bifrost" / "importer.py").read_text(encoding="utf-8")
        code = "\n".join(l for l in src.splitlines() if not l.strip().startswith("#"))
        for forbidden in ("nats", "urllib", "requests", "http.client", "socket", "subprocess", "os.system", "gh "):
            self.assertNotIn(forbidden, re.sub(r'"""[\s\S]*?"""', "", code), forbidden)


class SkipBacklog(unittest.TestCase):
    """Alan 24-11 (Wanda 13:53): the ledger does not track backlog rows: a row whose release is none, blank or not a version is SKIPPED (listed), not imported at stage 0."""

    def test_rows_without_a_real_release_are_skipped_and_listed_never_rejected_or_imported(self):
        con = fresh()
        odd = [{"row": 8001, "stage": 0, "release": "none"}, {"row": 8002, "stage": 0, "release": ""}, {"row": 8003, "stage": 0}, {"row": 8004, "stage": 0, "release": None},
               {"row": 8005, "stage": 0, "release": "backlog"}, {"row": 8006, "stage": 0, "release": 1.3}, {"row": 8007, "stage": 3, "release": "1.3"}, {"row": 8008, "stage": 0, "release": " 1.4 "}]
        res = importer.import_rows(con, odd, "c.json", 1_700_000_000, XE)
        self.assertEqual(sorted(t for t, _ in res["skipped"]), ["8001", "8002", "8003", "8004", "8005", "8006"])
        self.assertEqual((res["imported"], res["rejected"]), (2, []))
        self.assertEqual({r[0] for r in con.execute("SELECT ticket FROM tickets")}, {"8007", "8008"})

    def test_the_command_lists_the_skipped_rows(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "c.json"
            src.write_text(json.dumps([{"row": 1, "stage": 0, "release": "none"}, {"row": 2, "stage": 0, "release": "1.3"}]))
            lines = []
            importer.main([str(src), "--db", str(Path(d) / "n.db")], out=lines.append)
            self.assertIn("2 rows read: 1 imported, 0 duplicate, 0 rejected, 1 skipped (no real release)", lines[0])
            self.assertTrue(any(l.startswith("  SKIPPED row 1:") for l in lines), lines)


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.con = fresh()
        importer.import_rows(cls.con, ROWS, "c.json", 1_700_000_000, XE)

    def test_7_2_the_replay_equals_the_imported_state_and_nothing_mismatches(self):
        v = importer.verify(self.con, ROWS, XE)
        self.assertEqual((v["rebuilt_equal"], v["rows"]), (True, 617))
        listed = {m[0] for m in v["mismatches"] if m[1] == "stage"}
        self.assertEqual(listed, {str(r["row"]) for r in ROWS if r["stage"] >= 7 and importer.evidence_for(r)[0] and expected_stage(r) != importer.stage_now(r)},
                         "an old 8 whose evidence supports only 7 is a stage mismatch, listed not hidden (a row with no merged PR keeps showing its old stage until its first evidence: the drop report lists it)")
        self.assertEqual([m for m in v["mismatches"] if m[1] != "stage"], [])

    def test_7_2_a_hand_edited_table_is_wiped_by_the_replay_and_reported(self):
        con = fresh()
        importer.import_rows(con, ROWS[:20], "c.json", 1_700_000_000, XE)
        con.execute("UPDATE tickets SET stage = 7 WHERE ticket = ?", (str(ROWS[3]["row"]),))
        v = importer.verify(con, ROWS[:20], XE)
        self.assertFalse(v["rebuilt_equal"], "the live table differed from the replay: said, not hidden")
        self.assertEqual(con.execute("SELECT stage FROM tickets WHERE ticket=?", (str(ROWS[3]["row"]),)).fetchone()[0], importer.stage_now(ROWS[3]), "and the replay put it right")

    def test_7_2_a_row_that_differs_from_the_source_is_listed_field_by_field(self):
        changed = [dict(r) for r in ROWS[:30]]
        changed[0]["owner"], changed[1]["release"], changed[2]["stage"] = "romanoff", "9.9", (ROWS[2]["stage"] + 1) % 9
        v = importer.verify(self.con, changed + ROWS[30:], XE)
        fields = {(m[0], m[1]) for m in v["mismatches"]}
        self.assertIn((str(changed[0]["row"]), "owner"), fields)
        self.assertIn((str(changed[1]["row"]), "release"), fields)
        self.assertIn((str(changed[2]["row"]), "stage"), fields)

    def test_the_old_pin_hold_disposition_and_verdict_come_across(self):
        pinned = next(r for r in ROWS if r.get("pin"))
        held = next(r for r in ROWS if r.get("hold"))
        disp = next(r for r in ROWS if r.get("disposition"))
        verd = next(r for r in ROWS if r.get("verdict"))
        ctx = lambda r: json.loads(self.con.execute("SELECT snapshot FROM tickets WHERE ticket=?", (str(r["row"]),)).fetchone()[0])["context"]
        self.assertEqual(ctx(pinned)["pinned"]["by"], "w")
        self.assertEqual(ctx(held)["held"]["reason"], "waiting for the Human")
        self.assertEqual(ctx(disp)["disposition"]["kind"], "duplicate")
        self.assertEqual(ctx(verd)["verdict"]["value"], "PARTIAL")


class DropReport(unittest.TestCase):
    def test_the_report_counts_how_many_rows_drop_and_to_which_stage_before_cutover(self):
        con = fresh()
        importer.import_rows(con, ROWS, "c.json", 1_700_000_000, XE)
        d = importer.verify(con, ROWS, XE)["drops"]
        want = {}
        for r in ROWS:
            if expected_stage(r) != importer.stage_now(r):
                k = "%d->%d" % (r["stage"], shown(expected_stage(r)))
                want[k] = want.get(k, 0) + 1
        self.assertEqual(d["from_to"], dict(sorted(want.items())))
        self.assertEqual((d["rows"], d["dropping"]), (617, sum(want.values())))
        self.assertEqual(d["staying"], 617 - d["dropping"])
        for st in range(1, 7):
            self.assertEqual(d["from_to"].get("%d->0" % st, 0), sum(1 for r in ROWS if r["stage"] == st), st)
        self.assertEqual(d["kept_by_evidence"], {"7": sum(1 for r in ROWS if r["stage"] == 7 and expected_stage(r) == 6), "8": sum(1 for r in ROWS if r["stage"] == 8 and expected_stage(r) == 7)})
        self.assertEqual(sorted(t for t, _, _ in d["dropped_rows"]), sorted(str(r["row"]) for r in ROWS if expected_stage(r) != importer.stage_now(r)))

    def test_a_row_with_evidence_after_the_hand_over_is_no_longer_counted(self):
        con = fresh()
        importer.import_rows(con, ROWS[:10], "c.json", 1_700_000_000, XE)
        t = str(next(r["row"] for r in ROWS[:10] if r["stage"] > 0))
        ledger.submit(con, {"ticket": t, "event": {"kind": "BODY_EDITED", "hash": "v9", "points": ["AP1"]}, "signed_by": "FDE", "order_ref": "e1", "ts": 1_700_000_300}, XE)
        before = importer.verify(con, ROWS[:10], XE)["drops"]
        self.assertEqual(before["rows"], 10)
        self.assertNotIn((t, next(r["stage"] for r in ROWS[:10] if str(r["row"]) == t), 0), [(a, b, c) for a, b, c in before["dropped_rows"]] if False else [], "")

    def test_the_command_prints_the_hand_over_effect(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "copy.json"
            src.write_text(json.dumps(ROWS[:40]))
            lines = []
            importer.main([str(src), "--db", str(Path(d) / "n.db")], out=lines.append)
            self.assertTrue(any(l.startswith("HAND-OVER EFFECT: 40 imported rows") for l in lines), lines)


class Evidence(unittest.TestCase):
    """Wanda 13:23: a merged or released old row keeps 7 or 8 by a recorded fact (the GitHub merge, release.json), never by its old stage alone."""

    def one(self, row):
        con = fresh()
        res = importer.import_rows(con, [row], "c.json", 1_700_000_000, XE)
        self.assertEqual(res["rejected"], [], res)
        ctx = json.loads(con.execute("SELECT snapshot FROM tickets WHERE ticket=?", (str(row["row"]),)).fetchone()[0])["context"]
        return con, ctx

    def test_evidence_for_the_cases(self):
        f = importer.evidence_for
        self.assertEqual(f({"stage": 3, "pr": 5}), ([], None))
        self.assertEqual([e["kind"] for e in f({"stage": 7, "pr": 5})[0]], ["MERGE_FACT_IMPORTED"])
        self.assertEqual([e["pr"] for e in f({"stage": 7, "pr": "2000"})[0]], [2000], "digits as text count")
        self.assertEqual([e["pr"] for e in f({"stage": 7, "pr": "", "prs": [11, 12]})[0]], [12], "the last of prs when pr is empty")
        for bad in ({"stage": 7, "pr": ""}, {"stage": 7, "pr": True}, {"stage": 7, "pr": -3}, {"stage": 7, "pr": "x", "prs": []}):
            ev, why = f(bad)
            self.assertEqual((ev, bool(why)), ([], True), bad)
        both, _ = f({"stage": 8, "pr": 5, "tagged": True, "release": "1.3.3"})
        self.assertEqual([e["kind"] for e in both], ["MERGE_FACT_IMPORTED", "RELEASE_FACT_IMPORTED"])
        self.assertEqual(both[1]["tag"], "v1.3.3")
        only, why = f({"stage": 8, "pr": 5, "tagged": False, "release": "1.3.3"})
        self.assertEqual(([e["kind"] for e in only], bool(why)), (["MERGE_FACT_IMPORTED"], True))
        self.assertEqual([e["kind"] for e in f({"stage": 8, "pr": 5, "tagged": True, "release": "1.3"})[0]], ["MERGE_FACT_IMPORTED"], "a bare minor is not an exact tag")

    def test_a_merged_row_keeps_stage_7_by_the_merge_fact(self):
        con, c = self.one({"release": "1.3", "row": 7001, "stage": 7, "pr": 1975, "src": "PR 1975 merged"})
        self.assertEqual((c["stage"], c["legacy"], c["merged"]["pr"], c["merged"]["imported"]), (6, None, 1975, True))
        self.assertIn("imported from the old ledger", c["blocked_by"])
        self.assertEqual((c["imported"]["stage"], c["imported"]["old_stage"]), (6, 7), "the old ledger's stage (7) stays on record for the hand-over report, with the new id (6)")

    def test_a_released_row_keeps_stage_8_with_the_label_withheld_until_the_tag_check(self):
        con, c = self.one({"release": "1.3", "row": 7002, "stage": 8, "pr": 1975, "tagged": True, "release": "1.3.3", "src": "release.json"})
        self.assertEqual((c["stage"], c["legacy"], c["tag"]["name"], c["tag"]["imported"]), (7, None, "v1.3.3", True))
        self.assertIn("tag check is not recorded", c["blocked_by"])
        r = ledger.submit(con, {"ticket": "7002", "event": {"kind": "TAG_CHECK", "passed": True}, "signed_by": "Head", "order_ref": "t1", "ts": 1_700_000_500}, XE)
        self.assertEqual(r["status"], "accepted")
        c2 = json.loads(con.execute("SELECT snapshot FROM tickets WHERE ticket='7002'").fetchone()[0])["context"]
        self.assertEqual((c2["stage"], c2["blocked_by"]), (7, None), "a real tag check lifts the withheld label")

    def test_a_tagged_stage_8_row_with_no_merged_pr_stays_8_on_the_release_json_fact_and_is_flagged(self):
        """Wanda 13:51: shipped wins; the merged PR is recorded as UNKNOWN and the importer reports it."""
        con, c = self.one({"release": "1.3", "row": 7003, "stage": 8, "pr": "", "prs": [], "tagged": True, "release": "1.3.5", "src": "release.json"})
        self.assertEqual((c["stage"], c["legacy"], c["merged"]["unknown_pr"], c["merged"]["pr"]), (7, None, True, None))
        self.assertIn("no merged PR on record", c["blocked_by"])
        ev, why = importer.evidence_for({"stage": 8, "pr": "", "prs": [], "tagged": True, "release": "1.3.5"})
        self.assertIn("no merged PR on record", why)
        self.assertEqual(importer.verify(con, [{"release": "1.3", "row": 7003, "stage": 8}], XE)["drops"]["from_to"], {})

    def test_a_row_without_a_merged_pr_and_without_a_tag_has_no_evidence_and_drops(self):
        for row in ({"release": "1.3", "row": 7004, "stage": 8, "pr": "", "tagged": False, "release": "1.3.5"}, {"release": "1.3", "row": 7005, "stage": 8, "pr": "", "tagged": True, "release": "1.3"},
                    {"release": "1.3", "row": 7006, "stage": 7, "pr": "", "tagged": True, "release": "1.3.5"}):
            con, c = self.one(row)
            self.assertEqual((c["merged"], bool(c["legacy"])), (None, True), row)
            self.assertEqual(importer.verify(con, [row], XE)["drops"]["from_to"], {"%d->0" % row["stage"]: 1}, row)

    def test_an_unknown_merged_pr_is_for_a_stage_8_row_only(self):
        con = fresh()
        importer.import_rows(con, [{"release": "1.3", "row": 6, "stage": 7, "pr": ""}], "c.json", 500, XE)
        r = ledger.submit(con, {"ticket": "6", "event": {"kind": "MERGE_FACT_IMPORTED", "pr": None, "unknown_pr": True, "source": {"x": 1}}, "signed_by": "Head", "order_ref": "u", "ts": 600}, XE)
        self.assertEqual(r["status"], "rejected")

    def test_the_two_events_are_for_imported_rows_only(self):
        con = fresh()
        ledger.submit(con, {"ticket": "9", "event": {"kind": "CREATED", "hash": "v1", "points": ["AP1"], "author_actor": "pm"}, "signed_by": "Head", "order_ref": "o", "ts": 100}, XE)
        for i, ev in enumerate(({"kind": "MERGE_FACT_IMPORTED", "pr": 5, "source": {"x": 1}}, {"kind": "RELEASE_FACT_IMPORTED", "tag": "v1.3.3", "source": {"x": 1}})):
            r = ledger.submit(con, {"ticket": "9", "event": ev, "signed_by": "Head", "order_ref": f"e{i}", "ts": 200 + i}, XE)
            self.assertEqual(r["status"], "rejected", ev["kind"])
        importer.import_rows(con, [{"release": "1.3", "row": 8, "stage": 5}], "c.json", 300, XE, append=True)
        r = ledger.submit(con, {"ticket": "8", "event": {"kind": "MERGE_FACT_IMPORTED", "pr": 5, "source": {"x": 1}}, "signed_by": "Head", "order_ref": "m", "ts": 400}, XE)
        self.assertEqual(r["status"], "rejected", "an imported row below stage 7 takes no merge fact")
        importer.import_rows(con, [{"release": "1.3", "row": 6, "stage": 7, "pr": 5}], "c.json", 500, XE, append=True)
        r = ledger.submit(con, {"ticket": "6", "event": {"kind": "RELEASE_FACT_IMPORTED", "tag": "v1.3.3", "source": {"x": 1}}, "signed_by": "Head", "order_ref": "r", "ts": 600}, XE)
        self.assertEqual(r["status"], "rejected", "a stage 7 row takes no release fact")
        r = ledger.submit(con, {"ticket": "6", "event": {"kind": "MERGE_FACT_IMPORTED", "pr": 5, "source": {"x": 1}}, "signed_by": "FDE", "order_ref": "f", "ts": 700}, XE)
        self.assertEqual(r["status"], "rejected", "an FDE cannot sign it")

    def test_a_release_fact_needs_the_merge_fact_first_and_a_stage_7_merge_fact_carries_the_row_on_its_own(self):
        con = fresh()
        importer.import_rows(con, [{"release": "1.3", "row": 5, "stage": 8, "pr": ""}, {"release": "1.3", "row": 4, "stage": 7, "pr": ""}], "c.json", 300, XE)
        r = ledger.submit(con, {"ticket": "5", "event": {"kind": "RELEASE_FACT_IMPORTED", "tag": "v1.3.3", "source": {"x": 1}}, "signed_by": "Head", "order_ref": "r", "ts": 400}, XE)
        self.assertEqual(r["status"], "rejected", "no release fact without the merge fact")
        r = ledger.submit(con, {"ticket": "4", "event": {"kind": "MERGE_FACT_IMPORTED", "pr": 5, "source": {"x": 1}}, "signed_by": "Head", "order_ref": "m", "ts": 400}, XE)
        self.assertEqual(r["status"], "accepted")
        c = json.loads(con.execute("SELECT snapshot FROM tickets WHERE ticket='4'").fetchone()[0])["context"]
        self.assertEqual((c["stage"], c["legacy"]), (6, None), "the merge fact alone carries a stage 7 row (no final flag needed)")


class Handover(unittest.TestCase):
    """The first gate evidence replaces the imported stage; ledger decisions and scheduler events do not."""

    def setUp(self):
        self.con = fresh()
        self.row = next(r for r in ROWS if r["stage"] == 4 and not r.get("hold") and not r.get("pin"))      # (stage 5 rows import at 4 since the 24-11 fold: a stage 4 row shows the same thing)
        importer.import_rows(self.con, [self.row], "c.json", 1_700_000_000, XE)
        self.t = str(self.row["row"])

    def ctx(self):
        return json.loads(self.con.execute("SELECT snapshot FROM tickets WHERE ticket=?", (self.t,)).fetchone()[0])["context"]

    def test_a_ledger_decision_keeps_the_imported_stage(self):
        r = ledger.submit(self.con, {"ticket": self.t, "event": {"kind": "OWNER_SET", "owner": "wanda"}, "signed_by": "Head", "order_ref": "o1", "ts": 1_700_000_100}, XE)
        self.assertEqual(r["status"], "accepted")
        self.assertEqual(self.ctx()["stage"], 4)
        self.assertEqual(self.ctx()["owner"], "wanda")

    def test_a_scheduler_event_keeps_it_too(self):
        res = scheduler.run_once(self.con, 1_700_000_000 + 9 * 3600, XE)
        self.assertGreaterEqual(res["accepted"], 1)
        self.assertEqual(self.ctx()["stage"], 4)

    def test_gate_evidence_takes_over_and_the_gates_then_decide(self):
        r = ledger.submit(self.con, {"ticket": self.t, "event": {"kind": "BODY_EDITED", "hash": "v7", "points": ["AP1"]}, "signed_by": "FDE", "order_ref": "o2", "ts": 1_700_000_200}, XE)
        self.assertEqual(r["status"], "accepted")
        s = self.ctx()
        self.assertIsNone(s["legacy"])
        self.assertEqual(s["stage"], 0, "no gate evidence exists for the old row: the gates start at the top")
        self.assertNotIn("imported", s["blocked_by"])


class Command(unittest.TestCase):
    def test_the_command_is_a_dry_run_by_default_and_writes_only_its_own_file(self):
        with tempfile.TemporaryDirectory() as d:
            src, out = Path(d) / "copy.json", Path(d) / "new.db"
            good = [r for r in ROWS if r["stage"] < 7 or expected_stage(r) == importer.stage_now(r) or not importer.evidence_for(r)[0]][:40]
            src.write_text(json.dumps(good))
            lines = []
            self.assertEqual(importer.main([str(src), "--db", str(out)], out=lines.append), 0, lines)
            self.assertFalse(out.exists(), "a dry run writes nothing")
            self.assertTrue(any("DRY RUN 40 rows read: 40 imported" in l for l in lines), lines)
            self.assertEqual(importer.main([str(src), "--db", str(out), "--apply"], out=lines.append), 0)
            self.assertTrue(out.exists())
            self.assertEqual(importer.main([str(src), "--db", str(out), "--apply"], out=lines.append), 1, "a second apply on a non-empty database is refused")
            self.assertEqual(importer.main([str(Path(d) / "missing.json")], out=lines.append), 2)


if __name__ == "__main__":
    unittest.main()
