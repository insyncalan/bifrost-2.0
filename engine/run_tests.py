"""Run every test with the standard library only (pytest is not installed here): python3 run_tests.py
9.4: a stub `osascript` is first on PATH for the run (no real system dialog); each call is recorded and a run with a call fails."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
with tempfile.TemporaryDirectory(prefix="bifrost-stub-") as stub:
    calls = Path(stub) / "calls"
    (Path(stub) / "osascript").write_text('#!/bin/sh\necho "osascript $*" >> "%s"\nexit 1\n' % calls)
    (Path(stub) / "osascript").chmod(0o755)
    os.environ["PATH"] = stub + os.pathsep + os.environ.get("PATH", "")
    suite = unittest.defaultTestLoader.discover(str(here / "tests"), pattern="test_*.py", top_level_dir=str(here / "tests"))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    made = calls.read_text().splitlines() if calls.exists() else []
for c in made:
    print("osascript was called %d time(s) under test (stubbed, no dialog): %s" % (len(made), c))
sys.exit(0 if result.wasSuccessful() and not made else 1)
