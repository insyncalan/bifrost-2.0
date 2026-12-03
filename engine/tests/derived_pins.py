"""Row 2060: values that other tests pin as literals, computed from the source instead. Pure stdlib; imports no test file."""
import hashlib
import importlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PINS_JSON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pins", "frozen_shas.json")


class PinSourceError(Exception):
    """The source a pin reads is missing or malformed: a clear message, never a hang."""


def _module(module, name):
    if module is not None:
        return module
    engine = os.path.join(ROOT, "engine")
    if engine not in sys.path:
        sys.path.insert(0, engine)
    try:
        return importlib.import_module(name)
    except ImportError as exc:
        raise PinSourceError("cannot import %s: %s" % (name, exc))


def _attr(mod, attr, label):
    got = getattr(mod, attr, None)
    if not isinstance(got, dict):
        raise PinSourceError("%s.%s is missing or not a dict" % (label, attr))
    return got


def jobs_keys(module=None):
    """The set of JOBS keys of the heartbeat module (or of a stand-in object with a JOBS dict)."""
    return set(_attr(_module(module, "bifrost.heartbeat"), "JOBS", "heartbeat"))


def jobs_count(module=None):
    """len(heartbeat.JOBS), computed from the code."""
    return len(jobs_keys(module))


def engine_writer_count(module=None):
    """len(feed.ENGINE_WRITERS), computed from the code."""
    return len(_attr(_module(module, "bifrost.feed"), "ENGINE_WRITERS", "feed"))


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
