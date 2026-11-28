"""P8-17 / P8-18 / P8-19 (done.json D10): the two-lead READY gate and the no-partial-epic gate in engine/release/cut_ready.py, and its call from cut_plan.make_plan.
LIMIT: plain-data snapshots, a scratch ledger written through the real ledger gateway; no real lead, no real Mergify run, no real release is exercised."""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "release"))
sys.path.insert(0, str(ROOT))
import cut_plan  # noqa: E402
import cut_ready  # noqa: E402
from bifrost import dume  # noqa: E402

SHA, OTHER = "a" * 40, "b" * 40
NOON = "2026-11-27T12:00:00+04:00"


def says(lead, ready=True, evidence="ran the suite on the sha: Ran 4000 OK", sha=SHA):
    return {"lead": lead, "sha": sha, "evidence": evidence, "ready": ready}


def epic(name, *merged, title="DEFAULT"):
    """An epic with one part per flag of `merged`."""
    return {"epic": name, "title": "Epic - %d Features %s description" % (len(merged), name) if title == "DEFAULT" else title,
            "parts": [{"row": "%s-%d" % (name, i), "merged": m} for i, m in enumerate(merged)]}


def snap(ready=None, resolutions=None, epics=None, n=5):
    merges = [{"row": "r%d" % i, "pr": i, "merge_sha": "m%d" % i, "files": ["src/clark/app.py"]} for i in range(n)]
    s = {"last_release": {"tag": "v1.0.0", "sha": "old"}, "next_tag": "v1.0.1", "merges": merges, "main": [{"sha": SHA, "mergify": "success"}],
         "mac": {"runner": "on", "build": "ok"}, "ready": [says("lead-a"), says("lead-b")] if ready is None else ready,
         "epics": [] if epics is None else epics}
    if resolutions is not None:
        s["resolutions"] = resolutions
    return s


def gate(**kw):
    return cut_ready.gate(snap(**kw), SHA)


class TwoLeads(unittest.TestCase):
    def test_two_distinct_leads_ready_with_evidence_on_the_same_sha_goes_on(self):
        g = gate()
        self.assertTrue(g["ok"], g)
        self.assertEqual(g["ready_leads"], ["lead-a", "lead-b"])

    def test_the_leads_are_listed_in_name_order_whatever_the_order_they_spoke(self):
        g = gate(ready=[says("lead-b"), says("lead-a"), says("lead-d", ready=False), says("lead-c", ready=False)])
        self.assertEqual((g["ready_leads"], g["not_ready"]), (["lead-a", "lead-b"], ["lead-c", "lead-d"]))
        self.assertEqual(gate(ready=[says("lead-z"), says("lead-m"), says("lead-a")])["ready_leads"], ["lead-a", "lead-m", "lead-z"])

    def test_one_lead_the_same_lead_twice_or_a_lead_spelled_two_ways_is_not_two(self):
        for ready in ([says("lead-a")], [says("lead-a"), says("lead-a")], [says("lead-a"), says(" LEAD-A ")], []):
            g = gate(ready=ready)
            self.assertFalse(g["ok"], ready)
            self.assertIn("need 2", g["reason"])

    def test_no_evidence_blank_evidence_or_a_non_text_evidence_does_not_count(self):
        for bad in ("", "   ", None, 7):
            g = gate(ready=[says("lead-a"), says("lead-b", evidence=bad)])
            self.assertFalse(g["ok"], bad)
            self.assertEqual(g["ready_leads"], ["lead-a"], bad)

    def test_a_ready_on_another_sha_does_not_count_and_two_leads_on_two_shas_are_not_two(self):
        g = gate(ready=[says("lead-a"), says("lead-b", sha=OTHER)])
        self.assertFalse(g["ok"])
        self.assertEqual(g["ready_leads"], ["lead-a"])
        self.assertFalse(gate(ready=[says("lead-a", sha=OTHER), says("lead-b", sha=OTHER)])["ok"])
        self.assertFalse(gate(ready=[says("lead-a", sha=SHA[:7]), says("lead-b", sha=SHA[:7])])["ok"])      # an abbreviation is not the sha

    def test_the_last_statement_of_a_lead_on_the_sha_is_the_one_that_counts(self):
        self.assertFalse(gate(ready=[says("lead-a"), says("lead-b"), says("lead-b", ready=False)], resolutions=[])["ok"])
        g = gate(ready=[says("lead-a"), says("lead-b", ready=False), says("lead-b")])
        self.assertTrue(g["ok"], g)
        self.assertEqual(g["not_ready"], [])

    def test_a_statement_with_no_true_or_false_ready_or_no_lead_is_ignored(self):
        junk = [{"lead": "lead-c", "sha": SHA, "evidence": "x", "ready": "yes"}, {"lead": "", "sha": SHA, "evidence": "x", "ready": True},
                {"sha": SHA, "evidence": "x", "ready": True}, {"lead": "lead-d", "sha": SHA, "evidence": "x", "ready": 1}]
        g = gate(ready=[says("lead-a")] + junk)
        self.assertFalse(g["ok"])
        self.assertEqual(g["ready_leads"], ["lead-a"])


