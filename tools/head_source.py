#!/usr/bin/env python3
"""Row 2143: prints the live head sha of the branch row-<ticket> for each ticket given, read only through Dum-E (commit.get). NOT wired to cron; see docs/head-source-install.md.

    python3 tools/head_source.py 2082 2115 [--repo insyncalan/bifrost-2.0]

Nothing is written: one JSON line per ticket on stdout. A branch or read that fails is `NOT CHECKED: ...` for that ticket only. Exit 0 every sha read, 2 at least one NOT CHECKED.
The tool needs the tower's dume_cli.py (tower python); without it every ticket is NOT CHECKED."""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from bifrost import head_source as hs  # noqa: E402

DEFAULT_REPO = "insyncalan/bifrost-2.0"


def live_reader(wo=None):
    """-> reader over the tower's dume_client; a reader that says not done when dume_cli.py is not on this box."""
    wo = wo or os.environ.get("BIFROST_WO") or os.path.expanduser("~/wo")
    if not os.path.isfile(os.path.join(wo, "dume_cli.py")):
        return lambda repo, branch: {"status": "error", "detail": {"error": "dume_cli.py not in %s" % wo}}
    sys.path.insert(0, os.path.join(HERE, "..", "engine", "tower"))
    try:
        import dume_client
    except Exception:
        return lambda repo, branch: {"status": "error", "detail": {"error": "dume_client not importable"}}
    return hs.dume_reader(dume_client.send)


def run(tickets, reader, repo):
    rows = hs.read_heads(tickets, reader, repo)
    return {"rows": rows, "exit": 2 if any(r["sha"] is None for r in rows.values()) or not rows else 0}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("tickets", nargs="+")
    ap.add_argument("--repo", default=DEFAULT_REPO)
    a = ap.parse_args(argv)
    out = run(a.tickets, live_reader(), a.repo)
    for r in out["rows"].values():
        print(json.dumps(r, sort_keys=True))
    return out["exit"]


if __name__ == "__main__":
    sys.exit(main())
