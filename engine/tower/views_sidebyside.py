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


def main(argv):
    a = list(argv)
    arg = lambda k, d=None: a[a.index(k) + 1] if k in a and a.index(k) + 1 < len(a) else d      # noqa: E731
    old_p, new_p = arg("--old"), arg("--new")
    if not old_p or not new_p:
        print("usage: views_sidebyside.py --old OLD_release.json --new NEW_release.json [--rows 20]  (not checked: no files given)")
        return 2
    try:
        old, new, n = json.load(open(old_p)), json.load(open(new_p)), int(arg("--rows", 20))
        res = views_build.side_by_side(old, new, n, both_only=True)
        absent = views_build.absent_ids(old, new)
    except Exception as e:
        print("not checked: cannot compare %s and %s (%s)" % (old_p, new_p, type(e).__name__))
        return 2
    if len(res) < n or not res:
        print("not checked: %d of %d rows compared (the old file holds too few rows): this says nothing about the views" % (len(res), n))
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
        print("%d old row%s not in the new view (not compared, not a pass): first ids %s" % (len(absent), "" if len(absent) == 1 else "s", ", ".join(str(i) for i in absent[:10])))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