class Disagreement(unittest.TestCase):
    def test_a_not_ready_on_the_sha_without_a_recorded_resolution_stops_the_cut(self):
        for res in (None, [], [{"sha": OTHER, "command": "make test", "exit": 0}], [{"sha": SHA, "command": "", "exit": 0}], [{"sha": SHA, "command": "make test"}],
                    [{"sha": SHA, "command": "make test", "exit": True}], [{"sha": SHA, "command": "make test", "exit": "0"}]):
            g = gate(ready=[says("lead-a"), says("lead-b"), says("lead-c", ready=False)], resolutions=res)
            self.assertFalse(g["ok"], res)
            self.assertIn("no recorded resolution", g["reason"], res)

    def test_a_disagreement_resolved_by_a_command_that_exited_0_on_the_sha_goes_on_and_is_recorded(self):
        res = [{"sha": SHA, "command": "python3 -m unittest tests.test_x", "exit": 0}]
        g = gate(ready=[says("lead-a"), says("lead-b"), says("lead-c", ready=False)], resolutions=res)
        self.assertTrue(g["ok"], g)
        self.assertEqual(g["resolution"], res[0])
        self.assertIn("python3 -m unittest tests.test_x", g["reason"])
        self.assertIn("disagreement resolved by `python3 -m unittest tests.test_x` (exit 0)", g["reason"])

    def test_a_disagreement_resolved_by_a_failing_command_stops_the_cut(self):
        for code in (1, 2, -1, 127):
            g = gate(ready=[says("lead-a"), says("lead-b"), says("lead-c", ready=False)], resolutions=[{"sha": SHA, "command": "make test", "exit": code}])
            self.assertFalse(g["ok"], code)
            self.assertIn("exited %d" % code, g["reason"])

    def test_the_last_resolution_on_the_sha_decides(self):
        base = dict(ready=[says("lead-a"), says("lead-b"), says("lead-c", ready=False)])
        self.assertFalse(gate(resolutions=[{"sha": SHA, "command": "c", "exit": 0}, {"sha": SHA, "command": "c", "exit": 1}], **base)["ok"])
        g = gate(resolutions=[{"sha": SHA, "command": "c", "exit": 1}, {"sha": SHA, "command": "d", "exit": 0}], **base)
        self.assertTrue(g["ok"])
        self.assertEqual(g["resolution"], {"sha": SHA, "command": "d", "exit": 0})            # the recorded one is the last, not the first

    def test_a_not_ready_on_another_sha_is_no_disagreement_here(self):
        self.assertTrue(gate(ready=[says("lead-a"), says("lead-b"), says("lead-c", ready=False, sha=OTHER)])["ok"])


class Epics(unittest.TestCase):
    def test_an_epic_with_a_sub_ticket_that_is_not_merged_stops_the_cut_and_is_named(self):
        epics = [epic("e1", True, False), epic("e2", True, True)]
        g = gate(epics=epics)
        self.assertFalse(g["ok"])
        self.assertEqual(g["epics_open"], ["e1"])
        self.assertIn("e1", g["reason"])
        self.assertNotIn("e2", g["reason"])

    def test_a_part_that_does_not_say_merged_true_is_not_merged(self):
        for merged in (None, "true", 1, "yes"):
            self.assertFalse(gate(epics=[epic("e1", True, merged)])["ok"], merged)
        self.assertFalse(gate(epics=[dict(epic("e1", True, True), parts=[{"row": "1", "merged": True}, {"row": "2"}])])["ok"])

    def test_all_parts_merged_or_no_epic_goes_on(self):
        self.assertTrue(gate(epics=[epic("e1", True, True)])["ok"])
        self.assertTrue(gate(epics=[])["ok"])

    def test_the_epic_stop_holds_even_with_two_ready_leads_and_a_resolved_disagreement(self):
        g = gate(ready=[says("lead-a"), says("lead-b"), says("lead-c", ready=False)], resolutions=[{"sha": SHA, "command": "c", "exit": 0}],
                 epics=[epic("e1", True, False)])
        self.assertFalse(g["ok"])
        self.assertEqual(g["resolution"]["exit"], 0)


