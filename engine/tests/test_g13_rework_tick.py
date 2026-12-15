"""G13 (forward row T22): tools/rework_tick.py gathers the rework facts from a json file, hands them to rework_driver.drive_rework and, only with --apply, writes REWORK_SUBMITTED (pass) to the ledger,
so a 4R ticket with a passing rework goes to 4. Dry by default; a failing rework stays in 4R; a failed write is NOT CHECKED and taken again next run."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import rework_tick as rt  # noqa: E402
from bifrost import db, ledger  # noqa: E402

H, OLD = "a" * 40, "b" * 40
GOOD = {"honesty": H, "named_tests": H, "affected_tests": H}


def env(ev, sid, ts, ticket="T1"):
    return {"ticket": ticket, "source": "gh", "source_id": sid, "event": ev, "actor": "dume", "role": "Dum-E", "ts": ts}


def rework_ticket(con, ticket="T1"):
    evs = ({"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": "h0"}, {"type": "BUILD_ENTRY_CHECKED", "result": "pass"},
           {"type": "BUILD_EXIT_CHECKED", "result": "pass", "head": OLD}, {"type": "QA_PASSED", "head": OLD}, {"type": "MERGE_FAILED", "head": OLD})
    for i, e in enumerate(evs, 1):
        assert ledger.submit(con, env(e, "%s-s%d" % (ticket, i), i, ticket))["status"] == "accepted"


def facts(proofs=None, lead="Stark"):
    return {"lead": lead, "failed_head": OLD, "fixed_head": H, "pr_files": ["a.py"], "fix_files": ["a.py"], "proofs": GOOD if proofs is None else proofs, "read_head": H}


if __name__ == "__main__":
    unittest.main()
