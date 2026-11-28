"""Fixture: a pre-CI run where two steps fail (exit 1, one FAIL line per failing step)."""
import sys
print("ok ci_scan\nFAIL named_tests tests/test_x.py::test_a\nFAIL compile_py39 engine/bifrost/x.py")
sys.exit(1)
