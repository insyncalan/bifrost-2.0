"""26-11, Lang W1 item 19 (C5): a stored row that is an object but not a machine snapshot ({} , {"x": 1}, one without `context`) was swept as if it
were empty: not listed, nothing said. A machine snapshot is XState's persisted form (machine.mjs getPersistedSnapshot: status, value, context, ...).
Any other object is listed in 'frozen' like a row that is no object; the rows before and after it are swept as before."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import scheduler  # noqa: E402
from test_sweep_row_25_11 import H, rows  # noqa: E402
from xhelpers import XE  # noqa: E402


class NotAMachineSnapshot(unittest.TestCase):
    def test_listed_and_the_others_swept(self):
        for odd in ("{}", '{"x": 1}', '{"status": "active"}', '{"context": {}}', '{"status": "active", "value": {}, "context": []}', '{"status": "active", "context": {"stage": 1}}', '{"value": {}, "context": {"stage": 1}}'):
            con, since = rows("A", "M", "Z")
            con.execute("UPDATE tickets SET snapshot = ? WHERE ticket = 'M'", (odd,))
            res = scheduler.run_once(con, since + 2 * H + 60, XE)
            self.assertEqual(res.get("frozen"), ["M"], odd)
            got = {r[0] for r in con.execute("SELECT DISTINCT ticket FROM events WHERE signed_by = 'Scheduler'")}
            self.assertEqual(got, {"A", "Z"}, odd)

    def test_a_real_snapshot_is_not_listed(self):
        con, since = rows("A", "M", "Z")
        res = scheduler.run_once(con, since + 2 * H + 60, XE)
        self.assertNotIn("frozen", res)
        got = {r[0] for r in con.execute("SELECT DISTINCT ticket FROM events WHERE signed_by = 'Scheduler'")}
        self.assertEqual(got, {"A", "M", "Z"})


if __name__ == "__main__":
    unittest.main()