class EpicNaming(unittest.TestCase):
    def test_an_epic_not_named_epic_x_features_description_or_with_under_2_sub_tickets_stops_the_cut_and_is_named(self):
        for title in ("2 Features description", "epic - 2 Features description", "Epic - description only", "Epic - Features", "Epic - 2 Features", "Epic - 2 Features ", "Epic - ", "Epic - 2 Feature description", "Epic - 02 Features description",
                      "Epic - Backlog Features description", "Epic - 3 Features description", "Epic - 1 Features description", "Epic - 20 Features description", "Epic - 0 Features description", None, 5):
            g = gate(epics=[epic("e1", True, True, title=title)])
            self.assertFalse(g["ok"], title)
            self.assertIn("e1", g["reason"], title)
            self.assertIn("named", g["reason"], title)
        for one in ([True], []):
            self.assertFalse(gate(epics=[epic("e1", *one)])["ok"], one)
        self.assertTrue(gate(epics=[epic("e1", True, True, title="Epic - 2 Features Keep the last line of an ask")])["ok"])
        three = gate(epics=[epic("e1", True, True, True)])
        self.assertTrue(three["ok"], three)                                   # 3 sub-tickets, named '3 Features'
        self.assertFalse(gate(epics=[dict(epic("e1", True, True, True), title="Epic - 2 Features x")])["ok"])
        self.assertTrue(gate(epics=[dict(epic("e1", *[True] * 12), title="Epic - 12 Features x")])["ok"])

    def test_a_description_over_several_lines_is_a_description_and_a_missing_x_is_refused_not_a_crash(self):
        self.assertTrue(gate(epics=[epic("e1", True, True, title="Epic - 2 Features first line\nsecond line")])["ok"])
        for title in ("Epic -  Features description", "Epic -  Features d\nd"):
            g = gate(epics=[epic("e1", True, True, title=title)])
            self.assertFalse(g["ok"], title)
            self.assertIn("named", g["reason"], title)

    def test_every_bad_or_open_epic_is_named_not_only_the_first(self):
        g = gate(epics=[epic("e1", True, True, title="Split"), epic("e2", True, True), epic("e3", True, True, title="Other")])
        self.assertIn("e1", g["reason"])
        self.assertIn("e3", g["reason"])
        self.assertNotIn("e2", g["reason"])
        g = gate(epics=[epic("e1", True, False), epic("e2", True, True), epic("e3", False, False)])
        self.assertEqual(g["epics_open"], ["e1", "e3"])
        self.assertIn("e1, e3", g["reason"])

    def test_a_badly_named_epic_stops_the_cut_even_when_all_its_parts_are_merged_and_the_plan_says_so(self):
        p = cut_plan.make_plan(snap(epics=[epic("e1", True, True, title="Split of 1458")]), NOON, True, lambda a, b: True)
        self.assertFalse(p["cut"])
        self.assertIn("not named", p["reason"])


class NotChecked(unittest.TestCase):
    def test_missing_or_malformed_data_is_not_checked_never_a_pass(self):
        s = snap()
        for key, val in (("ready", None), ("ready", "x"), ("ready", [1]), ("epics", None), ("epics", "x"), ("epics", [{"epic": "e"}]), ("epics", [{"epic": "e", "parts": [1]}]),
                         ("resolutions", "x"), ("resolutions", [3])):
            bad = dict(s, **{key: val})
            g = cut_ready.gate(bad, SHA)
            self.assertFalse(g["ok"], (key, val))
            self.assertIn("NOT CHECKED", g["reason"], (key, val))
        gone = {k: v for k, v in s.items() if k not in ("ready", "epics")}
        self.assertIn("NOT CHECKED", cut_ready.gate(gone, SHA)["reason"])
        self.assertFalse(cut_ready.gate(s, "")["ok"])
        self.assertFalse(cut_ready.gate(s, None)["ok"])
        for bad in ({}, {"a": {}}, 0, ()):                                       # not a list, and no item to trip over: still not checked, with or without a disagreement
            for ready in (None, [says("lead-a"), says("lead-b"), says("lead-c", ready=False)]):
                g = cut_ready.gate(dict(snap(ready=ready), resolutions=bad), SHA)
                self.assertFalse(g["ok"], (bad, ready))
                self.assertIn("NOT CHECKED: the resolutions are not a list", g["reason"], (bad, ready))
        blank = snap(ready=[says("lead-a", sha=""), says("lead-b", sha="")])             # two leads READY on a blank sha are no sha
        for sha in ("", "   "):
            self.assertIn("NOT CHECKED: no sha", cut_ready.gate(blank, sha)["reason"])


