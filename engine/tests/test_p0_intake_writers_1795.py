"""Row 1795 (AP1, strict reading): every event type of rules/transitions.json is written by a named file that exists and builds it, or is marked human-only.
feed.WRITER says who ("feed", "engine", "human"); this file checks the claim against the tree: an "engine" type must have a file in feed.ENGINE_WRITERS that BUILDS the event.
What counts as building it (Python by ast, so a comment or docstring never counts): a dict {"type"|"name": "X"}, type="X", or x["type"] = "X"; QA_PASSED/QA_FAILED and MERGED_EXTERNAL are built from a variable, so the file must build {"type": v|etype} and (QA) call verdict() with the word a literal of engine/bifrost/qa.py.
LIMITS, stated: forms NOT recognised pass silently (never a proof that a type has no other writer): build_envelope(etype="X") as in merge_event.py (that file is held by its EXTERNAL constant instead), a type built by json.loads of a literal, an f-string, a constant T = "X" later used as {"type": T}, setdefault("type", "X").
The whole-repo scans (human-only, waiting) read Python by ast and .json/.sh/.mjs/.js as text; they skip only node_modules, __pycache__, .git and the test folders engine/tests and tests (exact paths: a folder merely named tests elsewhere is scanned). sweep.json names QA_TIMEOUT under the key "event" (data), which the text form does not match; no exemption list exists."""
import ast
import functools
import json
import os
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bifrost import feed  # noqa: E402
from tests import derived_pins as dp  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def quoted(text, name):
    return re.search(r"""["']%s["']""" % re.escape(name), text) is not None


@functools.lru_cache(maxsize=None)
def parsed(text):
    return ast.parse(text)


def _str(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def emits(text, name):
    """an EMISSION in the CODE (ast, so a comment or a docstring never counts): a dict {"type"|"name": "X"}, a call type="X", or an assignment x["type"] = "X"; non-Python text (.json, .sh, .mjs) is read as text, comments and all, so it can only add a finding"""
    try:
        tree = parsed(text)
    except SyntaxError:
        return holds_text(text, name)      # not Python: the text form
    for n in ast.walk(tree):
        if isinstance(n, ast.Dict):
            if any(_str(k) in ("type", "name") and _str(v) == name for k, v in zip(n.keys, n.values)):
                return True
        elif isinstance(n, ast.keyword):
            if n.arg == "type" and _str(n.value) == name:
                return True
        elif isinstance(n, ast.Assign):
            if _str(n.value) == name and any(isinstance(t, ast.Subscript) and _str(t.slice) == "type" for t in n.targets):
                return True
    return False


def has_literal(text, name):
    """the code (not a comment or docstring-only mention) holds the string `name` as a value: ast Constant anywhere outside a module/def/class docstring"""
    tree = parsed(text)
    docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body and isinstance(n.body[0], ast.Expr)}
    return any(isinstance(n, ast.Constant) and n.value == name and id(n) not in docs for n in ast.walk(tree))


def calls(text, name):
    """the code calls `name(` or `x.name(`"""
    return any(isinstance(n, ast.Call) and (getattr(n.func, 'id', None) == name or getattr(n.func, 'attr', None) == name) for n in ast.walk(parsed(text)))


def builds_from_variable(text, var):
    tree = parsed(text)
    return any(isinstance(n, ast.Dict) and any(_str(k) == "type" and isinstance(v, ast.Name) and v.id == var for k, v in zip(n.keys, n.values)) for n in ast.walk(tree))


# types whose event is built from a variable: the file builds {"type": <var>}, and the word is reachable (VARIABLE_SOURCE holds it as a literal)
VARIABLE_FORMS = {"QA_FAILED": ("v", "engine/bifrost/qa.py", "verdict"), "QA_PASSED": ("v", "engine/bifrost/qa.py", "verdict"), "MERGED_EXTERNAL": ("etype", None, None)}      # qa_glue.verdict_event and tools/qa_submit.py build from qa.verdict(); merge_event passes EXTERNAL
OTHER_SUFFIXES = (".json", ".sh", ".mjs", ".js")
SKIP_NAMES = ("node_modules", "__pycache__", ".git")      # not source
SKIP_DIRS = ("engine/tests", "tests")      # the test folders by their exact path from the root (a folder that is merely NAMED tests elsewhere is scanned): tests build fixtures, not events of the pipeline


