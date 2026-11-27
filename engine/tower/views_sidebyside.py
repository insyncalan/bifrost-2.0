#!/usr/bin/env python3
"""views_sidebyside.py (Bifrost 2.0, P10 D2 and D5): prints the side-by-side of the first N rows (default 20) that an old release.json and a new one both hold, and counts the old rows the new one lacks, and fails on any difference outside the by-design fields.
Run: python3 views_sidebyside.py --old OLD_release.json --new NEW_release.json [--rows 20]
Exit 0: no difference outside the by-design fields (stage, gh_stage, src: stages renumbered, ledger rebuilt). Exit 1: a difference. Exit 2: usage, a file that cannot be read, or fewer rows compared than asked (0 included): "not checked", never a pass.
For D5 --old is the real release.json of the tower; with any other file the result says nothing about the tower file."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import views_build  # noqa: E402


CORE = ("title", "stage", "owner", "pr", "release")          # a compared row without these on either side says nothing: not checked. No "id": a row without one never reaches here (views_build._by_id keys on it, so it is exit 2 "cannot compare")
FLAGS = ("--old", "--new", "--rows")


def absent_line(absent):
    return "%d old row%s not in the new view (not compared, not a pass): first ids %s" % (len(absent), "" if len(absent) == 1 else "s", ", ".join(str(i) for i in absent[:10]))


def main(argv):
    a = list(argv)
    vals = {}
    for k in FLAGS:
        if k in a:
            at = a.index(k)
            if at + 1 >= len(a) or a[at + 1] in FLAGS:
                print("not checked: %s has no value" % k)
                return 2
            vals[k] = a[at + 1]
    old_p, new_p = vals.get("--old"), vals.get("--new")
    if not old_p or not new_p:
        print("usage: views_sidebyside.py --old OLD_release.json --new NEW_release.json [--rows 20]  (not checked: no files given)")
        return 2
    try:
        n = int(vals.get("--rows", 20))
    except ValueError:
        n = 0
    if n < 1:
        print("not checked: --rows must be a whole number of 1 or more (got %r)" % vals.get("--rows"))
        return 2
    if os.path.realpath(old_p) == os.path.realpath(new_p):
        print("not checked: --old and --new are the same file; this compares nothing about the views")
        return 2
    docs = []
    for label, path in (("--old", old_p), ("--new", new_p)):
        try:
            docs.append(json.load(open(path)))
        except Exception as e:
            print("not checked: cannot read %s %s (%s)" % (label, path, type(e).__name__))
            return 2
    try:
        res = views_build.side_by_side(docs[0], docs[1], n, both_only=True)
        absent = views_build.absent_ids(docs[0], docs[1])
    except Exception as e:
        print("not checked: cannot compare %s and %s (%s)" % (old_p, new_p, type(e).__name__))
        return 2
    if len(res) < n or not res:
        old_rows = len(views_build._by_id(docs[0]))
        why = ("the OLD file holds %d rows" % old_rows) if old_rows < n else ("the NEW view lacks rows the old file holds (old %d rows, both hold %d)" % (old_rows, len(res)))
        print("not checked: %d of %d rows compared (%s): this says nothing about the views" % (len(res), n, why))
        if absent:
            print(absent_line(absent))
        return 2
    lacking = []
    for r in res:
        for side in ("old", "new"):
            if r[side] is not None:
                gone = [k for k in CORE if k not in r[side]]
                if gone:
                    lacking.append("%s row %s lacks %s" % (side, r["id"], ", ".join(gone)))
    if lacking:
        print("not checked: %s: this says nothing about the views" % "; ".join(lacking[:5]))
        return 2
    for r in res:
        print("%-8s %-5s %s" % (r["id"], "same" if r["same"] else "DIFF", ", ".join(r["differences"])))
    print("%s:" % views_build.BY_DESIGN)
    for r in res:
        for k, v in r["by_design"].items():
            print("%-8s %s old %s new %s" % (r["id"], k, v["old"], v["new"]))
    bad = [r for r in res if not r["same"]]
    print("%d rows compared, %d with a difference" % (len(res), len(bad)))
    if absent:
        print(absent_line(absent))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
