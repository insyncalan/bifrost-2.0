#!/usr/bin/env python3
"""Replay engine/bifrost/merge_path.engine_events on RAW Dum-E replies and print one JSON line per merge. Read only, stdlib plus merge_path, no network.
Usage: python3 tools/replay_p7_d1_raw.py DIR
DIR holds (each file ONE JSON line, a Dum-E reply {key, op, repo, target, status, detail}): pr_get_<draft pr>.out (pr.get of a Mergify merge-queue draft), commit_get_<sha8>.out (commit.get of the
draft head and of the merge commit), commit_checks_<draft head sha8>.out (commit.checks of the draft head), and trees.json ({"source", "trees": {sha or sha8: tree}}; the replies carry no tree).
What the raw files carry: the draft's head, title ("merged #N"), commit message ("Merge of PR N") and parents; the merge commit's sha, message and parents; the "Tests passed" check run's status and conclusion
on the draft head. They carry NO queue record: MERGE_FACTS.queue {head_sha, tree, conclusion} is BUILT here from the draft head, the tree from trees.json and the check run's conclusion. The merge commit is tied to
the draft only by equal parents (same base, same PR head) and its "Merge pull request #N" message. A value the files do not carry is NOT CHECKED, with a "reason", and its events are not built.
Output per merge: {"pr", "merge_sha", "tree", "tested_sha", "outside_pipeline", "sha_mismatch"} (+ "reason" when NOT CHECKED)."""
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))
from bifrost import merge_path  # noqa: E402

NC = "NOT CHECKED"


class Unread(Exception):
    pass


def load(path):
    """One Dum-E reply from a file of one JSON line -> its detail dict."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = [x for x in f.read().splitlines() if x.strip()]
        if len(lines) != 1:
            raise ValueError("%d lines, want 1" % len(lines))
        r = json.loads(lines[0])
        if not isinstance(r, dict) or r.get("status") != "done" or not isinstance(r.get("detail"), dict):
            raise ValueError("not a done reply with a detail")
        return r["detail"]
    except (OSError, ValueError) as ex:
        raise Unread("%s unreadable (%s)" % (os.path.basename(path), ex))


def tree_of(trees, sha):
    t = trees.get(sha) or trees.get(sha[:8])
    if not isinstance(t, str) or not t:
        raise Unread("tree of %s not in trees.json" % sha[:8])
    return t


def merge_commit(d, draft_parents, pr):
    """The merge commit: a commit_get whose message is 'Merge pull request #<pr> ...' and whose parents equal the draft's (unreadable files are skipped, not guessed)."""
    for p in sorted(glob.glob(os.path.join(d, "commit_get_*.out"))):
        try:
            c = load(p)
        except Unread:
            continue
        if str(c.get("message", "")).startswith("Merge pull request #%s " % pr) and c.get("parents") == draft_parents and c.get("sha"):
            return c
    raise Unread("no readable commit_get with message 'Merge pull request #%s' and the draft's parents" % pr)


def build(d, pr_file, trees):
    """-> (pr, merge sha, merge tree, collector events). Raises Unread with the reason a value is NOT CHECKED."""
    pr = load(pr_file).get("pr") or {}
    head, m = pr.get("head_sha"), re.search(r"merged #(\d+)", str(pr.get("title", "")))
    if not (pr.get("draft") is True and head and m):
        raise Unread("%s is not a merge-queue draft with a head and 'merged #N' in its title" % os.path.basename(pr_file))
    n = m.group(1)
    dc = load(os.path.join(d, "commit_get_%s.out" % head[:8]))
    if dc.get("sha") != head or dc.get("message") != "Merge of PR %s" % n or not isinstance(dc.get("parents"), list) or len(dc["parents"]) != 2:
        raise Unread("draft commit %s does not match the pr.get head %s / 'Merge of PR %s'" % (dc.get("sha"), head, n))
    mc = merge_commit(d, dc["parents"], n)
    runs = [c for c in (load(os.path.join(d, "commit_checks_%s.out" % head[:8])).get("check_runs") or []) if isinstance(c, dict) and c.get("name") == merge_path.COMBINED]
    if len(runs) != 1:
        raise Unread("%d '%s' check runs in the checks reply, want 1" % (len(runs), merge_path.COMBINED))
    chk = load(os.path.join(d, "commit_checks_%s.out" % head[:8]))
    if chk.get("sha") != head:
        raise Unread("checks reply is for %s, not the draft head %s" % (chk.get("sha"), head))
    run = runs[0]
    done = run.get("status") == "completed"
    draft_tree, merge_tree = tree_of(trees, head), tree_of(trees, mc["sha"])
    pr_head = dc["parents"][1]      # the second parent of a merge is the merged PR's head
    ev = [{"name": "MERGE_FACTS", "ticket": n, "head_sha": pr_head, "evidence": mc["sha"], "tree": merge_tree, "files": [],
           "queue": {"pr": pr.get("number"), "head_sha": head, "tree": draft_tree, "conclusion": run.get("conclusion") if done else None}}]
    if done and run.get("conclusion") == "success":
        ev.append({"name": "MERGIFY_RESULT", "check": merge_path.COMBINED, "result": "pass", "head_sha": head, "ticket": n})
    ev.append({"name": "MERGED", "ticket": n, "head_sha": pr_head, "evidence": mc["sha"], "tree": merge_tree, "actor": mc.get("author")})
    return n, mc["sha"], merge_tree, ev


def main(argv):
    if len(argv) != 1 or not os.path.isdir(argv[0]):
        raise SystemExit(__doc__)
    d = argv[0]
    try:
        with open(os.path.join(d, "trees.json"), encoding="utf-8") as f:
            trees = json.load(f)["trees"]
        if not isinstance(trees, dict):
            raise ValueError("trees is not an object")
    except (OSError, ValueError, KeyError) as ex:
        trees = {}
        print(json.dumps({"pr": NC, "merge_sha": NC, "tree": NC, "tested_sha": NC, "outside_pipeline": NC, "sha_mismatch": NC, "reason": "trees.json unreadable (%s)" % ex}))
    for p in sorted(glob.glob(os.path.join(d, "pr_get_*.out"))):
        try:
            n, sha, tree, ev = build(d, p, trees)
        except Unread as ex:
            m = re.search(r"pr_get_(\d+)", p)
            try:      # the PR number is known only when the pr.get is readable and its title says it
                t = re.search(r"merged #(\d+)", str(load(p).get("pr", {}).get("title", "")))
            except Unread:
                t = None
            print(json.dumps({"pr": t.group(1) if t else NC, "draft_pr": m.group(1) if m else NC, "merge_sha": NC, "tree": NC, "tested_sha": NC, "outside_pipeline": NC, "sha_mismatch": NC, "reason": str(ex)}))
            continue
        out = [e for e in merge_path.engine_events(ev) if e["type"] == "MERGED"][0]
        print(json.dumps({"pr": n, "merge_sha": sha, "tree": tree, "tested_sha": out["tested_sha"], "outside_pipeline": out["outside_pipeline"], "sha_mismatch": out["sha_mismatch"]}))


if __name__ == "__main__":
    main(sys.argv[1:])
