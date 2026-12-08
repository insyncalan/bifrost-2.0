"""Row 2252 (Bifrost 2.0, stage 0): LEAD_ROSTER (auto_stamp.py) must equal the LEADS set of ledger_cmds.
Source of LEADS: the importable module ledger_cmds when there is one, else the repo fixture read by path
(the fixture is parsed with ast, never executed, so its own imports are not needed). No network, no live state."""
import ast
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import auto_stamp  # noqa: E402

FIXTURE = os.path.join(HERE, "..", "..", "tower-patch", "fixtures", "ledger_cmds.live-5091fe8a.py")


class NotChecked(Exception):
    """The ledger_cmds lead list could not be read: the result is NOT CHECKED, never a pass."""


def read_leads(path=FIXTURE):
    try:
        if "ledger_cmds" in sys.modules:           # another test in the whole run put a stub there: never trusted as the live list (order-dependent otherwise)
            raise ImportError("ledger_cmds already loaded by another test")
        import ledger_cmds  # noqa: F401
        return set(ledger_cmds.LEADS)
    except ImportError:
        pass
    except (AttributeError, TypeError) as e:      # importable but no usable LEADS: a named NOT CHECKED, never an error or a pass
        raise NotChecked("NOT CHECKED: ledger_cmds is importable but LEADS is unusable (%s: %s)" % (type(e).__name__, e))
    try:
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "LEADS" for t in node.targets):
                return set(ast.literal_eval(node.value))
    except (OSError, SyntaxError, ValueError) as e:
        raise NotChecked("NOT CHECKED: ledger_cmds LEADS unreadable (%s: %s)" % (type(e).__name__, e))
    raise NotChecked("NOT CHECKED: no LEADS assignment in %s" % path)


def compare(roster, leads):
    """Return None when equal, else a message naming each differing lead and printing both sets."""
    roster, leads = set(roster), set(leads)
    if roster == leads:
        return None
    return "LEAD_ROSTER differs from ledger_cmds LEADS: only in roster %s, only in LEADS %s; roster=%s LEADS=%s" % (
        sorted(roster - leads), sorted(leads - roster), sorted(roster), sorted(leads))


class Test2252(unittest.TestCase):
    def test_the_roster_equals_the_ledger_leads(self):
        leads = read_leads()
        msg = compare(auto_stamp.LEAD_ROSTER, leads)
        self.assertIsNone(msg, msg)

    def test_a_drifted_roster_fails_the_compare(self):
        leads = read_leads()
        added = set(auto_stamp.LEAD_ROSTER) | {"zzextra"}
        msg = compare(added, leads)
        self.assertIsNotNone(msg)
        self.assertIn("only in roster ['zzextra']", msg)
        removed = set(auto_stamp.LEAD_ROSTER) - {"parker"}
        msg = compare(removed, leads)
        self.assertIsNotNone(msg)
        self.assertIn("only in LEADS ['parker']", msg)

    def test_an_unreadable_source_is_not_checked_not_a_pass(self):
        gone = os.path.join(HERE, "no-such-dir", "ledger_cmds.py")
        with self.assertRaises(NotChecked) as cm:
            read_leads(gone)
        self.assertIn("NOT CHECKED", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
