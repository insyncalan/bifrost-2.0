"""Row 2131: the pickup claim is read from the claims map, else the KV row owner, else [] (read, none). A row with no owner is skipped with its own reason and blocks no later row.
Nothing real is read: fake readers from test_pickup_inputs."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, os.path.join(HERE, ".."))
import pickup_inputs as pi  # noqa: E402
from bifrost import entry_check as e  # noqa: E402
import pickup_path as pp  # noqa: E402
from bifrost.ready import five_items_hash  # noqa: E402
from tests.test_pickup_inputs import ROWS, Src, Tmp, body, good_stamp  # noqa: E402
from tests.test_w5_1b_entry_check import facts, why  # noqa: E402

NO_OWNER = "no owner: row %s has no owner in the claims map or the KV row"


def rows_with(**owners):
    r = {k: dict(v) for k, v in ROWS.items()}
    for t, o in owners.items():
        r[t.lstrip("r")]["owner"] = o
    return r


GOOD = body("".join("%d. c (NEW) | test: engine/tests/test_new.py::test_a%d\n" % (i, i) for i in range(1, 6)))      # passes the ready lint (5 cases)


def good_docs(*tickets):
    """Dum-E copies with the good body and a current REVIEW stamp"""
    return {t: {"title": "Bifrost Defect: row %s thing" % t, "body": GOOD, "comments": [{"body": good_stamp(GOOD)}]} for t in tickets}


def rows_ready(**owners):
    """stage 1 KV rows with the ready hash of the good body"""
    return {t.lstrip("r"): {"stage": 1, "stage_numbering": 2, "owner": o, "ready_hash": five_items_hash(GOOD)} for t, o in owners.items()}


def decide(rows, queue, files):
    """the inputs build() made, handed to the real pickup_path.kv_decide (a dry tick: no apply)"""
    data = {k.replace("-", "_"): v for k, v in files.items()}
    data["queue"] = list(queue)
    return pp.kv_decide(rows, list(queue), "a" * 40, pp.kv_pickup("pick up (06-12-2026 23:30)", now=0), data)


class Claims(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.co = {"bifrost": self.d, "clark": self.d}

    def test_the_map_owner_is_read(self):
        """regression pin: passes before the fix too (the map was always read)"""
        files, _n = pi.build(["10"], {"10": "banner"}, Src(rows=rows_with(r10=None)), self.co)      # row 2396: was KV owner "kv-x" (the map won); the map is read only for a row with no owner
        self.assertEqual(files["claims"], {"10": ["banner"]})

    def test_the_claim_falls_back_to_the_kv_owner(self):
        files, _n = pi.build(["10"], {}, Src(rows=rows_with(r10="kv-x")), self.co)
        self.assertEqual(files["claims"], {"10": ["kv-x"]})

    def test_a_row_with_no_owner_is_one_skip_and_blocks_nothing(self):
        """AP3: three queue rows, the no-owner row first and TWO rows behind it. Facts built by pickup_inputs.build (real), decided by pickup_path.kv_decide (real, pure); the readers (KV, Dum-E store, git) are fakes.
        LIMIT: the live readers and the tower KV are not run."""
        rows = rows_ready(r10="", r13="cap", r14="stark")
        files, notes = pi.build(["10", "13", "14"], {}, Src(docs=good_docs("10", "13", "14"), rows=rows), self.co)
        self.assertEqual(notes, [])
        self.assertEqual(files["claims"], {"10": [], "13": ["cap"], "14": ["stark"]})      # read, none; never an absent entry
        out = decide(rows, ["10", "13", "14"], files)
        self.assertEqual([(r["ticket"], r["action"]) for r in out], [("10", "skip"), ("13", "pick"), ("14", "pick")])
        self.assertEqual([x["check"] for x in out[0]["check"]["failing"]], ["claim"])      # one skip, one reason
        self.assertEqual(why(out[0]["check"], "claim"), [NO_OWNER % "10"])
        self.assertIn(NO_OWNER % "10", out[0]["skipped"])
        for r in out[1:]:      # both rows behind are decided: no failing check at all, not even queue_order
            self.assertEqual((r["check"]["result"], r["check"]["failing"]), ("pass", []), r["ticket"])
        # the queue walk on bare facts: the no-owner row ahead settles (a true failure), the rows behind it are the top
        rows3 = [facts(ticket="10", queue_top=None, claim={"owners": []}), facts(ticket="11", queue_top=None), facts(ticket="12", queue_top=None)]
        self.assertEqual(why(e.entry_check(facts(ticket="11", queue_rows=rows3)), "queue_order"), [])
        rows4 = [facts(ticket="10", queue_top=None, claim={"owners": []}), facts(ticket="11", queue_top=None, claim={"owners": []}), facts(ticket="12", queue_top=None)]
        self.assertEqual(why(e.entry_check(facts(ticket="12", queue_rows=rows4)), "queue_order"), [])      # two no-owner rows ahead: row 12 is the top
        # the old blanket: an unread claim (None) is undecided and DOES block the rows behind it, so the no-owner row must never be that
        rows = [facts(ticket="10", queue_top=None, claim=None), facts(ticket="11", queue_top=None)]
        _top, _nc, _skipped, unread = e.queue_walk(rows, "11")      # row 2200 (main): an unread row ahead is listed as unread (never picked), never as a failed row
        self.assertEqual([u["ticket"] for u in unread], ["10"])
        _top, _nc, skipped3, unread3 = e.queue_walk(rows3, "11")      # the no-owner row is a settled failure: skipped, not unread
        self.assertEqual(([s["ticket"] for s in skipped3], unread3), (["10"], []))

    def test_an_unreadable_claim_source_is_not_checked(self):
        class Bad(Src):
            def rows(self):
                raise pi.NotChecked("NOT CHECKED: the KV rows were not read")
        files, notes = pi.build(["10"], {}, Bad(), self.co)
        self.assertEqual(files, {})
        self.assertTrue(notes and notes[0].startswith("NOT CHECKED"))
        self.assertTrue(why(e.entry_check(facts(claim=None)), "claim")[0].startswith(e.NC))      # no claim at all stays the not-read text

    def test_hostile_owners_read_as_none(self):
        """pin: a whitespace-only or non-str KV owner is read, none ([]), never a crash or an absent entry"""
        for bad in ("   ", "\t\n", ["a"], {"a": 1}, None, 7):
            files, _n = pi.build(["10"], {}, Src(rows=rows_with(r10=bad)), self.co)
            self.assertEqual(files["claims"], {"10": []}, repr(bad))

    def test_a_queue_row_absent_from_the_kv_rows_reads_none(self):
        """pin: the doc exists, the KV row does not"""
        rows = {k: v for k, v in ROWS.items() if k != "10"}
        files, _n = pi.build(["10"], {}, Src(rows=rows), self.co)
        self.assertEqual(files["claims"], {"10": []})

    def test_the_map_owner_is_taken_as_is_not_matched_to_the_kv_owner(self):
        """pin (row 2188, PM ruling 2(1)): the map is read as one lower-case name ('Banner' -> 'banner'), not verbatim; row 2396: only for a row with no KV owner (was KV owner 'wanda' and the map won)"""
        files, _n = pi.build(["10"], {"10": "Banner"}, Src(rows=rows_with(r10=None)), self.co)
        self.assertEqual(files["claims"], {"10": ["banner"]})

    def test_a_kv_owner_is_stripped(self):
        """pin"""
        files, _n = pi.build(["10"], {}, Src(rows=rows_with(r10="  kv-x ")), self.co)
        self.assertEqual(files["claims"], {"10": ["kv-x"]})


def owned_factory():
    return Src(docs=good_docs("10", "13"), rows=rows_ready(r10="parker", r13="wanda"))


class DryTick(Tmp):
    def test_a_dry_tick_with_owned_rows_is_clean(self):
        """AP4: pickup_inputs.main with an EMPTY claims map and owned KV rows -> rc 0, one owner per queue row; those files go to the real pickup_path.kv_decide (dry): picked ['10','13'], skipped [] and no row failing a check.
        LIMIT: the real tick on the tower (live KV, cron) is not run here; the fake readers are handed in."""
        c = os.path.join(self.d, "c.json")
        with open(c, "w") as fh:
            json.dump({}, fh)
        q = os.path.join(self.d, "q.json")
        with open(q, "w") as fh:
            json.dump(["10", "13"], fh)
        rc = pi.main(["--queue", q, "--out", os.path.join(self.d, "out"), "--claims-map", c, "--checkout", self.d, "--clark-checkout", self.d, "--sources", "%s:owned_factory" % __name__])
        self.assertEqual(rc, 0)
        claims = self.out("claims")
        self.assertEqual(claims, {"10": ["parker"], "13": ["wanda"]})
        files = {n: self.out(n) for n in pi.NAMES if os.path.exists(os.path.join(self.d, "out", n + ".json"))}
        out = decide(rows_ready(r10="parker", r13="wanda"), ["10", "13"], files)
        self.assertEqual([r["ticket"] for r in out if r["action"] == "pick"], ["10", "13"])      # picked 2
        self.assertEqual([(r["ticket"], r.get("skipped")) for r in out if r["action"] == "skip"], [])      # skipped 0
        for r in out:
            self.assertEqual(r["check"]["failing"], [], r["ticket"])


class ListOwnerPin(unittest.TestCase):
    def test_a_kv_owner_that_is_a_list_reads_as_no_owner_pending_ruling(self):
        # the PM ruled 23:31: list owner = no owner, reason says not a single name; name kept (test honesty)
        d = tempfile.mkdtemp()
        rows = rows_ready(r10=["a", "b"])
        files, _n = pi.build(["10"], {}, Src(rows=rows_with(r10=["a", "b"])), {"bifrost": d, "clark": d})
        self.assertEqual(files["claims"], {"10": []})
        files = {"claims": {"10": []}, "deps": {"10": []}, "files": {"10": []}, "bodies": {"10": GOOD}, "stamps": {"10": "current"}, "adds": {"10": []}, "on_main": []}
        out = decide(rows, ["10"], files)
        self.assertEqual(out[0]["action"], "skip")
        self.assertIn("no owner: row 10 owner is not a single name", " ".join(map(str, out[0]["check"]["failing"])))
        self.assertIn("not a single name", out[0]["skipped"])


class BlankMapOwner(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.co = {"bifrost": self.d, "clark": self.d}

    def claims(self, mapowner, kvowner):
        files, _n = pi.build(["10"], {"10": mapowner}, Src(rows=rows_with(r10=kvowner)), self.co)
        return files["claims"]["10"]

    def test_a_blank_map_owner_falls_to_the_kv_owner(self):
        for m in ("", " ", "  \t", None, 5, True, float("nan"), ["x"], {}):
            with self.subTest(m=m):
                if m in (["x"], 5, True) or m != m:      # row 2131 fix (read 3): a list, number, bool or NaN in the map is not replaced by the KV owner ([None] = not a name; pickup_path says so)
                    self.assertEqual(self.claims(m, "kv-x"), [None])
                    continue
                if isinstance(m, str):      # row 2188 (AP1): a blank map value is kept as blank (never a lead, never the KV owner) with ONE NOT CHECKED note
                    files, notes = pi.build(["10"], {"10": m}, Src(rows=rows_with(r10="kv-x")), self.co)
                    self.assertEqual(files["claims"]["10"], [""])
                    self.assertEqual(len([n for n in notes if n.startswith("NOT CHECKED")]), 1)
                    continue
                self.assertEqual(self.claims(m, "kv-x"), ["kv-x"])

    def test_a_blank_map_owner_with_no_kv_owner_is_no_owner(self):
        for m in ("", " ", "\n ", None, 5):
            for k in (None, "", "  "):
                with self.subTest(m=m, k=k):
                    self.assertEqual(self.claims(m, k), [None] if m == 5 else ([""] if isinstance(m, str) else []))      # row 2131 fix: 5 is not "no owner" ([None] = not a name); row 2188: a blank text is kept blank

    def test_a_map_owner_is_stripped(self):
        self.assertEqual(self.claims(" banner ", None), ["banner"])      # row 2396: was KV owner "kv-x"; the map is read only for a row with no owner


class BuilderOrder(unittest.TestCase):
    def test_a_kv_owned_row_with_no_map_claim_is_picked_and_gets_a_pooled_builder_not_the_owner(self):
        """Covers builder_assign_tick ONLY. signal_builders (the path pickup_cron.sh runs) orders the claim owner, not a pool builder: see test_signal_builders_sends_to_the_claim_owner (open PM question).
        #988 builder order: the KV owner only makes the row pickable (claim gate); builder_assign never reads owner/claims, so the builder comes from the --builders pool, never the owner.
        Real: pickup_inputs.build, pickup_path.kv_decide (dry), builder_assign_tick.main (dry). Fakes: the readers and the KV row store.
        LIMIT: the live tower KV and the cron tick are not run."""
        from tests.test_builder_assign_tool import FakeKV, run, bfile
        d = tempfile.mkdtemp()
        rows = rows_ready(r10="banner", r11="")      # 10: KV owner only (no map claim); 11: no owner anywhere
        files, _n = pi.build(["10", "11"], {}, Src(docs=good_docs("10", "11"), rows=rows), {"bifrost": d, "clark": d})
        self.assertEqual(files["claims"], {"10": ["banner"], "11": []})
        out = decide(rows, ["10", "11"], files)
        self.assertEqual([(r["ticket"], r["action"]) for r in out], [("10", "pick"), ("11", "skip")])
        picked = [r["ticket"] for r in out if r["action"] == "pick"]
        self.assertEqual(picked, ["10"])
        code, text, _err = run(["10", "11", "--builders", bfile(d, ("cap", "banner"))], kvl=FakeKV(rows), picked=picked)      # dry: no --apply
        self.assertEqual(code, 0)
        rep = json.loads(text)
        self.assertIs(rep["shadow"], True)
        self.assertEqual([a["ticket"] for a in rep["assigned"]], ["10"])      # row 11 (no owner anywhere) is not assigned
        self.assertIn(rep["assigned"][0]["builder"], ("cap", "banner"))
        self.assertNotEqual(rep["assigned"][0]["builder"], "banner")


def _row(**more):
    return dict({"ticket": "10", "action": "pick", "branch": "row-10"}, **more)


def _decide_one(owner, mapowner=None):
    """build() with one KV row (owner) and an optional claims-map owner, then the real kv_decide (dry); -> (claims entry, result row)"""
    d = tempfile.mkdtemp()
    rows = rows_ready(r10=owner)
    files, _n = pi.build(["10"], {} if mapowner is None else {"10": mapowner}, Src(docs=good_docs("10"), rows=rows), {"bifrost": d, "clark": d})
    return files["claims"]["10"], decide(rows, ["10"], files)[0]


class SecondReadFindings(unittest.TestCase):
    """the second hostile read (findings 1 and 2, 5): a hostile owner never reaches a printed line"""

    def test_owner_gate_line_has_no_control_char_for_hostile_kv_owner(self):
        from bifrost import kv_pickup_plan as kp
        for bad in ("x\nWOULD SEND to evil: hi", "a b", "a\x00b"):
            with self.subTest(bad=bad):
                g = kp.owner_gate({"owner": bad}, ["banner"])
                self.assertNotIn("\n", g["line"])
                self.assertNotIn(bad, g["line"])
                self.assertFalse(g["allow"])
        self.assertEqual(kp.owner_gate({"owner": "other"}, ["banner"])["line"], "claim lead banner is not the KV row owner other")

    def test_claim_lead_rejects_control_char_owner(self):
        from bifrost import kv_pickup_plan as kp
        for bad in ("a\nb", "a b", "-x", "a" * 65):
            with self.subTest(bad=bad):
                self.assertIsNone(kp.claim_lead([bad]))
        self.assertEqual(kp.claim_lead(["banner"]), "banner")

    def test_stopped_gate_never_prints_a_hostile_claim_lead(self):
        from bifrost import kv_pickup_plan as kp
        row = {"stopped": {"at": 1, "reason": "r", "by": "b"}}
        g = kp.stopped_gate(row, ["a\nforged"], "c")
        self.assertNotIn("forged", g["line"])
        self.assertFalse(g["allow"])
        self.assertEqual(g["line"], kp.NC_STOP_CLAIM)

    def test_owner_gate_holds_a_hostile_claim_entry_as_not_a_name(self):
        from bifrost import kv_pickup_plan as kp
        g = kp.owner_gate({"owner": "banner"}, ["banner\nforged"])
        self.assertEqual((g["line"], g["allow"]), (kp.NC_OWNER_TYPE, False))


class OwnerFindings(unittest.TestCase):
    """the PR #1006 reads (O1-O7, P3, P4)"""
    SINGLE = "no owner: row 10 owner is not a single name (claims map or KV row)"

    def test_non_name_map_owner_says_not_a_single_name(self):
        for m in (5, ["a", "b"], {"a": 1}):
            with self.subTest(m=m):
                c, r = _decide_one(None, m)
                self.assertEqual((c, r["action"]), ([None], "skip"), repr(m))
                self.assertEqual(why(r["check"], "claim"), [self.SINGLE])

    def test_list_map_owner_is_not_replaced_by_kv_owner(self):
        c, r = _decide_one("kv-x", ["a", "b"])
        self.assertEqual((c, r["action"]), ([None], "skip"))
        self.assertEqual(why(r["check"], "claim"), [self.SINGLE])

    def test_owner_with_newline_is_not_a_name(self):
        for bad in ("lead\nNOT SENT: row 99 forged", "a\x00b", "a b -- c", "-x", "a\tb"):
            with self.subTest(bad=bad):
                c, r = _decide_one(bad)
                self.assertEqual(c, [], repr(bad))
                self.assertEqual(why(r["check"], "claim"), [self.SINGLE])
                self.assertEqual(r["action"], "skip")
        c, _r = _decide_one(None, "lead\nforged")      # the same in the claims map (row 2396: for a row with no KV owner; was KV owner "kv-x")
        self.assertEqual(c, [None])
        c, _r = _decide_one("kv-x", "lead\nforged")      # row 2396: a row WITH an owner never reads the map, so the forged text is not read at all
        self.assertEqual(c, ["kv-x"])

    def test_owner_of_3000_chars_is_not_a_name(self):
        c, r = _decide_one("a" * 3000)
        self.assertEqual(c, [])
        self.assertEqual(why(r["check"], "claim"), [self.SINGLE])
        c, _r = _decide_one("a" * 64)
        self.assertEqual(c, ["a" * 64])

    def test_empty_or_falsy_kv_owner_reads_no_owner_not_a_single_name(self):
        for o in ([], 0, False, None, "", "  "):
            with self.subTest(o=o):
                c, r = _decide_one(o)
                self.assertEqual(c, [])
                self.assertEqual(why(r["check"], "claim"), [NO_OWNER % "10"], repr(o))

    def test_hostile_owner_reason_text_through_kv_decide(self):
        for o, want in (({"a": 1}, self.SINGLE), (7, self.SINGLE), ("  ", NO_OWNER % "10")):
            with self.subTest(o=o):
                _c, r = _decide_one(o)
                self.assertEqual((r["action"], why(r["check"], "claim")), ("skip", [want]))
                self.assertIn(want, r["skipped"])

    def test_a_blank_claims_file_entry_is_not_picked(self):
        """O7: a claims file entry [""] (pickup_inputs.build never writes it) is not a name: no pick; row 2162 (main): NOT CHECKED, not the no-owner skip"""
        d = tempfile.mkdtemp()
        rows = rows_ready(r10="parker")
        files, _n = pi.build(["10"], {}, Src(docs=good_docs("10"), rows=rows), {"bifrost": d, "clark": d})
        files["claims"] = {"10": [""]}
        r = decide(rows, ["10"], files)[0]
        self.assertEqual(r["action"], "skip")
        self.assertIn("NOT CHECKED", r["skipped"])

    def test_a_map_owner_that_differs_from_the_kv_owner_skips(self):
        """P4, re-pinned by row 2396 (was: the map wins, owner_gate skips with "claim lead banner is not the KV row owner wanda"): a map entry that differs from the KV owner no longer blocks; the lead is the KV owner and the row is picked"""
        c, r = _decide_one("wanda", "banner")
        self.assertEqual((c, r["action"]), (["wanda"], "pick"))

    def test_an_unreadable_claims_map_exits_2_and_names_the_file(self):
        """AP5 / P3"""
        import io
        from contextlib import redirect_stdout
        d = tempfile.mkdtemp()
        q = os.path.join(d, "q.json")
        with open(q, "w") as fh:
            json.dump(["10"], fh)
        missing = os.path.join(d, "no-such-claims.json")
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = pi.main(["--queue", q, "--out", os.path.join(d, "out"), "--claims-map", missing, "--checkout", d])
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: queue or claims map not read (%s: FileNotFoundError)" % missing, buf.getvalue())

    def test_signal_builders_sends_to_the_claim_owner(self):
        """OPEN PM QUESTION: with the KV owner in claims.json, signal_builders (the path pickup_cron.sh runs) orders the claim owner (here the KV-only owner), not a pool builder. Behaviour unchanged by this row; row 2162 adds --builders gating."""
        import argparse
        import pickup_tick_run as ptr
        d = tempfile.mkdtemp()
        rows = rows_ready(r10="banner")
        files, _n = pi.build(["10"], {}, Src(docs=good_docs("10"), rows=rows), {"bifrost": d, "clark": d})
        self.assertEqual(files["claims"], {"10": ["banner"]})
        paths = {}
        for k in ("claims", "repos", "heads"):
            paths[k] = os.path.join(d, k + ".json")
            with open(paths[k], "w") as fh:
                json.dump(files[k], fh)
        out = decide(rows, ["10"], files)
        self.assertEqual(out[0]["action"], "pick")
        text = json.dumps({"head": "a" * 40, "rows": out}, indent=1)
        for k, v in (("titles", {"10": "Row ten"}), ("builders", ["banner"])):      # row 2169 (title needed) and row 2162 (--builders lead registry) on main
            with open(os.path.join(d, k + ".json"), "w") as fh:
                json.dump(v, fh)
        a = argparse.Namespace(claims=paths["claims"], repos=paths["repos"], heads=paths["heads"], titles=os.path.join(d, "titles.json"), builders=os.path.join(d, "builders.json"), apply=False, order_sender=None)
        lines = []
        ptr.signal_builders(a, text, lines.append, None)
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("WOULD SEND to banner: "), lines)


