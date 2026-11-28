"""P10-04: board Status/Release written only by Dum-E's mirror (the mirror-only-writes scan).
The engine source (not the tests) is parsed with ast; every place that can write a board field is found by its marks, never by a text grep:
  - a string constant that is the Dum-E op "project.field.set" (a request that writes a board field, or the code that carries one out),
  - a string constant naming a GraphQL write or a gh edit: updateProjectV2ItemFieldValue, item-edit,
  - a dict {"kind": "BOARD_SET"} (an ORDER to write) and a dict {"kind": "BOARD_MIRRORED"} (the RECORD of a write).
The set of modules per mark is pinned. A new module that writes (or orders, or records) a board field fails here until the allowed set is changed on purpose.
Pins existing behaviour: GREEN by design on the base.

Allowed writer set pinned today (ALLOWED_FIELD_SET):
  - bifrost/gh_dume.py: the mirror's request builder (DumeGh.field_set).
  - tower/dume_consumer.py and tower/dume_queue.py: Dum-E itself (carries the op out; op allow-list and validation).
  - tower/dume_cli.py:225: Dum-E's own manual CLI (project-set); read as Dum-E itself, so it is in the set.

NAMED KNOWN EXCEPTION (KNOWN_EXCEPTIONS): release/nightly_handover.py:132 writes Release (project.field.set on the tickets it files) without the mirror.
It is pinned as part of today's allowed set, not a failure; it is decided later whether it is removed."""
import ast
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent

FIELD_SET_OP = "project.field.set"
WRITE_WORDS = ("updateProjectV2ItemFieldValue", "item-edit")

# module (relative to engine/) -> why it names the op. The mirror and Dum-E first; then the named known exception.
ALLOWED_FIELD_SET = {
    "bifrost/gh_dume.py": "mirror: builds the project.field.set request (DumeGh.field_set), the only sender the mirror uses",
    "tower/dume_consumer.py": "Dum-E: carries the op out (op_field_set)",
    "tower/dume_queue.py": "Dum-E: the op allow-list and its validation",
    "tower/dume_cli.py": "Dum-E itself: its manual CLI (project-set, line 225) sends the op by hand",
    "release/nightly_handover.py": "KNOWN EXCEPTION: writes Release on the tickets it files, without the mirror (see KNOWN_EXCEPTIONS)",
}
# KNOWN EXCEPTION: release/nightly_handover.py:132 writes Release without the mirror
KNOWN_EXCEPTIONS = {"release/nightly_handover.py": "writes Release at line 132 without the mirror; it is decided later whether it is removed"}
ALLOWED_BOARD_SET_ORDERS = {"bifrost/drift.py"}              # orders only: never a write
ALLOWED_BOARD_MIRRORED_RECORDS = {"bifrost/board_mirror_step.py"}   # the record, appended after the mirror's send succeeded


def _consts(tree):
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            yield n.lineno, n.value


def scan_source(src):
    """-> {"field_set": [lines], "write_words": [(line, word)], "board_set": [lines], "board_mirrored": [lines]} for one source text."""
    tree = ast.parse(src)
    out = {"field_set": [], "write_words": [], "board_set": [], "board_mirrored": []}
    for line, v in _consts(tree):
        if v == FIELD_SET_OP:
            out["field_set"].append(line)
        for w in WRITE_WORDS:
            if w in v:
                out["write_words"].append((line, w))
    for n in ast.walk(tree):
        if isinstance(n, ast.Dict):
            for k, v in zip(n.keys, n.values):
                if isinstance(k, ast.Constant) and k.value == "kind" and isinstance(v, ast.Constant):
                    if v.value == "BOARD_SET":
                        out["board_set"].append(v.lineno)
                    elif v.value == "BOARD_MIRRORED":
                        out["board_mirrored"].append(v.lineno)
    return out


def engine_sources():
    for p in sorted(ENGINE.rglob("*.py")):
        rel = p.relative_to(ENGINE)
        if "tests" in rel.parts or "__pycache__" in rel.parts:
            continue
        yield rel.as_posix(), p


def scan_engine():
    found = {"field_set": {}, "write_words": {}, "board_set": {}, "board_mirrored": {}}
    for rel, p in engine_sources():
        got = scan_source(p.read_text(encoding="utf-8"))
        for k, v in got.items():
            if v:
                found[k][rel] = v
    return found


class MirrorOnlyWrites(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.found = scan_engine()

    def test_the_scan_sees_the_engine(self):
        self.assertGreater(len(list(engine_sources())), 30)      # a scan that found no files would pass every pin below

    def test_the_modules_that_name_the_field_set_op_are_exactly_the_allowed_ones(self):
        got = {f: lines for f, lines in self.found["field_set"].items()}
        self.assertEqual(sorted(got), sorted(ALLOWED_FIELD_SET), "board field writers (file: lines): %r; a new writer must be added to the allowed set on purpose first" % got)

    def test_the_known_exceptions_are_inside_the_allowed_set_and_still_write(self):
        self.assertEqual(sorted(KNOWN_EXCEPTIONS), ["release/nightly_handover.py"])
        for f in KNOWN_EXCEPTIONS:
            self.assertIn(f, ALLOWED_FIELD_SET)
            self.assertIn(f, self.found["field_set"], "%s no longer writes: drop it from KNOWN_EXCEPTIONS and ALLOWED_FIELD_SET" % f)

    def test_no_graphql_mutation_and_no_gh_item_edit_in_the_engine(self):
        self.assertEqual(self.found["write_words"], {})

    def test_board_set_orders_come_only_from_drift(self):
        self.assertEqual(sorted(self.found["board_set"]), sorted(ALLOWED_BOARD_SET_ORDERS), "BOARD_SET dicts at %r" % self.found["board_set"])

    def test_board_mirrored_records_are_appended_only_by_the_mirror_step(self):
        self.assertEqual(sorted(self.found["board_mirrored"]), sorted(ALLOWED_BOARD_MIRRORED_RECORDS), "BOARD_MIRRORED dicts at %r" % self.found["board_mirrored"])

    def test_the_mirror_step_sends_only_through_field_set(self):
        # board_mirror_step.py itself carries no op name: its one write is DumeGh.field_set
        self.assertNotIn("bifrost/board_mirror_step.py", self.found["field_set"])
        tree = ast.parse((ENGINE / "bifrost/board_mirror_step.py").read_text(encoding="utf-8"))
        calls = [n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "field_set"]
        self.assertEqual(len(calls), 1)

    def test_regression_a_new_writer_would_be_seen(self):
        bad = scan_source('def f(req):\n    return req("project.field.set", {"field": "Status"})\n')
        self.assertEqual(bad["field_set"], [2])
        self.assertEqual(scan_source('q = "mutation { updateProjectV2ItemFieldValue }"')["write_words"], [(1, "updateProjectV2ItemFieldValue")])
        self.assertEqual(scan_source('o = {"kind": "BOARD_SET"}')["board_set"], [1])
        self.assertEqual(scan_source('# project.field.set in a comment\nx = 1')["field_set"], [])      # ast, not text: a comment is not a writer


if __name__ == "__main__":
    unittest.main()
