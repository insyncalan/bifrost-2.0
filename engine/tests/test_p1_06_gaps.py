"""P1-06 gaps: backup + checksum after each write. The first tests read the backup after a run of writes; these pin it write by write.
Pinned: the backup grows by one line at each accepted write and holds that event with the chain value of the ledger so far; a duplicate, a rejected and a conflicting write add no line;
a replayed item is backed up at once; verify names a changed checksum, a changed event and a missing line; a ledger with no backup file is told; a restore refuses a changed checksum and a path that is there.
Run: cd engine && python3 -m unittest tests.test_p1_06_gaps"""
import hashlib
import json
import os
import unittest
from pathlib import Path

from tests.test_p1_ledger_gateway import Case, T0, env


def sha(prev, event_row):
    body = json.dumps(event_row, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256((prev + body).encode("utf-8")).hexdigest()


class BackupAfterEachWrite(Case):
    def backup(self):
        return [json.loads(x) for x in Path(self.path + ".backup.jsonl").read_text(encoding="utf-8").splitlines()]

    def test_1_each_accepted_write_adds_one_line_with_the_chain_value_so_far(self):
        for i in range(1, 4):
            self.gw.append(env(seq=i, kind="TICKET_CREATED" if i == 1 else "HOLD_SET"))
            lines = self.backup()
            self.assertEqual(len(lines), i)
            self.assertEqual(lines[-1]["event"]["seq"], i)
            self.assertEqual(lines[-1]["sha256"], self.gw.checksum())
            self.assertEqual(len(lines[-1]["sha256"]), 64)

    def test_2_the_checksum_of_a_line_is_the_sha256_of_the_line_before_plus_its_event(self):
        self.gw.append(env())
        self.gw.append(env(seq=2, kind="HOLD_SET"))
        a, b = self.backup()
        self.assertEqual(a["sha256"], sha("", a["event"]))
        self.assertEqual(b["sha256"], sha(a["sha256"], b["event"]))
        self.assertNotEqual(a["sha256"], b["sha256"])

    def test_3_a_duplicate_a_rejected_and_a_conflicting_write_add_no_line(self):
        self.assertEqual(self.gw.append(env())["status"], "accepted")
        before = Path(self.path + ".backup.jsonl").read_bytes()
        self.assertEqual(self.gw.append(env())["status"], "duplicate")
        self.assertEqual(self.gw.append(env(kind="READY_CHECK_PASSED"))["status"], "rejected")
        self.assertEqual(self.gw.append(env(seq=1, sid="other-1", kind="HOLD_SET"))["status"], "conflict")
        self.assertEqual(Path(self.path + ".backup.jsonl").read_bytes(), before)
        self.assertEqual(self.gw.verify_backup(), [])

    def test_4_an_event_taken_in_by_a_replay_is_in_the_backup_at_once(self):
        e = env(sid="late")
        del e["seq"]
        self.dume.queue_out(self.path, e, T0)
        self.assertEqual(self.gw.replay()["applied"], 1)
        lines = self.backup()
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["sha256"], self.gw.checksum())

    def test_5_verify_names_a_changed_checksum_and_a_missing_last_line(self):
        self.gw.append(env())
        self.gw.append(env(seq=2, kind="HOLD_SET"))
        p = Path(self.path + ".backup.jsonl")
        good = p.read_text(encoding="utf-8")
        first = json.loads(good.splitlines()[0])
        p.write_text(good.replace(first["sha256"], "0" * 64), encoding="utf-8")
        found = self.gw.verify_backup()
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith("line 1 of the backup does not chain"), found)
        p.write_text(good.splitlines()[0] + "\n", encoding="utf-8")
        self.assertEqual(self.gw.verify_backup(), ["the ledger holds 2 event(s), the backup 1"])

    def test_6_a_gateway_with_no_backup_says_so_and_a_missing_file_is_not_called_good(self):
        gw = self.dume.Gateway(os.path.join(self.dir.name, "other.db"), backup=False, now=lambda: T0)
        self.addCleanup(gw.close)
        self.assertEqual(gw.verify_backup(), ["there is no backup file"])
        self.gw.append(env())
        os.remove(self.path + ".backup.jsonl")
        with self.assertRaises(FileNotFoundError):
            self.gw.verify_backup()

    def test_7_a_restore_refuses_a_changed_checksum_and_a_path_that_is_there(self):
        self.gw.append(env())
        self.gw.append(env(seq=2, kind="HOLD_SET"))
        p = Path(self.path + ".backup.jsonl")
        good = p.read_text(encoding="utf-8")
        new = os.path.join(self.dir.name, "again.db")
        p.write_text(good.replace("HOLD_SET", "HOLD_SEX"), encoding="utf-8")
        with self.assertRaises(ValueError) as c:
            self.dume.restore(str(p), new)
        self.assertEqual(str(c.exception), "line 2 of the backup does not chain: nothing was restored")
        self.assertFalse(os.path.exists(new))
        p.write_text(good, encoding="utf-8")
        with self.assertRaises(FileExistsError):
            self.dume.restore(str(p), self.path)


if __name__ == "__main__":
    unittest.main()
