"""Row 2027 (G11 V3): docs/v3-acceptance-run.md names #2027 as the V3 acceptance run and the judge file."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "v3-acceptance-run.md"


class V3AcceptanceDoc(unittest.TestCase):
    def test_names_ticket_and_judge(self):
        t = DOC.read_text(encoding="utf-8")
        self.assertIn("#2027", t)
        self.assertIn("v3_acceptance.py", t)

    def test_judge_file_exists(self):
        self.assertTrue((ROOT / "engine" / "bifrost" / "v3_acceptance.py").is_file())


if __name__ == "__main__":
    unittest.main()
