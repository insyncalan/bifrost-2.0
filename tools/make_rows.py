"""Row 1825: build the cutover rows.json (engine/bifrost/cutover.py) from a rows list and a merged-PRs list. No gh, no network, no sqlite.
Tower commands (gh first, then this, then keeper_off):
  python3 ~/wo/ledger.py list --json > rows-in.json
  gh pr list -R insyncalan/clark --state merged --base main --json number,title,mergedAt,body --limit 1000 > merged.json
  python3 tools/make_rows.py --rows-in rows-in.json --merged-in merged.json --out rows.json
--rows-in: [{"ticket","title"}] or the ledger shape {"rows":[{"row","title",...}]} (row = ticket).
old_merged = a merged PR names the ticket as 'Row <ticket>' (exact id) at the start of its title or in the first line of its body. Output: rows.json
[{"ticket","title","old_merged"}] (never overwrites), the line 'rows=N old_merged=M', and <out>.merged.txt (ticket -> PR numbers).
Exit 0 ok; 2 = NOT CHECKED, nothing written (unreadable input, duplicate or empty ticket, --out exists)."""
import argparse
import json
import os
import re
import sys


class Refused(Exception):
    pass


def _read(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise Refused(f"{path}: {type(e).__name__}")


def load_rows(path):
    """-> [{"ticket","title"}] from either input shape; ticket is a stripped str."""
    data = _read(path)
    if isinstance(data, dict):
        data = data.get("rows")
    if not isinstance(data, list):
        raise Refused(f"{path}: not a list of rows")
    out = []
    for i, r in enumerate(data):
        if not isinstance(r, dict):
            raise Refused(f"{path}: row {i} is not an object")
        t = r["ticket"] if "ticket" in r else r.get("row")
        if isinstance(t, bool) or not isinstance(t, (str, int)):
            raise Refused(f"row {i}: no ticket")
        out.append({"ticket": str(t).strip(), "title": r.get("title")})
    return out


def load_merged(path):
    data = _read(path)
    if not isinstance(data, list) or not all(isinstance(p, dict) for p in data):
        raise Refused(f"{path}: not a list of PRs")
    return data


def _named(pr):
    """-> the set of ticket ids a PR names: 'Row <id>' at the title start, or in the first body line."""
    ids = set()
    m = re.match(r"\s*Row\s+(\S+?)\s*[:\s]", (pr.get("title") or "") + " ")
    if m:
        ids.add(m.group(1))
    first = ((pr.get("body") or "").strip().splitlines() or [""])[0]
    ids.update(re.findall(r"\bRow\s+([^\s:,;.)]+)", first))
    return ids


def build(rows, prs):
    """-> {"rows": [{"ticket","title","old_merged"}], "merged": {ticket: [PR numbers]}}. Duplicate or empty ticket -> Refused."""
    seen = set()
    for r in rows:
        if not r["ticket"]:
            raise Refused("an empty ticket")
        if r["ticket"] in seen:
            raise Refused(f"ticket {r['ticket']} is repeated")
        seen.add(r["ticket"])
    merged = {}
    for pr in sorted(prs, key=lambda p: p.get("number") or 0):
        for t in _named(pr) & seen:
            merged.setdefault(t, []).append(pr.get("number"))
    return {"rows": [{"ticket": r["ticket"], "title": r["title"], "old_merged": r["ticket"] in merged} for r in rows], "merged": merged}


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--rows-in", required=True)
    a.add_argument("--merged-in", required=True)
    a.add_argument("--out", required=True)
    n = a.parse_args(argv)
    try:
        if os.path.exists(n.out) or os.path.exists(n.out + ".merged.txt"):
            raise Refused(f"{n.out} or its side file exists, never overwritten")
        res = build(load_rows(n.rows_in), load_merged(n.merged_in))
        with open(n.out, "x") as f:
            json.dump(res["rows"], f, indent=1)
            f.write("\n")
        with open(n.out + ".merged.txt", "x") as f:
            for t, nums in res["merged"].items():
                f.write(f"{t} -> {' '.join(str(x) for x in nums)}\n")
    except Refused as e:
        print(f"NOT CHECKED: {e}", file=sys.stderr)
        return 2
    print(f"rows={len(res['rows'])} old_merged={sum(1 for r in res['rows'] if r['old_merged'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