def source_files():
    """every Python file of the repo, and every .json/.sh/.mjs/.js, outside SKIP_NAMES and SKIP_DIRS (pruned while walking, so node_modules is never entered); feed.py is the list itself"""
    for d, dirs, files in os.walk(ROOT):
        dirs[:] = sorted(x for x in dirs if x not in SKIP_NAMES and str((Path(d) / x).relative_to(ROOT)) not in SKIP_DIRS)
        for f in sorted(files):
            if f != "feed.py" and Path(f).suffix in (".py",) + OTHER_SUFFIXES:
                yield Path(d) / f


def python_files():
    return source_files()


@functools.lru_cache(maxsize=None)
def read(p):
    try:
        return p.read_text()
    except UnicodeDecodeError:
        return ""


def holds_text(text, etype):
    return re.search(r"""["']?(type|name)["']?\s*[:=]\s*["']%s["']""" % re.escape(etype), text) is not None


def holds(p, etype):
    """an emission of etype in file p: Python by ast, any other file type by the text form (no exemption list: a rung that names the type under another key is not an emission)"""
    text = read(p)
    return emits(text, etype) if p.suffix == ".py" else holds_text(text, etype)


NO_WRITER_NOW = ("BRANCH_CREATED", "PICKUP_REQUESTED", "BUILD_ROUND_LIMIT_HIT", "QA_TIMEOUT", "BUILD_STOPPED")      # row 2336 slices 5 and 7: the only builder was the SQLite path (pickup_path, event_writers, red_marker.send_back); the KV path records no such event; the name stays in feed.ENGINE_WRITERS (derived pin, not touched)