class ExactReasons(unittest.TestCase):
    """The reason text is what a person reads when the cut stops: pinned whole."""
    def test_no_sha(self):
        self.assertEqual(cut_ready.gate(snap(), "")["reason"], "NOT CHECKED: no sha to ask about")

    def test_ready_missing(self):
        self.assertEqual(cut_ready.gate(dict(snap(), ready=None), SHA)["reason"], "NOT CHECKED: the leads' READY statements are missing or not a list: no cut")

    def test_epics_missing(self):
        self.assertEqual(cut_ready.gate(dict(snap(), epics=None), SHA)["reason"], "NOT CHECKED: the epics and their parts are missing or malformed: no cut")

    def test_one_lead(self):
        self.assertEqual(gate(ready=[says("lead-a")])["reason"], "READY with evidence from 1 distinct lead(s) on %s, need 2: no cut" % SHA)

    def test_disagreement_without_resolution(self):
        r = gate(ready=[says("lead-a"), says("lead-b"), says("lead-c", ready=False)])["reason"]
        self.assertEqual(r, "disagreement on %s (NOT READY from lead-c) with no recorded resolution (a command run on the sha decides): no cut" % SHA)

    def test_badly_named_epic(self):
        r = gate(epics=[epic("e1", True, True, title="Split")])["reason"]
        self.assertEqual(r, "epic(s) e1 are not named 'Epic - <x> Features <description>' with x = their number of sub-tickets, or have fewer than 2 sub-tickets: no cut")

    def test_ok(self):
        self.assertEqual(gate()["reason"], "READY with evidence from lead-a and lead-b on %s" % SHA)

    def test_open_epic(self):
        self.assertEqual(gate(epics=[epic("e1", True, False)])["reason"], "epic(s) e1 have a sub-ticket that is not merged: no cut")

    def test_a_refusal_carries_no_resolution_and_empty_lists(self):
        g = cut_ready.gate(dict(snap(), ready=None), SHA)
        self.assertEqual((g["ok"], g["resolution"], g["ready_leads"], g["not_ready"], g["epics_open"]), (False, None, [], [], []))

    def test_lead_names_are_compared_ignoring_case(self):
        g = gate(ready=[says("Lead-A"), says("LEAD-A"), says("lead-a")])
        self.assertEqual(g["ready_leads"], ["lead-a"])
        self.assertIn("1 distinct", g["reason"])
        g = gate(ready=[says("STRASSE"), says("stra\u00dfe")])             # casefold, not lower: sharp s and ss are one name
        self.assertEqual(g["ready_leads"], ["strasse"])


