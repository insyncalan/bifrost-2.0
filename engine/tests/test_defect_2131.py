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
from tests.test_pickup_inputs import ROWS, Src, Tmp  # noqa: E402
from tests.test_w5_1b_entry_check import facts, why  # noqa: E402

NO_OWNER = "no owner: row %s has no owner in the claims map or the KV row"


def rows_with(**owners):
    r = {k: dict(v) for k, v in ROWS.items()}
    for t, o in owners.items():
        r[t.lstrip("r")]["owner"] = o
    return r


class Claims(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.co = {"bifrost": self.d, "clark": self.d}

    def test_the_map_owner_is_read(self):
        """regression pin: passes before the fix too (the map was always read)"""
        files, _n = pi.build(["10"], {"10": "lead-a"}, Src(rows=rows_with(r10="kv-x")), self.co)
        self.assertEqual(files["claims"], {"10": ["lead-a"]})

    def test_the_claim_falls_back_to_the_kv_owner(self):
        files, _n = pi.build(["10"], {}, Src(rows=rows_with(r10="kv-x")), self.co)
        self.assertEqual(files["claims"], {"10": ["kv-x"]})

    def test_a_row_with_no_owner_is_one_skip_and_blocks_nothing(self):
        files, _n = pi.build(["10", "11"], {}, Src(rows=rows_with(r10="", r11="lead-b")), self.co)
        self.assertEqual(files["claims"], {"10": [], "11": ["lead-b"]})      # read, none; never an absent entry
        got = e.entry_check(facts(ticket="10", queue_top="10", claim={"owners": files["claims"]["10"]}))
        self.assertEqual([x["check"] for x in got["failing"]], ["claim"])
        self.assertEqual(why(got, "claim"), [NO_OWNER % "10"])
        self.assertEqual(why(e.entry_check(facts(ticket="11", queue_top="11", claim={"owners": files["claims"]["11"]})), "claim"), [])
        # the queue walk: the no-owner row ahead settles (a true failure), the row behind it is the top
        rows = [facts(ticket="10", queue_top=None, claim={"owners": []}), facts(ticket="11", queue_top=None)]
        self.assertEqual(why(e.entry_check(facts(ticket="11", queue_rows=rows)), "queue_order"), [])
        # the old blanket: an unread claim (None) is undecided and DOES block the rows behind it, so the no-owner row must never be that
        rows = [facts(ticket="10", queue_top=None, claim=None), facts(ticket="11", queue_top=None)]
        self.assertTrue(why(e.entry_check(facts(ticket="11", queue_rows=rows)), "queue_order"))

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
        """pin: the map wins verbatim; a case difference with the KV owner is not reconciled"""
        files, _n = pi.build(["10"], {"10": "Lead-A"}, Src(rows=rows_with(r10="lead-a")), self.co)
        self.assertEqual(files["claims"], {"10": ["Lead-A"]})

    def test_a_kv_owner_is_stripped(self):
        """pin"""
        files, _n = pi.build(["10"], {}, Src(rows=rows_with(r10="  kv-x ")), self.co)
        self.assertEqual(files["claims"], {"10": ["kv-x"]})


def owned_factory():
    return Src(rows=rows_with(r10="kv-a", r11="kv-b"))


class DryTick(Tmp):
    def test_a_dry_tick_with_owned_rows_is_clean(self):
        """pickup_inputs.main with an EMPTY claims map and owned KV rows: rc 0 and a claim of one owner for every queue row, which is what the entry check needs for skipped=0.
        LIMIT: the real pickup_path tick is not run here (needs the tower KV)."""
        c = os.path.join(self.d, "c.json")
        with open(c, "w") as fh:
            json.dump({}, fh)
        q = os.path.join(self.d, "q.json")
        with open(q, "w") as fh:
            json.dump(["10", "11"], fh)
        rc = pi.main(["--queue", q, "--out", os.path.join(self.d, "out"), "--claims-map", c, "--checkout", self.d, "--clark-checkout", self.d, "--sources", "%s:owned_factory" % __name__])
        self.assertEqual(rc, 0)
        claims = self.out("claims")
        self.assertEqual(claims, {"10": ["kv-a"], "11": ["kv-b"]})
        for t, o in claims.items():
            self.assertEqual(why(e.entry_check(facts(ticket=t, queue_top=t, claim={"owners": o})), "claim"), [])
