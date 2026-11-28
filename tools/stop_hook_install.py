"""W10-3, the install step of the Stop hook: adds the hook to a Claude Code settings file, keeping every other setting, and never twice.
    python3 tools/stop_hook_install.py --settings FILE --pre-ci "<pre-CI command>" [--timeout SECONDS] [--apply]
Without --apply it only prints the settings it would write (a dry run). With --apply it writes FILE atomically. Registering a hook is a hook-file edit: the owner runs it, not an agent.
Shape written (relayed from the hooks documentation, not read here): hooks.Stop = [{"hooks": [{"type": "command", "command": <command>, "timeout": <seconds>}]}], no matcher. The command line
sets PRE_CI_CMD for the script by passing --cmd. A settings file that is not a JSON object is refused (exit 2), never overwritten."""
import json
import os
import shlex
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def install(settings, pre_ci, timeout=330):
    """-> the settings with the Stop hook added (a new dict); the same hook already there is not added again."""
    if not isinstance(settings, dict):
        raise ValueError("the settings file is not a JSON object")
    cmd = f"{shlex.quote(sys.executable)} {shlex.quote(os.path.join(HERE, 'stop_hook_pre_ci.py'))} --cmd {shlex.quote(pre_ci)}"
    out = json.loads(json.dumps(settings))
    stop = out.setdefault("hooks", {}).setdefault("Stop", [])
    if not isinstance(stop, list):
        raise ValueError("hooks.Stop is not a list")
    if not any(isinstance(g, dict) and any(isinstance(h, dict) and h.get("command") == cmd for h in g.get("hooks", []) if isinstance(h, dict)) for g in stop):
        stop.append({"hooks": [{"type": "command", "command": cmd, "timeout": timeout}]})
    return out


def main(argv, stdout=sys.stdout, stderr=sys.stderr):
    a = {"--settings": None, "--pre-ci": None, "--timeout": "330"}
    it = iter(argv)
    apply = False
    for x in it:
        if x == "--apply":
            apply = True
        elif x in a:
            a[x] = next(it, None)
    if not a["--settings"] or not a["--pre-ci"]:
        stderr.write("usage: stop_hook_install.py --settings FILE --pre-ci \"<command>\" [--timeout S] [--apply]\n")
        return 2
    try:
        timeout = int(a["--timeout"])
        try:
            with open(a["--settings"], encoding="utf-8") as fh:
                cur = json.load(fh)
        except FileNotFoundError:
            cur = {}
        new = install(cur, a["--pre-ci"], timeout)
    except (ValueError, OSError) as e:
        stderr.write(f"not changed: {e}\n")
        return 2
    text = json.dumps(new, indent=2) + "\n"
    if not apply:
        stdout.write(text)
        return 0
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(a["--settings"])))
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, a["--settings"])
    stdout.write(f"hook written to {a['--settings']}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
