"""P3 (row 1816, plan C7d): the apply step of the QA driver. Takes the order of qa_order to apply(ticket, order, event); a `server` line is never in the order, a failed server run is one QA_FAILED event. Shadow first (plan O8)."""
import unittest

from bifrost import qa_apply as q

H = "a" * 40
OLD = "b" * 40
NEED = {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False}
AT = "2026-11-30T01:00:00+00:00"


def ln(check, head=H, result="pass", run_id=1, at=AT):
    return {"check": check, "ticket": "T1", "head": head, "result": result, "run_id": run_id, "finished_at": at}


ALL = [ln("test_honesty"), ln("scope"), ln("ci")]


def facts(lines, head=H, need=NEED):
    return lambda t: {"head": head, "need": need, "lines": lines}


class Order(unittest.TestCase):
    def test_a_server_line_is_kept_out_of_the_order(self):
        rep = q.drive_apply(["T1"], facts(ALL + [ln("server", result="fail")]))
        it = rep["items"][0]
        self.assertEqual([x["check"] for x in it["order"]["lines"] if x["check"] == "server"], [])
        self.assertEqual(len(it["order"]["lines"]), 3)
        self.assertEqual(len(it["server_lines"]), 1)
        self.assertEqual(it["result"], "ready")
        self.assertEqual(q.split_lines(ALL)[1], [])


class Server(unittest.TestCase):
    def test_a_failed_server_run_gives_one_qa_failed_event(self):
        old = ln("server", result="pass", run_id=1, at="2026-11-30T01:00:00+00:00")
        new = ln("server", result="fail", run_id=2, at="2026-11-30T02:00:00+00:00")
        rep = q.drive_apply(["T1"], facts(ALL + [old, new]))
        self.assertEqual(rep["items"][0]["event"], {"type": "QA_FAILED", "ticket": "T1", "head_sha": H})
        self.assertEqual(len([i for i in rep["items"] if i["event"]]), 1)

    def test_a_pass_a_not_checked_or_an_old_head_gives_no_event(self):
        for lines in ([ln("server", result="pass")], [ln("server", result="not checked")], [ln("server", result="fail", head=OLD)],
                      [ln("server", result="fail", run_id=1), ln("server", result="pass", run_id=2, at="2026-11-30T02:00:00+00:00")], []):
            rep = q.drive_apply(["T1"], facts(ALL + lines))
            self.assertIsNone(rep["items"][0]["event"], lines)


class Apply(unittest.TestCase):
    def test_a_ready_order_is_applied_and_a_waiting_one_is_not(self):
        got = []
        ap = lambda t, order, ev: got.append((t, order, ev))
        rep = q.drive_apply(["T1"], facts(ALL), live=True, apply=ap)
        self.assertEqual((len(got), got[0][0], got[0][2], rep["applied"]), (1, "T1", None, ["T1"]))
        self.assertEqual(len(got[0][1]["lines"]), 3)
        got.clear()
        rep = q.drive_apply(["T1"], facts(ALL[:2]), live=True, apply=ap)
        self.assertEqual((got, rep["applied"], rep["items"][0]["result"], rep["items"][0]["owed"]), ([], [], "waiting", ["ci"]))

    def test_the_same_lines_are_applied_once_and_a_new_run_again(self):
        got = []
        ap = lambda t, order, ev: got.append(t)
        r1 = q.drive_apply(["T1"], facts(ALL), live=True, apply=ap)
        r2 = q.drive_apply(["T1"], facts(ALL), live=True, apply=ap, done=r1["done"])
        self.assertEqual((len(got), r2["applied"], r2["skipped"]), (1, [], ["T1"]))
        again = ALL[:2] + [ln("ci", run_id=2, at="2026-11-30T03:00:00+00:00")]
        r3 = q.drive_apply(["T1"], facts(again), live=True, apply=ap, done=r2["done"])
        self.assertEqual((len(got), r3["applied"]), (2, ["T1"]))
        r4 = q.drive_apply(["T1"], facts([ln(c, head=OLD) for c in ("test_honesty", "scope", "ci")], head=OLD), live=True, apply=ap, done=r3["done"])     # another head is another key
        self.assertEqual(len(got), 3)


class Shadow(unittest.TestCase):
    def test_shadow_applies_nothing_and_live_needs_an_apply(self):
        got = []

        def ap(t, order, ev):
            if t == "T2":
                raise OSError("disk")
            got.append(t)
        shadow = q.drive_apply(["T1"], facts(ALL), apply=ap)
        self.assertEqual((shadow["shadow"], shadow["applied"], got), (True, [], []))
        self.assertEqual(shadow["items"][0]["result"], "ready")
        with self.assertRaises(q.DriverError):
            q.drive_apply(["T1"], facts(ALL), live=True)
        self.assertEqual(q.drive_apply(["T1"], facts(ALL), live="yes", apply=ap)["applied"], [])
        live = q.drive_apply(["T1", "T2", "T3"], facts(ALL), live=True, apply=ap)
        self.assertEqual(got, ["T1", "T3"])
        self.assertEqual(live["applied"], ["T1", "T3"])
        self.assertEqual([n["ticket"] for n in live["not_checked"]], ["T2"])

    def test_unread_facts_are_not_checked(self):
        fx = {"A": None, "B": {"need": NEED, "lines": ALL}, "C": {"head": H, "lines": ALL}, "D": {"head": H, "need": NEED}, "E": {"head": H, "need": NEED, "lines": "x"},
              "F": {"head": H, "need": dict(NEED, ci=False), "lines": ALL}, "G": {"head": H, "need": NEED, "lines": [None]}}
        got = []
        out = q.drive_apply(sorted(fx), lambda t: fx[t], live=True, apply=lambda *a: got.append(a))
        self.assertEqual([i["result"] for i in out["items"]], ["not checked"] * 7)
        self.assertEqual((len(out["not_checked"]), out["applied"], got), (7, [], []))

        def boom(t):
            raise RuntimeError("gh down")
        self.assertEqual(q.drive_apply(["A"], boom)["items"][0]["result"], "not checked")


if __name__ == "__main__":
    unittest.main()
