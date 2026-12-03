"""Row 2060: values that other tests pin as literals, computed from the source instead. Pure stdlib; imports no test file."""
import ast
import hashlib
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PINS_JSON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pins", "frozen_shas.json")


class PinSourceError(Exception):
    """The source a pin reads is missing or malformed: a clear message, never a hang."""


MAX_SOURCE = 8 * 1024 * 1024      # a source file bigger than this is refused, not parsed


def _read_source(source, default_rel):
    """The source text: `source` is None (the real file default_rel), a path to a file, or the TEXT itself (contains a newline or '=')."""
    if source is None:
        source = os.path.join(ROOT, default_rel)
    elif "\n" in source or "=" in source:
        return source
    if not os.path.isfile(source):      # a FIFO, a device or a folder is refused before any open (an open of a FIFO would block)
        raise PinSourceError("cannot read %s: not a regular file" % source)
    try:
        if os.path.getsize(source) > MAX_SOURCE:
            raise PinSourceError("%s is larger than %d bytes" % (source, MAX_SOURCE))
        with open(source, "r", encoding="utf-8") as fh:
            return fh.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise PinSourceError("cannot read %s: %s" % (source, exc))


def _literal_keys(source, default_rel, name):
    """The literal elements of the module-level `name = {...}` (or [..], (..), {..} set), found by parsing the source: nothing is imported or run."""
    text = _read_source(source, default_rel)
    if len(text) > MAX_SOURCE:
        raise PinSourceError("source text is larger than %d bytes" % MAX_SOURCE)
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
        raise PinSourceError("cannot parse the source for %s: %s" % (name, type(exc).__name__))
    found = None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets = [node.target]
        else:
            continue
        if any(isinstance(t, ast.Name) and t.id == name for t in targets):
            found = node.value
    if found is None:
        raise PinSourceError("no module-level %s in the source" % name)
    if isinstance(found, ast.Dict):
        elts = found.keys
    elif isinstance(found, (ast.List, ast.Tuple, ast.Set)):
        elts = found.elts
    else:
        raise PinSourceError("%s is not a literal dict, list, tuple or set" % name)
    out = []
    for e in elts:
        if not (isinstance(e, ast.Constant) and isinstance(e.value, str)):
            raise PinSourceError("%s has a non-literal element" % name)
        out.append(e.value)
    return out


def jobs_keys(source=None):
    """The set of keys of the module-level JOBS dict of engine/bifrost/heartbeat.py (or of a source text or path given for a test)."""
    return set(_literal_keys(source, "engine/bifrost/heartbeat.py", "JOBS"))


def jobs_count(source=None):
    """len(heartbeat.JOBS), read from the source without importing it."""
    return len(jobs_keys(source))


UNWATCHED_JOBS = ("shadow_daily", "drift_daily", "ledger_recompute_daily", "board_apply")     # the 4 JOBS keys that are not watched tool names


def watched_names_count(source=None):
    """len of the watched tool names: the JOBS keys minus the 4 UNWATCHED_JOBS, plus UNSCHEDULED (the `names` set of test_g11_heartbeat_jobs), read from the source without importing it."""
    text = _read_source(source, "engine/bifrost/heartbeat.py")
    names = set(_literal_keys(text, "engine/bifrost/heartbeat.py", "JOBS")) - set(UNWATCHED_JOBS)
    return len(names | set(_literal_keys(text, "engine/bifrost/heartbeat.py", "UNSCHEDULED")))


def engine_writer_count(source=None):
    """len(feed.ENGINE_WRITERS), read from the source without importing it."""
    return len(set(_literal_keys(source, "engine/bifrost/feed.py", "ENGINE_WRITERS")))


def file_sha256(path):
    try:
        with open(path, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    except OSError as exc:
        raise PinSourceError("cannot read %s: %s" % (path, exc))


def frozen_shas(pins_path=None):
    path = pins_path or PINS_JSON
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        raise PinSourceError("cannot read pin file %s: %s" % (path, exc))
    if not isinstance(data, dict):
        raise PinSourceError("pin file %s is not a json object" % path)
    return data


def frozen_sha(rel, pins_path=None):
    """The pinned sha256 of the repo-relative file `rel`, from the ONE json file."""
    data = frozen_shas(pins_path)
    if rel not in data:
        raise PinSourceError("no pin for %s" % rel)
    return data[rel]