class FromTheLedger(unittest.TestCase):
    def write(self, path, events):
        gw = dume.Gateway(path, now=lambda: 1000)
        seqs = {}
        for i, ev in enumerate(events):
            kind, body = ev[0], ev[1]
            ticket = ev[2] if len(ev) > 2 else "cut-" + SHA                  # the ticket column of the event; an EPIC_SPLIT is written on its epic's ticket
            seqs[ticket] = seqs.get(ticket, 0) + 1
            res = gw.append({"ticket": ticket, "seq": seqs[ticket], "source": "cut-ready", "source_id": "e%d" % i, "actor": "lead-a", "role": "Engine", "ts": 1000 + i,
                             "outside_pipeline": True, "event": dict(body, kind=kind)})
            self.assertEqual(res["status"], "accepted", res)
        gw.close()

    def test_the_statements_are_read_from_the_ledger_events_oldest_first_and_other_kinds_are_left_out(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "ledger.db")
            self.write(p, [("CUT_READY", says("lead-a")), ("NOTE", {"text": "x"}), ("CUT_READY", says("lead-b", ready=False)),
                           ("CUT_READY_RESOLVED", {"sha": SHA, "command": "make test", "exit": 0})])
            ready, res = cut_ready.ready_from_ledger(p)
            self.assertEqual([r["lead"] for r in ready], ["lead-a", "lead-b"])
            self.assertEqual([r["ready"] for r in ready], [True, False])
            self.assertEqual(res, [{"kind": "CUT_READY_RESOLVED", "sha": SHA, "command": "make test", "exit": 0}])

    def test_a_ledger_path_with_a_hash_a_question_mark_or_a_percent_is_read_as_that_file(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("a#b.db", "a?b.db", "a%20b.db", "a b.db"):
                p = os.path.join(d, name)
                self.write(p, [("CUT_READY", says("lead-" + name[:1] + str(len(name))))])
            for name in ("a#b.db", "a?b.db", "a%20b.db", "a b.db"):
                ready, _ = cut_ready.ready_from_ledger(os.path.join(d, name))
                self.assertEqual([r["lead"] for r in ready], ["lead-" + name[:1] + str(len(name))], name)

    def test_a_ledger_that_is_missing_or_is_not_a_ledger_raises_and_creates_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            gone = os.path.join(d, "none.db")
            with self.assertRaises(sqlite3.Error):
                cut_ready.ready_from_ledger(gone)
            self.assertFalse(os.path.exists(gone))
            empty = os.path.join(d, "empty.db")
            sqlite3.connect(empty).close()
            with self.assertRaises(sqlite3.Error):
                cut_ready.ready_from_ledger(empty)

    def test_the_epics_read_is_read_only_too_a_missing_ledger_or_a_file_that_is_not_one_raises_and_creates_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            gone = os.path.join(d, "none.db")
            with self.assertRaises(sqlite3.Error):
                cut_ready.epics_from_ledger(gone, [])
            self.assertFalse(os.path.exists(gone))
            empty = os.path.join(d, "empty.db")
            sqlite3.connect(empty).close()
            with self.assertRaises(sqlite3.Error):
                cut_ready.epics_from_ledger(empty, [])
            odd = os.path.join(d, "a#b?c%20d.db")
            self.write(odd, [("EPIC_SPLIT", {"epic": "E1", "title": "Epic - 2 Features x", "parts": ["1", "2"]}, "E1")])
            self.assertEqual([e["epic"] for e in cut_ready.epics_from_ledger(odd, [])], ["E1"])

    def bare(self, d, rows, name="bare.db"):
        """A ledger with only the three columns the read uses, so a blank ticket (which the real table refuses) can be tested: rows = [(ticket, kind, body)]."""
        p = os.path.join(d, name)
        con = sqlite3.connect(p)
        con.execute("CREATE TABLE event_log (id INTEGER PRIMARY KEY AUTOINCREMENT, ticket, kind TEXT, body TEXT)")     # no type on ticket: a number stays a number
        con.executemany("INSERT INTO event_log (ticket, kind, body) VALUES (?, ?, ?)", [(t, k, json.dumps(b)) for t, k, b in rows])
        con.commit()
        con.close()
        return p

    def test_epics_are_keyed_on_the_ticket_column_two_events_with_no_epic_in_the_body_are_two_epics_not_one(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "ledger.db")
            self.write(p, [("EPIC_SPLIT", {"title": "Epic - 2 Features a", "parts": ["1", "2"]}, "T-A"), ("EPIC_SPLIT", {"title": "Epic - 2 Features b", "parts": ["3", "4"]}, "T-B")])
            got = cut_ready.epics_from_ledger(p, ["1", "2"])
            self.assertEqual([e["epic"] for e in got], ["T-A", "T-B"])
            self.assertEqual([[x["row"] for x in e["parts"]] for e in got], [["1", "2"], ["3", "4"]])
            self.assertFalse(cut_ready.gate(snap(epics=got), SHA)["ok"])               # T-B is not merged: the gate sees it (it did not before: one epic, the last one)
            self.assertIn("T-B", cut_ready.gate(snap(epics=got), SHA)["reason"] + " ".join(cut_ready.gate(snap(epics=got), SHA)["epics_open"]))

    def test_the_body_epic_is_the_key_only_when_the_ticket_column_is_blank(self):
        with tempfile.TemporaryDirectory() as d:
            q = self.bare(d, [("", "EPIC_SPLIT", {"epic": "E1", "title": "Epic - 2 Features a", "parts": ["1", "2"]}), (None, "EPIC_SPLIT", {"epic": "E2", "title": "Epic - 2 Features b", "parts": ["3", "4"]}),
                              ("  ", "EPIC_SPLIT", {"epic": "E1", "title": "Epic - 3 Features a", "parts": ["1", "2", "5"]})])
            got = cut_ready.epics_from_ledger(q, [])
            self.assertEqual([e["epic"] for e in got], ["E1", "E2"])
            self.assertEqual(got[0]["title"], "Epic - 3 Features a")                    # the last event of an epic wins
            r = self.bare(d, [("E7", "EPIC_SPLIT", {"epic": "E7", "title": "Epic - 2 Features a", "parts": ["1", "2"]})], "r.db")
            self.assertEqual([e["epic"] for e in cut_ready.epics_from_ledger(r, [])], ["E7"])

    def test_the_last_event_of_a_ticket_is_its_whole_list_and_the_first_seen_order_of_the_epics_is_kept(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "ledger.db")
            self.write(p, [("EPIC_SPLIT", {"title": "Epic - 1 Features a", "parts": ["1"]}, "T-A"), ("EPIC_SPLIT", {"title": "Epic - 2 Features b", "parts": ["2", "3"]}, "T-B"),
                           ("EPIC_SPLIT", {"title": "Epic - 2 Features a", "parts": ["1", "9"]}, "T-A")])
            got = cut_ready.epics_from_ledger(p, [])
            self.assertEqual([(e["epic"], e["title"], [x["row"] for x in e["parts"]]) for e in got], [("T-A", "Epic - 2 Features a", ["1", "9"]), ("T-B", "Epic - 2 Features b", ["2", "3"])])

    def test_an_epic_split_event_with_no_ticket_and_no_epic_in_the_body_raises_naming_its_rowid_so_the_caller_says_not_checked(self):
        with tempfile.TemporaryDirectory() as d:
            for blank in ("", None, "  "):
                for body in ({"title": "Epic - 2 Features a", "parts": ["1", "2"]}, {"epic": "", "title": "t"}, {"epic": None}, {"epic": "  "}):
                    q = self.bare(d, [("E1", "EPIC_SPLIT", {"epic": "E1", "parts": ["1"]}), (blank, "EPIC_SPLIT", body)])
                    with self.assertRaises(ValueError) as cm:
                        cut_ready.epics_from_ledger(q, [])
                    self.assertIn("rowid 2", str(cm.exception))
                    os.remove(q)

    def test_the_live_shape_of_an_epic_split_reads_as_the_epic_row_number(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "ledger.db")
            self.write(p, [("EPIC_SPLIT", {"event": "EPIC_SPLIT", "epic": "1503", "title": "Epic - 2 Features big", "parts": ["1", "2"], "by": "lead-a", "ts": "2026-11-28T10:00:00+04:00"}, "1503")])
            got = cut_ready.epics_from_ledger(p, ["1"])
            self.assertEqual([(e["epic"], e["title"], [(x["row"], x["merged"]) for x in e["parts"]]) for e in got], [("1503", "Epic - 2 Features big", [("1", True), ("2", False)])])

    def test_the_epic_split_event_of_the_epic_feed_pr_219_reads_as_the_epic_its_whole_parts_and_the_last_event_wins(self):
        """The shadow event bifrost.feed.epic_events writes (PR 219): ticket column = the epic row as digit text, body {kind, epic: text, title, parts: [whole numbers], by}; built literally, not imported."""
        t = "Epic - 3 Features split a big ticket"
        first = {"kind": "EPIC_SPLIT", "epic": "1726", "title": t, "parts": [1727, 1728, 1729], "by": "lead-a"}
        later = {"kind": "EPIC_SPLIT", "epic": "1726", "title": "Epic - 2 Features split smaller", "parts": [1727, 1728]}
        shape = lambda got: [(e["epic"], e["title"], [(x["row"], x["merged"]) for x in e["parts"]]) for e in got]
        with tempfile.TemporaryDirectory() as d:
            p, q = os.path.join(d, "one.db"), os.path.join(d, "two.db")
            self.write(p, [("EPIC_SPLIT", first, "1726")])
            self.assertEqual(shape(cut_ready.epics_from_ledger(p, ["1727"])), [("1726", t, [("1727", True), ("1728", False), ("1729", False)])])
            self.write(q, [("EPIC_SPLIT", first, "1726"), ("EPIC_SPLIT", later, "1726")])
            self.assertEqual(shape(cut_ready.epics_from_ledger(q, ["1727"])), [("1726", "Epic - 2 Features split smaller", [("1727", True), ("1728", False)])])

    def test_a_ticket_and_a_body_epic_that_differ_as_text_raise_naming_the_rowid_and_equal_as_text_does_not(self):
        with tempfile.TemporaryDirectory() as d:
            q = self.bare(d, [("1503", "EPIC_SPLIT", {"epic": "1503", "parts": ["1"]}), ("1504", "EPIC_SPLIT", {"epic": "1505", "parts": ["1"]})])
            with self.assertRaises(ValueError) as cm:
                cut_ready.epics_from_ledger(q, [])
            self.assertIn("rowid 2", str(cm.exception))
            self.assertNotIsInstance(cm.exception, cut_ready.EpicsNotChecked)
            r = self.bare(d, [(1503, "EPIC_SPLIT", {"epic": "1503", "parts": ["1"]}), (" 7 ", "EPIC_SPLIT", {"epic": 7, "parts": ["1"]})], "r.db")
            self.assertEqual([e["epic"] for e in cut_ready.epics_from_ledger(r, [])], ["1503", "7"])

    def test_live_epics_against_the_shadow_count_and_list(self):
        with tempfile.TemporaryDirectory() as d:
            made = []
            def ledger(n):
                made.append(n)
                p = os.path.join(d, "l%d_%d.db" % (n, len(made)))
                self.write(p, [("EPIC_SPLIT", {"epic": str(i), "title": "Epic - 2 Features x", "parts": ["1", "2"]}, str(i)) for i in range(1, n + 1)])
                return p
            def refused(p, live, live_n, shadow_n):
                with self.assertRaises(cut_ready.EpicsNotChecked) as cm:
                    cut_ready.epics_from_ledger(p, [], live_epics=live)
                self.assertEqual(str(cm.exception), "epics NOT CHECKED: live ledger has %d epics, the shadow has %d" % (live_n, shadow_n))
            refused(ledger(0), 3, 3, 0)
            refused(ledger(2), 3, 3, 2)
            self.assertEqual(len(cut_ready.epics_from_ledger(ledger(2), [], live_epics=2)), 2)
            self.assertEqual(len(cut_ready.epics_from_ledger(ledger(3), [], live_epics=2)), 3)
            self.assertEqual(cut_ready.epics_from_ledger(ledger(0), [], live_epics=0), [])
            self.assertEqual(len(cut_ready.epics_from_ledger(ledger(2), [], live_epics=None)), 2)
            self.assertEqual(cut_ready.epics_from_ledger(ledger(0), []), [])
            self.assertEqual(len(cut_ready.epics_from_ledger(ledger(2), [], live_epics=["1", 2])), 2)
            refused(ledger(2), ["1", "9", "10"], 3, 2)
            refused(ledger(2), ["1", "9"], 2, 2)                        # same count, a live epic the shadow lacks
            self.assertEqual(len(cut_ready.epics_from_ledger(ledger(2), [], live_epics=[" 1 ", 2])), 2)       # row numbers are compared as trimmed text
            for bad in (-1, True, "3", 2.0, [None], [True], [""], {"a": 1}):
                with self.assertRaises(ValueError, msg=repr(bad)) as cm:
                    cut_ready.epics_from_ledger(ledger(2), [], live_epics=bad)
                self.assertNotIsInstance(cm.exception, cut_ready.EpicsNotChecked, repr(bad))       # a malformed input, not a count that is too low

    def test_a_numeric_ticket_is_a_key_as_text_and_parts_given_as_numbers_are_matched_to_merged_rows_as_text(self):
        with tempfile.TemporaryDirectory() as d:
            q = self.bare(d, [(7, "EPIC_SPLIT", {"title": "Epic - 2 Features a", "parts": [1, 2]}), (8, "EPIC_SPLIT", {"title": "Epic - 2 Features b", "parts": [3, 4]})])
            got = cut_ready.epics_from_ledger(q, ["1", 2])
            self.assertEqual([e["epic"] for e in got], ["7", "8"])
            self.assertEqual([[(x["row"], x["merged"]) for x in e["parts"]] for e in got], [[("1", True), ("2", True)], [("3", False), ("4", False)]])

    def test_a_split_event_whose_parts_are_not_a_list_has_no_parts_and_so_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            for i, bad in enumerate(("ab", {"a": 1}, None, 7, "")):
                p = os.path.join(d, "l%d.db" % i)
                self.write(p, [("EPIC_SPLIT", {"epic": "E1", "title": "Epic - 2 Features x", "parts": bad}, "E1")])
                got = cut_ready.epics_from_ledger(p, ["a", "b", "a", "1"])
                self.assertEqual(got[0]["parts"], [], bad)
                self.assertFalse(cut_ready.gate(snap(epics=got), SHA)["ok"], bad)

    def test_the_epics_come_from_the_epic_split_events_the_last_one_is_the_whole_list_and_a_part_is_merged_when_its_row_is_a_merged_row(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "ledger.db")
            self.write(p, [("EPIC_SPLIT", {"epic": "E1", "title": "Epic - 2 Features big thing", "parts": ["1", "2"]}, "E1"),
                           ("EPIC_SPLIT", {"epic": "E1", "title": "Epic - 3 Features big thing", "parts": ["1", "2", "3"]}, "E1"),
                           ("EPIC_SPLIT", {"epic": "E2", "title": "Epic - 2 Features other", "parts": ["4", "5"]}, "E2"), ("NOTE", {"text": "x"})])
            got = cut_ready.epics_from_ledger(p, ["1", 2, "4", "5", "9"])
            self.assertEqual([e["epic"] for e in got], ["E1", "E2"])
            self.assertEqual([(x["row"], x["merged"]) for x in got[0]["parts"]], [("1", True), ("2", True), ("3", False)])
            self.assertEqual([x["merged"] for x in got[1]["parts"]], [True, True])
            self.assertEqual(got[0]["title"], "Epic - 3 Features big thing")
            self.assertFalse(cut_ready.gate(snap(epics=got), SHA)["ok"])                # E1 part 3 is not merged
            self.assertEqual(cut_ready.epics_from_ledger(p, ["1", "2", "3", "4", "5"])[0]["parts"][2]["merged"], True)
            self.assertTrue(cut_ready.gate(snap(epics=cut_ready.epics_from_ledger(p, ["1", "2", "3", "4", "5"])), SHA)["ok"])

    def test_what_the_ledger_holds_feeds_the_gate_end_to_end(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "ledger.db")
            self.write(p, [("CUT_READY", says("lead-a")), ("CUT_READY", says("lead-b"))])
            ready, res = cut_ready.ready_from_ledger(p)
            self.assertTrue(cut_ready.gate(snap(ready=ready, resolutions=res), SHA)["ok"])
            self.write(os.path.join(d, "one.db"), [("CUT_READY", says("lead-a"))])
            ready, res = cut_ready.ready_from_ledger(os.path.join(d, "one.db"))
            self.assertFalse(cut_ready.gate(snap(ready=ready, resolutions=res), SHA)["ok"])

    def test_error_texts_name_what_is_wrong(self):
        with tempfile.TemporaryDirectory() as d:
            q = self.bare(d, [("1503", "EPIC_SPLIT", {"epic": "1505", "parts": ["1"]})])
            with self.assertRaises(ValueError) as cm:
                cut_ready.epics_from_ledger(q, [])
            self.assertIn("differ: the epic row is unknown", str(cm.exception))
            r = self.bare(d, [("", "EPIC_SPLIT", {"parts": ["1"]})], "r.db")
            with self.assertRaises(ValueError) as cm:
                cut_ready.epics_from_ledger(r, [])
            self.assertIn("its epic is unknown, not merged into another", str(cm.exception))
            with self.assertRaises(ValueError) as cm:
                cut_ready.epics_from_ledger(q, [], live_epics=-1)
            self.assertIn("a count (0 or more) or a list of epic row numbers", str(cm.exception))

    def test_rows_are_read_oldest_first_by_rowid(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "o.db")
            self.write(p, [("CUT_READY", says("lead-a")), ("CUT_READY", says("lead-b")), ("CUT_READY", says("lead-c"))])
            self.assertEqual([r["lead"] for r in cut_ready.ready_from_ledger(p)[0]], ["lead-a", "lead-b", "lead-c"])
            q = self.bare(d, [("E1", "EPIC_SPLIT", {"epic": "E1", "title": "Epic - 2 Features old", "parts": ["1", "2"]}),
                              ("E1", "EPIC_SPLIT", {"epic": "E1", "title": "Epic - 2 Features new", "parts": ["1", "2"]})])
            self.assertEqual(cut_ready.epics_from_ledger(q, [])[0]["title"], "Epic - 2 Features new")


class InThePlan(unittest.TestCase):
    """make_plan asks the gate at the sha it picked, scheduled or cut now."""
    def plan(self, cut_now=False, **kw):
        return cut_plan.make_plan(snap(**kw), NOON, cut_now, lambda a, b: True)

    def test_a_plan_that_would_cut_does_not_cut_without_two_ready_leads_cut_now_included(self):
        for cut_now in (False, True):
            p = self.plan(cut_now=cut_now, ready=[says("lead-a")])
            self.assertFalse(p["cut"], cut_now)
            self.assertIn("need 2", p["reason"])
            self.assertEqual(p["steps"]["publish"], "no cut")
            self.assertEqual(p["released"], [])

    def test_a_refusal_of_the_gate_still_names_the_green_sha_that_was_not_on_main(self):
        main = [{"sha": "fork", "mergify": "success"}, {"sha": SHA, "mergify": "success"}]
        for ready, epics, word in (([says("lead-a")], [], "need 2"), (None, [epic("e1", True, False)], "not merged"), (None, [epic("e1", True, True, title="Split")], "not named")):
            p = cut_plan.make_plan(dict(snap(ready=ready, epics=epics), main=main), NOON, False, lambda a, b: a != "fork")
            self.assertFalse(p["cut"])
            self.assertIn(word, p["reason"])
            self.assertTrue(p["reason"].endswith("; green fork is not on main, not picked"), p["reason"])

    def test_two_ready_leads_cut_and_the_plan_carries_the_gate_result(self):
        p = self.plan()
        self.assertTrue(p["cut"], p["reason"])
        self.assertEqual(p["sha"], SHA)
        self.assertEqual(p["ready_gate"]["ready_leads"], ["lead-a", "lead-b"])

    def test_an_open_epic_or_an_unresolved_disagreement_stops_the_plan(self):
        self.assertFalse(self.plan(epics=[epic("e1", True, False)])["cut"])
        self.assertFalse(self.plan(ready=[says("lead-a"), says("lead-b"), says("lead-c", ready=False)])["cut"])
        self.assertTrue(self.plan(ready=[says("lead-a"), says("lead-b"), says("lead-c", ready=False)], resolutions=[{"sha": SHA, "command": "c", "exit": 0}])["cut"])

    def test_the_gate_is_asked_at_the_picked_sha_not_at_a_newer_one(self):
        s = snap(ready=[says("lead-a", sha=OTHER), says("lead-b", sha=OTHER)])
        s["main"] = [{"sha": OTHER, "mergify": None}, {"sha": SHA, "mergify": "success"}]
        p = cut_plan.make_plan(s, NOON, False, lambda a, b: True)
        self.assertFalse(p["cut"])
        self.assertIn(SHA, p["reason"])

    def test_the_gate_does_not_make_a_cut_that_the_other_rules_refuse(self):
        self.assertFalse(self.plan(n=4)["cut"])                       # 4 user-visible merges, the gate is satisfied
        s = snap()
        s["main"] = [{"sha": SHA, "mergify": None}]
        self.assertFalse(cut_plan.make_plan(s, NOON, True, lambda a, b: True)["cut"])


if __name__ == "__main__":
    unittest.main()
