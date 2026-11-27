"""P7 D2, the clock's door: python3 -m bifrost.tick_cli <the arguments of bifrost.tick> [--executor-live]. Without --executor-live this is bifrost.tick as it is (no gh: the QUEUE_AGAIN step says
'NOT CHECKED: executor not live'). With it, --gh-repo OWNER/NAME is required (exit 2 without) and the tick gets DumeGh(real transport: the `dume` CLI). The flag is set nowhere in the repo."""
import json
import subprocess
import sys

from . import gh_dume, tick

LIVE = "--executor-live"
TIMEOUT = 150


def real_transport(op, args):
    """One `dume` call per request, never repeated here. Reads: JSON on stdout. The edit gets the body on stdin."""
    t, repo = args["target"], args["repo"]
    cmd = {"pr.get": ["pr", "get", t], "issue.comments.list": ["comments", "list", t], "issue.comment.edit": ["comment-edit", t, "--body-file", "-"]}.get(op)
    if cmd is None:
        raise ValueError("op %s is not one this transport sends" % op)
    p = subprocess.run(["dume", *cmd, "--repo", repo, "--json"], input=args["payload"].get("body", "") if op == "issue.comment.edit" else "", capture_output=True, text=True, timeout=TIMEOUT)
    try:
        return json.loads(p.stdout)
    except ValueError:
        raise RuntimeError("dume exit %s, no JSON: %s" % (p.returncode, (p.stderr or p.stdout)[:150]))


def main(argv=None, tick_main=None, make_transport=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    tick_main = tick_main or tick.main
    if LIVE not in argv:
        return tick_main(argv)
    argv = [a for a in argv if a != LIVE]
    if "--gh-repo" not in argv:
        print("ValueError: %s needs --gh-repo OWNER/NAME" % LIVE, file=sys.stderr)
        return 2
    return tick_main(argv, gh=gh_dume.DumeGh((make_transport or (lambda: real_transport))()))


if __name__ == "__main__":
    sys.exit(main())
