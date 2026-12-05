#!/usr/bin/env python3
"""board_fields (go-live, Cap): makes the --fields file of tools/board_read.py ({"field_id": <int>, "options": {"<name>": "<option id>"}}) from ONE fields file of the board (project 3). Dry by default.

    python3 tools/board_fields.py --in FIELDS.json [--out FILE] [--write]

--in is the json of a board fields read: {"fields": [{"name", "id", "dataType", "rest_field_id": <int>, "options": [{"name", "id"}]}]} (the shape of the tower's project3-fields.json; SINGLE_SELECT fields carry options). This tool opens that one file and nothing else: no Dum-E, no GitHub, no network, no process.
The Status field is the one field named "Status" of type SINGLE_SELECT; there must be exactly one. field_id is its rest_field_id (a positive int); options maps every option name to its id (text, 1 to 64 characters, names unique); the option "1 Ready for Build" must exist.
Dry (default): prints the file it would write and writes nothing. --write needs --out: temp file in the same folder (mode 0600), read back by board_read.read_fields (the reader that uses it), then os.replace; a target that is not a regular file is REFUSED; a NOT CHECKED never replaces a good file.
Last line: `board-fields field_id=<n or -> options=<n> written=<path or -> not_checked=<n>`; exit 0 = a good file made, 2 = anything else.
LIMIT: the live ids are NOT CHECKED here: the input file of 25-11 on the tower holds old Status names; a live READ op for the board fields is a tower step. Run against a fixture only."""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
import board_read as br  # noqa: E402
import exit_tick  # noqa: E402


def read_input(path):
    """-> the parsed json of the one input file. Raises br.NotChecked(line)."""
    try:
        fd = exit_tick.open_regular(path, os.O_RDONLY)
    except OSError:
        raise br.NotChecked("NOT CHECKED: board fields: input file not readable")
    try:
        data = b""
        while len(data) <= br.MAX_FIELDS_BYTES:
            chunk = os.read(fd, 1 << 16)
            if not chunk:
                break
            data += chunk
    except OSError:
        raise br.NotChecked("NOT CHECKED: board fields: input file not readable")
    finally:
        os.close(fd)
    bad = br.NotChecked("NOT CHECKED: board fields: input file too big or not json")
    if len(data) > br.MAX_FIELDS_BYTES:
        raise bad
    try:
        d = br.parse(data.decode("utf-8"))
    except ValueError:
        raise bad
    if br.too_deep(d):
        raise bad
    return d


def pick(d):
    """-> (field_id, {name: id}) from the parsed input. Raises br.NotChecked(line)."""
    fields = d.get("fields") if isinstance(d, dict) else None
    if not isinstance(fields, list):
        raise br.NotChecked("NOT CHECKED: board fields: no fields list")
    status = [f for f in fields if isinstance(f, dict) and f.get("name") == "Status" and f.get("dataType") == "SINGLE_SELECT"]
    if len(status) != 1:
        raise br.NotChecked("NOT CHECKED: board fields: %d single-select fields named Status (need exactly 1)" % len(status))
    f = status[0]
    fid = f.get("rest_field_id")
    if isinstance(fid, bool) or not isinstance(fid, int) or fid < 1:
        raise br.NotChecked("NOT CHECKED: board fields: Status rest_field_id is not a positive int")
    raw = f.get("options")
    if not isinstance(raw, list) or not raw:
        raise br.NotChecked("NOT CHECKED: board fields: Status has no options")
    opts = {}
    for o in raw:
        name, oid = (o.get("name"), o.get("id")) if isinstance(o, dict) else (None, None)
        if not (isinstance(name, str) and name and isinstance(oid, str) and 0 < len(oid) <= br.MAX_ID):
            raise br.NotChecked("NOT CHECKED: board fields: an option name or id is not text")
        if name in opts:
            raise br.NotChecked("NOT CHECKED: board fields: option name twice: %s" % name)
        opts[name] = oid
    if br.READY not in opts:
        raise br.NotChecked('NOT CHECKED: board fields: no option named "%s" (NEEDS JARVIS)' % br.READY)
    return fid, opts


def main(argv=None, out=print):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], allow_abbrev=False)
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    lines, nc, fid, opts, written = [], 0, None, {}, None
    try:
        fid, opts = pick(read_input(a.inp))
    except br.NotChecked as e:
        lines.append(str(e))
        nc += 1
    except Exception as e:      # noqa: BLE001  (never a traceback)
        lines.append("NOT CHECKED: board fields crashed (%s)" % type(e).__name__)
        nc += 1
    if a.write and not a.out:
        lines.append("REFUSED: --write needs --out FILE; nothing written")
        nc += 1
    elif a.write and a.out and fid is not None:
        if br.not_regular(a.out):
            lines.append("REFUSED: %s exists and is not a regular file" % a.out)
            nc += 1
        else:
            try:
                br.write_atomic(a.out, json.dumps({"field_id": fid, "options": opts}), lambda p: br.read_fields(p) == (fid, opts))
                written = a.out
            except br.NotChecked as e:
                lines.append(str(e))
                nc += 1
            except OSError as e:
                lines.append("NOT CHECKED: %s could not be written (%s)" % (os.path.basename(a.out), type(e).__name__))
                nc += 1
    if fid is not None:
        lines.append("dry: would write " + json.dumps({"field_id": fid, "options": opts}, sort_keys=True) if not a.write else "board-fields status-field %d" % fid)
    for ln in lines:
        out(exit_tick.safe_line(ln))
    out(exit_tick.safe_line("board-fields field_id=%s options=%d written=%s not_checked=%d" % (fid if fid is not None else "-", len(opts), written or "-", nc)))
    return 2 if nc else 0


if __name__ == "__main__":
    sys.exit(main())
