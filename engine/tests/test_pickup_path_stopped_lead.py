"""Row 1905: `pickup_path --kv` picks (stage 1) or resumes (stage 2) a STOPPED ticket only for its claim lead: the one owner of the ticket in the claims file, compared as the same text with the caller
(`--actor`). Anyone else gets a skip line naming the lead; an unread or malformed claim or a malformed `stopped` field is NOT CHECKED. Nothing is written in any refused case.
Plain dict rows, a recording mover and a recording Dum-E client: no live KV, no GitHub."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import pickup_path  # noqa: E402
from tests.test_entry_facts_queue_rows import HEAD, data, kvrows  # noqa: E402

STOP = {"at": 1764000000, "reason": "r", "by": "x"}
RESUME_HEAD = "b" * 40


def w1(lead, caller):
    return "stopped: only the claim lead %s may re-enter this ticket (caller %s)" % (lead, caller)


W2 = "NOT CHECKED: stopped: the claim lead was not read or is not one name"
W3 = "NOT CHECKED: stopped: the `stopped` field of the KV row is malformed (needs at, reason, by)"


def w4(lead):
    return "stopped: claim lead %s" % lead


def row(stage, **more):
    r = {"row": 7, "stage": stage, "stage_numbering": 2, "ready_hash": kvrows({"1": 1})["1"]["ready_hash"]}
    r.update(more)
    return r


def go(rows, tickets, claims, caller, apply=True, limit=None, **more):
    """kv_run with the inputs as files, a recording mover and a recording Dum-E client -> (out, mover calls, client calls). claims None: no --claims file."""
    d = data(list(tickets), {t: ["a%s.py" % t] for t in tickets}, open_prs={}, **more)
    d["claims"] = claims
    d["repos"], d["heads"] = {str(t): "insyncalan/bifrost-2.0" for t in tickets}, {"insyncalan/bifrost-2.0": HEAD}      # row 2171 AP3: no default repo
    tmp = tempfile.mkdtemp()
    inputs = {}
    for k, v in d.items():
        if v is not None:
            inputs[k] = os.path.join(tmp, k + ".json")
            with open(inputs[k], "w") as f:
                json.dump(v, f)
    moves, orders = [], []

    def mover(t, step, cmd, reason, fields=None):
        moves.append((t, step))
        return {"frm": 1, "to": 2, "applied": True, "rev": 1}

    def client(cmd, params, key, repo=None):
        orders.append(params["ref"])
        return {"status": "done"}
    out = pickup_path.kv_run(rows, [], list(tickets), HEAD, "go", inputs, actor=caller, apply=apply, mover=mover, client=client, limit=limit)
    return out, moves, orders


class Lead(unittest.TestCase):
    def test_another_caller_gets_a_skip_line_and_no_write(self):
        for apply in (False, True):
            for caller in ("Cap", "banner", "relay"):
                with self.subTest(apply=apply, caller=caller):
                    out, moves, orders = go({"7": row(1, stopped=STOP)}, ["7"], {"7": ["Banner"]}, caller, apply=apply)
                    r = out["rows"][0]
                    self.assertEqual((r["action"], r["skipped"]), ("skip", w1("Banner", caller)))
                    self.assertEqual((moves, orders, "note" in r), ([], [], False))

    def test_the_claim_lead_re_enters_the_ticket(self):
        for claim in (["Banner"], ["Banner", "Banner"]):
            with self.subTest(claim=claim):
                out, moves, orders = go({"7": row(1, stopped=STOP, owner="Banner")}, ["7"], {"7": claim}, "Banner")
                if len(claim) == 2:      # row 2188: the same lead twice is not one lead: skip, NOT CHECKED, no write
                    self.assertEqual((out["rows"][0]["action"], moves, orders), ("skip", [], []))
                    self.assertIn("NOT CHECKED", out["rows"][0]["skipped"])
                    continue
                self.assertEqual((out["rows"][0]["action"], moves, orders), ("pick", [("7", 2)], ["refs/heads/row-7"]))
                self.assertEqual(out["rows"][0]["moved"]["to"], 2)

    def test_a_failing_stopped_ticket_still_names_its_lead(self):
        bad = {"7": [{"ticket": "1", "merged": False}]}
        base, _, _ = go({"7": row(1)}, ["7"], {"7": ["Banner"]}, "Banner", deps=bad)
        today = base["rows"][0]["skipped"]
        self.assertIn("entry check failed", today)
        for caller, line in (("Cap", w1("Banner", "Cap")), ("Banner", w4("Banner"))):
            with self.subTest(caller=caller):
                out, moves, _ = go({"7": row(1, stopped=STOP, owner="Banner")}, ["7"], {"7": ["Banner"]}, caller, deps=bad)
                self.assertEqual((out["rows"][0]["skipped"], moves), (today + "; " + line, []))


class Resume(unittest.TestCase):
    def test_the_branch_order_is_for_the_claim_lead_only(self):
        r = {"7": row(2, stopped=STOP, entry_head=RESUME_HEAD)}
        out, moves, orders = go(r, ["7"], {"7": ["Banner"]}, "Cap")
        self.assertEqual((out["rows"][0]["action"], out["rows"][0]["skipped"], moves, orders), ("skip", w1("Banner", "Cap"), [], []))
        out, moves, orders = go(r, ["7"], {"7": ["Banner"]}, "Banner")
        self.assertEqual((out["rows"][0]["action"], moves, orders), ("resume", [], ["refs/heads/row-7"]))


class NotChecked(unittest.TestCase):
    CLAIMS = (None, {}, {"7": []}, {"7": [""]}, {"7": ["  "]}, {"7": [7]}, {"7": [None]}, {"7": ["Banner", "Cap"]}, {"7": "Banner"})

    def test_an_unread_or_malformed_claim_writes_nothing(self):
        for stage, extra in ((1, {}), (2, {"entry_head": RESUME_HEAD})):
            for claims in self.CLAIMS:
                for caller in ("Banner", "Cap"):
                    with self.subTest(stage=stage, claims=claims, caller=caller):
                        out, moves, orders = go({"7": row(stage, stopped=STOP, **extra)}, ["7"], claims, caller)
                        r = out["rows"][0]
                        self.assertEqual(r["action"], "skip")
                        self.assertIn(W2, r["skipped"])
                        self.assertEqual((moves, orders, pickup_path.kv_exit(out)), ([], [], 2))

    def test_an_owner_that_is_a_list_does_not_stop_the_run(self):
        for claim in ([["Banner"]], [{}]):
            with self.subTest(claim=claim):
                r = {"7": row(1, stopped=STOP), "8": row(1)}
                out, moves, _ = go(r, ["7", "8"], {"7": claim, "8": ["Cap"]}, "Banner")
                self.assertEqual([x["ticket"] for x in out["rows"]], ["7", "8"])
                self.assertEqual(out["rows"][0]["action"], "skip")
                self.assertIn(W2, out["rows"][0]["skipped"])
                self.assertNotIn(("7", 2), moves)
                self.assertEqual(pickup_path.kv_exit(out), 2)

    def test_a_malformed_stop_writes_nothing(self):
        stops = [dict(STOP, at=at) for at in ("yesterday", "yes", "", {}, False)]
        for stage, extra in ((1, {}), (2, {"entry_head": RESUME_HEAD})):
            for stop in stops:
                for caller in ("Banner", "Cap"):
                    with self.subTest(stage=stage, stop=stop, caller=caller):
                        out, moves, orders = go({"7": row(stage, stopped=stop, **extra)}, ["7"], {"7": ["Banner"]}, caller)
                        r = out["rows"][0]
                        self.assertEqual(r["action"], "skip")
                        self.assertIn(W3, r["skipped"])
                        self.assertEqual((moves, orders, pickup_path.kv_exit(out)), ([], [], 2))
        out, moves, _ = go({"7": row(1, stopped=None)}, ["7"], {"7": ["Banner"]}, "Cap")      # null is not stopped
        self.assertEqual((out["rows"][0]["action"], moves), ("pick", [("7", 2)]))
        out, moves, _ = go({"7": row(1, stopped=False)}, ["7"], {"7": ["Banner"]}, "Banner")      # a claim that is also bad: W3 wins
        self.assertIn(W3, out["rows"][0]["skipped"])


class Run(unittest.TestCase):
    def test_a_refusal_exits_1_and_uses_no_slot(self):
        r = {"7": row(1, stopped=STOP), "8": row(1)}
        out, moves, _ = go(r, ["7", "8"], {"7": ["Banner"], "8": ["Cap"]}, "Cap", limit=1)
        self.assertEqual([(x["ticket"], x["action"]) for x in out["rows"]], [("7", "skip"), ("8", "pick")])
        self.assertEqual((moves, pickup_path.kv_exit(out)), ([("8", 2)], 1))
        r = {"7": row(2, stopped=STOP, entry_head=RESUME_HEAD), "8": row(1)}
        out, moves, orders = go(r, ["7", "8"], {"7": ["Banner"], "8": ["Cap"]}, "Cap", limit=1)
        self.assertEqual(([x["action"] for x in out["rows"]], moves, pickup_path.kv_exit(out)), (["skip", "pick"], [("8", 2)], 1))

    def test_a_ticket_that_is_not_stopped_is_unchanged(self):
        for caller in ("Cap", "relay"):
            with self.subTest(caller=caller):
                out, moves, _ = go({"7": row(1)}, ["7"], {"7": ["Banner"]}, caller)
                self.assertEqual((out["rows"][0]["action"], moves), ("pick", [("7", 2)]))
                out, moves, orders = go({"7": row(2, entry_head=RESUME_HEAD)}, ["7"], {"7": ["Banner"]}, caller)
                self.assertEqual((out["rows"][0]["action"], moves, orders), ("resume", [], ["refs/heads/row-7"]))


if __name__ == "__main__":
    unittest.main()
