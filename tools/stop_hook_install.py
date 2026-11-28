"""W10-3, the install step of the Stop hook: adds the hook to a Claude Code settings file, keeping every other setting, and never twice.
    python3 tools/stop_hook_install.py --settings FILE --pre-ci "<pre-CI command>" [--timeout SECONDS] [--create] [--apply]
Without --apply it only prints the settings it would write (a dry run). With --apply it first copies FILE to FILE.bak-<YYYYmmdd-HHMM> (the path is printed), then writes it atomically, keeping its mode and following a symlink to the real file. A missing FILE is refused unless --create. Registering a hook is a hook-file edit: the owner runs it, not an agent.
Shape written (relayed from the hooks documentation, not read here): hooks.Stop = [{"hooks": [{"type": "command", "command": <command>, "timeout": <seconds>}]}], no matcher. The command line
sets PRE_CI_CMD for the script by passing --cmd. A settings file that is not a JSON object, or a hooks / hooks.Stop of the wrong type, is refused (exit 2), never overwritten. Our own entry is recognised by the script name stop_hook_pre_ci.py in its command, so a changed path updates it and never adds a second."""
import json
import os
import shlex
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = "stop_hook_pre_ci.py"


def install(settings, pre_ci, timeout=330):
    """-> the settings with the Stop hook added or updated (a new dict). ValueError on a wrong type anywhere on the way."""
    if not isinstance(settings, dict):
        raise ValueError("the settings file is not a JSON object")
    cmd = f"{shlex.quote(sys.executable)} {shlex.quote(os.path.join(HERE, SCRIPT))} --cmd {shlex.quote(pre_ci)}"
    out = json.loads(json.dumps(settings))
    hooks = out.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError("hooks is not an object")
    stop = hooks.setdefault("Stop", [])
    if not isinstance(stop, list):
        raise ValueError("hooks.Stop is not a list")
    ours = [h for g in stop if isinstance(g, dict) and isinstance(g.get("hooks"), list) for h in g["hooks"] if isinstance(h, dict) and SCRIPT in str(h.get("command", ""))]
    if ours:
        for h in ours:
            h.update({"type": "command", "command": cmd, "timeout": timeout})
    else:
        stop.append({"hooks": [{"type": "command", "command": cmd, "timeout": timeout}]})
    return out


def backup(path):
    """Copy PATH to PATH.bak-<YYYYmmdd-HHMM> (a number after it if that name is taken) -> the backup path."""
    base = f"{path}.bak-{time.strftime('%Y%m%d-%H%M')}"
    dest, n = base, 1
    while os.path.exists(dest):
        n += 1
        dest = f"{base}-{n}"
    shutil.copy2(path, dest)
    return dest


def write(path, text):
    """Atomic write of PATH (already symlink-resolved), keeping its mode; a new file gets 0600. The temp file is removed on any failure."""
    mode = os.stat(path).st_mode & 0o7777 if os.path.exists(path) else 0o600
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def main(argv, stdout=sys.stdout, stderr=sys.stderr):
    a = {"--settings": None, "--pre-ci": None, "--timeout": "330"}
    it = iter(argv)
    apply = create = False
    for x in it:
        if x == "--apply":
            apply = True
        elif x == "--create":
            create = True
        elif x in a:
            a[x] = next(it, None)
    if not a["--settings"] or not a["--pre-ci"]:
        stderr.write("usage: stop_hook_install.py --settings FILE --pre-ci \"<command>\" [--timeout S] [--create] [--apply]\n")
        return 2
    path = os.path.realpath(a["--settings"])
    existed = os.path.exists(path)
    try:
        timeout = int(a["--timeout"])
        if existed:
            with open(path, encoding="utf-8") as fh:
                cur = json.load(fh)
        elif create:
            cur = {}
        else:
            raise ValueError(f"{a['--settings']} does not exist (use --create to make it)")
        new = install(cur, a["--pre-ci"], timeout)
    except (ValueError, OSError) as e:
        stderr.write(f"not changed: {e}\n")
        return 2
    text = json.dumps(new, indent=2) + "\n"
    if not apply:
        stdout.write(text)
        return 0
    try:
        bak = backup(path) if existed else None
        write(path, text)
    except OSError as e:
        stderr.write(f"not changed: {e}\n")
        return 2
    if bak:
        stdout.write(f"backup {bak}\n")
    stdout.write(f"hook written to {path}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
