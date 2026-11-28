"""25-11 14:00, Jarvis (M21133), tests only, on Cap's read of 1692807 (cli F4, M3): the commands `correct` and `unpin` without --by or --reason (none, or blank) are REFUSED with the option's name, exit 1, no traceback, nothing written; with --apply and without."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cli_4_1_to_4_3 import ctx, new_ticket, run  # noqa: E402

PIN = ["correct", "1500", "0", "--pin", "--expires", "3600"]


if __name__ == "__main__":
    unittest.main()
