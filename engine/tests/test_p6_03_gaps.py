"""P6-03 gap tests: the QA entry starts its checks in parallel (one QA_CHECK_STARTED each, all at once) and the orders are written once from them. The box tests
pin the set of blocking checks for one visible-UI entry and the four order files; these pin the order and flags of every start, which checks a small plain ticket
starts, the shared time and head of the starts, the refusals of an entry (message text, nothing queued), a head entered twice, and which started checks are not ordered."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
T0 = 1795000000
A = "a" * 40
PLAIN = {"size": "S", "lines": 5, "risk": []}


def git(repo, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
               GIT_AUTHOR_DATE="%d +0000" % T0, GIT_COMMITTER_DATE="%d +0000" % T0)
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True, env=env).stdout.strip()


class Starts(unittest.TestCase):
    """qa.entry itself, no ledger."""

    def setUp(self):
        from bifrost import qa
        self.qa = qa

    def starts(self, declared, comp):
        got = self.qa.entry("1712", declared, comp, A, T0)
        return got, [(e["event"]["check"], e["event"]["blocking"]) for e in got["envelopes"] if e["event"]["kind"] == "QA_CHECK_STARTED"]

    def test_a_small_plain_ticket_starts_only_the_three_always_checks_and_the_mac_that_never_blocks(self):
        got, starts = self.starts({"size": "S", "risk": "none"}, PLAIN)
        self.assertEqual(starts, [("test_honesty", True), ("scope", True), ("ci", True), ("mac", False)])
        self.assertEqual((got["raised"], got["required"]["read"], got["required"]["by_eye"]), (False, False, False))
        self.assertEqual(len(got["envelopes"]), 4)                                   # no RISK_RAISED when nothing was raised

    def test_a_ticket_that_needs_the_read_and_the_by_eye_starts_all_five_blocking_checks_in_the_rules_order_then_the_mac(self):
        got, starts = self.starts({"size": "S", "risk": "none"}, {"size": "S", "lines": 1, "risk": ["visible UI"]})
        self.assertEqual(starts, [("test_honesty", True), ("scope", True), ("ci", True), ("read", True), ("by_eye", True), ("mac", False)])
        self.assertEqual([e["event"]["kind"] for e in got["envelopes"]], ["RISK_RAISED"] + ["QA_CHECK_STARTED"] * 6)      # the raise comes before every start

    def test_a_medium_ticket_starts_the_read_but_not_the_by_eye(self):
        _, starts = self.starts({"size": "M", "risk": "none"}, {"size": "M", "lines": 500, "risk": []})
        self.assertEqual(starts, [("test_honesty", True), ("scope", True), ("ci", True), ("read", True), ("mac", False)])

    def test_every_start_has_the_same_time_the_same_head_and_its_own_source_id(self):
        got, _ = self.starts({"size": "S", "risk": "none"}, {"size": "S", "lines": 1, "risk": ["visible UI"]})
        starts = [e for e in got["envelopes"] if e["event"]["kind"] == "QA_CHECK_STARTED"]
        self.assertEqual({(e["ts"], e["head"], e["ticket"], e["source"]) for e in starts}, {(T0, A, "1712", "qa")})
        self.assertEqual([e["source_id"] for e in starts], ["1712:start:%s:%s" % (c, A) for c in ("test_honesty", "scope", "ci", "read", "by_eye", "mac")])

    def test_the_raise_has_its_own_source_id_of_the_ticket_and_the_head(self):
        got, _ = self.starts({"size": "S", "risk": "none"}, {"size": "S", "lines": 1, "risk": ["visible UI"]})
        self.assertEqual(got["envelopes"][0]["source_id"], "1712:risk:%s" % A)

    def test_a_declared_visible_ui_risk_raises_nothing_and_still_starts_the_read_and_the_by_eye(self):
        got, starts = self.starts({"size": "S", "risk": "visible UI"}, {"size": "S", "lines": 1, "risk": ["visible UI"]})
        self.assertEqual((got["raised"], ("read", True) in starts, ("by_eye", True) in starts), (False, True, True))      # not raised, yet visible UI in the risk needs both

    def test_a_size_that_is_not_in_the_lists_is_refused_with_its_text_and_a_short_head_too(self):
        with self.assertRaises(ValueError) as cm:
            self.qa.entry("1712", {"size": "XL", "risk": "none"}, PLAIN, A, T0)
        self.assertEqual(str(cm.exception), "the ticket declares no size or risk from the lists: 'XL', 'none'")
        with self.assertRaises(ValueError) as cm:
            self.qa.entry("1712", {"size": "S", "risk": "bogus"}, PLAIN, A, T0)
        self.assertEqual(str(cm.exception), "the ticket declares no size or risk from the lists: 'S', 'bogus'")
        with self.assertRaises(ValueError) as cm:
            self.qa.entry("1712", {"size": "S", "risk": "none"}, PLAIN, "abc123", T0)
        self.assertEqual(str(cm.exception), "the head is not a full sha")


class Wired(unittest.TestCase):
    def setUp(self):
        from bifrost import dume, qa, sweep
        self.dume, self.qa, self.sweep = dume, qa, sweep
        self.dir = tempfile.TemporaryDirectory(prefix="p603-")
        self.addCleanup(self.dir.cleanup)
        self.repo = self.at("repo")
        os.mkdir(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        Path(self.repo, "a.txt").write_text("one\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")
        self.base = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "checkout", "-q", "-b", "row-1712")
        Path(self.repo, "page.html").write_text("<p>one</p>\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "page")
        self.head = git(self.repo, "rev-parse", "HEAD")
        self.path, self.now = self.at("ledger.db"), T0
        self.put("TICKET_CREATED", source="engine", stage=0)
        self.facts = {"ticket": "1712", "head": self.head, "base_sha": self.base, "declared": {"size": "S", "risk": "none"}}
        self.orders = self.at("orders")

    def at(self, *parts):
        return os.path.join(self.dir.name, *parts)

    def file(self, name, content):
        Path(self.at(name)).write_text(json.dumps(content), encoding="utf-8")
        return self.at(name)

    def put(self, kind, source="collector", stage=None, env_head=None, **body):
        self.now += 1
        gw = self.dume.Gateway(self.path, now=lambda: self.now)
        try:
            env = {"ticket": "1712", "seq": gw.last_seq("1712") + 1, "source": source, "source_id": "1712-%d" % self.now, "event": dict(body, kind=kind),
                   "actor": "dume-bot", "role": "Engine", "ts": self.now}
            if stage is not None:
                env["stage"] = stage
            if env_head is not None:
                env["head"] = env_head
            got = gw.append(env)
        finally:
            gw.close()
        self.assertEqual(got["status"], "accepted", got)

    def run_qa(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.qa.main([self.path, *args, "--now", str(self.now + 1)])
        return code, [json.loads(line) for line in out.getvalue().splitlines() if line.strip()], err.getvalue()

    def take_in(self):
        gw = self.dume.Gateway(self.path, now=lambda: self.now + 2)
        try:
            return gw.replay()
        finally:
            gw.close()

    def waiting(self):
        con = self.sweep.open_read_only(self.path)
        try:
            return con.execute("SELECT count(*) FROM outbox WHERE status = 'pending'").fetchone()[0]
        finally:
            con.close()

    def entered(self):
        self.assertEqual(self.run_qa("entry", self.file("e.json", self.facts), "--repo", self.repo, "--queue")[0], 0)
        self.take_in()

    def files(self):
        return sorted(str(p.relative_to(self.orders)) for p in Path(self.orders).rglob("*.json"))

    def test_the_entry_queues_the_raise_first_then_all_starts_at_once_and_prints_them_in_that_order(self):
        code, envs, _ = self.run_qa("entry", self.file("e.json", self.facts), "--repo", self.repo, "--queue")
        self.assertEqual(code, 0)
        self.assertEqual([e["event"]["kind"] for e in envs], ["RISK_RAISED"] + ["QA_CHECK_STARTED"] * 6)
        self.assertEqual([e["event"]["check"] for e in envs[1:]], ["test_honesty", "scope", "ci", "read", "by_eye", "mac"])
        self.assertEqual(self.waiting(), 7)                                           # every printed envelope is waiting in the outbox, none lost, none doubled

    def test_without_queue_the_starts_are_printed_but_not_waiting_and_the_same_head_can_be_entered_after(self):
        code, envs, _ = self.run_qa("entry", self.file("e.json", self.facts), "--repo", self.repo)
        self.assertEqual((code, len(envs), self.waiting()), (0, 7, 0))
        code, envs, _ = self.run_qa("entry", self.file("e.json", self.facts), "--repo", self.repo, "--queue")
        self.assertEqual((code, len(envs), self.waiting()), (0, 7, 7))                # a print is not an entry: this one still starts everything

    def test_the_head_entered_again_prints_and_queues_nothing_while_the_starts_still_wait_and_after_they_are_taken_in(self):
        self.run_qa("entry", self.file("e.json", self.facts), "--repo", self.repo, "--queue")
        self.assertEqual(self.run_qa("entry", self.file("e.json", self.facts), "--repo", self.repo, "--queue"), (0, [], ""))
        self.assertEqual(self.waiting(), 7)
        self.take_in()
        self.assertEqual(self.run_qa("entry", self.file("e.json", self.facts), "--repo", self.repo, "--queue"), (0, [], ""))
        self.assertEqual(self.waiting(), 0)

    def test_a_refused_entry_says_why_on_stderr_and_queues_nothing(self):
        bad = self.file("bad.json", dict(self.facts, declared={"size": "S", "risk": "bogus"}))
        code, envs, err = self.run_qa("entry", bad, "--repo", self.repo, "--queue")
        self.assertEqual((code, envs, self.waiting()), (2, [], 0))
        self.assertEqual(err.strip(), "ValueError: the ticket declares no size or risk from the lists: 'S', 'bogus'")
        code, envs, err = self.run_qa("entry", self.file("sha.json", dict(self.facts, head="abc")), "--repo", self.repo, "--queue")
        self.assertEqual((code, envs, self.waiting(), err.strip()), (2, [], 0, "ValueError: the facts need ticket and head (a full sha)"))
        code, envs, err = self.run_qa("entry", self.file("nb.json", {k: v for k, v in self.facts.items() if k != "base_sha"}), "--repo", self.repo, "--queue")
        self.assertEqual((code, envs, self.waiting(), err.strip()), (2, [], 0, "ValueError: entry facts need base_sha (a full sha) and declared {size, risk}"))

    def test_the_orders_are_written_for_the_four_ordered_checks_with_their_exact_content_and_the_ci_and_mac_starts_get_none(self):
        self.entered()
        code, lines, _ = self.run_qa("starts", "--orders", self.orders)
        self.assertEqual(code, 0)
        self.assertEqual(sorted(o["check"] for o in lines), ["by_eye", "read", "scope", "test_honesty"])
        for o in lines:
            self.assertEqual(o, {"ticket": "1712", "head": self.head, "check": o["check"], "blocking": True, "ordered_at": self.now + 1})
            self.assertEqual(json.loads(Path(self.orders, o["check"], "1712-%s.json" % self.head).read_text()), o)      # the printed line is the file
        self.assertEqual(sorted(os.listdir(self.orders)), ["by_eye", "read", "scope", "test_honesty"])
        self.assertFalse(os.path.exists(self.at("orders", "ci")) or os.path.exists(self.at("orders", "mac")))

    def test_a_declared_visible_ui_ticket_is_ordered_four_checks_and_a_declared_risk_of_a_plain_page_needs_no_raise(self):
        facts = dict(self.facts, declared={"size": "S", "risk": "visible UI"})      # the page is a visible change, declared: no raise
        self.entered_with(facts)
        code, lines, _ = self.run_qa("starts", "--orders", self.orders)
        self.assertEqual((code, sorted(o["check"] for o in lines)), (0, ["by_eye", "read", "scope", "test_honesty"]))

    def entered_with(self, facts):
        self.assertEqual(self.run_qa("entry", self.file("e.json", facts), "--repo", self.repo, "--queue")[0], 0)
        self.take_in()

    def test_an_entry_still_waiting_in_the_outbox_is_not_ordered_the_ledger_has_to_hold_it(self):
        self.run_qa("entry", self.file("e.json", self.facts), "--repo", self.repo, "--queue")
        self.assertEqual(self.run_qa("starts", "--orders", self.orders), (0, [], ""))
        self.assertFalse(os.path.exists(self.orders))
        self.take_in()
        self.assertEqual(len(self.run_qa("starts", "--orders", self.orders)[1]), 4)

    def test_a_head_that_has_its_verdict_or_was_replaced_is_not_ordered(self):
        self.entered()
        self.put("HEAD_CHANGED", head="b" * 40, **{"from": self.head})
        self.assertEqual(self.run_qa("starts", "--orders", self.orders), (0, [], ""))
        self.assertEqual(self.files(), [])

    def test_a_head_that_already_has_a_qa_passed_or_a_qa_failed_gets_no_orders(self):
        for verdict in ("QA_PASSED", "QA_FAILED"):
            with self.subTest(verdict=verdict):
                self.setUp()
                self.entered()
                self.put(verdict, source="qa", env_head=self.head)
                self.assertEqual(self.run_qa("starts", "--orders", self.orders), (0, [], ""))
                self.assertEqual(self.files(), [])

    def test_starts_refuses_the_queue_flag_and_a_missing_orders_folder_name_and_writes_nothing(self):
        self.entered()
        code, lines, err = self.run_qa("starts", "--orders", self.orders, "--queue")
        self.assertEqual((code, lines, os.path.exists(self.orders)), (2, [], False))
        self.assertTrue(err.startswith("ValueError: usage: python3 -m bifrost.qa <ledger file> entry"), err)
        code, lines, err = self.run_qa("starts")
        self.assertEqual((code, lines), (2, []))
        self.assertTrue(err.startswith("ValueError: usage:"), err)

    def test_orders_made_by_one_run_are_not_written_again_by_the_next_and_the_ledger_is_not_written(self):
        self.entered()
        con = self.sweep.open_read_only(self.path)
        before = con.execute("SELECT count(*) FROM event_log").fetchone()[0]
        con.close()
        self.assertEqual(len(self.run_qa("starts", "--orders", self.orders)[1]), 4)
        self.assertEqual((self.run_qa("starts", "--orders", self.orders)[1], self.waiting()), ([], 0))
        con = self.sweep.open_read_only(self.path)
        self.assertEqual(con.execute("SELECT count(*) FROM event_log").fetchone()[0], before)
        con.close()


if __name__ == "__main__":
    unittest.main()
