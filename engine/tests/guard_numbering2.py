"""Row 1878 step 6b: tower-ref/ is a REFERENCE copy of the live tower (the tests apply tower-patch/*.patch onto it). The engine tests that need the guard with the stage_numbering gate and the refusal of the old numbers get a temp copy of tower-ref with the two patches applied, never an edit of tower-ref."""
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
PATCHES = ("ledger_guard_stage_numbering.patch", "ledger_guard_refuse_old_numbers.patch")
_dir = None


def patched_ref_dir():
    """A temp copy of tower-ref/ whose ledger_guard.py has PATCHES applied (built once per process, removed at exit)."""
    global _dir
    if _dir is None:
        d = tempfile.mkdtemp(prefix="tower_ref_n2_")
        shutil.copytree(os.path.join(ROOT, "tower-ref"), os.path.join(d, "tower-ref"))
        f = os.path.join(d, "tower-ref", "ledger_guard.py")
        for p in PATCHES:
            subprocess.run(["patch", "-s", f, os.path.join(ROOT, "tower-patch", p)], check=True)
        import atexit
        atexit.register(shutil.rmtree, d, True)
        _dir = os.path.join(d, "tower-ref")
    return _dir


def use():
    """Put the patched copy first on sys.path; drop an already imported unpatched ledger_guard."""
    sys.modules.pop("ledger_guard", None)
    sys.path.insert(0, patched_ref_dir())
