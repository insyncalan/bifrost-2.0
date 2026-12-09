"""Row 2269: the live proof of rework_notify_run (tick 31). Fakes only: temp dirs, the Sender stub, a fake run for say_sender; nothing real is sent."""
import os
import sys
import unittest

from bifrost import notifier

import test_g11_v1_n8a_rework_notify_run as n8a
from test_g11_v1_2112_rework_notify_sender import FakeRun

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import rework_notify  # noqa: E402
import rework_notify_run as rnr  # noqa: E402

H3 = "c" * 40


class Doc(unittest.TestCase):
    def test_install_doc_has_a_live_proof_section_with_the_six_strings(self):
        with open(os.path.join(ROOT, "docs", "rework-notify-install.md")) as f:
            doc = f.read()
        self.assertIn("\n## Live proof", doc)
        cut = doc.split("## Live proof", 1)[1]
        for want in ("rework_notify_run.py --state-dir", "REWORK_NOTIFY_SAY_SH", "mode=dry", "mode=send would=0 not_checked=0 exit=0", "rm STATE/rework-notify.send", "SELECT count(*) FROM outbox WHERE kind='NOTIFY' AND status='sent'"):
            self.assertIn(want, cut, want)
        self.assertNotIn("--apply", doc)


class Proof(n8a.Base):
    def sent_rows(self, outbox):
        con = notifier.open_outbox(outbox)
        try:
            return con.execute("SELECT count(*) FROM outbox WHERE kind = 'NOTIFY' AND status = 'sent'").fetchone()[0]
        finally:
            con.close()

    def test_removing_the_send_file_after_a_send_returns_to_dry_with_no_more_sends(self):
        outbox = self.p("rework-outbox.sqlite")
        n8a.make_outbox(outbox, [("T1", "lead-a", n8a.H1)])
        s = n8a.Sender()
        self.touch("rework-notify.send")
        rc, lines = self.go(sender=s, tickets={"T1": 1})
        self.assertEqual((rc, len(s.calls), self.sent_rows(outbox)), (0, 1, 1))
        self.assertEqual(lines, ["rework-notify-run %s mode=send would=0 not_checked=0 exit=0" % n8a.TS])
        os.remove(self.p("rework-notify.send"))
        n8a.make_outbox(outbox, [("T1", "lead-a", n8a.H2)])      # job B: same ticket, a different head
        rc, lines = self.go(sender=s, tickets={"T1": 1})
        self.assertEqual((rc, len(s.calls), self.sent_rows(outbox)), (0, 1, 1))
        self.assertEqual(lines[-1], "rework-notify-run %s mode=dry would=1 not_checked=0 exit=0" % n8a.TS)

    def test_the_proof_message_text_is_exact_and_goes_to_wanda(self):
        outbox = self.p("rework-outbox.sqlite")
        n8a.make_outbox(outbox, [("T1", "cap", H3)])
        fr = FakeRun()
        con = notifier.open_outbox(outbox)
        try:
            rc = rework_notify.main(["--outbox", outbox, "--apply"], sender=rnr.say_sender("/x/say.sh", run=fr), con=con, now=n8a.EPOCH, tickets={"T1": 1})
        finally:
            con.close()
        self.assertEqual(rc, 0)
        self.assertEqual(len(fr.calls), 1)
        argv = fr.calls[0][0]
        self.assertEqual(argv[:2], ["/x/say.sh", "wanda"])
        self.assertEqual(argv[2], rework_notify.MESSAGE % "step one" + " Lead: cap." + " T1 " + "c" * 8)


if __name__ == "__main__":
    unittest.main()
