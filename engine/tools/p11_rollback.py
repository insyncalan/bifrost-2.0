"""P11 rollback steps C1 to C4 of docs/p11-cutover/steps.md. DRY by default: prints what it would do and changes nothing.

  python3 engine/tools/p11_rollback.py --ledger LEDGER.db --kept DIR --root ALLOWED_ROOT --expect-checksum SUM [--apply]

DIR holds the two files kept on the day (step B3): ledger.db's name, and its .backup.jsonl; SUM is the `dume checksum` written down then.
C1 (stop the clock) and C4 (old ledger writable, Keeper's cron back) are LIVE steps of other owners: named, never run here.
C2 (put back BOTH files) is done only with --apply; C3 (checksum equals SUM, selfcheck, verify-backup, rebuild exit 0) is then run on the result.
Refused (exit 2, nothing changed): a ledger or kept path outside --root (symlinks and .. resolved), a non-empty -wal or -shm beside the ledger (writer open), a kept ledger or backup file that is missing, --apply
without --expect-checksum. Exit 1: the kept pair does not agree with itself or with SUM (checked on a scratch copy before any file is touched), or C3 fails.
Exit 0 all well. Not run on a real box."""
import argparse
import io
import os
import shutil
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bifrost import dume  # noqa: E402


class Refused(Exception):
    pass


def _inside(path, root):
    real, base = os.path.realpath(path), os.path.realpath(root)
    return real == base or real.startswith(base.rstrip(os.sep) + os.sep)


def _dume(path, what):
    out = io.StringIO()
    with redirect_stdout(out), redirect_stderr(out):
        code = dume.main([path, what])
    return code, out.getvalue().strip()


def check_pair(db, backup, expect):
    """Run the C3 checks on a scratch copy of the pair. -> list of what is wrong (empty = agrees)."""
    with tempfile.TemporaryDirectory(prefix="p11rb-scratch-") as d:
        shutil.copy2(db, os.path.join(d, "ledger.db"))
        shutil.copy2(backup, os.path.join(d, "ledger.db.backup.jsonl"))
        p = os.path.join(d, "ledger.db")
        bad = []
        code, got = _dume(p, "checksum")
        if code != 0 or (expect is not None and got != expect):
            bad.append(f"checksum is {got!r}, expected {expect!r}")
        for what in ("verify-backup", "selfcheck", "rebuild"):
            code, text = _dume(p, what)
            if code != 0:
                bad.append(f"{what} exit {code}: {text[:200]}")
        with open(backup, "rb") as x, open(os.path.join(d, "ledger.db.backup.jsonl"), "rb") as y:
            if x.read() != y.read():                                   # opening a ledger cuts a torn last line: the kept file is not whole as it lies
                bad.append("the backup file was changed by opening it (a torn or unreadable last line): it is not the copy kept")
        return bad


def main(argv=None):
    ap = argparse.ArgumentParser(description="P11 rollback C1 to C4 (dry unless --apply)")
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--kept", required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--expect-checksum")
    ap.add_argument("--apply", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    try:
        if not os.path.isdir(a.root):
            raise Refused(f"the allowed root {a.root} is not a directory")
        for what, p in (("ledger", a.ledger), ("kept directory", a.kept)):
            if not _inside(p, a.root):
                raise Refused(f"the {what} path {p} is outside the allowed root {a.root}")
        name = os.path.basename(a.ledger)
        if not name or os.path.islink(a.ledger) and not _inside(a.ledger, a.root):
            raise Refused("the ledger path is not a file name inside the root")
        kept_db, kept_bk = os.path.join(a.kept, name), os.path.join(a.kept, name + ".backup.jsonl")
        if not os.path.isfile(kept_db):
            raise Refused(f"the kept ledger file {kept_db} is missing")
        if not os.path.isfile(kept_bk):
            raise Refused(f"the kept backup file {kept_bk} is missing: with the ledger file alone verify-backup is exit 1")
        for side in ("-wal", "-shm"):                                   # sidecars of an open writer: put back over them and the old frames replay onto the kept file
            side_path = a.ledger + side
            if os.path.exists(side_path) and os.path.getsize(side_path) > 0:
                raise Refused(f"{side_path} has content: a writer has the ledger open (step C1, stop the clock, is not done)")
        if a.apply and not a.expect_checksum:
            raise Refused("--apply needs --expect-checksum (the dume checksum written down in step B3): no apply without the backup check")
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    bad = check_pair(kept_db, kept_bk, a.expect_checksum)
    mode = "APPLY" if a.apply else "DRY RUN (nothing is changed)"
    print(f"{mode}")
    print("C1 stop the clock (bifrost.tick, bifrost.hourly): LIVE, run by its owner, not run here")
    print(f"C2 put back {kept_db} -> {a.ledger} and {kept_bk} -> {a.ledger}.backup.jsonl")
    print("C3 checksum equals the one written down; selfcheck, verify-backup, rebuild exit 0")
    print("C4 old ledger writable again, Keeper's cron restored: LIVE, run by the Head, not run here")
    if bad:
        for b in bad:
            print(f"kept copy: {b}", file=sys.stderr)
        print("refused: the kept pair does not pass the C3 checks (checksum or checksum written down); no file touched", file=sys.stderr)
        return 1
    print("kept copy: checksum and checks agree" + ("" if a.expect_checksum else " (no --expect-checksum given: checksum not compared)"))
    if not a.apply:
        return 0
    shutil.copy2(kept_db, a.ledger)
    shutil.copy2(kept_bk, a.ledger + ".backup.jsonl")
    after = check_pair(a.ledger, a.ledger + ".backup.jsonl", a.expect_checksum)
    for b in after:
        print(f"after put back: {b}", file=sys.stderr)
    print("C3 " + ("FAILED" if after else "ok"))
    return 1 if after else 0


if __name__ == "__main__":
    raise SystemExit(main())
