"""Plan item 4.4: a pin is a state flag with owner (the role that signed it), reason and expiry, and it is shown on every report. A pin past its expiry is shown as EXPIRED, never dropped.
A new pin without an expiry is refused (Q4, the Head 25-11 02:34); an imported pin is kept as imported and shown "no expiry". LIMIT: nothing happens by itself when an expiry passes. Scratch databases only."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import cli, db, importer, ledger, readapi, scheduler  # noqa: E402
from bifrost.common import pin_text  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

H = 3600
WHEN = 1764000000                                                           # 24-11-2025 20:00 Dubai


def load(con, ticket, t):
    for n, (by, ev, ts) in enumerate(t.log):
        r = ledger.submit(con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
        assert r["status"] == "accepted", r


class TheFlag(unittest.TestCase):
    def test_owner_is_the_signing_role_and_reason_and_expiry_are_kept(self):
        for role in ("Head", "Human"):
            t = XT(3)
            t.do(role, {"kind": "PIN", "reason": "freeze", "by": "w", "expires": WHEN})
            self.assertEqual({k: t.s["pinned"][k] for k in ("owner", "reason", "expires", "by", "stage", "ts")}, {"owner": role, "reason": "freeze", "expires": WHEN, "by": "w", "stage": 3, "ts": t.ts})
            self.assertEqual(t.stage, 3)

    def test_bad_pins_are_refused_and_change_nothing(self):
        t = XT(3)
        for ev in ({"reason": "no expiry given"}, {"reason": "null", "expires": None}, {"reason": " ", "expires": t.ts + 9000}, {"expires": t.ts + 9000}, {"reason": " "}, {}, {"reason": "r", "expires": t.ts + 60}, {"reason": "r", "expires": 1}, {"reason": "r", "expires": "soon"}, {"reason": "r", "expires": 1.5}, {"reason": "r", "expires": True},
                   {"reason": "r", "expires": t.ts + 9000.5}, {"reason": "r", "expires": str(t.ts + 9000)}):      # later than the pin, so only the kind of value is wrong
            self.assertIsNotNone(t.refused("Head", dict(ev, kind="PIN")), ev)
        self.assertIn("may be signed", t.refused("FDE", {"kind": "PIN", "reason": "r"}))
        self.assertIsNone(t.s["pinned"])
        t.do("Head", {"kind": "PIN", "reason": "r", "expires": t.ts + 61})      # one second after the pin

    def test_a_later_pin_replaces_the_earlier_and_unpin_removes_it(self):
        t = XT(3)
        t.do("Head", {"kind": "PIN", "reason": "a", "expires": WHEN})
        t.do("Human", {"kind": "PIN", "reason": "b", "expires": WHEN + 5})
        self.assertEqual((t.s["pinned"]["owner"], t.s["pinned"]["reason"], t.s["pinned"]["expires"]), ("Human", "b", WHEN + 5))
        t.do("Head", {"kind": "UNPIN"})
        self.assertEqual((t.s["pinned"], pin_text(t.s)), (None, ""))


class TheText(unittest.TestCase):
    def test_every_form(self):
        p = lambda **k: {"pinned": dict({"owner": "Head", "reason": "freeze", "expires": None}, **k)}
        self.assertEqual(pin_text(p()), " [PINNED by Head: freeze; no expiry]")
        self.assertEqual(pin_text(p(expires=WHEN)), " [PINNED by Head: freeze; until 24-11-2025 20:00 Dubai]")
        self.assertEqual(pin_text(p(expires=WHEN), WHEN - 1), " [PINNED by Head: freeze; until 24-11-2025 20:00 Dubai]")
        self.assertEqual(pin_text(p(expires=WHEN), WHEN), " [PINNED by Head: freeze; until 24-11-2025 20:00 Dubai, EXPIRED]")
        self.assertEqual(pin_text({"pinned": {"reason": "", "by": "w"}}), " [PINNED by no role recorded: no reason recorded; no expiry]")
        self.assertEqual(pin_text({"pinned": None}), "")


class EveryReport(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        self.t = XT(2)
        self.t.do("Head", {"kind": "PIN", "reason": "freeze", "expires": self.t.ts + 10 * H})
        load(self.con, "P", self.t)
        load(self.con, "Q", XT(2))
        self.now = self.t.s["stage_since"] + 3 * H

    def test_the_build_report_and_the_scheduler_lines_show_it_and_only_for_the_pinned_row(self):
        rows = {t: line for t, line, _ in scheduler.build_activity(self.con, self.now)}
        self.assertIn("[PINNED by Head: freeze; until ", rows["P"])
        self.assertNotIn("PINNED", rows["Q"])
        scheduler.run_once(self.con, self.now, XE)
        lines = scheduler.report_lines(self.con, 0, self.now)
        self.assertTrue({t for _, t, _ in lines} == {"P", "Q"})
        for _, ticket, text in lines:
            self.assertEqual("PINNED by Head: freeze" in text, ticket == "P", text)

    def test_an_expired_pin_is_still_shown_and_says_so(self):
        late = self.t.ts + 20 * H
        self.assertIn(", EXPIRED]", dict((t, l) for t, l, _ in scheduler.build_activity(self.con, late))["P"])
        scheduler.run_once(self.con, self.now, XE)
        self.assertTrue(all(", EXPIRED]" in x for _, t, x in scheduler.report_lines(self.con, 0, late) if t == "P"))

    def test_the_assign_line_of_a_pinned_stage_0_row_shows_it(self):
        t = XT()
        t.do("Head", {"kind": "PIN", "reason": "wait for PM", "expires": WHEN})
        load(self.con, "Z", t)
        scheduler.run_once(self.con, t.s["stage_since"] + 5 * H, XE)
        self.assertTrue(any("assign" in x and "[PINNED by Head: wait for PM; until " in x for _, k, x in scheduler.report_lines(self.con) if k == "Z"))

    def test_the_read_api_gives_the_pin_on_the_row_the_list_and_the_pinned_list(self):
        want = {"owner": "Head", "by": None, "reason": "freeze", "expires": self.t.s["pinned"]["expires"], "stage": 2, "ts": self.t.s["pinned"]["ts"]}
        self.assertEqual(readapi.ticket(self.con, "P")["pin"], want)
        self.assertEqual({r["ticket"]: r["pin"] for r in readapi.tickets(self.con)["tickets"]}, {"P": want, "Q": None})
        self.assertEqual([(r["ticket"], r["pin"]["owner"]) for r in readapi.pinned(self.con)], [("P", "Head")])


class Doors(unittest.TestCase):
    def test_the_cli_takes_an_expiry_and_refuses_a_bad_one(self):
        for value, ok in (("2000000000", True), ("soon", False), ("-5", False), ("1", False)):
            con = db.migrate(db.connect())
            load(con, "1500", XT(3))
            out = []
            code = cli.main(["correct", "1500", "3", "--reason", "keep", "--by", "w", "--pin", "--expires", value, "--apply"], con=con, engine=XE, out=out.append, now=1_700_100_000)
            pin = json.loads(con.execute("SELECT snapshot FROM tickets").fetchone()[0])["context"]["pinned"]
            self.assertEqual((code == 0, bool(pin)), (ok, ok), (value, out))
            if ok:
                self.assertEqual((pin["expires"], pin["by"]), (2000000000, "w"))

    def test_an_imported_pin_has_no_role_and_no_expiry_and_is_shown_so(self):
        con = db.migrate(db.connect())
        importer.import_rows(con, [{"row": 77, "stage": 2, "title": "t", "owner": "cap", "release": "1.3", "src": "open issue", "pin": {"stage": 2, "by": "w", "ts": 5, "reason": "kept"}}], "f.json", 1_700_000_000, XE)
        self.assertEqual(readapi.ticket(con, "77")["pin"], {"owner": None, "by": "w", "reason": "kept", "expires": None, "stage": 2, "ts": 5})


if __name__ == "__main__":
    unittest.main()
