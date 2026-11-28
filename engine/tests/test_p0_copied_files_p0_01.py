"""P0-01: pin docs/copied-files.tsv against drift.

Each tsv row has new_path, origin, origin_version, sha256 (first 12 hex chars of sha256 over the file bytes, not a git blob).
For rows marked 'identical tree' the file must still match, except files listed in CHANGED (edited after the copy) or MISSING
(not at the tsv path now). A listed entry that is no longer true fails the test, so the lists cannot rot.
"""
import hashlib
import tempfile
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
    "engine/tests/test_6_8_paths_into_5_26_11.py": "changed after the copy by P2-18a-9 (retired commands)",
    "engine/tests/test_9_4_26_11.py": "changed after the copy by cf2f003",
    "engine/tests/test_9_5b_26_11.py": "changed after the copy by P2-18a-9 (retired commands)",
    "engine/tests/test_a17_human_26_11.py": "changed after the copy by P2-18a-9 (retired commands)",
    "engine/tests/test_a21_pin_hold_lines_26_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_box_4_3_order_key_26_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_breaker_item6_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_cli_4_1_to_4_3.py": "changed after the copy by P2-18a-9 (retired commands)",
    "engine/tests/test_cli_importer_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_cli_needs_25_11.py": "changed after the copy by P2-18a-9 (retired commands)",
    "engine/tests/test_closed_4_5.py": "changed after the copy by 8604b05",
    "engine/tests/test_closed_again_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_doors_25_11.py": "changed after the copy by P2-18a-9 (retired commands)",
    "engine/tests/test_f18_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_facts_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_facts_9_5_26_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_fold_stage5_24_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_gaps_old_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_hawkeye_4_4_owner_words_26_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_hold_dr16_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_import_rules_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_lang_4_4_owner_26_11.py": "changed after the copy by P2-18a-9 (retired commands)",
    "engine/tests/test_lang_9_5_cli_26_11.py": "changed after the copy by P2-18a-9 (retired commands)",
    "engine/tests/test_merge_evidence_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_mutants_python_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_not_planned_opens_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_pins_4_4.py": "changed after the copy by 8604b05",
    "engine/tests/test_python_findings_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_readapi_8_1.py": "changed after the copy by P2-18a-9 (retired commands)",
    "engine/tests/test_reader_0500_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_reader_0525_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_reader_0614_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_reader_0743_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_rebuild_r2_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_released_open_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_repairs_r_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_repairs_s_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_retry_4_3_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_routes_diagram_x6_x9.py": "changed after the copy by 1670d94",
    "engine/tests/test_rulings_0710_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_saved_ledger_25_11.py": "changed after the copy by P2-18a-9 (retired commands)",
    "engine/tests/test_second_import_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_smoke_14.py": "changed after the copy by 1670d94",
    "engine/tests/test_state_names_x11.py": "changed after the copy by 69ff191",
    "engine/tests/test_stop_3_12.py": "changed after the copy by 8604b05",
    "engine/tests/test_tag_release_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_tag_seen_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_ticks_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_two_writers_25_11.py": "changed after the copy by 8604b05",
    "engine/tests/test_upgrade_25_11.py": "changed after the copy by 8604b05",
    "engine/xstate/diagram.mjs": "changed after the copy by 1670d94",
    "engine/xstate/package.json": "changed after the copy by 31b23b9",
    "engine/xstate/routes.mjs": "changed after the copy by 1670d94",
}
MISSING = {
    "engine/bifrost/importer.py": "deleted by 8604b05 (old importer and its tests), file not at its tsv path now",
    "engine/tests/test_7_2_26_11.py": "deleted by 8604b05 (old importer and its tests), file not at its tsv path now",
    "engine/tests/test_7_2_skipped_fields_26_11.py": "deleted by 8604b05 (old importer and its tests), file not at its tsv path now",
    "engine/tests/test_d36_pin_reason_26_11.py": "deleted by 8604b05 (old importer and its tests), file not at its tsv path now",
    "engine/tests/test_diagram_landings_25_11.py": "file not at its tsv path now",
    "engine/tests/test_exact_release_25_11.py": "deleted by 8604b05 (old importer and its tests), file not at its tsv path now",
    "engine/tests/test_imported_stamp_25_11.py": "deleted by 8604b05 (old importer and its tests), file not at its tsv path now",
    "engine/tests/test_imported_tag_25_11.py": "deleted by 8604b05 (old importer and its tests), file not at its tsv path now",
    "engine/tests/test_importer_7_1_7_2.py": "deleted by 8604b05 (old importer and its tests), file not at its tsv path now",
    "engine/tests/test_importer_pins_25_11.py": "deleted by 8604b05 (old importer and its tests), file not at its tsv path now",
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

    def test_identical_tree_row_set_is_pinned(self):
        # a deliberate add/remove of an identical-tree row updates this pin in the same change
        paths = sorted(r["path"] for r in rows() if "identical tree" in r["version"])
        self.assertEqual(len(paths), 314)
        self.assertEqual(hashlib.sha256("\n".join(paths).encode()).hexdigest()[:12], "a4f58cd8ef69")


class ProblemsBranches(unittest.TestCase):
    """problems() on a tmp fixture: tiny tsv, tiny tree."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "a.txt").write_bytes(b"alpha")
        (self.root / "b.txt").write_bytes(b"beta")
        self.sha_a, self.sha_b = sha12(self.root / "a.txt"), sha12(self.root / "b.txt")

    def run_problems(self, rows_, **kw):
        tsv = self.root / "t.tsv"
        head = "new_path\torigin\torigin_version\tsha256\n"
        tsv.write_text(head + "".join(f"{p}\to\tbundle (identical tree)\t{s}\n" for p, s in rows_), encoding="utf-8")
        kw.setdefault("changed", {})
        kw.setdefault("missing", {})
        return problems(tsv=tsv, root=self.root, **kw)

    def test_clean_fixture_returns_empty(self):
        self.assertEqual(self.run_problems([("a.txt", self.sha_a), ("b.txt", self.sha_b)]), [])

    def test_stale_changed_entry_reported(self):
        got = self.run_problems([("a.txt", self.sha_a)], changed={"a.txt": "x"})
        self.assertEqual(got, ["stale CHANGED entry (sha equals tsv): a.txt"])

    def test_stale_missing_entry_reported(self):
        got = self.run_problems([("a.txt", self.sha_a)], missing={"a.txt": "x"})
        self.assertEqual(got, ["stale MISSING entry (file exists): a.txt"])

    def test_allow_entry_without_row_reported(self):
        got = self.run_problems([("a.txt", self.sha_a)], changed={"b.txt": "x"}, missing={"c.txt": "x"})
        self.assertEqual(got, ["allow-list entry has no identical-tree row: b.txt",
                               "allow-list entry has no identical-tree row: c.txt"])


if __name__ == "__main__":
    unittest.main()
