"""25-11 14:00, Jarvis (M21133), tests only, on Cap's read of 1692807 (cli F4, M3): the commands `correct` and `unpin` without --by or --reason (none, or blank) are REFUSED with the option's name, exit 1, no traceback, nothing written; with --apply and without."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cli_4_1_to_4_3 import ctx, new_ticket, run  # noqa: E402

PIN = ["correct", "1500", "0", "--pin", "--expires", "3600"]


class Needs(unittest.TestCase):
    def test_who_and_why_are_asked_first(self):
        for argv, pinned in ((PIN, False), (["correct", "1500", "0"], False), (["correct", "1500", "9"], False), (PIN, True), (["unpin", "1500"], True), (["unpin", "1500"], False)):
            for have, missing in ((["--reason", "r"], "by"), (["--by", "w"], "reason"), ([], "reason"), (["--reason", "r", "--by", "  "], "by"), (["--reason", "", "--by", "w"], "reason"), (["--reason", "r", "--by", ""], "by")):
                for apply in ([], ["--apply"]):
                    con = new_ticket()
                    if pinned:
                        self.assertEqual(run(con, *PIN, "--reason", "r", "--by", "w", "--apply")[0], 0)
                    was = [tuple(x) for t in ("events", "rejected", "tickets") for x in con.execute(f"SELECT * FROM {t}")]
                    rc, out = run(con, *argv, *have, *apply)
                    self.assertEqual((rc, out.strip().splitlines()[-1]), (1, f"REFUSED: row 1500: --{missing} is required"), (argv, have, apply))
                    self.assertEqual([tuple(x) for t in ("events", "rejected", "tickets") for x in con.execute(f"SELECT * FROM {t}")], was)

    def test_with_both_they_do_what_they_say(self):
        con = new_ticket()
        rc, out = run(con, *PIN, "--reason", "r", "--by", "w", "--apply")
        self.assertEqual((rc, ctx(con)["pinned"]["by"], ctx(con)["pinned"]["reason"]), (0, "w", "r"), out)
        rc, out = run(con, "unpin", "1500", "--reason", "r", "--by", "w", "--apply")
        self.assertEqual((rc, ctx(con)["pinned"]), (0, None), out)


if __name__ == "__main__":
    unittest.main()
