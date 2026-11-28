"""P9b-05 (Done 2: Keeper cron removed by Jarvis, one line to Alan): the checker of a crontab text.
On main no code reads a crontab or checks a Keeper cron (grep cron: only comments and the P11 rollback print). done.json P9b-05 says "no file check".
Function chosen for this test (name is a choice, NOT in the plan): bifrost.keeper_cron.keeper_cron_gone(crontab_text) -> dict
  {"state": "done"|"not_done"|"not_checked", "lines": [the Keeper cron lines found, text as in the crontab]}
  done: crontab text read and no active Keeper line. not_done: at least one, named in "lines". not_checked: the input is None (crontab not read or unreadable) or not text: never done.
ASSUMPTION (shape of the Keeper cron line is UNKNOWN: no repo doc or tower note holds the real line; engine/tower/dume_keeper_poll.py only says the old line is `keeper.py once`,
run by cron every minute, holding state/keeper.lock): an active (not commented) crontab line whose command has the word keeper.py.
Fixtures are crontab text built here. Red on main: ImportError (no module bifrost.keeper_cron).
Run: cd engine && python3 -m unittest tests.test_p9b_05_cron_gone"""
import unittest

from bifrost import keeper_cron

KEEPER = "* * * * * cd ~/wo && flock -n state/keeper.lock venv/bin/python keeper.py once >> state/keeper.out 2>&1"      # ASSUMED shape
HOURLY = "7 * * * * cd ~/bifrost-2.0/engine && flock -n ~/bifrost-shadow/lock python3 -m bifrost.hourly --ledger ~/bifrost-shadow/ledger.db >> ~/bifrost-shadow/run.log 2>&1"
OTHER = "*/5 * * * * cd ~/wo && venv/bin/python ledger.py sync >> state/ledger.out 2>&1"
CONSUMER = "* * * * * cd ~/wo && flock -n state/dume.lock venv/bin/python dume_consumer.py loop --max-seconds 58"


class KeeperCron(unittest.TestCase):
    def test_1_the_line_present_is_not_done_and_names_the_line(self):
        self.assertEqual(keeper_cron.keeper_cron_gone("\n".join([OTHER, KEEPER, HOURLY]) + "\n"), {"state": "not_done", "lines": [KEEPER]})

    def test_2_two_keeper_lines_are_both_named_in_order(self):
        second = KEEPER.replace("* * * * *", "30 3 * * *")
        self.assertEqual(keeper_cron.keeper_cron_gone("\n".join([KEEPER, OTHER, second])), {"state": "not_done", "lines": [KEEPER, second]})

    def test_3_a_crontab_without_it_is_done(self):
        self.assertEqual(keeper_cron.keeper_cron_gone("\n".join([OTHER, HOURLY, CONSUMER]) + "\n"), {"state": "done", "lines": []})

    def test_4_a_commented_out_line_does_not_count_and_an_empty_crontab_is_done(self):
        self.assertEqual(keeper_cron.keeper_cron_gone("# " + KEEPER + "\n" + OTHER + "\n"), {"state": "done", "lines": []})
        self.assertEqual(keeper_cron.keeper_cron_gone(""), {"state": "done", "lines": []})

    def test_5_a_crontab_that_was_not_read_is_not_checked_never_done(self):
        for bad in (None, b"* * * * * keeper.py once", 0):
            self.assertEqual(keeper_cron.keeper_cron_gone(bad), {"state": "not_checked", "lines": []})

    def test_6_a_dume_line_with_keeper_in_its_name_is_not_the_keeper_line(self):
        dume = "* * * * * cd ~/wo && venv/bin/python dume_keeper_poll.py once"
        self.assertEqual(keeper_cron.keeper_cron_gone(dume + "\n"), {"state": "done", "lines": []})


if __name__ == "__main__":
    unittest.main()
