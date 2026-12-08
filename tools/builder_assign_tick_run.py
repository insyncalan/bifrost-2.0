#!/usr/bin/env python3
"""builder_assign_tick_run (row 2266, tick 16): the thin run wrapper of tools/builder_assign_tick.py. Dry unless a person made the switch file DIR/builder-assign.apply.

    python3 tools/builder_assign_tick_run.py --state-dir DIR TICKET... --head SHA --quote TEXT [--builders FILE] [--actor A] [--queue FILE ...] [--python PATH] [--checkout DIR]

--state-dir (required), --python (default python3) and --checkout (default this checkout) are read here and not passed on. Every other argument is passed to the tool unchanged and in the given order.
The switch file is read as tools/rework_tick_run.py switch_mode reads rework-tick.apply: a regular file by lstat adds exactly one --apply at the end of the command; no file is dry; a symlink, folder or FIFO is never opened,
the run is dry and prints "NOT CHECKED: builder-assign.apply is not a regular file, run is dry". The wrapper never creates, changes or deletes the file and never passes the board order flag; --apply or that flag given by hand, or any abbreviation of either (--ap, --app, --ou ...), is REFUSED.
One run prints every tool line unchanged, then one line "builder-assign-run <date time Dubai> mode=<dry|apply> exit=<code>"; the exit is the tool's when it is 0, 1 or 2 with output; an exit outside 0/1/2, exit 0 with no output, or exit 0 with a NOT CHECKED line is "NOT CHECKED ..." and exit 2 (as queue_tick_run and pickup_tick_run). An abbreviation of --state-dir, --python or --checkout is REFUSED (rc 2, tool not called). A raise or a timeout (120 s) prints "NOT CHECKED: builder assign did not complete (<reason>)" and exits 2.
The environment is handed to the tool unchanged. See docs/builder-assign-tick-install.md."""
import datetime
import os
import stat
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pickup_tick_run as ptr  # noqa: E402  (real_run and the Dubai clock: one copy)

CHECKOUT = os.path.dirname(HERE)
TIMEOUT = 120
OUT_MAX = 1048576
SWITCH = "builder-assign.apply"
OWN = ("--state-dir", "--python", "--checkout")
NEVER = ("--apply", "--outbox")


def is_never(x):
    """True for a guarded flag by exact name or by any abbreviation argparse of the tool would take (2+ letters after the dashes), with or without =value."""
    k = x.split("=", 1)[0]
    return k in NEVER or (k.startswith("--") and len(k) >= 4 and any(n.startswith(k) for n in NEVER))


def is_own_abbrev(x):
    """True for a strict abbreviation of a flag this wrapper reads (--state, --py, --check ...). The wrapper parses by exact name, so such a token would reach the tool unread: it is refused, not consumed."""
    k = x.split("=", 1)[0]
    return k.startswith("--") and len(k) >= 4 and k not in OWN and any(n.startswith(k) for n in OWN)


def split_args(argv):
    """-> (own values dict, the rest in the given order, why or None)."""
    own, rest, i = {}, [], 0
    while i < len(argv):
        x = argv[i]
        k = x.split("=", 1)[0]
        if k in OWN:
            if "=" in x:
                own[k] = x.split("=", 1)[1]
            elif i + 1 < len(argv):
                own[k] = argv[i + 1]
                i += 1
            else:
                return own, rest, "%s needs a value" % k
        else:
            rest.append(x)
        i += 1
    return own, rest, None


def switch_mode(path, out):
    """-> "apply" only when path is a regular file by lstat (never opened); a symlink, folder or FIFO is dry plus one NOT CHECKED line; no file is dry."""
    try:
        st = os.lstat(path)
    except OSError:
        return "dry"
    if stat.S_ISREG(st.st_mode):
        return "apply"
    out("NOT CHECKED: %s is not a regular file, run is dry" % SWITCH)
    return "dry"


def main(argv=None, run=None, now=None, out=print):
    own, rest, why = split_args(list(sys.argv[1:] if argv is None else argv))
    if why or "--state-dir" not in own:
        out("REFUSED: %s" % (why or "--state-dir is required"))
        return 2
    bad = [x for x in rest if is_never(x)]
    if bad:
        out("REFUSED: %s is set by the switch file or by a person later, not given to this wrapper" % bad[0])
        return 2
    ab = [x for x in rest if is_own_abbrev(x)]
    if ab:
        out("REFUSED: %s abbreviates a flag of this wrapper; give the full name (--state-dir, --python, --checkout)" % ab[0])
        return 2
    sd = os.path.abspath(own["--state-dir"])
    checkout = os.path.abspath(own.get("--checkout") or CHECKOUT)
    now = now or datetime.datetime.now(ptr.DUBAI)
    mode = switch_mode(os.path.join(sd, SWITCH), out)
    cmd = [own.get("--python", "python3"), os.path.join(checkout, "tools", "builder_assign_tick.py")] + rest + (["--apply"] if mode == "apply" else [])
    rc, text, why = 2, "", None
    try:
        rc, text = (run or ptr.real_run)(cmd, TIMEOUT, dict(os.environ))
    except subprocess.TimeoutExpired:
        why = "timeout after %d s" % TIMEOUT
    except Exception as e:  # noqa: BLE001  (a call that raises is NOT CHECKED, never "no change")
        why = "raised %s" % type(e).__name__
    if why:
        out("NOT CHECKED: builder assign did not complete (%s)" % why)
        rc = 2
    else:
        text = (text or "").encode("utf-8", "replace")[:OUT_MAX].decode("utf-8", "ignore") if isinstance(text, (str, type(None))) else ""
        if type(rc) is not int or rc not in (0, 1, 2):
            if text:
                out(text.rstrip("\n"))
            out("NOT CHECKED: builder assign gave an unknown exit code (%s)" % (rc if type(rc) is int and abs(rc) < 10 ** 6 else "?"))
            rc = 2
        elif rc == 0 and not text.strip():
            out("NOT CHECKED: builder assign printed nothing")
            rc = 2
        else:
            if text:
                out(text.rstrip("\n"))
            if rc == 0 and "NOT CHECKED" in text:
                out("NOT CHECKED: builder assign text says NOT CHECKED, exit 0 is not clean")
                rc = 2
    out("builder-assign-run %s mode=%s exit=%d" % (now.strftime("%Y-%m-%d %H:%M"), mode, rc))
    return rc


if __name__ == "__main__":
    sys.exit(main())