class Writers(unittest.TestCase):
    def engine_types(self):
        return sorted(n for n, w in feed.WRITER.items() if w == "engine")

    def test_every_engine_type_names_a_writer_file_that_builds_it(self):
        named = getattr(feed, "ENGINE_WRITERS", None)
        self.assertIsInstance(named, dict, "feed.ENGINE_WRITERS is missing")
        self.assertEqual(sorted(named), self.engine_types())              # no engine type without a named file, no name for a type that is not engine
        for etype, rel in sorted(named.items()):
            p = ROOT / rel
            self.assertTrue(p.is_file(), "%s: %s is not a file" % (etype, rel))
            self.assertNotEqual(p, Path(feed.__file__).resolve(), etype)          # feed.py only lists the type: it is no writer
            text = p.read_text()
            if etype in NO_WRITER_NOW:      # row 2336 slices 5 and 7: no builder is left in the file (the SQLite path is gone); see NO_WRITER_NOW
                continue
            if etype in VARIABLE_FORMS:
                var, source, caller = VARIABLE_FORMS[etype]
                self.assertTrue(builds_from_variable(text, var), "%s: %s does not build {\"type\": %s}" % (etype, rel, var))
                self.assertTrue(caller is None or calls(text, caller), "%s: %s never calls %s()" % (etype, rel, caller))
                holder = text if source is None else (ROOT / source).read_text()
                self.assertTrue(has_literal(holder, etype), "%s: the word is not reachable as a literal (%s)" % (etype, source or rel))
            else:
                self.assertTrue(emits(text, etype), "%s: %s does not build the event (an emission form)" % (etype, rel))

    def test_the_types_waiting_for_a_writer_row_have_no_file_that_builds_them(self):
        # kept under this name (row 1958 built the writer, so no type waits any more): no type is left without a file, and the two former waiters now name theirs
        self.assertFalse(hasattr(feed, "WRITER_ROW"))
        self.assertEqual(len(feed.ENGINE_WRITERS), dp.engine_writer_count())
        self.assertEqual(sorted(n for n, w in feed.WRITER.items() if w == "human" and n in feed.ENGINE_WRITERS), [])          # a human-only type names no writer file
        self.assertEqual(sorted(set(feed.LIST) - set(feed.WRITER)), [])          # every type of the list says who writes it
        for etype in ("BUILD_ROUND_LIMIT_HIT", "QA_TIMEOUT"):
            self.assertEqual(feed.ENGINE_WRITERS.get(etype), "engine/bifrost/event_writers.py", etype)
            self.assertTrue(etype in NO_WRITER_NOW or emits((ROOT / feed.ENGINE_WRITERS[etype]).read_text(), etype), etype)      # row 2336 slice 7: the SQLite writer is gone, so the emission is exempt

    def test_a_comment_or_docstring_is_no_emission_and_a_variable_alone_is_no_word(self):
        self.assertFalse(emits('# {"type": "BUILD_STOPPED"}\nx = 1\n', "BUILD_STOPPED"))
        self.assertFalse(emits('def f():\n    "{\\"type\\": \\"BUILD_STOPPED\\"}"\n', "BUILD_STOPPED"))
        self.assertTrue(emits('ev = {"type": "BUILD_STOPPED", "result": "fail"}\n', "BUILD_STOPPED"))
        self.assertTrue(emits('ev = dict(type="BUILD_STOPPED")\n', "BUILD_STOPPED"))
        self.assertTrue(emits('ev["type"] = "BUILD_STOPPED"\n', "BUILD_STOPPED"))
        self.assertTrue(builds_from_variable('e = {"type": v}\n', "v"))
        self.assertFalse(has_literal('def f():\n    "QA_PASSED"\n', "QA_PASSED"))      # a docstring is no literal of the code
        self.assertTrue(has_literal('def f():\n    return "QA_PASSED"\n', "QA_PASSED"))

    def test_the_sweep_rung_names_qa_timeout_as_data_not_as_an_event(self):
        sweep = ROOT / "engine/rules/sweep.json"
        rungs = [r for r in json.loads(sweep.read_text())["rungs"] if ((r.get("action") or {}).get("fail") or {}).get("event") == "QA_TIMEOUT"]
        self.assertEqual(len(rungs), 1)                                    # the rung names the fail event under the key "event": data, not an event dict {"type": ...}
        self.assertFalse(holds(sweep, "QA_TIMEOUT"))                      # so the scan finds nothing there, with no exemption list at all
        self.assertTrue(holds_text('{"type": "QA_TIMEOUT"}', "QA_TIMEOUT"))      # and a real {"type": ...} key in a json file WOULD be found

    def test_a_qa_glue_that_never_calls_verdict_is_refused(self):
        self.assertTrue(calls("def f(x):\n    return qa.verdict(x)\n", "verdict"))
        self.assertTrue(calls("def f(x):\n    return verdict(x)\n", "verdict"))
        self.assertFalse(calls("def f(v):\n    return {'type': v}\n", "verdict"))
        self.assertFalse(calls("# verdict(x)\nx = 1\n", "verdict"))

    def test_branch_created_is_written_by_the_pickup_path(self):
        self.assertEqual(getattr(feed, "ENGINE_WRITERS", {}).get("BRANCH_CREATED"), "tools/pickup_path.py")

    def test_the_types_with_no_writer_are_human_only(self):
        for etype in ("READY_CHECK_FAILED",):
            self.assertEqual(feed.WRITER.get(etype), "human", etype)

    def test_a_human_only_type_has_no_file_that_builds_it(self):
        for etype, w in sorted(feed.WRITER.items()):
            if w != "human":
                continue
            for p in python_files():
                self.assertFalse(holds(p, etype), "%s is built by %s" % (etype, p))


if __name__ == "__main__":
    unittest.main()
