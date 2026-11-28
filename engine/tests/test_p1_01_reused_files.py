"""P1-01 box: "Reused: db.py, replay.py (as is); migrations, envelope.py, roles.py, ledger.py (changes); TOWER dume_consumer.py, dume_queue.py, dume_client.py, gh_shared.py,
dume_watch.py; WIP x-ir2, m-ir8 (set to 10 min), y-ir16 (untested: run their tests first)."
Pins what is on main for that row: the reused files are there, db.py and replay.py hold no legacy marker and keep their names, the five TOWER files are in engine/tower, and
the three WIP ideas are on main under the names below (one write path, the 10 minute future limit, the event id shape).
LIMIT: 'as is' is not pinned as a diff or a hash: the proxy is "no legacy / deprecated / compat / shim / TODO / FIXME token, standard library plus db.py <-> replay.py and replay.py -> common.py only,
the public function names". 'changes' (migrations, envelope.py, roles.py, ledger.py) is not pinned as a change: only that the files are there and used (P1-02..P1-09 change them).
The five TOWER files are only checked as present, valid Python and used by the callers named below; the tower tests import dume_queue and dume_consumer from the tower copy (~/wo), a copy that differs byte for byte from engine/tower (cmp, 28-11), so they are NOT a run of these files. dume_watch.py has no caller or test on main. The WIP branches x-ir2 (f955c46), m-ir8 (1540275), y-ir16 (136e7ed) are not in this repository:
what they hold, and their own tests, are NOT CHECKED."""
import ast
import re
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))

TOWER_FILES = ("dume_consumer.py", "dume_queue.py", "dume_client.py", "gh_shared.py", "dume_watch.py")
LEGACY = re.compile(r"legacy|deprecated|compat|shim|todo|fixme", re.I)


def imports_of(path):
    names = set()
    for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(n, ast.Import):
            names |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            names.add(("." * n.level) + (n.module or ""))
    return names


def functions_of(path):
    return [n.name for n in ast.parse(path.read_text(encoding="utf-8")).body if isinstance(n, ast.FunctionDef)]


class P101ReusedFiles(unittest.TestCase):
    def test_db_and_replay_are_there_with_the_function_names_the_engine_calls(self):
        self.assertEqual(functions_of(ENGINE / "bifrost" / "db.py"), ["connect", "migrate", "_applied", "_apply", "_already_there", "canon", "append_event"])
        self.assertEqual(functions_of(ENGINE / "bifrost" / "replay.py"), ["apply_to_row", "table_rows", "rebuild", "mismatches"])

    def test_db_and_replay_hold_no_legacy_marker(self):
        for f in ("db.py", "replay.py"):
            self.assertEqual(LEGACY.findall((ENGINE / "bifrost" / f).read_text(encoding="utf-8")), [], f)

    def test_db_and_replay_import_the_standard_library_and_only_common_and_db(self):
        self.assertEqual(imports_of(ENGINE / "bifrost" / "db.py"), {"json", "sqlite3", "pathlib", ".replay"})
        self.assertEqual(imports_of(ENGINE / "bifrost" / "replay.py"), {"json", ".common", ".db"})

    def test_the_migrations_the_row_names_are_on_main_in_name_order(self):
        names = sorted(p.name for p in (ENGINE / "migrations").glob("*.sql"))
        for want in ("0001_scaffold_events_tickets.sql", "0006_append_only_doors.sql", "0008_ledger_gateway.sql"):
            self.assertIn(want, names)
        self.assertEqual(names[:8], [f"000{i}" + n[4:] for i, n in enumerate(names[:8], 1)])

    def test_the_four_files_of_the_changes_group_are_there_and_other_modules_use_them(self):
        user = {}
        for p in (ENGINE / "bifrost").glob("*.py"):
            for name in ("envelope", "roles", "ledger"):
                if re.search(rf"^\s*(from \.{name} import|from \. import .*\b{name}\b|from bifrost\.{name} import|from bifrost import .*\b{name}\b)", p.read_text(encoding="utf-8"), re.M):
                    user.setdefault(name, []).append(p.name)
        self.assertTrue(all(user.get(n) for n in ("envelope", "roles", "ledger")), user)
        from bifrost import envelope, ledger, roles
        self.assertEqual(roles.ROLES[:2], ("FDE", "Product Manager"))
        self.assertIn("Dum-E", roles.LEDGER_ROLES)
        self.assertEqual(envelope.STATES, tuple(f"S{n}" for n in range(8)))
        self.assertTrue(callable(ledger.default_engine))

    def test_the_five_tower_files_are_in_engine_tower_and_are_python(self):
        for f in TOWER_FILES:
            p = ENGINE / "tower" / f
            self.assertTrue(p.is_file(), f)
            self.assertTrue(ast.parse(p.read_text(encoding="utf-8")).body, f)

    def test_the_callers_on_main_reach_the_tower_files_by_name(self):
        steps = (ENGINE / "release" / "dume_steps.py").read_text(encoding="utf-8")
        self.assertIn("dume_client", steps)
        self.assertIn("import dume_queue", steps)
        self.assertIn("dume_consumer", (ENGINE / "bifrost" / "gh_dume.py").read_text(encoding="utf-8"))
        self.assertIn("gh_shared", (ENGINE / "tower" / "dume_consumer.py").read_text(encoding="utf-8") + (ENGINE / "tower" / "dume_queue.py").read_text(encoding="utf-8") + (ENGINE / "tower" / "dume_client.py").read_text(encoding="utf-8") + (ENGINE / "tower" / "dume_watch.py").read_text(encoding="utf-8"))

    def test_ir2_one_write_path_only_dume_py_inserts_into_the_ledger_tables(self):
        holders = sorted(p.name for p in (ENGINE / "bifrost").glob("*.py") if re.search(r"INSERT\s+(OR\s+\w+\s+)?INTO\s+(event_log|ticket_state)\b", p.read_text(encoding="utf-8")))
        self.assertEqual(holders, ["dume.py"])

    def test_ir8_the_future_limit_is_ten_minutes_and_not_the_300_seconds_of_the_old_branch(self):
        from bifrost import dume
        self.assertEqual(dume.FUTURE_LIMIT, 10 * 60)

    def test_ir16_the_event_id_is_source_colon_source_id(self):
        from bifrost import dume
        self.assertEqual(dume.event_id({"source": "github", "source_id": "pr:7"}), "github:pr:7")


if __name__ == "__main__":
    unittest.main()
