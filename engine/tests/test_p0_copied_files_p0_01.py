"""P0-01: pin docs/copied-files.tsv against drift.

Each tsv row has new_path, origin, origin_version, sha256 (first 12 hex chars of sha256 over the file bytes, not a git blob).
For rows marked 'identical tree' the file must still match, except files listed in CHANGED (edited after the copy) or MISSING
(not at the tsv path now). A listed entry that is no longer true fails the test, so the lists cannot rot.
"""
import hashlib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
TSV = ROOT / "docs" / "copied-files.tsv"
P0_01_PATHS = ("engine/run_tests.py", "engine/xstate/package.json", "engine/xstate/package-lock.json")

CHANGED = {
    "engine/bifrost/cli.py": "changed after the copy by ce47812",
    "engine/bifrost/common.py": "changed after the copy by ce47812",
    "engine/bifrost/importer.py": "changed after the copy by ce47812",
    "engine/bifrost/ledger.py": "changed after the copy by ce47812",
    "engine/bifrost/lint.py": "changed after the copy by 944985f",
    "engine/bifrost/readapi.py": "changed after the copy by ce47812",
    "engine/bifrost/replay.py": "changed after the copy by ce47812",
    "engine/bifrost/roles.py": "changed after the copy by 386aaf3",
    "engine/bifrost/scheduler.py": "changed after the copy by ce47812",
    "engine/bifrost/xengine.py": "changed after the copy by ce47812",
    "engine/diagrams/stages-xstate.mmd": "changed after the copy by 1670d94",
    "engine/smoke.sh": "changed after the copy by 31b23b9",
    "engine/tests/test_9_4_26_11.py": "changed after the copy by cf2f003",
    "engine/tests/test_routes_diagram_x6_x9.py": "changed after the copy by 1670d94",
    "engine/tests/test_smoke_14.py": "changed after the copy by 1670d94",
    "engine/tests/test_state_names_x11.py": "changed after the copy by 69ff191",
    "engine/xstate/diagram.mjs": "changed after the copy by 1670d94",
    "engine/xstate/package.json": "changed after the copy by 31b23b9",
    "engine/xstate/routes.mjs": "changed after the copy by 1670d94",
}
MISSING = {
    "engine/tests/test_diagram_landings_25_11.py": "file not at its tsv path now",
    "engine/tests/test_lang_x11_released_26_11.py": "file not at its tsv path now",
    "engine/tests/test_x13_landings_26_11.py": "file not at its tsv path now",
}


def rows(tsv=TSV, root=ROOT):
    lines = Path(tsv).read_text(encoding="utf-8").splitlines()[1:]
    return [dict(zip(("path", "origin", "version", "sha"), ln.split("\t"))) for ln in lines if ln.strip()]


def sha12(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:12]


def problems(tsv=TSV, root=ROOT, changed=CHANGED, missing=MISSING):
    """Return a list of one-line problems; empty means the record matches the tree."""
    out = []
    ident = {r["path"]: r for r in rows(tsv) if "identical tree" in r["version"]}
    for p, r in sorted(ident.items()):
        f = Path(root) / p
        if not f.is_file():
            if p not in missing:
                out.append(f"missing and not allow-listed: {p}")
            continue
        if p in missing:
            out.append(f"stale MISSING entry (file exists): {p}")
        same = sha12(f) == r["sha"]
        if not same and p not in changed:
            out.append(f"drift not allow-listed: {p}")
        if same and p in changed:
            out.append(f"stale CHANGED entry (sha equals tsv): {p}")
    for p in list(changed) + list(missing):
        if p not in ident:
            out.append(f"allow-list entry has no identical-tree row: {p}")
    return out


class CopiedFilesRecord(unittest.TestCase):
    def test_p0_01_paths_have_one_row_each(self):
        paths = [r["path"] for r in rows()]
        for p in P0_01_PATHS:
            self.assertEqual(paths.count(p), 1, p)

    def test_identical_tree_rows_match_tree(self):
        self.assertEqual(problems(), [])

    def test_allow_list_has_reasons(self):
        for p, why in {**CHANGED, **MISSING}.items():
            self.assertTrue(why.strip(), p)


if __name__ == "__main__":
    unittest.main()
