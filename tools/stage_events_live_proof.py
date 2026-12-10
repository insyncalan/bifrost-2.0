#!/usr/bin/env python3
"""Row 1879 AP4, AP7, AP10: READ-ONLY live proof of the stage event log. Run it on the tower; it writes nothing (no append, no file, no flag).

    python3 tools/stage_events_live_proof.py --movements FILE --swap TS [--mode-file FILE] [--movements-old FILE] [--json]

AP4  every stored stage event has the 9 keys, and ticket + source_rev is unique (one event per KV revision, never two). Counts events and duplicate keys.
AP7  the lines the import selects (stage_events_import.select with --swap TS, the guard swap time; --swap is required, a missing or bad value = NOT CHECKED, nothing read) are looked up in the log by their import key (stage_events.import_event): a line whose key is already in the log would be a duplicate on import. Lines the import skips (paired with a guard event, or later than swap + 1200 s) are counted apart as paired and later, never missing. Prints lines in (chosen), already in the log, missing from the log, bad lines, paired, later. A second import adds 0 exactly when missing = 0. Nothing is imported here.
AP10 --mode-file (the feed's stage_events.mode): prints mode_of(text) and source(flag) and, with --movements-old, that the old file is still there with its lines (kept 14 days after the cut). The rollback itself (writing 'file') is NOT done here.
Output: one line per check, then `stage_events_live_proof ap4=<OK|FAIL|NOT CHECKED> ap7=<..> ap10=<..>`. Exit 0 only when all three are OK, 1 when one FAILS, 2 when one is NOT CHECKED (log unreadable, file unreadable). A log that cannot be read is NOT CHECKED, never an empty pass.
LIMIT: needs the tower python with nats-py and the real stream; not run on the build box. The rollback (flag 'file' then one feed run reading movements.jsonl) is a tower step for Jarvis."""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from bifrost import stage_events as se  # noqa: E402
from bifrost import stage_events_import as imp  # noqa: E402


def ap4(events):
    if not events:
        return "NOT CHECKED", "events=0: an empty log proves nothing"
    seen, dup, bad = set(), 0, 0
    for e in events:
        k = se.key_of(e)
        if k is None or not all(x in e for x in se.KEYS):
            bad += 1
        elif k in seen:
            dup += 1
        else:
            seen.add(k)
    ok = dup == 0 and bad == 0
    return ("OK" if ok else "FAIL"), "events=%d unique_keys=%d duplicate_keys=%d bad=%d" % (len(events), len(seen), dup, bad)


def read_lines(path):
    """-> (lines, None) or (None, why)"""
    try:
        with open(path, encoding="utf-8") as f:
            raw = f.read().splitlines()
    except Exception as e:
        return None, "%s: %s" % (path, type(e).__name__)
    out = []
    for r in raw:
        if not r.strip():
            continue
        try:
            out.append(json.loads(r))
        except Exception:
            out.append(None)
    return out, None


def ap7(events, lines, swap_ts=None):
    """With swap_ts: only the lines the import selects (stage_events_import.select) are looked up; paired and later lines are counted apart, never missing. Without it (old call): every line."""
    have = {se.key_of(e) for e in events}
    paired = later = 0
    if swap_ts is None:
        chosen = lines
    else:
        chosen, c = imp.select(lines, swap_ts, events)
        paired, later = c["paired"], c["later"]
    n_in = already = missing = bad = 0
    for ln in chosen:
        n_in += 1
        ev = se.import_event(ln)
        if ev is None:
            bad += 1
        elif se.key_of(ev) in have:
            already += 1
        else:
            missing += 1
    ok = missing == 0 and n_in > 0
    extra = "" if swap_ts is None else " paired=%d later=%d (not imported, not missing)" % (paired, later)
    return ("OK" if ok else "FAIL"), "lines_in=%d already_in_log=%d missing=%d bad=%d%s (second import adds %d)" % (n_in, already, missing, bad, extra, missing)


def parse_swap(text):
    """-> epoch seconds (int) or None for a missing / non-numeric / not positive value"""
    try:
        v = int(str(text).strip())
    except Exception:
        return None
    return v if v > 0 else None


def ap10(mode_path, old_path):
    try:
        with open(mode_path, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        text = None
    except Exception as e:
        return "NOT CHECKED", "mode file unreadable: %s" % type(e).__name__
    mode = se.mode_of(text)
    msg = "mode=%s source_if_flag_file=%s source_now=%s" % (mode, se.source("file"), se.source(text.strip() if text else None))
    if old_path:
        lines, why = read_lines(old_path)
        if lines is None:
            return "NOT CHECKED", why
        msg += " old_movements_lines=%d" % len(lines)
        if not lines:
            return "FAIL", msg + " (old file empty: not kept)"
    return "OK", msg


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--movements")
    p.add_argument("--swap", help="epoch seconds when the guard began to publish (required for AP7)")
    p.add_argument("--mode-file")
    p.add_argument("--movements-old")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    res = {}
    try:
        from bifrost import stage_events_store
        events, why = se.read_events(stage_events_store.open_reader())
    except Exception as e:
        events, why = None, "store: %s" % type(e).__name__
    return run(a, events, why, res)


def run(a, events, why, res):
    if events is None:
        res["ap4"] = res["ap7"] = ("NOT CHECKED", why)
    else:
        res["ap4"] = ap4(events)
        if a.movements and parse_swap(getattr(a, "swap", None)) is None:
            res["ap7"] = ("NOT CHECKED", "--swap (epoch seconds of the guard swap) is missing or not a number: nothing read")
        elif a.movements:
            lines, w = read_lines(a.movements)
            res["ap7"] = ("NOT CHECKED", w) if lines is None else ap7(events, lines, parse_swap(a.swap))
        else:
            res["ap7"] = ("NOT CHECKED", "no --movements file given")
    res["ap10"] = ap10(a.mode_file, a.movements_old) if a.mode_file else ("NOT CHECKED", "no --mode-file given")
    for k in ("ap4", "ap7", "ap10"):
        print("%s %s: %s" % (k.upper(), res[k][0], res[k][1]))
    print("stage_events_live_proof " + " ".join("%s=%s" % (k, res[k][0]) for k in ("ap4", "ap7", "ap10")))
    st = [res[k][0] for k in ("ap4", "ap7", "ap10")]
    return 2 if "NOT CHECKED" in st else (1 if "FAIL" in st else 0)


if __name__ == "__main__":
    sys.exit(main())
