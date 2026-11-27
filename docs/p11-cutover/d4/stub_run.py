"""D4 classification runner: run the whole engine suite with the stub importer and write every test id with its status as JSON (exact, from the unittest API, no log parsing)."""
import json, os, sys, tempfile, unittest
from pathlib import Path
here = Path(sys.argv[1]).resolve(); out = sys.argv[2]
sys.path.insert(0, str(here))
class R(unittest.TextTestResult):
    def __init__(s, *a, **k):
        super().__init__(*a, **k); s.rec = {}
    def _set(s, t, st):
        i = t.id()
        if s.rec.get(i) in ("ERROR", "FAIL"): return
        s.rec[i] = st
    def addSuccess(s, t): super().addSuccess(t); s._set(t, "ok")
    def addError(s, t, e): super().addError(t, e); s._set(t, "ERROR")
    def addFailure(s, t, e): super().addFailure(t, e); s._set(t, "FAIL")
    def addSkip(s, t, r): super().addSkip(t, r); s._set(t, "skipped")
    def addExpectedFailure(s, t, e): super().addExpectedFailure(t, e); s._set(t, "xfail")
    def addUnexpectedSuccess(s, t): super().addUnexpectedSuccess(t); s._set(t, "ok")
    def addSubTest(s, t, sub, err):
        super().addSubTest(t, sub, err)
        if err is not None: s.rec[t.id()] = "FAIL"
with tempfile.TemporaryDirectory(prefix="bifrost-stub-") as stub:
    (Path(stub) / "osascript").write_text('#!/bin/sh\nexit 1\n'); (Path(stub) / "osascript").chmod(0o755)
    os.environ["PATH"] = stub + os.pathsep + os.environ.get("PATH", "")
    suite = unittest.defaultTestLoader.discover(str(here / "tests"), pattern="test_*.py", top_level_dir=str(here / "tests"))
    res = unittest.TextTestRunner(resultclass=R, verbosity=0, stream=open(os.devnull, "w")).run(suite)
json.dump({"ran": res.testsRun, "rec": res.rec}, open(out, "w"))
print("ran", res.testsRun, "recorded", len(res.rec))
