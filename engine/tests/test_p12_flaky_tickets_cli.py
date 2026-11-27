"""P12 D7b: `nightly_handover.py flaky-tickets --tickets FILE [--repo plan|code] [--send]`: dry by default, --send files through file_flaky_tickets.
Fake request and ticket fixture of test_p12_nightly_handover; NO real Dum-E request, no token.
Run: cd engine && python3 -W ignore -m unittest tests.test_p12_flaky_tickets_cli"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for sub in ("release", "tower", ""):
    sys.path.insert(0, str(ROOT / sub) if sub else str(ROOT))
import nightly_handover as nh  # noqa: E402
from tests.test_p12_nightly_handover import Fake, TICKET  # noqa: E402


def run(text, *flags, fake=None):
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "tickets.json")
        if text is not None:
            Path(p).write_text(text, encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = nh.main(["flaky-tickets", "--tickets", p, *flags], request=fake)
    return code, out.getvalue(), err.getvalue()


class FlakyTicketsCli(unittest.TestCase):
    def test_dry_run_sends_nothing(self):
        f = Fake()
        code, out, _ = run(json.dumps([TICKET]), fake=f)
        self.assertEqual((code, f.calls), (0, []))
        self.assertIn(TICKET["title"], out)

    def test_send_files_through_the_existing_function_and_counts(self):
        f = Fake()
        code, out, _ = run(json.dumps({"tickets": [TICKET]}), "--send", fake=f)
        self.assertEqual(code, 0)
        self.assertEqual([c[0] for c in f.calls], ["issue.list", "issue.create", "project.item.add", "project.field.set"])
        self.assertIn("filed 1, already 0, failed 0", out)
        f2 = Fake(fail={"issue.create": ("failed", "boom")})
        code, out, _ = run(json.dumps([TICKET]), "--send", fake=f2)
        self.assertEqual(code, 1)
        self.assertIn("failed 1", out)

    def test_unreadable_or_malformed_is_exit_2_and_sends_nothing(self):
        for text in (None, "{not json", '{"x": 1}', "[1]"):
            f = Fake()
            code, _, err = run(text, "--send", fake=f)
            self.assertEqual((code, f.calls), (2, []))
            self.assertIn("not checked", err)


if __name__ == "__main__":
    unittest.main()
