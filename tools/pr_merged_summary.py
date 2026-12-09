#!/usr/bin/env python3
"""pr_merged_summary (row 2285): the words of the merged-PR cron log line. Reads files, prints one fragment, writes nothing, calls nothing.

    python3 tools/pr_merged_summary.py step NAME FILE [FILE ...]   -> NAME_written=N NAME_not_checked=N NAME_reasons="reason=count;..."
    python3 tools/pr_merged_summary.py feed LIST                   -> feed_age=Ns feed_prs=N   (feed_age=NOT_CHECKED feed_prs=NOT_CHECKED when the list cannot be read)

A step's output (stdout and stderr files) is counted line by line: a line that starts WOULD WRITE, WROTE, WOULD MOVE, MOVED, WOULD LINK or LINKED is written;
a line that starts "NOT CHECKED:" is not_checked, grouped by its reason with the ticket and PR numbers left out. The aggregate lines ("a planned link ...")
are not counted. The exit codes of the steps are not read or changed here: this only describes them."""
import collections
import json
import re
import sys
import time

WRITTEN = ("WOULD WRITE", "WROTE", "WOULD MOVE", "MOVED", "WOULD LINK", "LINKED")
NC = "NOT CHECKED: "
AGGREGATE = ("a planned link",)


def reason_of(line):
    """PURE. The short reason of one NOT CHECKED line"""
    body = line[len(NC):]
    if "is not in the merged feed" in body:
        return "not in the feed"
    if "merged before the feed window" in body or "merged before window_from" in body:
        return "merged before the feed window"
    body = re.sub(r"^(ticket \S+: )?(PRs? [0-9, ]+:? ?)?", "", body)
    body = re.sub(r"\b[0-9a-f]{40}\b", "N", body)
    body = re.sub(r"(?<![/\w.-])\d+(?![/\w.-])", "N", body)
    return body.replace('"', "'").replace(";", ",").strip()[:60] or "no reason given"


def summarize(text):
    """PURE. (written, not_checked, {reason: count}) of the output of one step"""
    w, nc, why = 0, 0, collections.Counter()
    for line in text.splitlines():
        if line.startswith(WRITTEN):
            w += 1
        elif line.startswith(NC) and not line[len(NC):].startswith(AGGREGATE):
            nc += 1
            why[reason_of(line)] += 1
    return w, nc, why


def fragment(name, text):
    w, nc, why = summarize(text)
    reasons = ";".join("%s=%d" % (r, c) for r, c in sorted(why.items(), key=lambda x: (-x[1], x[0])))
    return '%s_written=%d %s_not_checked=%d %s_reasons="%s"' % (name, w, name, nc, name, reasons)


def feed(path, now=None):
    try:
        with open(path) as fh:
            d = json.load(fh)
        age = int((now if now is not None else time.time()) - d["written_at"])
        return "feed_age=%ds feed_prs=%d" % (age, len(d["prs"]))
    except Exception:      # noqa: BLE001
        return "feed_age=NOT_CHECKED feed_prs=NOT_CHECKED"


def main(argv):
    if len(argv) >= 4 and argv[0] == "step":
        text = ""
        for p in argv[2:]:
            try:
                with open(p, errors="replace") as fh:
                    text += fh.read() + "\n"
            except OSError:
                pass
        print(fragment(argv[1], text))
        return 0
    if len(argv) == 2 and argv[0] == "feed":
        print(feed(argv[1]))
        return 0
    print("usage: step NAME FILE... | feed LIST", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