class ReadThreeFindings(unittest.TestCase):
    def test_a_look_alike_letter_owner_is_not_a_name(self):
        from bifrost import kv_pickup_plan as kp
        self.assertIsNone(kp.owner_name("W\u0430nda"))      # Cyrillic a
        self.assertEqual(kp.owner_name("wanda"), "wanda")

    def test_a_fifo_claims_map_is_not_read_and_does_not_hang(self):
        import io
        from contextlib import redirect_stdout
        d = tempfile.mkdtemp()
        q = os.path.join(d, "q.json")
        with open(q, "w") as fh:
            json.dump(["10"], fh)
        fifo = os.path.join(d, "map.fifo")
        os.mkfifo(fifo)
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = pi.main(["--queue", q, "--out", os.path.join(d, "out"), "--claims-map", fifo, "--checkout", d])
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: queue or claims map not read", buf.getvalue())

    def test_a_deeply_nested_claims_map_is_not_checked_not_a_crash(self):
        import io
        from contextlib import redirect_stdout
        d = tempfile.mkdtemp()
        q = os.path.join(d, "q.json")
        with open(q, "w") as fh:
            json.dump(["10"], fh)
        m = os.path.join(d, "m.json")
        with open(m, "w") as fh:
            fh.write("[" * 100000)
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = pi.main(["--queue", q, "--out", os.path.join(d, "out"), "--claims-map", m, "--checkout", d])
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", buf.getvalue())
