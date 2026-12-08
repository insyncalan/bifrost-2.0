"""Row 2200: a queue row whose gates were not read is SKIPPED (named by one NOT CHECKED line, never picked); the rows behind it are still considered, each on its own checks,
including the file clash with the skipped row's files (unreadable = a clash) and its depends. Reproduced first on main (RED), then fixed in bifrost/entry_check.py."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import pickup_path  # noqa: E402
import pickup_tick_run  # noqa: E402
from bifrost import entry_check as e  # noqa: E402
from tests.test_entry_facts_queue_rows import data, kvrows, HEAD  # noqa: E402
from tests.test_w5_1b_entry_check import facts, why  # noqa: E402

PICKUP = pickup_path.kv_pickup("go", now=0)


def kv(stages, tickets, files, unread=(), **more):
    """kv_decide over a stub queue; `unread` rows have no claim in the input files: that gate is NOT CHECKED, nothing else fails."""
    d = data(list(stages), files, **more)
    for t in unread:
        d["claims"].pop(t)
    return pickup_path.kv_decide(kvrows(stages), tickets, HEAD, PICKUP, d)


def row(t, **more):
    return facts(ticket=t, queue_top=None, **more)


class Defect2200(unittest.TestCase):
    def test_an_unread_top_row_is_skipped_and_the_next_is_picked(self):
        out = kv({"1": 1, "2": 1}, ["1", "2"], {"1": ["a.py"], "2": ["z.py"]}, unread=["1"])
        self.assertEqual([(r["ticket"], r["action"]) for r in out], [("1", "skip"), ("2", "pick")])
        self.assertEqual(out[1]["check"]["result"], "pass")
        self.assertEqual(out[0]["check"]["result"], "fail")      # row 1 itself is NOT CHECKED, never a pass

    def test_the_skipped_row_is_named_and_counted(self):
        out = kv({"1": 1, "2": 1}, ["1", "2"], {"1": ["a.py"], "2": ["z.py"]}, unread=["1"])
        chk = out[1]["check"]
        self.assertEqual(chk["not_checked_lines"], [e.NC + "queue row 1 skipped, its gates were not read (claim)"])
        self.assertEqual([u["ticket"] for u in chk["unread_skipped"]], ["1"])
        self.assertEqual(chk["skipped"], [])      # `skipped` stays the rows that truly failed
        self.assertEqual(pickup_path.unread_lines(out), chk["not_checked_lines"])      # one line, no duplicate
        self.assertEqual(pickup_path.kv_exit({"rows": out}), 2)      # the wrapper rc is row 2201's: unchanged here

    def test_all_unread_rows_pick_nothing_and_exit_2(self):
        out = kv({"1": 1, "2": 1, "3": 1}, ["1", "2", "3"], {"1": ["a.py"], "2": ["b.py"], "3": ["c.py"]}, unread=["1", "2", "3"])
        self.assertEqual([r["action"] for r in out], ["skip", "skip", "skip"])
        self.assertEqual(pickup_path.kv_exit({"rows": out}), 2)
        self.assertEqual(sorted(r["ticket"] for r in out if r["action"] == "pick"), [])
        # a ticket with only unread rows ahead and none of its own in the list: no top, NOT CHECKED
        got = e.entry_check(facts(ticket="9", queue_rows=[row("1", busy=None), row("2", busy=None)]))
        self.assertTrue(why(got, "queue_order")[0].startswith(e.NC))

    def test_read_rows_keep_their_order(self):
        rows = [row("1"), row("2"), row("3")]
        self.assertEqual(e.queue_walk(rows, "3")[0], "1")
        self.assertEqual(e.queue_walk(rows[1:], "3")[0], "2")
        self.assertEqual(e.queue_walk(rows, "1")[0], "1")
        got = e.entry_check(facts(ticket="2", queue_rows=rows))
        self.assertEqual(why(got, "queue_order"), ["the top of the queue is 1, not this ticket"])
        self.assertNotIn("unread_skipped", got)      # nothing unread: the result has no new key

    def test_hostile_gate_values_are_skipped_never_picked(self):
        for bad in (None, "", "Traceback: boom", ["current"], 5):
            with self.subTest(stamp=bad):
                rows = [row("1", stamp=bad, files=["a.py"]), row("2", files=["z.py"])]
                top, nc, skipped, unread = e.queue_walk(rows, "3")
                self.assertEqual((top, [u["ticket"] for u in unread]), ("2", ["1"]))      # 1 skipped, never the top
                self.assertEqual(e.entry_check(facts(ticket="1", stamp=bad))["result"], "fail")

    def test_a_skipped_row_is_never_picked_or_resumed(self):
        out = kv({"1": 1, "2": 1}, ["1", "2"], {"1": ["a.py"], "2": ["z.py"]}, unread=["1"])
        self.assertEqual([r["ticket"] for r in out if r["action"] in ("pick", "resume")], ["2"])
        self.assertNotIn("resumed", out[0])
        with open(os.path.join(HERE, "..", "bifrost", "entry_check.py")) as fh:
            src = fh.read()
        for w in ("open(", ".write(", "subprocess", "urlopen"):
            self.assertNotIn(w, src)      # the check still has no write path

    def test_pinned_asserts_change_only_for_the_skip_and_a_lower_row_still_passes_its_checks(self):
        # a real failure is still skipped and recorded as before
        got = e.entry_check(facts(ticket="2", queue_rows=[row("1", busy=[{"ticket": "9", "stage": 3, "files": ["engine/bifrost/a.py"]}]), row("2")]))
        self.assertEqual((got["result"], [s["ticket"] for s in got["skipped"]]), ("pass", ["1"]))
        # the lower row's own failure still fails it, behind a skipped row
        got = e.entry_check(facts(ticket="2", stamp="stale", queue_rows=[row("1", busy=None, files=["a.py"]), row("2", files=["z.py"])]))
        self.assertEqual([x["check"] for x in got["failing"]], ["review_stamp"])
        # the clash with the skipped row's files refuses the lower row (same file)
        got = e.entry_check(facts(ticket="2", files=["a.py"], queue_rows=[row("1", busy=None, files=["a.py"]), row("2", files=["a.py"])]))
        self.assertEqual((got["result"], got["reason"], why(got, "file_clash")), ("fail", "clash", ["same files as skipped row 1 (a.py)"]))
        # an unreadable skipped row's files are a clash, whatever the lower row names
        got = e.entry_check(facts(ticket="2", files=["z.py"], queue_rows=[row("1", busy=None, files=None), row("2", files=["z.py"])]))
        self.assertEqual((got["result"], got["reason"]), ("fail", "clash"))
        self.assertIn("were not read", why(got, "file_clash")[0])
        # a lower row that depends on the skipped row stays blocked
        deps = [{"ticket": "1", "merged": True}]
        got = e.entry_check(facts(ticket="2", files=["z.py"], depends_on=deps, queue_rows=[row("1", busy=None, files=["a.py"]), row("2", files=["z.py"], depends_on=deps)]))
        self.assertEqual((got["result"], why(got, "file_clash")), ("fail", ["depends on skipped row 1"]))
        # a middle row behind a skipped one that clashes is skipped, the next clear row is the top
        top, _nc, skipped, unread = e.queue_walk([row("1", busy=None, files=["a.py"]), row("2", files=["a.py"]), row("3", files=["z.py"])], "4")
        self.assertEqual((top, [s["ticket"] for s in skipped], [u["ticket"] for u in unread]), ("3", ["2"], ["1"]))


    def test_a_clash_refusal_that_rests_on_unread_files_counts_as_not_decided(self):
        # Hawkeye's reader 02:03: the clash text must match tools/pickup_tick_run.UNREAD_WORDS, else unread_skip calls the refusal decided (row 2201's exit code)
        for mine, theirs in ((["z.py"], None), (None, ["a.py"])):
            got = e.entry_check(facts(ticket="2", files=mine, queue_rows=[row("1", busy=None, files=theirs), row("2", files=mine)]))
            self.assertEqual((got["result"], got["reason"]), ("fail", "clash"))
            self.assertTrue(why(got, "file_clash")[0].startswith(e.NC), why(got, "file_clash"))
            self.assertTrue(pickup_tick_run.unread_skip({"skipped": "entry check failed", "queue_skipped": [], "check": got}))

if __name__ == "__main__":
    unittest.main()
