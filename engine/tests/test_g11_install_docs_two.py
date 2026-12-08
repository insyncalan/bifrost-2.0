"""G11 row 2034: install docs for ledger_recompute_daily and board_apply (AP1, AP2).
AP2 reading: a tool that has --print-cron must print the very line the doc shows. On origin/main neither tool has --print-cron yet (row 2033), so the doc line must equal the line the code itself fixes: the heartbeat.JOBS `at` of the job, the tool path and the arguments the tool requires. LIMIT: the tower crontab, the tower python and the live ledger or board are NOT CHECKED."""
import contextlib
import io
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))
import board_apply  # noqa: E402
import ledger_recompute_daily  # noqa: E402
from bifrost import heartbeat  # noqa: E402

DOCS = {
    "ledger_recompute_daily": (ledger_recompute_daily, ROOT / "docs" / "ledger-recompute-install.md", "--db LEDGER"),
    "board_apply": (board_apply, ROOT / "docs" / "board-apply-install.md", "--kv --board-json ITEMS.json"),
}
PARTS = ("## Usage", "## Files read and written", "## The apply switch and its owner", "## NOT CHECKED")


def doc_cron_lines(text):
    return [l.strip() for l in text.splitlines() if re.match(r"^\s*[0-9*]", l) and "/tools/" in l]


def tool_print_cron(mod):
    """The tool's own --print-cron output, or None when the tool has no such flag."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        try:
            rc = mod.main(["--print-cron", "--db", "LEDGER", "--checkout", "CHECKOUT"])
        except SystemExit:
            return None
    return [l for l in buf.getvalue().splitlines() if not l.startswith("#")] if rc == 0 else None


class InstallDocsTwo(unittest.TestCase):
    def test_each_doc_has_the_five_parts(self):
        for job, (mod, path, _args) in DOCS.items():
            self.assertTrue(path.is_file(), str(path))
            text = path.read_text()
            for p in PARTS:
                self.assertEqual(text.count(p + "\n"), 1, "%s: %s" % (path.name, p))
            self.assertIn("tools/%s.py" % job, text)
            usage = text.split("## Usage")[1].split("\n## ")[0]
            self.assertIn("python3 tools/%s.py" % job, usage)
            files = text.split("## Files read and written")[1].split("\n## ")[0]
            self.assertIn("reads", files)
            self.assertIn("writes", files)
            sw = text.split("## The apply switch and its owner")[1].split("\n## ")[0]
            self.assertIn("dry", sw.lower())
            self.assertIn("owner", sw)
            self.assertIn("NOT CHECKED:", text.split("## NOT CHECKED")[1])
        self.assertIn("--apply", (DOCS["board_apply"][1]).read_text().split("## The apply switch and its owner")[1])
        self.assertIn("no apply switch", (DOCS["ledger_recompute_daily"][1]).read_text())

    def test_doc_cron_line_equals_the_tool(self):
        for job, (mod, path, args) in DOCS.items():
            lines = doc_cron_lines(path.read_text())
            printed = tool_print_cron(mod)
            if printed is not None:
                self.assertEqual([l for l in printed if "/tools/" in l], lines, job)
                continue
            at = heartbeat.JOBS[job]["at"]
            want = "%s * * * python3 CHECKOUT/tools/%s.py %s" % (at, job, args)
            self.assertEqual(lines, [want], job)
            self.assertNotIn("--apply", lines[0])


if __name__ == "__main__":
    unittest.main()
